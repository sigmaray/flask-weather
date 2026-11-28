from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, cast

import requests
from sqlalchemy.exc import IntegrityError

from app.app_log import (
    log_app_error,
    log_weather_api_request_failed,
    log_weather_api_request_from_response,
    weather_api_get,
)
from app.extensions import db
from app.models import AppSettings, City, OmWeatherRecord, OwmWeatherRecord
from app.services.geocoding import GeocodingError, geocode_city

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
OPENWEATHERMAP_URL = "https://api.openweathermap.org/data/2.5/weather"
HPA_TO_MMHG = 0.750061683
WEATHER_REQUEST_TIMEOUT_SECONDS = 15
WEATHER_RETRY_BASE_SECONDS = 60
WEATHER_RETRY_MAX_SECONDS = 6 * 60 * 60
WEATHER_MAX_CONCURRENT_REQUESTS = 6
OPEN_METEO_BATCH_SIZE = 50


async def _weather_api_get_async(
    url: str,
    params: dict[str, Any],
    timeout: int,
) -> requests.Response:
    """Run blocking HTTP I/O in a worker, keeping app logging on the event loop."""
    try:
        response = await asyncio.to_thread(
            requests.get,
            url,
            params=params,
            timeout=timeout,
        )
    except requests.RequestException as exc:
        request = exc.request
        log_weather_api_request_failed(
            method=(request.method if request is not None else None) or "GET",
            url=(request.url if request is not None else None) or url,
            client_headers=(
                {str(key): str(value) for key, value in request.headers.items()}
                if request is not None and request.headers is not None
                else {}
            ),
            error_message=str(exc),
        )
        raise

    log_weather_api_request_from_response(response)
    return response


class WeatherFetchError(Exception):
    def __init__(self, message: str, retry_after_seconds: int | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


def _retry_after_seconds(exc: requests.RequestException) -> int | None:
    response = getattr(exc, "response", None)
    if response is None:
        return None
    return _retry_after_from_headers(response.headers)


def _retry_after_from_headers(headers: Any) -> int | None:
    raw_value = headers.get("Retry-After")
    if not raw_value:
        return None
    try:
        return max(0, int(raw_value))
    except (TypeError, ValueError):
        try:
            retry_at = parsedate_to_datetime(raw_value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=UTC)
            return max(0, int((retry_at - datetime.now(UTC)).total_seconds()))
        except (TypeError, ValueError, OverflowError):
            return None


def _response_json(response: requests.Response, provider: str) -> Any:
    try:
        return response.json()
    except (requests.RequestException, ValueError, TypeError) as exc:
        raise WeatherFetchError(f"Invalid {provider} JSON response") from exc


def resolve_city_coordinates(city: City) -> tuple[float, float]:
    """Return latitude and longitude for a city, geocoding by name if needed."""
    if city.has_coordinate_location():
        assert city.latitude is not None
        assert city.longitude is not None
        return city.latitude, city.longitude

    if city.has_name_location():
        assert city.name is not None
        assert city.country is not None
        _, latitude, longitude = geocode_city(city.name, city.country)
        return latitude, longitude

    raise GeocodingError("City has no location data.")


def ensure_city_coordinates(city: City) -> tuple[float, float]:
    """Resolve coordinates and persist them on the city when missing."""
    if city.has_coordinate_location():
        assert city.latitude is not None
        assert city.longitude is not None
        return city.latitude, city.longitude

    latitude, longitude = resolve_city_coordinates(city)
    city.latitude = latitude
    city.longitude = longitude
    return latitude, longitude


def _parse_local_observation_time(current: dict[str, Any]) -> datetime | None:
    time_str = current.get("time")
    if not time_str:
        return None
    try:
        return datetime.fromisoformat(str(time_str))
    except ValueError:
        return None


def _pressure_hpa_to_mmhg(hpa: float | None) -> float | None:
    if hpa is None:
        return None
    return round(hpa * HPA_TO_MMHG, 1)


def _daily_uv_index(data: dict[str, Any]) -> float | None:
    daily = data.get("daily")
    if not isinstance(daily, dict):
        return None
    values = daily.get("uv_index_max")
    if not isinstance(values, list) or not values:
        return None
    return _optional_float(values[0])


def _fetch_open_meteo_for_city(
    city: City,
    latitude: float,
    longitude: float,
    recorded_at: datetime,
) -> OmWeatherRecord | None:
    params: dict[str, str | float] = {
        "latitude": latitude,
        "longitude": longitude,
        "current": (
            "temperature_2m,relative_humidity_2m,dew_point_2m,pressure_msl,"
            "apparent_temperature,wind_speed_10m,weather_code,precipitation,snow_depth,"
            "cloud_cover"
        ),
        "daily": "uv_index_max",
        "timezone": "auto",
        "wind_speed_unit": "ms",
    }
    try:
        response = weather_api_get(
            OPEN_METEO_URL, params=params, timeout=WEATHER_REQUEST_TIMEOUT_SECONDS
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        log_app_error(
            "weather.fetch.open_meteo",
            f"Failed to fetch Open-Meteo weather for city {city.id}: {exc}",
            exc,
        )
        raise WeatherFetchError(str(exc), _retry_after_seconds(exc)) from exc

    data = _response_json(response, "Open-Meteo")
    if not isinstance(data, dict):
        raise WeatherFetchError("Invalid Open-Meteo response format")
    try:
        return _store_open_meteo_data(city, data, recorded_at)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as exc:
        error = WeatherFetchError(f"Invalid Open-Meteo response: {exc}")
        log_app_error(
            "weather.fetch.open_meteo",
            f"Failed to parse Open-Meteo response for city {city.id}: {error}",
            error,
        )
        raise error from exc


def _store_open_meteo_data(
    city: City,
    data: dict[str, Any],
    recorded_at: datetime,
) -> OmWeatherRecord:
    current = data.get("current")
    if not isinstance(current, dict) or current.get("temperature_2m") is None:
        log_app_error(
            "weather.fetch.open_meteo",
            f"No current weather data in Open-Meteo response for city {city.id}",
        )
        raise WeatherFetchError("No current weather data in Open-Meteo response")

    observed_at_local = _parse_local_observation_time(current)

    if observed_at_local is not None:
        existing = cast(
            OmWeatherRecord | None,
            OmWeatherRecord.query.filter_by(
                city_id=city.id,
                observed_at_local=observed_at_local,
            ).first(),
        )
        if existing is not None:
            return existing

    record = OmWeatherRecord(
        city_id=city.id,
        recorded_at=recorded_at,
        observed_at_local=observed_at_local,
        timezone=_optional_str(data.get("timezone")),
        temperature_c=float(current["temperature_2m"]),
        dew_point_c=_optional_float(current.get("dew_point_2m")),
        humidity_percent=_optional_float(current.get("relative_humidity_2m")),
        pressure_mmhg=_pressure_hpa_to_mmhg(_optional_float(current.get("pressure_msl"))),
        wind_speed_ms=_optional_float(current.get("wind_speed_10m")),
        apparent_temperature_c=_optional_float(current.get("apparent_temperature")),
        weather_code=_optional_int(current.get("weather_code")),
        uv_index=_daily_uv_index(data),
        precipitation_mm=_optional_float(current.get("precipitation")),
        snow_depth_m=_optional_float(current.get("snow_depth")),
        cloudiness_percent=_optional_float(current.get("cloud_cover")),
    )
    try:
        with db.session.begin_nested():
            db.session.add(record)
            db.session.flush()
    except IntegrityError:
        if observed_at_local is None:
            raise
        return cast(
            OmWeatherRecord,
            OmWeatherRecord.query.filter_by(
                city_id=city.id,
                observed_at_local=observed_at_local,
            ).one(),
        )
    return record


async def _request_open_meteo_batch(
    semaphore: asyncio.Semaphore,
    cities: list[City],
    coordinates: dict[int, tuple[float, float]],
) -> dict[int, dict[str, Any] | WeatherFetchError]:
    latitudes = [coordinates[city.id][0] for city in cities]
    longitudes = [coordinates[city.id][1] for city in cities]
    params: dict[str, str | float] = {
        "latitude": ",".join(str(value) for value in latitudes),
        "longitude": ",".join(str(value) for value in longitudes),
        "current": (
            "temperature_2m,relative_humidity_2m,dew_point_2m,pressure_msl,"
            "apparent_temperature,wind_speed_10m,weather_code,precipitation,snow_depth,"
            "cloud_cover"
        ),
        "daily": "uv_index_max",
        "timezone": "auto",
        "wind_speed_unit": "ms",
    }
    try:
        async with semaphore:
            response = await _weather_api_get_async(
                OPEN_METEO_URL,
                params,
                WEATHER_REQUEST_TIMEOUT_SECONDS,
            )
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException as exc:
        error = WeatherFetchError(str(exc), _retry_after_seconds(exc))
        for city in cities:
            log_app_error(
                "weather.fetch.open_meteo",
                f"Failed to fetch Open-Meteo weather for city {city.id}: {exc}",
                exc,
            )
        return {city.id: error for city in cities}
    except (ValueError, TypeError) as exc:
        error = WeatherFetchError("Invalid Open-Meteo JSON response")
        for city in cities:
            log_app_error(
                "weather.fetch.open_meteo",
                f"Failed to decode Open-Meteo response for city {city.id}: {exc}",
                exc,
            )
        return {city.id: error for city in cities}

    if len(cities) == 1 and isinstance(payload, dict):
        payloads = [payload]
    elif isinstance(payload, list):
        payloads = payload
    else:
        payloads = []

    results: dict[int, dict[str, Any] | WeatherFetchError] = {}
    for index, city in enumerate(cities):
        city_payload = payloads[index] if index < len(payloads) else None
        if isinstance(city_payload, dict):
            results[city.id] = city_payload
        else:
            error = WeatherFetchError("Invalid Open-Meteo location response")
            log_app_error(
                "weather.fetch.open_meteo",
                f"Missing or invalid Open-Meteo response for city {city.id}",
                error,
            )
            results[city.id] = error
    return results


async def _request_openweathermap_for_city(
    semaphore: asyncio.Semaphore,
    latitude: float,
    longitude: float,
    api_key: str,
) -> dict[str, Any] | WeatherFetchError:
    try:
        async with semaphore:
            params: dict[str, str | float] = {
                "lat": latitude,
                "lon": longitude,
                "appid": api_key,
                "units": "metric",
            }
            response = await _weather_api_get_async(
                OPENWEATHERMAP_URL,
                params,
                WEATHER_REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            data = _response_json(response, "OpenWeatherMap")
            if not isinstance(data, dict):
                raise WeatherFetchError("Invalid OpenWeatherMap response format")
            try:
                return _parse_owm_weather(data)
            except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as exc:
                raise WeatherFetchError(
                    f"Invalid OpenWeatherMap response: {exc}"
                ) from exc
    except WeatherFetchError as exc:
        return exc
    except requests.RequestException as exc:
        return WeatherFetchError(str(exc), _retry_after_seconds(exc))
    except Exception as exc:
        return WeatherFetchError(f"OpenWeatherMap request failed: {exc}")


async def _request_due_weather_payloads(
    om_cities: list[City],
    owm_cities: list[City],
    coordinates: dict[int, tuple[float, float]],
    api_key: str,
) -> tuple[
    dict[int, dict[str, Any] | WeatherFetchError],
    dict[int, dict[str, Any] | WeatherFetchError],
]:
    semaphore = asyncio.Semaphore(WEATHER_MAX_CONCURRENT_REQUESTS)
    om_batches = [
        om_cities[offset : offset + OPEN_METEO_BATCH_SIZE]
        for offset in range(0, len(om_cities), OPEN_METEO_BATCH_SIZE)
    ]

    om_tasks = [
        _request_open_meteo_batch(semaphore, batch, coordinates)
        for batch in om_batches
    ]
    owm_tasks = [
        _request_openweathermap_for_city(
            semaphore,
            *coordinates[city.id],
            api_key,
        )
        for city in owm_cities
    ]
    responses = await asyncio.gather(*om_tasks, *owm_tasks, return_exceptions=True)

    om_results: dict[int, dict[str, Any] | WeatherFetchError] = {}
    for batch, result in zip(om_batches, responses[: len(om_batches)], strict=True):
        if isinstance(result, BaseException):
            if not isinstance(result, Exception):
                raise result
            error = WeatherFetchError(f"Open-Meteo request failed: {result}")
            om_results.update({city.id: error for city in batch})
        else:
            om_results.update(result)

    owm_results: dict[int, dict[str, Any] | WeatherFetchError] = {}
    owm_responses = responses[len(om_batches) :]
    for city, result in zip(owm_cities, owm_responses, strict=True):
        if isinstance(result, BaseException):
            if not isinstance(result, Exception):
                raise result
            owm_results[city.id] = WeatherFetchError(
                f"OpenWeatherMap request failed: {result}"
            )
        else:
            owm_results[city.id] = result
    return om_results, owm_results


def _optional_hourly_volume_mm(section: Any) -> float | None:
    if not isinstance(section, dict):
        return None
    return _optional_float(section.get("1h")) or _optional_float(section.get("3h"))


def _parse_owm_weather(data: dict[str, Any]) -> dict[str, Any]:
    main = data.get("main")
    if not main:
        raise WeatherFetchError("No weather data in OpenWeatherMap response")

    dt = data.get("dt")
    if dt is None:
        raise WeatherFetchError("No observation time in OpenWeatherMap response")

    weather_items = data.get("weather") or []
    weather_item = weather_items[0] if weather_items else {}
    wind = data.get("wind") or {}
    clouds = data.get("clouds") or {}

    temperature_c = float(main["temp"])
    humidity_percent = _optional_float(main.get("humidity"))

    return {
        "observed_at": datetime.fromtimestamp(int(dt), tz=UTC).replace(tzinfo=None),
        "timezone_offset_sec": _optional_int(data.get("timezone")),
        "temperature_c": temperature_c,
        "feels_like_c": _optional_float(main.get("feels_like")),
        "temp_min_c": _optional_float(main.get("temp_min")),
        "temp_max_c": _optional_float(main.get("temp_max")),
        "humidity_percent": humidity_percent,
        "pressure_mmhg": _pressure_hpa_to_mmhg(_optional_float(main.get("pressure"))),
        "wind_speed_ms": _optional_float(wind.get("speed")),
        "wind_deg": _optional_float(wind.get("deg")),
        "weather_id": _optional_int(weather_item.get("id")),
        "weather_main": _optional_str(weather_item.get("main")),
        "weather_description": _optional_str(weather_item.get("description")),
        "visibility_m": _optional_float(data.get("visibility")),
        "cloudiness_percent": _optional_float(clouds.get("all")),
        "precipitation_mm": _optional_hourly_volume_mm(data.get("rain")),
        "snow_1h_mm": _optional_hourly_volume_mm(data.get("snow")),
    }


def _request_openweathermap_data(
    latitude: float,
    longitude: float,
    api_key: str,
) -> dict[str, Any]:
    params: dict[str, str | float] = {
        "lat": latitude,
        "lon": longitude,
        "appid": api_key,
        "units": "metric",
    }
    try:
        response = weather_api_get(
            OPENWEATHERMAP_URL, params=params, timeout=WEATHER_REQUEST_TIMEOUT_SECONDS
        )
        response.raise_for_status()
        data = _response_json(response, "OpenWeatherMap")
    except requests.RequestException as exc:
        raise WeatherFetchError(str(exc), _retry_after_seconds(exc)) from exc
    if not isinstance(data, dict):
        raise WeatherFetchError("Invalid OpenWeatherMap response format")
    try:
        return _parse_owm_weather(data)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as exc:
        raise WeatherFetchError(f"Invalid OpenWeatherMap response: {exc}") from exc


def _fetch_openweathermap_for_city(
    city: City,
    latitude: float,
    longitude: float,
    recorded_at: datetime,
    api_key: str,
) -> OwmWeatherRecord:
    try:
        parsed = _request_openweathermap_data(latitude, longitude, api_key)
        return _store_openweathermap_data(city, parsed, recorded_at)
    except WeatherFetchError as exc:
        log_app_error(
            "weather.fetch.openweathermap",
            f"Failed to fetch OpenWeatherMap weather for city {city.id}: {exc}",
            exc,
        )
        raise


def _store_openweathermap_data(
    city: City,
    parsed: dict[str, Any],
    recorded_at: datetime,
) -> OwmWeatherRecord:
    observed_at = parsed["observed_at"]
    assert isinstance(observed_at, datetime)

    existing = cast(
        OwmWeatherRecord | None,
        OwmWeatherRecord.query.filter_by(
            city_id=city.id,
            observed_at=observed_at,
        ).first(),
    )
    if existing is not None:
        return existing

    record = OwmWeatherRecord(
        city_id=city.id,
        recorded_at=recorded_at,
        observed_at=observed_at,
        timezone_offset_sec=cast(int | None, parsed["timezone_offset_sec"]),
        temperature_c=cast(float, parsed["temperature_c"]),
        feels_like_c=cast(float | None, parsed["feels_like_c"]),
        temp_min_c=cast(float | None, parsed["temp_min_c"]),
        temp_max_c=cast(float | None, parsed["temp_max_c"]),
        humidity_percent=cast(float | None, parsed["humidity_percent"]),
        pressure_mmhg=cast(float | None, parsed["pressure_mmhg"]),
        wind_speed_ms=cast(float | None, parsed["wind_speed_ms"]),
        wind_deg=cast(float | None, parsed["wind_deg"]),
        weather_id=cast(int | None, parsed["weather_id"]),
        weather_main=cast(str | None, parsed["weather_main"]),
        weather_description=cast(str | None, parsed["weather_description"]),
        visibility_m=cast(float | None, parsed["visibility_m"]),
        cloudiness_percent=cast(float | None, parsed["cloudiness_percent"]),
        precipitation_mm=cast(float | None, parsed["precipitation_mm"]),
        snow_1h_mm=cast(float | None, parsed["snow_1h_mm"]),
    )
    try:
        with db.session.begin_nested():
            db.session.add(record)
            db.session.flush()
    except IntegrityError:
        return cast(
            OwmWeatherRecord,
            OwmWeatherRecord.query.filter_by(
                city_id=city.id,
                observed_at=observed_at,
            ).one(),
        )
    return record


def fetch_weather_for_city(
    city: City,
) -> tuple[OmWeatherRecord | None, OwmWeatherRecord | None]:
    settings = AppSettings.get_singleton()
    if not settings.enable_open_meteo and not settings.enable_openweathermap:
        raise WeatherFetchError("No weather data sources are enabled in settings.")

    try:
        latitude, longitude = ensure_city_coordinates(city)
    except GeocodingError as exc:
        log_app_error(
            "weather.fetch",
            f"Geocoding failed for city {city.id}: {exc}",
            exc,
        )
        raise WeatherFetchError(str(exc)) from exc

    recorded_at = datetime.now(UTC).replace(tzinfo=None)
    open_meteo_record: OmWeatherRecord | None = None
    owm_record: OwmWeatherRecord | None = None
    errors: list[str] = []

    if settings.enable_open_meteo:
        try:
            open_meteo_record = _fetch_open_meteo_for_city(
                city,
                latitude,
                longitude,
                recorded_at,
            )
        except WeatherFetchError as exc:
            errors.append(f"Open-Meteo: {exc}")

    if settings.enable_openweathermap:
        api_key = (settings.openweathermap_api_key or "").strip()
        if not api_key:
            errors.append("OpenWeatherMap: API key is not configured.")
        else:
            try:
                owm_record = _fetch_openweathermap_for_city(
                    city,
                    latitude,
                    longitude,
                    recorded_at,
                    api_key,
                )
            except WeatherFetchError as exc:
                errors.append(f"OpenWeatherMap: {exc}")

    if open_meteo_record is None and owm_record is None:
        if errors:
            raise WeatherFetchError("; ".join(errors))
        raise WeatherFetchError("No weather data was fetched.")

    city.last_checked_at = recorded_at
    if open_meteo_record is not None:
        city.open_meteo_retry_at = None
        city.open_meteo_retry_attempts = 0
    if owm_record is not None:
        city.openweathermap_retry_at = None
        city.openweathermap_retry_attempts = 0
    db.session.commit()
    return open_meteo_record, owm_record


def fetch_due_cities() -> list[tuple[OmWeatherRecord | None, OwmWeatherRecord | None]]:
    settings = AppSettings.get_singleton()
    if not settings.enable_open_meteo and not settings.enable_openweathermap:
        return []
    default_interval = settings.default_check_interval_minutes
    now = datetime.now(UTC).replace(tzinfo=None)
    due_cities: list[City] = []
    due_sources: dict[int, tuple[bool, bool]] = {}
    for city in City.query.order_by(City.id).all():
        interval = (
            city.check_interval_minutes
            if city.check_interval_minutes is not None
            else default_interval
        )
        interval_due = city.last_checked_at is None or now - city.last_checked_at >= timedelta(
            minutes=interval
        )
        om_due = settings.enable_open_meteo and (
            city.open_meteo_retry_at <= now
            if city.open_meteo_retry_at is not None
            else interval_due
        )
        owm_due = settings.enable_openweathermap and (
            city.openweathermap_retry_at <= now
            if city.openweathermap_retry_at is not None
            else interval_due
        )
        if om_due or owm_due:
            due_cities.append(city)
            due_sources[city.id] = (om_due, owm_due)

    if not due_cities:
        return []

    om_records: dict[int, OmWeatherRecord] = {}
    owm_records: dict[int, OwmWeatherRecord] = {}
    coordinates: dict[int, tuple[float, float]] = {}

    def schedule_retry(city: City, provider: str, error: Exception) -> None:
        city_id = city.id
        if provider == "open_meteo":
            attempts = (city.open_meteo_retry_attempts or 0) + 1
        else:
            attempts = (city.openweathermap_retry_attempts or 0) + 1
        db.session.rollback()
        backoff = min(
            WEATHER_RETRY_BASE_SECONDS * (2 ** min(attempts - 1, 16)),
            WEATHER_RETRY_MAX_SECONDS,
        )
        retry_after = (
            error.retry_after_seconds if isinstance(error, WeatherFetchError) else None
        )
        delay = max(backoff, retry_after or 0)
        current_city = db.session.get(City, city_id)
        if current_city is None:
            return
        retry_at = now + timedelta(seconds=delay)
        if provider == "open_meteo":
            current_city.open_meteo_retry_attempts = attempts
            current_city.open_meteo_retry_at = retry_at
        else:
            current_city.openweathermap_retry_attempts = attempts
            current_city.openweathermap_retry_at = retry_at
        db.session.commit()
        log_app_error(
            f"weather.fetch.retry.{provider}",
            (
                f"City {city_id} {provider} fetch deferred for {delay}s after "
                f"{attempts} failed attempt(s): {error}"
            ),
            error,
        )

    def clear_retry(city: City, provider: str) -> None:
        if provider == "open_meteo":
            city.open_meteo_retry_at = None
            city.open_meteo_retry_attempts = 0
        else:
            city.openweathermap_retry_at = None
            city.openweathermap_retry_attempts = 0

    for city in due_cities:
        try:
            coordinates[city.id] = ensure_city_coordinates(city)
            db.session.commit()
        except Exception as exc:
            log_app_error(
                "weather.fetch",
                f"Failed to prepare city {city.id} for weather fetch: {exc}",
                exc,
            )
            om_due, owm_due = due_sources[city.id]
            if om_due:
                schedule_retry(city, "open_meteo", exc)
            if owm_due:
                schedule_retry(city, "openweathermap", exc)

    active_cities = [city for city in due_cities if city.id in coordinates]
    recorded_at = datetime.now(UTC).replace(tzinfo=None)
    om_cities = [city for city in active_cities if due_sources[city.id][0]]
    owm_cities = [city for city in active_cities if due_sources[city.id][1]]
    api_key = (settings.openweathermap_api_key or "").strip()
    owm_request_cities = owm_cities if api_key else []

    if owm_cities and not api_key:
        for city in owm_cities:
            error = WeatherFetchError("OpenWeatherMap API key is not configured.")
            log_app_error(
                "weather.fetch.openweathermap",
                f"OpenWeatherMap API key is not configured for city {city.id}.",
                error,
            )
            schedule_retry(city, "openweathermap", error)

    if om_cities or owm_request_cities:
        om_payloads, owm_payloads = asyncio.run(
            _request_due_weather_payloads(
                om_cities,
                owm_request_cities,
                coordinates,
                api_key,
            )
        )

        for city in om_cities:
            payload = om_payloads.get(city.id)
            if isinstance(payload, WeatherFetchError) or payload is None:
                schedule_retry(
                    city,
                    "open_meteo",
                    payload
                    if isinstance(payload, WeatherFetchError)
                    else WeatherFetchError("Open-Meteo response did not include this city."),
                )
                continue
            try:
                om_records[city.id] = _store_open_meteo_data(city, payload, recorded_at)
                db.session.commit()
                clear_retry(city, "open_meteo")
                db.session.commit()
            except Exception as exc:
                db.session.rollback()
                error = (
                    exc
                    if isinstance(exc, WeatherFetchError)
                    else WeatherFetchError(f"Could not save Open-Meteo data: {exc}")
                )
                schedule_retry(city, "open_meteo", error)

        for city in owm_request_cities:
            parsed = owm_payloads.get(city.id)
            if isinstance(parsed, WeatherFetchError) or parsed is None:
                schedule_retry(
                    city,
                    "openweathermap",
                    parsed
                    if isinstance(parsed, WeatherFetchError)
                    else WeatherFetchError("OpenWeatherMap response did not include this city."),
                )
                continue
            try:
                owm_records[city.id] = _store_openweathermap_data(
                    city, parsed, recorded_at
                )
                db.session.commit()
                clear_retry(city, "openweathermap")
                db.session.commit()
            except Exception as exc:
                db.session.rollback()
                error = (
                    exc
                    if isinstance(exc, WeatherFetchError)
                    else WeatherFetchError(f"Could not save OpenWeatherMap data: {exc}")
                )
                schedule_retry(city, "openweathermap", error)

    results: list[tuple[OmWeatherRecord | None, OwmWeatherRecord | None]] = []
    for city in active_cities:
        om_record = om_records.get(city.id)
        owm_record = owm_records.get(city.id)
        if om_record is None and owm_record is None:
            continue
        current_city = db.session.get(City, city.id)
        if current_city is None:
            continue
        current_city.last_checked_at = datetime.now(UTC).replace(tzinfo=None)
        db.session.commit()
        results.append((om_record, owm_record))

    return results


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    return int(value)


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


OM_WEATHER_DEMO_HISTORY_COUNT = 510
OWM_WEATHER_DEMO_HISTORY_COUNT = 510
DEMO_HISTORY_MAX_COUNT = 5000


def seed_om_weather_demo_history(
    city_name: str = "Berlin",
    country: str = "Germany",
    count: int = OM_WEATHER_DEMO_HISTORY_COUNT,
) -> tuple[str, str]:
    """Create synthetic Open-Meteo records for pagination and demo testing."""
    city = City.query.filter_by(name=city_name, country=country).first()
    if city is None:
        return ("error", f"City {city_name!r}, {country!r} not found.")

    base_time = datetime(2026, 1, 1)
    for index in range(count):
        observed_at = base_time + timedelta(hours=index)
        db.session.add(
            OmWeatherRecord(
                city_id=city.id,
                recorded_at=observed_at,
                observed_at_local=observed_at,
                timezone="UTC",
                temperature_c=float(index),
                humidity_percent=50.0,
                pressure_mmhg=760.0,
                wind_speed_ms=2.0,
                weather_code=0,
            )
        )
    db.session.commit()
    return ("success", f"Added {count} Open-Meteo demo records for {city.display_name}.")


def seed_owm_weather_demo_history(
    city_name: str = "Berlin",
    country: str = "Germany",
    count: int = OWM_WEATHER_DEMO_HISTORY_COUNT,
) -> tuple[str, str]:
    """Create synthetic OpenWeatherMap records for pagination and demo testing."""
    city = City.query.filter_by(name=city_name, country=country).first()
    if city is None:
        return ("error", f"City {city_name!r}, {country!r} not found.")

    base_time = datetime(2026, 1, 1)
    for index in range(count):
        observed_at = base_time + timedelta(hours=index)
        db.session.add(
            OwmWeatherRecord(
                city_id=city.id,
                recorded_at=observed_at,
                observed_at=observed_at,
                timezone_offset_sec=0,
                temperature_c=float(index),
                feels_like_c=float(index) - 1.0,
                humidity_percent=50.0,
                pressure_mmhg=760.0,
                wind_speed_ms=2.0,
                weather_id=800,
                weather_main="Clear",
                weather_description="clear sky",
                cloudiness_percent=10.0,
            )
        )
    db.session.commit()
    return ("success", f"Added {count} OpenWeatherMap demo records for {city.display_name}.")


def clear_om_weather_records() -> tuple[str, str]:
    """Delete all Open-Meteo weather records. Returns (flash category, message)."""
    count = OmWeatherRecord.query.count()
    if count == 0:
        return ("info", "No Open-Meteo weather records to delete.")

    OmWeatherRecord.query.delete()
    db.session.commit()
    return ("success", f"Deleted {count} Open-Meteo weather record(s).")


def clear_owm_weather_records() -> tuple[str, str]:
    """Delete all OpenWeatherMap weather records. Returns (flash category, message)."""
    count = OwmWeatherRecord.query.count()
    if count == 0:
        return ("info", "No OpenWeatherMap weather records to delete.")

    OwmWeatherRecord.query.delete()
    db.session.commit()
    return ("success", f"Deleted {count} OpenWeatherMap weather record(s).")
