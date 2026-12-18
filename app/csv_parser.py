"""Разбор и валидация CSV прайс-листов (UTF-8 / UTF-8 BOM / CP1251, ',' или ';')."""

import csv
import io
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

_CURRENCY_RE = re.compile(r"(?i)\s*(?:₽|руб\.?|р\.?)\s*$")
_SPACE_RE = re.compile(r"\s+")

_COLUMN_ALIASES: dict[str, set[str]] = {
    "sku": {"sku", "артикул", "код", "article", "id"},
    "name": {"name", "название", "наименование", "товар", "title"},
    "price": {"price", "цена", "стоимость", "cost"},
    "stock": {"stock", "остаток", "количество", "кол-во", "qty", "quantity"},
}
_REQUIRED_COLUMNS = ("sku", "name", "price")


class CsvValidationError(ValueError):
    """Ошибка формата или содержимого загруженного CSV-файла."""


@dataclass(frozen=True)
class PriceRow:
    sku: str
    name: str
    price_kop: int
    stock: int | None


def _decode_bytes(raw: bytes, label: str) -> str:
    if not raw or not raw.strip():
        raise CsvValidationError(f"{label}: файл пустой.")
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise CsvValidationError(
        f"{label}: не удалось прочитать кодировку (нужна UTF-8 или CP1251)."
    )


def _detect_delimiter(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return ";" if stripped.count(";") > stripped.count(",") else ","
    return ","


def _map_headers(header: list[str], label: str) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for idx, raw_col in enumerate(header):
        norm = raw_col.strip().lower()
        for field, aliases in _COLUMN_ALIASES.items():
            if norm in aliases and field not in mapping:
                mapping[field] = idx
                break

    missing = [col for col in _REQUIRED_COLUMNS if col not in mapping]
    if missing:
        raise CsvValidationError(
            f"{label}: не найдены обязательные колонки: {', '.join(missing)}. "
            "Ожидаются sku/артикул, name/название, price/цена (опционально stock/остаток)."
        )
    return mapping


def _parse_price_kop(raw_val: str, row_num: int, label: str) -> int:
    cleaned = raw_val.strip().replace("\xa0", " ")
    cleaned = _CURRENCY_RE.sub("", cleaned)
    cleaned = _SPACE_RE.sub("", cleaned)
    if "," in cleaned and "." not in cleaned:
        cleaned = cleaned.replace(",", ".")

    if not cleaned:
        raise CsvValidationError(f"{label}, строка {row_num}: пустая цена.")

    try:
        dec = Decimal(cleaned)
    except InvalidOperation as exc:
        raise CsvValidationError(
            f"{label}, строка {row_num}: некорректная цена '{raw_val}'."
        ) from exc

    if not dec.is_finite() or dec < 0:
        raise CsvValidationError(f"{label}, строка {row_num}: цена должна быть >= 0.")

    return int((dec * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _parse_stock(raw_val: str, row_num: int, label: str) -> int | None:
    cleaned = _SPACE_RE.sub("", raw_val.replace("\xa0", ""))
    if not cleaned:
        return None
    try:
        value = int(cleaned)
    except ValueError as exc:
        raise CsvValidationError(
            f"{label}, строка {row_num}: некорректный остаток '{raw_val}'."
        ) from exc
    if value < 0:
        raise CsvValidationError(f"{label}, строка {row_num}: остаток должен быть >= 0.")
    return value


def parse_price_csv(raw: bytes, label: str = "CSV") -> list[PriceRow]:
    """Разбирает байты CSV в список проверенных строк PriceRow."""
    text = _decode_bytes(raw, label)
    delimiter = _detect_delimiter(text)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)

    header: list[str] | None = None
    header_line = 0
    for line_num, row in enumerate(reader, start=1):
        if any(cell.strip() for cell in row):
            header = row
            header_line = line_num
            break

    if header is None:
        raise CsvValidationError(f"{label}: файл пустой.")

    col_map = _map_headers(header, label)
    stock_idx = col_map.get("stock")
    rows: list[PriceRow] = []
    seen_skus: set[str] = set()

    for line_num, row in enumerate(reader, start=header_line + 1):
        if not any(cell.strip() for cell in row):
            continue

        def _cell(idx: int, current_row: list[str] = row) -> str:
            return current_row[idx].strip() if idx < len(current_row) else ""

        sku = _cell(col_map["sku"])
        if not sku:
            raise CsvValidationError(f"{label}, строка {line_num}: пустой артикул (sku).")
        if sku in seen_skus:
            raise CsvValidationError(
                f"{label}, строка {line_num}: дубликат артикула '{sku}' внутри одного файла."
            )
        seen_skus.add(sku)

        name = _cell(col_map["name"])
        if not name:
            raise CsvValidationError(f"{label}, строка {line_num}: пустое название товара.")

        price_kop = _parse_price_kop(_cell(col_map["price"]), line_num, label)
        stock = (
            _parse_stock(_cell(stock_idx), line_num, label)
            if stock_idx is not None
            else None
        )
        rows.append(PriceRow(sku=sku, name=name, price_kop=price_kop, stock=stock))

    if not rows:
        raise CsvValidationError(f"{label}: в файле нет строк с товарами.")
    return rows
