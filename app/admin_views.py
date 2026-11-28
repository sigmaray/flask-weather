from __future__ import annotations

import json
import time
from datetime import date
from typing import Any

from flask import flash, jsonify, redirect, request, url_for
from flask_admin import expose
from flask_admin.model.helpers import get_mdict_item_or_list
from flask_login import current_user
from markupsafe import Markup, escape
from werkzeug.wrappers.response import Response
from wtforms import FloatField, PasswordField, validators

from app.admin_auth import SecureBaseView, SecureModelView
from app.extensions import db
from app.models import AppSettings, City, OmWeatherRecord, OwmWeatherRecord
from app.services.city_local_days import get_weather_day_window, parse_local_day
from app.services.geocoding import GeocodingError
from app.services.weather import ensure_city_coordinates
from app.services.weather_codes import owm_weather_emoji, weather_code_emoji, weather_code_label


def _weather_history_local_day(arg_name: str) -> date | None:
    try:
        return parse_local_day(request.args.get(arg_name))
    except ValueError:
        return None


def _city_weather_context(city: City) -> dict[str, Any]:
    om_day = _weather_history_local_day("om_day")
    owm_day = _weather_history_local_day("owm_day")

    om_window = get_weather_day_window(city.id, "om", local_day=om_day)
    owm_window = get_weather_day_window(city.id, "owm", local_day=owm_day)

    om_records = list(reversed(om_window.records)) if om_window else []
    owm_records = list(reversed(owm_window.records)) if owm_window else []

    active_tab = request.args.get("tab", "owm")
    if active_tab not in ("owm", "om"):
        active_tab = "owm"

    active_view = request.args.get("view", "table")
    if active_view not in ("table", "charts"):
        active_view = "table"

    return {
        "city": city,
        "om_records": om_records,
        "om_pagination": om_window,
        "owm_records": owm_records,
        "owm_pagination": owm_window,
        "default_interval": AppSettings.get_singleton().default_check_interval_minutes,
        "active_tab": active_tab,
        "active_view": active_view,
    }


class UserAdmin(SecureModelView):
    column_list = ["id", "username", "created_at"]
    column_searchable_list = ["username"]
    column_sortable_list = ["id", "username", "created_at"]
    column_default_sort = ("id", False)
    column_exclude_list = ["password_hash"]
    form_excluded_columns = ["password_hash"]

    column_labels = {
        "id": "ID",
        "username": "Username",
        "created_at": "Created",
    }

    form_columns = ["username", "password", "password_confirm"]
    form_args = {
        "username": {"label": "Username"},
    }

    form_extra_fields = {
        "password": PasswordField("Password"),
        "password_confirm": PasswordField("Confirm password"),
    }

    can_view_details = True
    page_size = 25

    def create_form(self, obj: Any = None) -> Any:
        form = super().create_form(obj)
        form.password.validators = [
            validators.DataRequired(message="Password is required."),
        ]
        form.password_confirm.validators = [
            validators.DataRequired(),
            validators.EqualTo("password", message="Passwords do not match."),
        ]
        return form

    def edit_form(self, obj: Any = None) -> Any:
        form = super().edit_form(obj)
        form.password.validators = [validators.Optional()]
        form.password_confirm.validators = [
            validators.Optional(),
            validators.EqualTo("password", message="Passwords do not match."),
        ]
        return form

    def on_model_change(self, form: Any, model: Any, is_created: bool) -> None:
        if form.password.data:
            model.set_password(form.password.data)

    def delete_model(self, model: Any) -> Any:
        if model.id == current_user.id:
            flash("Cannot delete the current user.", "error")
            return False
        return super().delete_model(model)


class CityAdmin(SecureModelView):
    # SQLAlchemy 2.1 no longer makes Float a Numeric subclass. Flask-Admin's
    # default converter only recognizes Numeric, so declare these explicitly.
    form_overrides = {
        "latitude": FloatField,
        "longitude": FloatField,
    }
    column_list = [
        "id",
        "name",
        "country",
        "geocoded_name",
        "latitude",
        "longitude",
        "check_interval_minutes",
        "last_checked_at",
        "created_at",
    ]
    column_searchable_list = ["name", "country", "geocoded_name"]
    column_filters = ["name", "country"]
    column_sortable_list = ["id", "name", "created_at", "last_checked_at"]
    column_default_sort = ("id", False)

    column_labels = {
        "id": "ID",
        "name": "Name",
        "country": "Country",
        "geocoded_name": "Geocoded name",
        "latitude": "Latitude",
        "longitude": "Longitude",
        "check_interval_minutes": "Check interval (min)",
        "last_checked_at": "Last checked",
        "created_at": "Created",
    }

    form_columns = [
        "name",
        "country",
        "latitude",
        "longitude",
        "check_interval_minutes",
    ]
    form_excluded_columns = ["geocoded_name"]
    form_args = {
        "name": {"label": "Name", "validators": [validators.Optional()]},
        "country": {"label": "Country", "validators": [validators.Optional()]},
        "latitude": {"label": "Latitude", "validators": [validators.Optional()]},
        "longitude": {"label": "Longitude", "validators": [validators.Optional()]},
        "check_interval_minutes": {"label": "Check interval (minutes)"},
    }

    can_view_details = True
    page_size = 25
    details_template = "admin/city_detail.html"

    def validate_form(self, form: Any) -> bool:
        if not super().validate_form(form):
            return False

        has_name = bool(form.name.data and str(form.name.data).strip())
        has_country = bool(form.country.data and str(form.country.data).strip())
        has_latitude = form.latitude.data not in (None, "")
        has_longitude = form.longitude.data not in (None, "")

        has_name_location = has_name and has_country
        has_coordinate_location = has_latitude and has_longitude

        if has_name_location and has_coordinate_location:
            flash(
                "Specify either name and country, or latitude and longitude.",
                "error",
            )
            return False

        if not has_name_location and not has_coordinate_location:
            flash(
                "Specify either name and country, or latitude and longitude.",
                "error",
            )
            return False

        if has_name != has_country:
            flash("Name and country must both be provided.", "error")
            return False

        if has_latitude != has_longitude:
            flash("Latitude and longitude must both be provided.", "error")
            return False

        return True

    def on_model_change(self, form: Any, model: City, is_created: bool) -> None:
        from app.services.geocoding import GeocodingError, reverse_geocode

        has_name = bool(form.name.data and str(form.name.data).strip())
        has_country = bool(form.country.data and str(form.country.data).strip())
        has_latitude = form.latitude.data not in (None, "")
        has_longitude = form.longitude.data not in (None, "")

        if has_name and has_country:
            model.name = str(form.name.data).strip()
            model.country = str(form.country.data).strip()
            model.latitude = None
            model.longitude = None
            model.geocoded_name = None
            return

        if has_latitude and has_longitude:
            model.latitude = float(form.latitude.data)
            model.longitude = float(form.longitude.data)
            model.name = None
            model.country = None
            try:
                model.geocoded_name = reverse_geocode(model.latitude, model.longitude)
            except GeocodingError as exc:
                raise validators.ValidationError(f"Failed to geocode coordinates: {exc}") from exc

    @expose("/details/", methods=("GET",))
    def details_view(self) -> Any:
        return_url = self.get_url(".index_view")

        if not self.can_view_details:
            return redirect(return_url)

        city_id = get_mdict_item_or_list(request.args, "id")
        if city_id is None:
            return redirect(return_url)

        city = self.get_one(city_id)
        if city is None:
            flash("Record does not exist.", "error")
            return redirect(return_url)

        return self.render(
            self.details_template,
            model=city,
            return_url=return_url,
            **_city_weather_context(city),
        )

    @expose("/fetch-weather/", methods=["POST"])
    def fetch_weather_now(self) -> Response:
        from app.services.weather import WeatherFetchError, fetch_weather_for_city

        return_url = self.get_url(".index_view")
        city_id = get_mdict_item_or_list(request.args, "id")
        if city_id is None:
            flash("City not found.", "error")
            return redirect(return_url)

        city = db.session.get(City, int(city_id))
        if city is None:
            flash("City not found.", "error")
            return redirect(return_url)

        try:
            fetch_weather_for_city(city)
            flash("Weather data fetched.", "success")
        except WeatherFetchError as exc:
            flash(f"Failed to fetch weather: {exc}", "danger")

        return redirect(self.get_url(".details_view", id=city_id))

    @expose("/chart-data/")
    def chart_data(self) -> Any:
        from app.services.city_charts import get_city_chart_data

        city_id = get_mdict_item_or_list(request.args, "id")
        if city_id is None:
            return jsonify({"error": "City not found."}), 404

        city = self.get_one(city_id)
        if city is None:
            return jsonify({"error": "City not found."}), 404

        source = request.args.get("source", "om")
        try:
            payload = get_city_chart_data(
                int(city.id),
                source,
                day=request.args.get("day"),
            )
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        return jsonify(payload)


def _weather_record_city_link(_view: Any, _context: Any, model: Any, _name: str) -> Markup:
    if model.city is None:
        return Markup(f"<span>#{model.city_id}</span>")
    city_url = url_for("admin_cities.details_view", id=model.city.id)
    return Markup(f'<a href="{city_url}">{escape(model.city.display_name)}</a>')


class OmWeatherRecordAdmin(SecureModelView):
    column_list = [
        "id",
        "city_id",
        "recorded_at",
        "observed_at_local",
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
    ]
    column_filters = ["city_id", "recorded_at"]
    column_sortable_list = ["id", "recorded_at", "temperature_c"]
    column_default_sort = ("recorded_at", True)

    column_formatters = {
        "city_id": _weather_record_city_link,
    }
    column_formatters_detail = {
        "city_id": _weather_record_city_link,
    }

    column_labels = {
        "id": "ID",
        "city_id": "City",
        "recorded_at": "Recorded at (UTC)",
        "observed_at_local": "Observed at (local)",
        "temperature_c": "Temperature (°C)",
        "dew_point_c": "Dew point (°C)",
        "humidity_percent": "Humidity (%)",
        "pressure_mmhg": "Pressure (mmHg)",
        "wind_speed_ms": "Wind speed (m/s)",
        "apparent_temperature_c": "Feels like (°C)",
        "weather_code": "Weather code",
        "uv_index": "UV index (daily max)",
        "precipitation_mm": "Precipitation (mm)",
        "snow_depth_m": "Snow depth (m)",
        "cloudiness_percent": "Cloudiness (%)",
    }

    can_create = False
    can_edit = False
    can_view_details = True
    page_size = 25


class OwmWeatherRecordAdmin(SecureModelView):
    column_list = [
        "id",
        "city_id",
        "recorded_at",
        "observed_at",
        "temperature_c",
        "feels_like_c",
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
    ]
    column_filters = ["city_id", "recorded_at"]
    column_sortable_list = ["id", "recorded_at", "temperature_c"]
    column_default_sort = ("recorded_at", True)

    column_formatters = {
        "city_id": _weather_record_city_link,
    }
    column_formatters_detail = {
        "city_id": _weather_record_city_link,
    }

    column_labels = {
        "id": "ID",
        "city_id": "City",
        "recorded_at": "Recorded at (UTC)",
        "observed_at": "Observed at (UTC)",
        "temperature_c": "Temperature (°C)",
        "feels_like_c": "Feels like (°C)",
        "temp_min_c": "Temp min (°C)",
        "temp_max_c": "Temp max (°C)",
        "humidity_percent": "Humidity (%)",
        "pressure_mmhg": "Pressure (mmHg)",
        "wind_speed_ms": "Wind speed (m/s)",
        "wind_deg": "Wind direction (°)",
        "weather_id": "Weather ID",
        "weather_main": "Weather",
        "weather_description": "Description",
        "visibility_m": "Visibility (m)",
        "cloudiness_percent": "Cloudiness (%)",
        "precipitation_mm": "Precipitation (mm)",
        "snow_1h_mm": "Snow (1h, mm)",
    }

    can_create = False
    can_edit = False
    can_view_details = True
    page_size = 25


class AppSettingsAdmin(SecureModelView):
    column_list = [
        "id",
        "default_check_interval_minutes",
        "enable_open_meteo",
        "enable_openweathermap",
        "updated_at",
    ]
    column_sortable_list = [
        "id",
        "default_check_interval_minutes",
        "enable_open_meteo",
        "enable_openweathermap",
        "updated_at",
    ]
    column_default_sort = ("id", False)

    column_labels = {
        "id": "ID",
        "default_check_interval_minutes": "Default check interval (min)",
        "openweathermap_api_key": "OpenWeatherMap API key",
        "enable_open_meteo": "Open-Meteo enabled",
        "enable_openweathermap": "OpenWeatherMap enabled",
        "updated_at": "Updated",
    }

    form_columns = [
        "default_check_interval_minutes",
        "enable_open_meteo",
        "enable_openweathermap",
        "openweathermap_api_key",
    ]
    form_args = {
        "default_check_interval_minutes": {"label": "Default check interval (minutes)"},
        "openweathermap_api_key": {"label": "OpenWeatherMap API key"},
        "enable_open_meteo": {"label": "Enable Open-Meteo"},
        "enable_openweathermap": {"label": "Enable OpenWeatherMap"},
    }

    can_create = False
    can_delete = False
    can_view_details = True
    page_size = 25

    def validate_form(self, form: Any) -> bool:
        if not super().validate_form(form):
            return False

        enable_open_meteo = bool(form.enable_open_meteo.data)
        enable_openweathermap = bool(form.enable_openweathermap.data)
        api_key = (form.openweathermap_api_key.data or "").strip()

        if not enable_open_meteo and not enable_openweathermap:
            flash("Enable at least one weather data source.", "error")
            return False

        if enable_openweathermap and not api_key:
            flash("OpenWeatherMap API key is required when OpenWeatherMap is enabled.", "error")
            return False

        return True

    def get_query(self) -> Any:
        AppSettings.get_singleton()
        return super().get_query()


class ToolsAdmin(SecureBaseView):
    def _tools_context(self, **extra: Any) -> dict[str, Any]:
        from app.models import City, User

        return {
            "cities_count": City.query.count(),
            "om_weather_records_count": OmWeatherRecord.query.count(),
            "owm_weather_records_count": OwmWeatherRecord.query.count(),
            "users_count": User.query.count(),
            **extra,
        }

    @expose("/")
    def index(self) -> Any:
        return self.render("admin/tools.html", **self._tools_context())

    @expose("/run-sql/", methods=["POST"])
    def run_sql(self) -> Any:
        from app.services.sql_console import SqlConsoleResult, execute_sql_query, sql_result_to_dict

        payload = request.get_json(silent=True) or {}
        sql_query = str(payload.get("sql_query") or request.form.get("sql_query", ""))

        if not sql_query.strip():
            result = SqlConsoleResult(ok=False, error="SQL query cannot be empty.")
            return jsonify(sql_result_to_dict(result)), 400

        result = execute_sql_query(sql_query)
        status = 200 if result.ok else 400
        return jsonify(sql_result_to_dict(result)), status

    @expose("/fetch-weather/", methods=["POST"])
    def fetch_weather(self) -> Response:
        from app.services.weather import fetch_due_cities

        start = time.perf_counter()
        records = fetch_due_cities()
        elapsed = time.perf_counter() - start
        flash(f"Fetched weather for {len(records)} cities in {elapsed:.2f}s.", "success")
        return redirect(url_for(".index"))

    @expose("/seed-cities/", methods=["POST"])
    def seed_cities(self) -> Response:
        from app.services.city_service import seed_test_cities

        category, message = seed_test_cities()
        flash(message, category)
        return redirect(url_for(".index"))

    @expose("/clear-cities/", methods=["POST"])
    def clear_cities(self) -> Response:
        from app.services.city_service import clear_cities_table

        category, message = clear_cities_table()
        flash(message, category)
        return redirect(url_for(".index"))

    @expose("/clear-om-weather/", methods=["POST"])
    def clear_om_weather(self) -> Response:
        from app.services.weather import clear_om_weather_records

        category, message = clear_om_weather_records()
        flash(message, category)
        return redirect(url_for(".index"))

    @expose("/seed-om-demo-history/", methods=["POST"])
    def seed_om_demo_history(self) -> Response:
        from app.services.weather import (
            DEMO_HISTORY_MAX_COUNT,
            OM_WEATHER_DEMO_HISTORY_COUNT,
            seed_om_weather_demo_history,
        )

        count_raw = request.form.get("count", str(OM_WEATHER_DEMO_HISTORY_COUNT))
        try:
            count = int(count_raw)
        except (TypeError, ValueError):
            flash("Invalid demo history record count.", "error")
            return redirect(url_for(".index"))

        if count < 1 or count > DEMO_HISTORY_MAX_COUNT:
            flash(
                f"Demo history record count must be between 1 and {DEMO_HISTORY_MAX_COUNT}.",
                "error",
            )
            return redirect(url_for(".index"))

        category, message = seed_om_weather_demo_history(count=count)
        flash(message, category)
        return redirect(url_for(".index"))

    @expose("/clear-owm-weather/", methods=["POST"])
    def clear_owm_weather(self) -> Response:
        from app.services.weather import clear_owm_weather_records

        category, message = clear_owm_weather_records()
        flash(message, category)
        return redirect(url_for(".index"))

    @expose("/seed-owm-demo-history/", methods=["POST"])
    def seed_owm_demo_history(self) -> Response:
        from app.services.weather import (
            DEMO_HISTORY_MAX_COUNT,
            OWM_WEATHER_DEMO_HISTORY_COUNT,
            seed_owm_weather_demo_history,
        )

        count_raw = request.form.get("count", str(OWM_WEATHER_DEMO_HISTORY_COUNT))
        try:
            count = int(count_raw)
        except (TypeError, ValueError):
            flash("Invalid demo history record count.", "error")
            return redirect(url_for(".index"))

        if count < 1 or count > DEMO_HISTORY_MAX_COUNT:
            flash(
                f"Demo history record count must be between 1 and {DEMO_HISTORY_MAX_COUNT}.",
                "error",
            )
            return redirect(url_for(".index"))

        category, message = seed_owm_weather_demo_history(count=count)
        flash(message, category)
        return redirect(url_for(".index"))

    @expose("/seed-users/", methods=["POST"])
    def seed_users(self) -> Response:
        from app.services.user_service import seed_admin_user

        category, message = seed_admin_user()
        flash(message, category)
        return redirect(url_for(".index"))

    @expose("/clear-users/", methods=["POST"])
    def clear_users(self) -> Response:
        from app.services.user_service import clear_users_table

        category, message = clear_users_table()
        flash(message, category)
        return redirect(url_for(".index"))

    @expose("/trigger-test-error/", methods=["POST"])
    def trigger_test_error(self) -> Response:
        from app.app_log import trigger_monitoring_test_error

        trigger_monitoring_test_error()
        flash(
            "Test error sent to the application error log, server console, and AppSignal "
            "(when configured).",
            "success",
        )
        return redirect(url_for(".index"))


class WeatherMapAdmin(SecureBaseView):
    @expose("/")
    def index(self) -> Any:
        cities_with_weather = (
            City.query.filter(
                db.or_(
                    City.weather_records.any(),
                    City.owm_weather_records.any(),
                )
            )
            .order_by(City.id.asc())
            .all()
        )

        map_points: list[dict[str, Any]] = []
        records_without_coordinates = 0
        for city in cities_with_weather:
            latest_om = city.weather_records[0] if city.weather_records else None
            latest_owm = city.owm_weather_records[0] if city.owm_weather_records else None
            if latest_om is None and latest_owm is None:
                continue

            try:
                latitude, longitude = ensure_city_coordinates(city)
            except GeocodingError:
                records_without_coordinates += 1
                continue

            map_points.append(
                {
                    "city_id": city.id,
                    "city_name": city.display_name,
                    "latitude": latitude,
                    "longitude": longitude,
                    "om_temperature_c": latest_om.temperature_c if latest_om else None,
                    "om_weather_emoji": weather_code_emoji(latest_om.weather_code)
                    if latest_om
                    else None,
                    "om_weather_label": weather_code_label(latest_om.weather_code)
                    if latest_om
                    else None,
                    "om_recorded_at": latest_om.display_time.strftime("%Y-%m-%d %H:%M")
                    if latest_om
                    else None,
                    "owm_temperature_c": latest_owm.temperature_c if latest_owm else None,
                    "owm_weather_emoji": owm_weather_emoji(latest_owm.weather_id)
                    if latest_owm
                    else None,
                    "owm_weather_label": (
                        latest_owm.weather_description or latest_owm.weather_main
                    )
                    if latest_owm
                    else None,
                    "owm_recorded_at": latest_owm.display_time.strftime("%Y-%m-%d %H:%M")
                    if latest_owm
                    else None,
                    "details_url": url_for("admin_cities.details_view", id=city.id),
                }
            )

        db.session.commit()

        return self.render(
            "admin/weather_map.html",
            map_points=map_points,
            records_with_coordinates=len(map_points),
            records_without_coordinates=records_without_coordinates,
            total_records=len(cities_with_weather),
        )


class SchedulerAdmin(SecureBaseView):
    @expose("/")
    def index(self) -> Any:
        from app.scheduler import get_running_job_ids, get_scheduler

        scheduler = get_scheduler()
        jobs = scheduler.get_jobs() if scheduler else []

        return self.render(
            "admin/scheduler.html",
            jobs=jobs,
            running_job_ids=get_running_job_ids(),
            scheduler_enabled=scheduler is not None,
        )

    @expose("/pause/<job_id>", methods=["POST"])
    def pause_job(self, job_id: str) -> Response:
        from app.scheduler import get_scheduler

        scheduler = get_scheduler()
        if scheduler:
            try:
                scheduler.pause_job(job_id)
                flash(f"Job {job_id} paused successfully.", "success")
            except Exception as e:
                from app.app_log import log_app_error

                log_app_error("scheduler.pause", f"Failed to pause job {job_id}: {e}", e)
                flash(f"Failed to pause job {job_id}: {e}", "danger")
        else:
            flash("Scheduler is not enabled.", "danger")

        return redirect(url_for(".index"))

    @expose("/resume/<job_id>", methods=["POST"])
    def resume_job(self, job_id: str) -> Response:
        from app.scheduler import get_scheduler

        scheduler = get_scheduler()
        if scheduler:
            try:
                scheduler.resume_job(job_id)
                flash(f"Job {job_id} resumed successfully.", "success")
            except Exception as e:
                from app.app_log import log_app_error

                log_app_error("scheduler.resume", f"Failed to resume job {job_id}: {e}", e)
                flash(f"Failed to resume job {job_id}: {e}", "danger")
        else:
            flash("Scheduler is not enabled.", "danger")

        return redirect(url_for(".index"))

    @expose("/remove/<job_id>", methods=["POST"])
    def remove_job(self, job_id: str) -> Response:
        from app.scheduler import get_scheduler

        scheduler = get_scheduler()
        if scheduler:
            try:
                scheduler.remove_job(job_id)
                flash(f"Job {job_id} removed successfully.", "success")
            except Exception as e:
                from app.app_log import log_app_error

                log_app_error("scheduler.remove", f"Failed to remove job {job_id}: {e}", e)
                flash(f"Failed to remove job {job_id}: {e}", "danger")
        else:
            flash("Scheduler is not enabled.", "danger")

        return redirect(url_for(".index"))


class WeatherApiLogAdmin(SecureBaseView):
    @expose("/")
    def index(self) -> Any:
        from app.app_log import get_weather_api_requests

        return self.render(
            "admin/weather_api_log.html",
            requests=get_weather_api_requests(),
        )


class ChartsAdmin(SecureBaseView):
    @expose("/")
    def index(self) -> Any:
        from app.app_log import get_weather_api_load_stats

        raw_hours = request.args.get("hours", "24")
        try:
            hours = int(raw_hours)
        except (TypeError, ValueError):
            hours = 24
        hours = max(1, min(hours, 168))

        stats = get_weather_api_load_stats(hours=hours)
        return self.render(
            "admin/charts.html",
            stats=stats,
            stats_json=json.dumps(stats),
            hours=hours,
        )


class InfoAdmin(SecureBaseView):
    @expose("/")
    def index(self) -> Any:
        from app.services.archive_info import get_weather_archive_info

        return self.render(
            "admin/info.html",
            info=get_weather_archive_info(),
        )


class AppErrorLogAdmin(SecureBaseView):
    @expose("/")
    def index(self) -> Any:
        from app.app_log import get_app_errors

        return self.render(
            "admin/app_error_log.html",
            errors=get_app_errors(),
        )
