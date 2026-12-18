"""Чистая логика сравнения двух прайс-листов (без HTTP и базы данных)."""

from dataclasses import dataclass

from app.csv_parser import PriceRow

VALID_STATUSES = (
    "increased",
    "decreased",
    "added",
    "removed",
    "stock_changed",
    "unchanged",
)


@dataclass(frozen=True)
class DiffRow:
    sku: str
    name: str
    old_price_kop: int | None
    new_price_kop: int | None
    delta_kop: int | None
    delta_pct: float | None
    old_stock: int | None
    new_stock: int | None
    status: str
    is_alert: bool


def kop_to_rub(value: int | None) -> float | None:
    """Переводит копейки в рубли для ответа API и экспорта."""
    if value is None:
        return None
    return round(value / 100, 2)


def compute_diff(
    old_rows: list[PriceRow],
    new_rows: list[PriceRow],
    alert_threshold_pct: float = 10.0,
) -> list[DiffRow]:
    """Сравнивает старый и новый прайс-листы по артикулу (sku)."""
    old_map = {row.sku: row for row in old_rows}
    new_map = {row.sku: row for row in new_rows}
    result: list[DiffRow] = []

    for sku in sorted(old_map.keys() | new_map.keys()):
        old = old_map.get(sku)
        new = new_map.get(sku)

        if old is None and new is not None:
            result.append(
                DiffRow(
                    sku=sku,
                    name=new.name,
                    old_price_kop=None,
                    new_price_kop=new.price_kop,
                    delta_kop=None,
                    delta_pct=None,
                    old_stock=None,
                    new_stock=new.stock,
                    status="added",
                    is_alert=False,
                )
            )
            continue

        if new is None and old is not None:
            result.append(
                DiffRow(
                    sku=sku,
                    name=old.name,
                    old_price_kop=old.price_kop,
                    new_price_kop=None,
                    delta_kop=None,
                    delta_pct=None,
                    old_stock=old.stock,
                    new_stock=None,
                    status="removed",
                    is_alert=False,
                )
            )
            continue

        assert old is not None and new is not None
        delta_kop = new.price_kop - old.price_kop
        if old.price_kop > 0:
            delta_pct: float | None = round((delta_kop / old.price_kop) * 100, 2)
        elif new.price_kop == 0:
            delta_pct = 0.0
        else:
            delta_pct = None

        if delta_kop > 0:
            status = "increased"
            is_alert = delta_pct is None or delta_pct >= alert_threshold_pct
        elif delta_kop < 0:
            status = "decreased"
            is_alert = False
        elif old.stock != new.stock:
            status = "stock_changed"
            is_alert = False
        else:
            status = "unchanged"
            is_alert = False

        result.append(
            DiffRow(
                sku=sku,
                name=new.name,
                old_price_kop=old.price_kop,
                new_price_kop=new.price_kop,
                delta_kop=delta_kop,
                delta_pct=delta_pct,
                old_stock=old.stock,
                new_stock=new.stock,
                status=status,
                is_alert=is_alert,
            )
        )

    return result
