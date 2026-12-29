"""User settings stored in data/settings.json, layered over config.py."""
from __future__ import annotations

import json

import config

SETTINGS_PATH = config.DATA_DIR / "settings.json"

DEFAULTS: dict = {
    "model_path": str(config.MODEL_PATH),
    "n_ctx": config.N_CTX,
    "temperature": config.TEMPERATURE,
    "n_threads": config.N_THREADS,
    "debug_retrieval": config.DEBUG_RETRIEVAL,
}


def load_settings() -> dict:
    """Read settings.json if present, otherwise use config.py defaults."""
    stored: dict = {}
    if SETTINGS_PATH.is_file():
        try:
            data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        if isinstance(data, dict):
            stored = data
    merged = dict(DEFAULTS)
    for key in DEFAULTS:
        if key in stored:
            merged[key] = stored[key]
    return _sanitize(merged)


def save_settings(settings: dict) -> None:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(_sanitize(settings), indent=2), encoding="utf-8")


def _sanitize(data: dict) -> dict:
    return {
        "model_path": str(data.get("model_path") or DEFAULTS["model_path"]),
        "n_ctx": _clamp_int(data.get("n_ctx"), 1024, 8192, int(DEFAULTS["n_ctx"])),
        "temperature": _clamp_float(
            data.get("temperature"), 0.0, 1.5, float(DEFAULTS["temperature"])
        ),
        "n_threads": _clamp_int(data.get("n_threads"), 1, 32, int(DEFAULTS["n_threads"])),
        "debug_retrieval": _to_bool(
            data.get("debug_retrieval"), bool(DEFAULTS["debug_retrieval"])
        ),
    }


def _to_bool(value, fallback: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(value, (int, float)):
        return bool(value)
    return fallback


def _clamp_int(value, low: int, high: int, fallback: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return fallback


def _clamp_float(value, low: float, high: float, fallback: float) -> float:
    try:
        return max(low, min(high, float(value)))
    except (TypeError, ValueError):
        return fallback
