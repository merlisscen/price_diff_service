"""Pydantic-схемы запросов и ответов REST API."""

from pydantic import BaseModel, Field


class HealthOut(BaseModel):
    status: str
    version: str


class PublicConfigOut(BaseModel):
    default_alert_threshold_pct: float
    max_upload_mb: int


class ComparisonSummary(BaseModel):
    id: int
    supplier_id: int
    supplier_name: str
    old_filename: str
    new_filename: str
    alert_threshold_pct: float
    summary_note: str
    created_at: str
    total_items: int
    increased_count: int
    decreased_count: int
    added_count: int
    removed_count: int
    stock_changed_count: int
    unchanged_count: int
    alerts_count: int
    reviewed_count: int


class DiffItemOut(BaseModel):
    id: int
    comparison_id: int
    sku: str
    name: str
    old_price: float | None
    new_price: float | None
    delta_abs: float | None
    delta_pct: float | None
    old_stock: int | None
    new_stock: int | None
    status: str
    is_alert: bool
    reviewed: bool
    comment: str


class ItemUpdateIn(BaseModel):
    reviewed: bool | None = None
    comment: str | None = Field(default=None, max_length=500)
