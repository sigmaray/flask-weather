from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select

from app.extensions import db
from app.models import City, OmWeatherRecord, OwmWeatherRecord


@dataclass(frozen=True)
class RecordDateRange:
    count: int
    oldest: datetime | None
    newest: datetime | None


@dataclass(frozen=True)
class WeatherArchiveInfo:
    cities_count: int
    om_weather_records: RecordDateRange
    owm_weather_records: RecordDateRange


def _record_date_range(model: type[OmWeatherRecord] | type[OwmWeatherRecord]) -> RecordDateRange:
    count = db.session.scalar(select(func.count()).select_from(model)) or 0
    if count == 0:
        return RecordDateRange(count=0, oldest=None, newest=None)

    oldest = db.session.scalar(select(func.min(model.recorded_at)))
    newest = db.session.scalar(select(func.max(model.recorded_at)))
    return RecordDateRange(count=count, oldest=oldest, newest=newest)


def get_weather_archive_info() -> WeatherArchiveInfo:
    cities_count = db.session.scalar(select(func.count()).select_from(City)) or 0
    return WeatherArchiveInfo(
        cities_count=cities_count,
        om_weather_records=_record_date_range(OmWeatherRecord),
        owm_weather_records=_record_date_range(OwmWeatherRecord),
    )
