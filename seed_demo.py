"""Заполняет локальную БД одной демонстрационной сверкой из demo_data/."""

from pathlib import Path

from app.config import load_settings
from app.csv_parser import parse_price_csv
from app.database import init_db, open_db
from app.diff_engine import compute_diff
from app.repository import create_comparison, list_comparisons


def main() -> None:
    cfg = load_settings()
    init_db(cfg.db_path)

    with open_db(cfg.db_path) as conn:
        if list_comparisons(conn):
            print("База уже содержит сверки. Удалите файл БД, если хотите пересоздать демо.")
            return

        demo_dir = Path(__file__).resolve().parent / "demo_data"
        old_path = demo_dir / "denim_old.csv"
        new_path = demo_dir / "denim_new.csv"
        old_rows = parse_price_csv(old_path.read_bytes(), label="Старый CSV")
        new_rows = parse_price_csv(new_path.read_bytes(), label="Новый CSV")
        diff_rows = compute_diff(
            old_rows, new_rows, alert_threshold_pct=cfg.default_alert_threshold_pct
        )
        comp_id = create_comparison(
            conn,
            supplier_name="Деним Опт (демо)",
            old_filename=old_path.name,
            new_filename=new_path.name,
            alert_threshold_pct=cfg.default_alert_threshold_pct,
            summary_note="Тестовые данные из demo_data/",
            items=diff_rows,
        )
    print(f"Готово: создана демо-сверка #{comp_id} ({len(diff_rows)} позиций).")


if __name__ == "__main__":
    main()
