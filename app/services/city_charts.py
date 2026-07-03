from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Literal, cast
from zoneinfo import ZoneInfo

from app.models import OmWeatherRecord, OwmWeatherRecord
from app.services.city_local_days import (
    LOCAL_DAY_FMT,
    DayPaginationLink,
    get_weather_day_window,
    parse_local_day,
)

ChartSource = Literal["om", "owm"]

CHART_TIME_FMT = "%Y-%m-%d %H:%M"


def _utc_offset_suffix(offset: timedelta | None) -> str:
    if offset is None:
        return "+0"
    total_seconds = int(offset.total_seconds())
    sign = "+" if total_seconds >= 0 else "-"
    abs_seconds = abs(total_seconds)
    hours, remainder = divmod(abs_seconds, 3600)
    minutes = remainder // 60
    if minutes:
        return f"{sign}{hours}:{minutes:02d}"
    return f"{sign}{hours}"


def _format_chart_time_label(dt: datetime, offset: timedelta | None) -> str:
    return f"{dt.strftime(CHART_TIME_FMT)} {_utc_offset_suffix(offset)}"


def _local_utc_offset(record: OmWeatherRecord | OwmWeatherRecord) -> timedelta | None:
    if isinstance(record, OmWeatherRecord):
        if record.observed_at_local is None or not record.timezone:
            return None
        try:
            local_tz = ZoneInfo(record.timezone)
            local_aware = record.observed_at_local.replace(tzinfo=local_tz)
            return cast(timedelta | None, local_aware.utcoffset())
        except (KeyError, ValueError):
            return None
    if record.timezone_offset_sec is None:
        return None
    return timedelta(seconds=record.timezone_offset_sec)


def chart_time_labels(record: OmWeatherRecord | OwmWeatherRecord) -> tuple[str | None, str]:
    utc_dt = record.observed_at_utc
    utc_str = _format_chart_time_label(utc_dt, timedelta(0))
    local_dt = getattr(record, "observed_at_local", None)
    if local_dt is None:
        return None, utc_str
    offset = _local_utc_offset(record)
    if offset is None:
        return None, utc_str
    return _format_chart_time_label(local_dt, offset), utc_str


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


def _serialize_day_links(links: list[DayPaginationLink]) -> list[dict[str, Any]]:
    return [
        {
            "day": link.day.isoformat() if link.day else None,
            "label": link.label,
            "is_current": link.is_current,
            "is_ellipsis": link.is_ellipsis,
        }
        for link in links
    ]


def _empty_chart_response(source: str) -> dict[str, Any]:
    series = _empty_openweathermap_series() if source == "owm" else _empty_open_meteo_series()
    return {
        **series,
        "source": source,
        "local_day": None,
        "timezone": None,
        "range_label": "No records",
        "total": 0,
        "count": 0,
        "has_older": False,
        "has_newer": False,
        "older_day": None,
        "newer_day": None,
        "day_links": [],
    }


def _day_range_label(local_day: date, timezone_name: str) -> str:
    return f"{local_day.strftime(LOCAL_DAY_FMT)} ({timezone_name})"


def get_city_chart_data(
    city_id: int,
    source: str,
    *,
    day: str | None = None,
) -> dict[str, Any]:
    if source not in ("om", "owm"):
        raise ValueError(f"Unsupported chart source: {source}")

    parsed_day = parse_local_day(day) if day else None
    window = get_weather_day_window(city_id, source, local_day=parsed_day)
    if window is None:
        return _empty_chart_response(source)

    records = window.records
    series = (
        _build_openweathermap_series(records)
        if source == "owm"
        else _build_open_meteo_series(records)
    )

    return {
        **series,
        "source": source,
        "local_day": window.local_day.isoformat(),
        "timezone": window.timezone_name,
        "range_label": _day_range_label(window.local_day, window.timezone_name),
        "total": window.total_records,
        "count": window.count,
        "has_older": window.has_older,
        "has_newer": window.has_newer,
        "older_day": window.older_day.isoformat() if window.older_day else None,
        "newer_day": window.newer_day.isoformat() if window.newer_day else None,
        "day_links": _serialize_day_links(window.day_links),
    }
