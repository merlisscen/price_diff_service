"""Точка входа FastAPI: эндпоинты REST API и раздача статического интерфейса."""

import csv
import io
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app import APP_NAME, APP_VERSION
from app.config import STATIC_DIR, Settings, load_settings
from app.csv_parser import CsvValidationError, parse_price_csv
from app.database import init_db, open_db
from app.diff_engine import VALID_STATUSES, compute_diff
from app.repository import (
    create_comparison,
    delete_comparison,
    get_comparison,
    list_comparisons,
    list_items,
    update_item,
)
from app.schemas import (
    ComparisonSummary,
    DiffItemOut,
    HealthOut,
    ItemUpdateIn,
    PublicConfigOut,
)

SortField = Literal["sku", "delta_abs", "delta_pct", "new_price", "status"]
SortOrder = Literal["asc", "desc"]


async def _read_limited(upload: UploadFile, max_bytes: int, label: str) -> bytes:
    data = await upload.read(max_bytes + 1)
    if len(data) > max_bytes:
        limit_mb = max_bytes // (1024 * 1024)
        raise HTTPException(
            status_code=413,
            detail=f"{label}: размер файла превышает лимит {limit_mb} МБ.",
        )
    return data


def _safe_csv_cell(value: str) -> str:
    """Нейтрализует CSV-инъекцию формул при открытии в Excel."""
    if value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _validate_status_filter(status: str | None) -> None:
    if status is not None and status != "" and status not in VALID_STATUSES:
        allowed = ", ".join(VALID_STATUSES)
        raise HTTPException(
            status_code=400,
            detail=f"Недопустимый статус '{status}'. Доступны: {allowed}.",
        )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Фабрика FastAPI-приложения (удобно для тестов с отдельной временной БД)."""
    cfg = settings or load_settings()
    logging.basicConfig(
        level=getattr(logging, cfg.log_level, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        init_db(cfg.db_path)
        yield

    application = FastAPI(title=APP_NAME, version=APP_VERSION, lifespan=lifespan)

    @application.exception_handler(CsvValidationError)
    async def handle_csv_error(_request: Request, exc: CsvValidationError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @application.get("/", include_in_schema=False)
    def index_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @application.get("/api/health", response_model=HealthOut)
    def health() -> HealthOut:
        return HealthOut(status="ok", version=APP_VERSION)

    @application.get("/api/config", response_model=PublicConfigOut)
    def public_config() -> PublicConfigOut:
        return PublicConfigOut(
            default_alert_threshold_pct=cfg.default_alert_threshold_pct,
            max_upload_mb=cfg.max_upload_mb,
        )

    @application.post("/api/comparisons", response_model=ComparisonSummary, status_code=201)
    async def upload_comparison(
        supplier_name: str = Form(...),
        old_file: UploadFile = File(...),
        new_file: UploadFile = File(...),
        alert_threshold_pct: float | None = Form(default=None),
        summary_note: str = Form(default=""),
    ) -> dict[str, object]:
        supplier = supplier_name.strip()
        if not supplier:
            raise HTTPException(status_code=400, detail="Укажите название поставщика.")
        if len(supplier) > 120:
            raise HTTPException(
                status_code=400,
                detail="Название поставщика длиннее 120 символов.",
            )

        threshold = (
            cfg.default_alert_threshold_pct
            if alert_threshold_pct is None
            else alert_threshold_pct
        )
        if not (0 <= threshold <= 10000):
            raise HTTPException(
                status_code=400,
                detail="Порог алерта должен быть от 0 до 10000%.",
            )

        note = summary_note.strip()
        if len(note) > 300:
            raise HTTPException(status_code=400, detail="Заметка длиннее 300 символов.")

        old_bytes = await _read_limited(old_file, cfg.max_upload_bytes, "Старый CSV")
        new_bytes = await _read_limited(new_file, cfg.max_upload_bytes, "Новый CSV")

        old_rows = parse_price_csv(old_bytes, label="Старый CSV")
        new_rows = parse_price_csv(new_bytes, label="Новый CSV")
        diff_rows = compute_diff(old_rows, new_rows, alert_threshold_pct=threshold)

        old_name = Path(old_file.filename or "old.csv").name
        new_name = Path(new_file.filename or "new.csv").name

        with open_db(cfg.db_path) as conn:
            comp_id = create_comparison(
                conn,
                supplier_name=supplier,
                old_filename=old_name,
                new_filename=new_name,
                alert_threshold_pct=threshold,
                summary_note=note,
                items=diff_rows,
            )
            summary = get_comparison(conn, comp_id)
            assert summary is not None
            return summary

    @application.get("/api/comparisons", response_model=list[ComparisonSummary])
    def get_comparisons(supplier: str | None = None) -> list[dict[str, object]]:
        with open_db(cfg.db_path) as conn:
            return list_comparisons(conn, supplier=supplier)

    @application.get("/api/comparisons/{comparison_id}", response_model=ComparisonSummary)
    def get_comparison_detail(comparison_id: int) -> dict[str, object]:
        with open_db(cfg.db_path) as conn:
            summary = get_comparison(conn, comparison_id)
        if summary is None:
            raise HTTPException(status_code=404, detail="Сверка не найдена.")
        return summary

    @application.get("/api/comparisons/{comparison_id}/items", response_model=list[DiffItemOut])
    def get_comparison_items(
        comparison_id: int,
        status: str | None = None,
        only_changed: bool = False,
        only_alerts: bool = False,
        search: str | None = None,
        sort_by: SortField = "sku",
        order: SortOrder = "asc",
    ) -> list[dict[str, object]]:
        _validate_status_filter(status)
        with open_db(cfg.db_path) as conn:
            if get_comparison(conn, comparison_id) is None:
                raise HTTPException(status_code=404, detail="Сверка не найдена.")
            return list_items(
                conn,
                comparison_id,
                status=status or None,
                only_changed=only_changed,
                only_alerts=only_alerts,
                search=search,
                sort_by=sort_by,
                order=order,
            )

    @application.get("/api/comparisons/{comparison_id}/export")
    def export_comparison_csv(
        comparison_id: int,
        status: str | None = None,
        only_changed: bool = False,
        only_alerts: bool = False,
        search: str | None = None,
        sort_by: SortField = "sku",
        order: SortOrder = "asc",
    ) -> Response:
        _validate_status_filter(status)
        with open_db(cfg.db_path) as conn:
            if get_comparison(conn, comparison_id) is None:
                raise HTTPException(status_code=404, detail="Сверка не найдена.")
            items = list_items(
                conn,
                comparison_id,
                status=status or None,
                only_changed=only_changed,
                only_alerts=only_alerts,
                search=search,
                sort_by=sort_by,
                order=order,
            )

        buf = io.StringIO(newline="")
        buf.write("\ufeff")
        writer = csv.writer(buf, delimiter=";", lineterminator="\n")
        writer.writerow([
            "sku",
            "name",
            "old_price",
            "new_price",
            "delta_abs",
            "delta_pct",
            "old_stock",
            "new_stock",
            "status",
            "is_alert",
            "reviewed",
            "comment",
        ])
        for item in items:
            writer.writerow([
                _safe_csv_cell(str(item["sku"])),
                _safe_csv_cell(str(item["name"])),
                "" if item["old_price"] is None else f"{item['old_price']:.2f}",
                "" if item["new_price"] is None else f"{item['new_price']:.2f}",
                "" if item["delta_abs"] is None else f"{item['delta_abs']:.2f}",
                "" if item["delta_pct"] is None else f"{item['delta_pct']:.2f}",
                "" if item["old_stock"] is None else item["old_stock"],
                "" if item["new_stock"] is None else item["new_stock"],
                item["status"],
                "1" if item["is_alert"] else "0",
                "1" if item["reviewed"] else "0",
                _safe_csv_cell(str(item["comment"])),
            ])

        headers = {
            "Content-Disposition": f'attachment; filename="comparison_{comparison_id}.csv"'
        }
        return Response(
            content=buf.getvalue().encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers=headers,
        )

    @application.patch("/api/items/{item_id}", response_model=DiffItemOut)
    def patch_item(item_id: int, payload: ItemUpdateIn) -> dict[str, object]:
        with open_db(cfg.db_path) as conn:
            updated = update_item(
                conn,
                item_id,
                reviewed=payload.reviewed,
                comment=payload.comment,
            )
        if updated is None:
            raise HTTPException(status_code=404, detail="Позиция не найдена.")
        return updated

    @application.delete("/api/comparisons/{comparison_id}", status_code=204)
    def remove_comparison(comparison_id: int) -> Response:
        with open_db(cfg.db_path) as conn:
            deleted = delete_comparison(conn, comparison_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Сверка не найдена.")
        return Response(status_code=204)

    return application


app = create_app()


if __name__ == "__main__":
    _cfg = load_settings()
    uvicorn.run("app.main:app", host=_cfg.host, port=_cfg.port, reload=True)
