from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any, cast
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select

from app.extensions import db
from app.models import OmWeatherRecord, OwmWeatherRecord

LOCAL_DAY_FMT = "%Y-%m-%d"
DAY_PAGINATION_BOUNDARY_COUNT = 3
SourceModel = type[OmWeatherRecord] | type[OwmWeatherRecord]


@dataclass(frozen=True)
class DayPaginationLink:
    day: date | None = None
    is_current: bool = False
    is_ellipsis: bool = False

    @property
    def label(self) -> str:
        if self.is_ellipsis:
            return "…"
        if self.day is None:
            return ""
        return self.day.strftime(LOCAL_DAY_FMT)


@dataclass(frozen=True)
class WeatherDayWindow:
    local_day: date
    timezone_name: str
    records: list[Any]
    total_records: int
    has_older: bool
    has_newer: bool
    older_day: date | None
    newer_day: date | None
    day_links: list[DayPaginationLink]

    @property
    def count(self) -> int:
        return len(self.records)

    @property
    def range_label(self) -> str:
        return self.local_day.strftime(LOCAL_DAY_FMT)

    @property
    def has_prev(self) -> bool:
        return self.has_older

    @property
    def has_next(self) -> bool:
        return self.has_newer


def parse_local_day(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Invalid local day.") from exc


def resolve_source_timezone(city_id: int, source: str) -> timezone | ZoneInfo:
    if source == "om":
        record = (
            OmWeatherRecord.query.filter_by(city_id=city_id)
            .order_by(OmWeatherRecord.recorded_at.desc())
            .first()
        )
        if record and record.timezone:
            try:
                return ZoneInfo(record.timezone)
            except (KeyError, ValueError):
                pass
    else:
        record = (
            OwmWeatherRecord.query.filter_by(city_id=city_id)
            .order_by(OwmWeatherRecord.recorded_at.desc())
            .first()
        )
        if record and record.timezone_offset_sec is not None:
            return timezone(timedelta(seconds=record.timezone_offset_sec))
    return ZoneInfo("UTC")


def timezone_display_name(tz: timezone | ZoneInfo) -> str:
    if isinstance(tz, ZoneInfo):
        return tz.key
    offset = tz.utcoffset(None)
    if offset is None:
        return "UTC"
    return _utc_offset_suffix(offset)


def _utc_offset_suffix(offset: timedelta) -> str:
    total_seconds = int(offset.total_seconds())
    sign = "+" if total_seconds >= 0 else "-"
    abs_seconds = abs(total_seconds)
    hours, remainder = divmod(abs_seconds, 3600)
    minutes = remainder // 60
    if minutes:
        return f"{sign}{hours}:{minutes:02d}"
    return f"{sign}{hours}"


def local_day_to_utc_bounds(
    local_day: date,
    tz: timezone | ZoneInfo,
) -> tuple[datetime, datetime]:
    start_local = datetime(
        local_day.year,
        local_day.month,
        local_day.day,
        tzinfo=tz,
    )
    end_local = start_local + timedelta(days=1)
    start_utc = start_local.astimezone(UTC).replace(tzinfo=None)
    end_utc = end_local.astimezone(UTC).replace(tzinfo=None)
    return start_utc, end_utc


def record_local_day(record: OmWeatherRecord | OwmWeatherRecord) -> date:
    if isinstance(record, OmWeatherRecord):
        if record.observed_at_local is not None:
            return cast(date, record.observed_at_local.date())
        return cast(date, record.recorded_at.date())
    local_dt = record.observed_at_local
    if local_dt is not None:
        return local_dt.date()
    return cast(date, record.recorded_at.date())


def _source_model(source: str) -> SourceModel:
    if source == "om":
        return OmWeatherRecord
    if source == "owm":
        return OwmWeatherRecord
    raise ValueError(f"Unsupported source: {source}")


def _record_bounds(
    model: SourceModel,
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


def _records_for_local_day(
    city_id: int,
    model: SourceModel,
    local_day: date,
    tz: timezone | ZoneInfo,
) -> list[Any]:
    start_utc, end_utc = local_day_to_utc_bounds(local_day, tz)
    if model is OmWeatherRecord:
        return cast(
            list[Any],
            OmWeatherRecord.query.filter(
                OmWeatherRecord.city_id == city_id,
                or_(
                    and_(
                        OmWeatherRecord.observed_at_local.isnot(None),
                        func.date(OmWeatherRecord.observed_at_local) == local_day,
                    ),
                    and_(
                        OmWeatherRecord.observed_at_local.is_(None),
                        OmWeatherRecord.recorded_at >= start_utc,
                        OmWeatherRecord.recorded_at < end_utc,
                    ),
                ),
            )
            .order_by(OmWeatherRecord.recorded_at.asc())
            .all(),
        )

    margin = timedelta(hours=14)
    candidates = (
        model.query.filter(
            model.city_id == city_id,
            model.recorded_at >= start_utc - margin,
            model.recorded_at < end_utc + margin,
        )
        .order_by(model.recorded_at.asc())
        .all()
    )
    return [
        cast(Any, record)
        for record in candidates
        if record_local_day(cast(Any, record)) == local_day
    ]


def _has_records_on_local_day(
    city_id: int,
    model: SourceModel,
    local_day: date,
    tz: timezone | ZoneInfo,
) -> bool:
    return bool(_records_for_local_day(city_id, model, local_day, tz))


def _nearest_local_day_with_records(days: list[date], target: date) -> date:
    return min(days, key=lambda day: (abs((day - target).days), day))


def _find_adjacent_local_day(
    city_id: int,
    model: SourceModel,
    current_day: date,
    tz: timezone | ZoneInfo,
    *,
    direction: int,
) -> date | None:
    oldest_record = (
        model.query.filter_by(city_id=city_id).order_by(model.recorded_at.asc()).first()
    )
    latest_record = (
        model.query.filter_by(city_id=city_id).order_by(model.recorded_at.desc()).first()
    )
    if oldest_record is None or latest_record is None:
        return None

    min_day = record_local_day(cast(Any, oldest_record))
    max_day = record_local_day(cast(Any, latest_record))
    candidate = current_day + timedelta(days=direction)

    if direction < 0:
        while candidate >= min_day:
            if _has_records_on_local_day(city_id, model, candidate, tz):
                return candidate
            candidate -= timedelta(days=1)
        return None

    while candidate <= max_day:
        if _has_records_on_local_day(city_id, model, candidate, tz):
            return candidate
        candidate += timedelta(days=1)
    return None


def default_local_day(city_id: int, source: str) -> date | None:
    model = _source_model(source)
    latest = (
        model.query.filter_by(city_id=city_id).order_by(model.recorded_at.desc()).first()
    )
    if latest is None:
        return None
    return record_local_day(cast(Any, latest))


def list_local_days_with_records(city_id: int, source: str) -> list[date]:
    model = _source_model(source)
    tz = resolve_source_timezone(city_id, source)
    records = model.query.filter_by(city_id=city_id).order_by(model.recorded_at.asc()).all()
    if not records:
        return []
    candidate_days = sorted({record_local_day(cast(Any, record)) for record in records})
    return [
        day
        for day in candidate_days
        if _has_records_on_local_day(city_id, model, day, tz)
    ]


def build_day_pagination_links(
    days: list[date],
    current: date,
    *,
    boundary_count: int = DAY_PAGINATION_BOUNDARY_COUNT,
) -> list[DayPaginationLink]:
    if not days:
        return []

    if current not in days:
        current = _nearest_local_day_with_records(days, current)

    if len(days) <= boundary_count * 2 + 1:
        return [
            DayPaginationLink(day=day, is_current=day == current)
            for day in days
        ]

    current_index = days.index(current)

    indices_to_show = set(range(boundary_count))
    indices_to_show.update(range(len(days) - boundary_count, len(days)))
    indices_to_show.add(current_index)

    items: list[DayPaginationLink] = []
    for position, index in enumerate(sorted(indices_to_show)):
        if position > 0 and index - sorted(indices_to_show)[position - 1] > 1:
            items.append(DayPaginationLink(is_ellipsis=True))
        items.append(
            DayPaginationLink(
                day=days[index],
                is_current=days[index] == current,
            )
        )
    return items


def get_weather_day_window(
    city_id: int,
    source: str,
    *,
    local_day: date | None = None,
) -> WeatherDayWindow | None:
    model = _source_model(source)
    tz = resolve_source_timezone(city_id, source)
    oldest_at, latest_at, total_records = _record_bounds(model, city_id)
    if oldest_at is None or latest_at is None or total_records == 0:
        return None

    all_days = list_local_days_with_records(city_id, source)
    if not all_days:
        return None

    if local_day is None:
        selected_day = all_days[-1]
    elif local_day in all_days:
        selected_day = local_day
    else:
        selected_day = _nearest_local_day_with_records(all_days, local_day)

    records = _records_for_local_day(city_id, model, selected_day, tz)
    older_day = _find_adjacent_local_day(
        city_id,
        model,
        selected_day,
        tz,
        direction=-1,
    )
    newer_day = _find_adjacent_local_day(
        city_id,
        model,
        selected_day,
        tz,
        direction=1,
    )
    return WeatherDayWindow(
        local_day=selected_day,
        timezone_name=timezone_display_name(tz),
        records=records,
        total_records=total_records,
        has_older=older_day is not None,
        has_newer=newer_day is not None,
        older_day=older_day,
        newer_day=newer_day,
        day_links=build_day_pagination_links(all_days, selected_day),
    )
