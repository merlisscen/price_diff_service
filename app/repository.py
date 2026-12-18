"""SQL-запросы к базе SQLite (INSERT, SELECT, JOIN, GROUP BY, UPDATE, DELETE)."""

import sqlite3
from typing import Any

from app.database import utc_now_iso
from app.diff_engine import DiffRow, kop_to_rub

_SUMMARY_SELECT = """
SELECT
    c.id,
    c.supplier_id,
    s.name AS supplier_name,
    c.old_filename,
    c.new_filename,
    c.alert_threshold_pct,
    c.summary_note,
    c.created_at,
    COUNT(d.id) AS total_items,
    COALESCE(SUM(CASE WHEN d.status = 'increased' THEN 1 ELSE 0 END), 0)
        AS increased_count,
    COALESCE(SUM(CASE WHEN d.status = 'decreased' THEN 1 ELSE 0 END), 0)
        AS decreased_count,
    COALESCE(SUM(CASE WHEN d.status = 'added' THEN 1 ELSE 0 END), 0)
        AS added_count,
    COALESCE(SUM(CASE WHEN d.status = 'removed' THEN 1 ELSE 0 END), 0)
        AS removed_count,
    COALESCE(SUM(CASE WHEN d.status = 'stock_changed' THEN 1 ELSE 0 END), 0)
        AS stock_changed_count,
    COALESCE(SUM(CASE WHEN d.status = 'unchanged' THEN 1 ELSE 0 END), 0)
        AS unchanged_count,
    COALESCE(SUM(CASE WHEN d.is_alert = 1 THEN 1 ELSE 0 END), 0)
        AS alerts_count,
    COALESCE(SUM(CASE WHEN d.reviewed = 1 THEN 1 ELSE 0 END), 0)
        AS reviewed_count
FROM comparisons c
JOIN suppliers s ON s.id = c.supplier_id
LEFT JOIN diff_items d ON d.comparison_id = c.id
"""

_SUMMARY_GROUP_BY = """
GROUP BY
    c.id, c.supplier_id, s.name, c.old_filename, c.new_filename,
    c.alert_threshold_pct, c.summary_note, c.created_at
"""

_SORT_COLUMNS = {
    "sku": "sku",
    "delta_abs": "ABS(COALESCE(delta_kop, 0))",
    "delta_pct": "COALESCE(delta_pct, -999999)",
    "new_price": "COALESCE(new_price_kop, -1)",
    "status": "status",
}


def _row_to_item(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "comparison_id": row["comparison_id"],
        "sku": row["sku"],
        "name": row["name"],
        "old_price": kop_to_rub(row["old_price_kop"]),
        "new_price": kop_to_rub(row["new_price_kop"]),
        "delta_abs": kop_to_rub(row["delta_kop"]),
        "delta_pct": row["delta_pct"],
        "old_stock": row["old_stock"],
        "new_stock": row["new_stock"],
        "status": row["status"],
        "is_alert": bool(row["is_alert"]),
        "reviewed": bool(row["reviewed"]),
        "comment": row["comment"],
    }


def _escape_like(value: str) -> str:
    return value.replace("!", "!!").replace("%", "!%").replace("_", "!_")


def get_or_create_supplier(conn: sqlite3.Connection, name: str, created_at: str) -> int:
    conn.execute(
        "INSERT OR IGNORE INTO suppliers (name, created_at) VALUES (?, ?)",
        (name, created_at),
    )
    row = conn.execute("SELECT id FROM suppliers WHERE name = ?", (name,)).fetchone()
    assert row is not None
    return int(row["id"])


def create_comparison(
    conn: sqlite3.Connection,
    *,
    supplier_name: str,
    old_filename: str,
    new_filename: str,
    alert_threshold_pct: float,
    summary_note: str,
    items: list[DiffRow],
) -> int:
    """Сохраняет поставщика, сверку и все её строки в рамках одной транзакции."""
    now = utc_now_iso()
    supplier_id = get_or_create_supplier(conn, supplier_name, now)
    cur = conn.execute(
        """
        INSERT INTO comparisons (
            supplier_id, old_filename, new_filename,
            alert_threshold_pct, created_at, summary_note
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (supplier_id, old_filename, new_filename, alert_threshold_pct, now, summary_note),
    )
    assert cur.lastrowid is not None
    comparison_id = int(cur.lastrowid)

    conn.executemany(
        """
        INSERT INTO diff_items (
            comparison_id, sku, name, old_price_kop, new_price_kop,
            delta_kop, delta_pct, old_stock, new_stock, status, is_alert
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                comparison_id,
                item.sku,
                item.name,
                item.old_price_kop,
                item.new_price_kop,
                item.delta_kop,
                item.delta_pct,
                item.old_stock,
                item.new_stock,
                item.status,
                int(item.is_alert),
            )
            for item in items
        ],
    )
    return comparison_id


def list_comparisons(
    conn: sqlite3.Connection, *, supplier: str | None = None
) -> list[dict[str, Any]]:
    params: list[Any] = []
    where = ""
    if supplier:
        where = "WHERE py_lower(s.name) = ?"
        params.append(supplier.strip().lower())
    sql = f"{_SUMMARY_SELECT} {where} {_SUMMARY_GROUP_BY} ORDER BY c.id DESC"
    rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def get_comparison(conn: sqlite3.Connection, comparison_id: int) -> dict[str, Any] | None:
    sql = f"{_SUMMARY_SELECT} WHERE c.id = ? {_SUMMARY_GROUP_BY}"
    row = conn.execute(sql, (comparison_id,)).fetchone()
    return dict(row) if row is not None else None


def delete_comparison(conn: sqlite3.Connection, comparison_id: int) -> bool:
    cur = conn.execute("DELETE FROM comparisons WHERE id = ?", (comparison_id,))
    return cur.rowcount > 0


def list_items(
    conn: sqlite3.Connection,
    comparison_id: int,
    *,
    status: str | None = None,
    only_changed: bool = False,
    only_alerts: bool = False,
    search: str | None = None,
    sort_by: str = "sku",
    order: str = "asc",
) -> list[dict[str, Any]]:
    clauses = ["comparison_id = ?"]
    params: list[Any] = [comparison_id]

    if status:
        clauses.append("status = ?")
        params.append(status)
    if only_changed:
        clauses.append("status != 'unchanged'")
    if only_alerts:
        clauses.append("is_alert = 1")
    if search and search.strip():
        pattern = f"%{_escape_like(search.strip().lower())}%"
        clauses.append("(py_lower(sku) LIKE ? ESCAPE '!' OR py_lower(name) LIKE ? ESCAPE '!')")
        params.extend([pattern, pattern])

    sort_expr = _SORT_COLUMNS.get(sort_by, "sku")
    direction = "DESC" if order == "desc" else "ASC"
    where_sql = " AND ".join(clauses)
    sql = (
        f"SELECT * FROM diff_items WHERE {where_sql} "
        f"ORDER BY {sort_expr} {direction}, sku ASC"
    )
    rows = conn.execute(sql, params).fetchall()
    return [_row_to_item(row) for row in rows]


def update_item(
    conn: sqlite3.Connection,
    item_id: int,
    *,
    reviewed: bool | None = None,
    comment: str | None = None,
) -> dict[str, Any] | None:
    existing = conn.execute("SELECT * FROM diff_items WHERE id = ?", (item_id,)).fetchone()
    if existing is None:
        return None

    new_reviewed = int(reviewed) if reviewed is not None else int(existing["reviewed"])
    new_comment = comment.strip() if comment is not None else str(existing["comment"])
    conn.execute(
        "UPDATE diff_items SET reviewed = ?, comment = ? WHERE id = ?",
        (new_reviewed, new_comment, item_id),
    )
    refreshed = conn.execute("SELECT * FROM diff_items WHERE id = ?", (item_id,)).fetchone()
    return _row_to_item(refreshed) if refreshed is not None else None
