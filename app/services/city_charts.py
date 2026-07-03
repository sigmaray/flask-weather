from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Literal, cast

from sqlalchemy import func, select

from app.extensions import db
from app.models import OmWeatherRecord, OwmWeatherRecord

ChartSource = Literal["om", "owm"]

CHART_TIME_FMT = "%Y-%m-%d %H:%M"
CHART_WINDOW_HOURS = 24
CHART_WINDOW_HOURS_MAX = 168


def chart_time_labels(record: OmWeatherRecord | OwmWeatherRecord) -> tuple[str | None, str]:
    utc_str = record.observed_at_utc.strftime(CHART_TIME_FMT)
    local_dt = getattr(record, "observed_at_local", None)
    if local_dt is None:
        return None, utc_str
    return local_dt.strftime(CHART_TIME_FMT), utc_str


def _chart_time_fields(
    records: list[OmWeatherRecord | OwmWeatherRecord],
) -> dict[str, list[str | None]]:
    if not records:
        return {"labels_local": [], "labels_utc": []}
    local_labels, utc_labels = zip(*[chart_time_labels(r) for r in records], strict=True)
    return {
        "labels_local": list(local_labels),
        "labels_utc": list(utc_labels),
    }


def _empty_open_meteo_series() -> dict[str, Any]:
    return {
        "labels_local": [],
        "labels_utc": [],
        "temperatures": [],
        "humidity": [],
        "wind": [],
        "snow_depth": [],
        "pressure": [],
    }


def _empty_openweathermap_series() -> dict[str, Any]:
    return {
        "labels_local": [],
        "labels_utc": [],
        "temperatures": [],
        "humidity": [],
        "wind": [],
        "pressure": [],
        "cloudiness": [],
    }


def _build_open_meteo_series(records: list[OmWeatherRecord]) -> dict[str, Any]:
    return {
        **_chart_time_fields(records),
        "temperatures": [r.temperature_c for r in records],
        "humidity": [r.humidity_percent for r in records],
        "wind": [r.wind_speed_ms for r in records],
        "snow_depth": [r.snow_depth_m for r in records],
        "pressure": [r.pressure_mmhg for r in records],
    }


def _build_openweathermap_series(records: list[OwmWeatherRecord]) -> dict[str, Any]:
    return {
        **_chart_time_fields(records),
        "temperatures": [r.temperature_c for r in records],
        "humidity": [r.humidity_percent for r in records],
        "wind": [r.wind_speed_ms for r in records],
        "pressure": [r.pressure_mmhg for r in records],
        "cloudiness": [r.cloudiness_percent for r in records],
    }


def _parse_window_end(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Invalid window end time.") from exc


def _normalize_hours(hours: int | str | None) -> int:
    try:
        parsed = int(hours or CHART_WINDOW_HOURS)
    except (TypeError, ValueError):
        parsed = CHART_WINDOW_HOURS
    return max(1, min(parsed, CHART_WINDOW_HOURS_MAX))


def _range_label(window_start: datetime, window_end: datetime) -> str:
    return (
        f"{window_start.strftime(CHART_TIME_FMT)} – "
        f"{window_end.strftime(CHART_TIME_FMT)} UTC"
    )


def _record_bounds(
    model: type[OmWeatherRecord] | type[OwmWeatherRecord],
    city_id: int,
) -> tuple[datetime | None, datetime | None, int]:
    oldest_at, latest_at, total = db.session.execute(
        select(
            func.min(model.recorded_at),
            func.max(model.recorded_at),
            func.count(),
        ).where(model.city_id == city_id)
    ).one()
    return oldest_at, latest_at, int(total or 0)


def _empty_chart_response(source: str, hours: int) -> dict[str, Any]:
    series = _empty_openweathermap_series() if source == "owm" else _empty_open_meteo_series()
    return {
        **series,
        "source": source,
        "window_hours": hours,
        "window_start": None,
        "window_end": None,
        "range_label": "No records",
        "total": 0,
        "count": 0,
        "has_older": False,
        "has_newer": False,
        "older_end": None,
        "newer_end": None,
    }


def get_city_chart_data(
    city_id: int,
    source: str,
    *,
    end: str | None = None,
    hours: int | str | None = None,
) -> dict[str, Any]:
    if source not in ("om", "owm"):
        raise ValueError(f"Unsupported chart source: {source}")

    window_hours = _normalize_hours(hours)
    model = OwmWeatherRecord if source == "owm" else OmWeatherRecord

    oldest_at, latest_at, total = _record_bounds(model, city_id)
    if latest_at is None or total == 0:
        return _empty_chart_response(source, window_hours)

    parsed_end = _parse_window_end(end)
    window_end = parsed_end if parsed_end is not None else latest_at
    if window_end > latest_at:
        window_end = latest_at

    window_start = window_end - timedelta(hours=window_hours)

    records = cast(
        list[Any],
        model.query.filter(
            model.city_id == city_id,
            model.recorded_at > window_start,
            model.recorded_at <= window_end,
        )
        .order_by(model.recorded_at.asc())
        .all(),
    )

    series = (
        _build_openweathermap_series(records)
        if source == "owm"
        else _build_open_meteo_series(records)
    )

    has_older = oldest_at is not None and oldest_at < window_start
    has_newer = latest_at > window_end
    older_end = window_start.isoformat() if has_older else None
    newer_end = None
    if has_newer:
        next_end = window_end + timedelta(hours=window_hours)
        newer_end = min(next_end, latest_at).isoformat()

    return {
        **series,
        "source": source,
        "window_hours": window_hours,
        "window_start": window_start.isoformat(),
        "window_end": window_end.isoformat(),
        "range_label": _range_label(window_start, window_end),
        "total": total,
        "count": len(records),
        "has_older": has_older,
        "has_newer": has_newer,
        "older_end": older_end,
        "newer_end": newer_end,
    }
