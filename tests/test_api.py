"""Интеграционные тесты FastAPI + SQLite + миграций."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.database import apply_migrations, init_db, open_db
from app.main import create_app


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "test_price_diff.db"


@pytest.fixture
def client(db_path: Path) -> Iterator[TestClient]:
    settings = Settings(db_path=db_path, max_upload_mb=1, default_alert_threshold_pct=10.0)
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def test_health_and_config(client: TestClient) -> None:
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_cfg = client.get("/api/config")
    assert r_cfg.status_code == 200
    assert r_cfg.json() == {"default_alert_threshold_pct": 10.0, "max_upload_mb": 1}


def test_migration_preserves_existing_rows_and_is_idempotent(db_path: Path) -> None:
    apply_migrations(db_path, max_version=1)
    with open_db(db_path) as conn:
        conn.execute("INSERT INTO suppliers (name, created_at) VALUES ('OldSup', '2026-01-01')")
        conn.execute(
            """
            INSERT INTO comparisons (
                supplier_id, old_filename, new_filename, alert_threshold_pct, created_at
            ) VALUES (1, 'a.csv', 'b.csv', 10.0, '2026-01-01')
            """
        )

    init_db(db_path)
    init_db(db_path)

    with open_db(db_path) as conn:
        row = conn.execute("SELECT summary_note FROM comparisons WHERE id = 1").fetchone()
        assert row is not None and row["summary_note"] == ""
        versions = [r["version"] for r in conn.execute("SELECT version FROM schema_migrations")]
        assert versions == [1, 2]


def test_full_comparison_lifecycle(client: TestClient, db_path: Path) -> None:
    old_csv = "Артикул;Название;Цена;Остаток\nD-1;Джинсы Синие;1000;10\nD-2;Куртка;2000;5\n"
    new_csv = "Артикул;Название;Цена;Остаток\nD-1;Джинсы Синие;1200;8\nD-3;=cmd;500;2\n"

    r_post = client.post(
        "/api/comparisons",
        data={
            "supplier_name": "Тест Поставщик",
            "alert_threshold_pct": "10",
            "summary_note": "первая проверка",
        },
        files={
            "old_file": ("old.csv", old_csv.encode("utf-8"), "text/csv"),
            "new_file": ("new.csv", new_csv.encode("utf-8"), "text/csv"),
        },
    )
    assert r_post.status_code == 201
    comp = r_post.json()
    comp_id = comp["id"]
    assert comp["total_items"] == 3
    assert comp["increased_count"] == 1
    assert comp["removed_count"] == 1
    assert comp["added_count"] == 1
    assert comp["alerts_count"] == 1

    # Поиск по кириллице без учёта регистра
    r_items = client.get(f"/api/comparisons/{comp_id}/items", params={"search": "джинсы"})
    assert r_items.status_code == 200
    items = r_items.json()
    assert len(items) == 1
    item_id = items[0]["id"]
    assert items[0]["is_alert"] is True

    # Обновление отметки и комментария
    r_patch = client.patch(
        f"/api/items/{item_id}",
        json={"reviewed": True, "comment": "=SUM(A1) уточнить"},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["reviewed"] is True

    r_detail = client.get(f"/api/comparisons/{comp_id}")
    assert r_detail.json()["reviewed_count"] == 1

    # Экспорт CSV (BOM + защита от формул)
    r_exp = client.get(f"/api/comparisons/{comp_id}/export")
    assert r_exp.status_code == 200
    assert r_exp.content.startswith(b"\xef\xbb\xbf")
    text = r_exp.content.decode("utf-8-sig")
    assert "'=cmd" in text
    assert "'=SUM(A1)" in text

    # Проверка foreign key и каскадного удаления
    with pytest.raises(sqlite3.IntegrityError):
        with open_db(db_path) as conn:
            conn.execute(
                """
                INSERT INTO diff_items (comparison_id, sku, name, status)
                VALUES (99999, 'X', 'Bad', 'added')
                """
            )

    r_del = client.delete(f"/api/comparisons/{comp_id}")
    assert r_del.status_code == 204
    assert client.get(f"/api/comparisons/{comp_id}").status_code == 404

    with open_db(db_path) as conn:
        cnt = conn.execute("SELECT COUNT(*) AS c FROM diff_items").fetchone()["c"]
        assert cnt == 0


def test_validation_and_error_codes(client: TestClient) -> None:
    valid = b"sku,name,price\nA-1,Item,100\n"

    r_empty_sup = client.post(
        "/api/comparisons",
        data={"supplier_name": "   "},
        files={"old_file": ("o.csv", valid), "new_file": ("n.csv", valid)},
    )
    assert r_empty_sup.status_code == 400

    r_bad_csv = client.post(
        "/api/comparisons",
        data={"supplier_name": "Sup"},
        files={"old_file": ("o.csv", b"wrong,cols\n1,2\n"), "new_file": ("n.csv", valid)},
    )
    assert r_bad_csv.status_code == 400

    big = b"sku,name,price\n" + b"A,B,1\n" * 200_000
    r_big = client.post(
        "/api/comparisons",
        data={"supplier_name": "Sup"},
        files={"old_file": ("o.csv", big), "new_file": ("n.csv", valid)},
    )
    assert r_big.status_code == 413

    assert client.get("/api/comparisons/999").status_code == 404
    assert client.get("/api/comparisons/999/items").status_code == 404
    assert client.get("/api/comparisons/1/items", params={"status": "nope"}).status_code == 400
    assert client.patch("/api/items/999", json={"reviewed": True}).status_code == 404
    assert client.delete("/api/comparisons/999").status_code == 404
