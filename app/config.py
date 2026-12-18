"""Чтение настроек из переменных окружения и файла .env."""

import os
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT_DIR / "static"
ENV_FILE = ROOT_DIR / ".env"


@dataclass(frozen=True)
class Settings:
    db_path: Path = ROOT_DIR / "data" / "price_diff.db"
    host: str = "127.0.0.1"
    port: int = 8000
    default_alert_threshold_pct: float = 10.0
    max_upload_mb: int = 5
    log_level: str = "INFO"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


def read_env_file(env_path: Path = ENV_FILE) -> dict[str, str]:
    """Читает простой KEY=VALUE файл без сторонних библиотек."""
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    try:
        content = env_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return values

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip().strip("'\"")
    return values


def _parse_int(raw: str, default: int, *, low: int, high: int) -> int:
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(low, min(high, value))


def _parse_float(raw: str, default: float, *, low: float, high: float) -> float:
    try:
        value = float(raw)
    except ValueError:
        return default
    return max(low, min(high, value))


def load_settings(env_path: Path = ENV_FILE) -> Settings:
    """Собирает настройки: сначала os.environ, затем .env, затем значения по умолчанию."""
    file_vars = read_env_file(env_path)

    def _get(name: str, default: str) -> str:
        return os.environ.get(name) or file_vars.get(name) or default

    raw_db = Path(_get("APP_DB_PATH", "data/price_diff.db"))
    db_path = raw_db if raw_db.is_absolute() else (ROOT_DIR / raw_db)

    return Settings(
        db_path=db_path,
        host=_get("APP_HOST", "127.0.0.1"),
        port=_parse_int(_get("APP_PORT", "8000"), 8000, low=1, high=65535),
        default_alert_threshold_pct=_parse_float(
            _get("DEFAULT_ALERT_THRESHOLD_PCT", "10.0"), 10.0, low=0.0, high=10000.0
        ),
        max_upload_mb=_parse_int(_get("MAX_UPLOAD_MB", "5"), 5, low=1, high=50),
        log_level=_get("LOG_LEVEL", "INFO").upper(),
    )
