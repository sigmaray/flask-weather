from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import timedelta
from time import monotonic
from typing import Any

from app.extensions import db
from app.models import OmWeatherRecord, OwmWeatherRecord

PROVIDERS: dict[str, tuple[Any, tuple[str, ...]]] = {
    "open-meteo": (
        OmWeatherRecord,
        (
            "temperature_c",
            "dew_point_c",
            "humidity_percent",
            "pressure_mmhg",
            "wind_speed_ms",
            "apparent_temperature_c",
            "weather_code",
            "uv_index",
            "precipitation_mm",
            "snow_depth_m",
            "cloudiness_percent",
        ),
    ),
    "openweathermap": (
        OwmWeatherRecord,
        (
            "temperature_c",
            "feels_like_c",
            "temp_min_c",
            "temp_max_c",
            "humidity_percent",
            "pressure_mmhg",
            "wind_speed_ms",
            "wind_deg",
            "weather_id",
            "weather_main",
            "weather_description",
            "visibility_m",
            "cloudiness_percent",
            "precipitation_mm",
            "snow_1h_mm",
        ),
    ),
}


def find_redundant_weather_records(
    provider: str,
    max_gap: timedelta,
    progress: Callable[[int, int], None] | None = None,
) -> list[int]:
    """Find interior records in runs of identical observations for each city.

    Runs are bounded by ``recorded_at`` gaps, so identical readings far apart
    in time are kept. The first and last record in each run are retained to
    preserve the period represented by the observation.
    """
    model, field_names = PROVIDERS[provider]
    fields = [getattr(model, name) for name in field_names]
    query_columns: list[Any] = [
        model.id,
        model.city_id,
        model.recorded_at,
        *fields,
    ]
    rows: Iterable[Any] = (
        db.session.query(*query_columns)
        .order_by(model.city_id, model.recorded_at, model.id)
        .yield_per(1000)
    )

    redundant_ids: list[int] = []
    current_city: int | None = None
    previous_id: int | None = None
    previous_time = None
    previous_signature: tuple[Any, ...] | None = None
    first_id: int | None = None
    run_length = 0
    scanned = 0
    last_progress_at = monotonic()

    for row in rows:
        scanned += 1
        record_id, city_id, recorded_at, *values = row
        signature = tuple(values)
        adjacent = (
            city_id == current_city
            and signature == previous_signature
            and previous_time is not None
            and recorded_at - previous_time <= max_gap
        )

        if adjacent:
            run_length += 1
            if run_length > 1 and previous_id is not None and previous_id != first_id:
                redundant_ids.append(previous_id)
        else:
            current_city = city_id
            first_id = record_id
            run_length = 1

        previous_id = record_id
        previous_time = recorded_at
        previous_signature = signature

        now = monotonic()
        if progress is not None and (scanned % 10_000 == 0 or now - last_progress_at >= 2):
            progress(scanned, len(redundant_ids))
            last_progress_at = now

    if progress is not None:
        progress(scanned, len(redundant_ids))

    return redundant_ids


def delete_weather_records(
    provider: str,
    record_ids: list[int],
    batch_size: int = 1000,
    progress: Callable[[int, int], None] | None = None,
) -> int:
    """Delete records in independently committed batches."""
    if not record_ids:
        return 0
    model, _ = PROVIDERS[provider]
    deleted = 0
    try:
        for start in range(0, len(record_ids), batch_size):
            batch = record_ids[start : start + batch_size]
            result = db.session.execute(db.delete(model).where(model.id.in_(batch)))
            deleted += int(result.rowcount or 0)  # type: ignore[attr-defined]
            db.session.commit()
            if progress is not None:
                progress(min(start + len(batch), len(record_ids)), len(record_ids))
    except BaseException:
        db.session.rollback()
        raise
    return deleted
