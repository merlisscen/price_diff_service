"""Юнит-тесты парсера CSV и движка сравнения прайс-листов."""

from pathlib import Path

import pytest

from app.csv_parser import CsvValidationError, PriceRow, parse_price_csv
from app.diff_engine import compute_diff, kop_to_rub


def test_parse_semicolon_cp1251_and_comma_price() -> None:
    text = "Артикул;Название;Цена;Остаток\nA-1;Джинсы;1 250,50 р.;12\nA-2;Ремень;500 руб.;\n"
    rows = parse_price_csv(text.encode("cp1251"))
    assert rows == [
        PriceRow(sku="A-1", name="Джинсы", price_kop=125050, stock=12),
        PriceRow(sku="A-2", name="Ремень", price_kop=50000, stock=None),
    ]


def test_parse_utf8_bom_and_english_headers_without_stock() -> None:
    text = "\ufeffsku,name,price\nSKU-1,Shirt,100.10 ₽\n"
    rows = parse_price_csv(text.encode("utf-8"))
    assert rows == [PriceRow(sku="SKU-1", name="Shirt", price_kop=10010, stock=None)]


def test_parse_missing_required_column_raises() -> None:
    with pytest.raises(CsvValidationError, match="price"):
        parse_price_csv(b"sku,name\nA-1,Item\n")


def test_parse_duplicate_sku_raises() -> None:
    with pytest.raises(CsvValidationError, match="дубликат"):
        parse_price_csv(b"sku,name,price\nA-1,One,10\nA-1,Two,20\n")


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"   \n",
        b"sku,name,price\n",
        b"sku,name,price\n,NoSku,10\n",
        b"sku,name,price\nA-1,Neg,-5\n",
        b"sku,name,price\nA-1,Bad,abc\n",
    ],
)
def test_parse_invalid_inputs_raise(payload: bytes) -> None:
    with pytest.raises(CsvValidationError):
        parse_price_csv(payload)


def test_compute_diff_all_statuses_and_alerts() -> None:
    old = [
        PriceRow("1", "High", 10000, 5),
        PriceRow("2", "Small", 10000, 5),
        PriceRow("3", "Down", 10000, 5),
        PriceRow("4", "Stock", 10000, 5),
        PriceRow("5", "Same", 10000, 5),
        PriceRow("6", "Gone", 10000, 5),
        PriceRow("7", "ZeroToPaid", 0, 1),
    ]
    new = [
        PriceRow("1", "High", 11500, 5),
        PriceRow("2", "Small", 10200, 5),
        PriceRow("3", "Down", 9000, 5),
        PriceRow("4", "Stock", 10000, 0),
        PriceRow("5", "Same", 10000, 5),
        PriceRow("7", "ZeroToPaid", 5000, 1),
        PriceRow("8", "Added", 7500, 3),
    ]
    by_sku = {r.sku: r for r in compute_diff(old, new, alert_threshold_pct=10.0)}

    assert (by_sku["1"].status, by_sku["1"].is_alert, by_sku["1"].delta_pct) == (
        "increased",
        True,
        15.0,
    )
    assert (by_sku["2"].status, by_sku["2"].is_alert, by_sku["2"].delta_pct) == (
        "increased",
        False,
        2.0,
    )
    assert (by_sku["3"].status, by_sku["3"].is_alert) == ("decreased", False)
    assert (by_sku["4"].status, by_sku["4"].is_alert) == ("stock_changed", False)
    assert (by_sku["5"].status, by_sku["5"].is_alert) == ("unchanged", False)
    assert by_sku["6"].status == "removed"
    assert (by_sku["7"].status, by_sku["7"].is_alert, by_sku["7"].delta_pct) == (
        "increased",
        True,
        None,
    )
    assert by_sku["8"].status == "added"


def test_no_float_drift_on_kopecks() -> None:
    diff = compute_diff(
        [PriceRow("X", "Item", 10010, None)],
        [PriceRow("X", "Item", 10030, None)],
    )
    assert diff[0].delta_kop == 20
    assert kop_to_rub(diff[0].delta_kop) == 0.2


def test_demo_csv_files_are_valid() -> None:
    demo_dir = Path(__file__).resolve().parent.parent / "demo_data"
    old_rows = parse_price_csv((demo_dir / "denim_old.csv").read_bytes())
    new_rows = parse_price_csv((demo_dir / "denim_new.csv").read_bytes())
    diff = compute_diff(old_rows, new_rows, alert_threshold_pct=10.0)
    assert len(diff) == 7
