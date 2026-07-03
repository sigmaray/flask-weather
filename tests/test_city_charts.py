from __future__ import annotations

from datetime import date, datetime, timedelta

from app.extensions import db
from app.models import City, OmWeatherRecord
from app.services.city_charts import chart_time_labels, get_city_chart_data
from app.services.city_local_days import (
    build_day_pagination_links,
    get_weather_day_window,
    list_local_days_with_records,
)


def test_chart_time_labels() -> None:
    om_record = OmWeatherRecord(
        city_id=1,
        recorded_at=datetime(2026, 1, 1, 12, 0),
        observed_at_local=datetime(2026, 1, 1, 13, 0),
        timezone="Europe/Berlin",
        temperature_c=10.0,
    )
    assert chart_time_labels(om_record) == ("2026-01-01 13:00 +1", "2026-01-01 12:00 +0")

    om_record_no_local = OmWeatherRecord(
        city_id=1,
        recorded_at=datetime(2026, 1, 1, 12, 0),
        temperature_c=10.0,
    )
    assert chart_time_labels(om_record_no_local) == (None, "2026-01-01 12:00 +0")


def test_build_day_pagination_links() -> None:
    days = [date(2026, 1, day) for day in range(1, 11)]
    links = build_day_pagination_links(days, date(2026, 1, 5))
    assert [link.label for link in links] == [
        "2026-01-01",
        "2026-01-02",
        "2026-01-03",
        "…",
        "2026-01-05",
        "…",
        "2026-01-08",
        "2026-01-09",
        "2026-01-10",
    ]
    assert sum(link.is_current for link in links) == 1
    assert links[4].is_current is True

    compact_links = build_day_pagination_links(days[:4], date(2026, 1, 2))
    assert [link.label for link in compact_links] == [
        "2026-01-01",
        "2026-01-02",
        "2026-01-03",
        "2026-01-04",
    ]


def test_get_city_chart_data_groups_by_local_day(app) -> None:
    with app.app_context():
        city = City(name="Berlin", country="Germany")
        db.session.add(city)
        db.session.flush()
        base_time = datetime(2026, 1, 1)
        for hour in range(30):
            observed_at = base_time + timedelta(hours=hour)
            db.session.add(
                OmWeatherRecord(
                    city_id=city.id,
                    recorded_at=observed_at,
                    observed_at_local=observed_at,
                    timezone="UTC",
                    temperature_c=float(hour),
                )
            )
        db.session.commit()
        city_id = city.id

        latest_window = get_city_chart_data(city_id, "om")
        older_window = get_city_chart_data(
            city_id,
            "om",
            day=latest_window["older_day"],
        )

    assert latest_window["local_day"] == "2026-01-02"
    assert latest_window["count"] == 6
    assert latest_window["temperatures"][0] == 24.0
    assert latest_window["temperatures"][-1] == 29.0
    assert latest_window["has_older"] is True
    assert latest_window["has_newer"] is False
    assert latest_window["range_label"] == "2026-01-02 (UTC)"

    assert older_window["local_day"] == "2026-01-01"
    assert older_window["count"] == 24
    assert older_window["temperatures"][0] == 0.0
    assert older_window["temperatures"][-1] == 23.0
    assert older_window["has_older"] is False
    assert older_window["has_newer"] is True


def test_get_weather_day_window_for_table(app) -> None:
    with app.app_context():
        city = City(name="Paginated", country="Testland")
        db.session.add(city)
        db.session.flush()
        for hour in range(51):
            observed_at = datetime(2026, 1, 1) + timedelta(hours=hour)
            db.session.add(
                OmWeatherRecord(
                    city_id=city.id,
                    recorded_at=observed_at,
                    observed_at_local=observed_at,
                    timezone="UTC",
                    temperature_c=float(hour),
                    weather_code=0,
                )
            )
        db.session.commit()
        city_id = city.id

        latest_day = get_weather_day_window(city_id, "om")
        previous_day = get_weather_day_window(
            city_id,
            "om",
            local_day=date(2026, 1, 2),
        )

    assert latest_day is not None
    assert latest_day.local_day == date(2026, 1, 3)
    assert latest_day.count == 3
    assert len(latest_day.day_links) == 3
    assert latest_day.day_links[-1].is_current is True
    assert previous_day is not None
    assert previous_day.local_day == date(2026, 1, 2)
    assert previous_day.count == 24


def test_city_chart_data_requires_auth(client) -> None:
    response = client.get("/admin/admin_cities/chart-data/?id=1&source=om")
    assert response.status_code == 302
    assert "/auth/login" in response.location


def test_city_chart_data_api(auth_client) -> None:
    with auth_client.application.app_context():
        city = City(name="Paris", country="France")
        db.session.add(city)
        db.session.flush()
        db.session.add(
            OmWeatherRecord(
                city_id=city.id,
                recorded_at=datetime(2026, 1, 1, 12, 0),
                observed_at_local=datetime(2026, 1, 1, 13, 0),
                timezone="Europe/Paris",
                temperature_c=10.0,
                humidity_percent=50.0,
                pressure_mmhg=760.0,
                wind_speed_ms=2.0,
                snow_depth_m=0.05,
            )
        )
        db.session.commit()
        city_id = city.id

    response = auth_client.get(f"/admin/admin_cities/chart-data/?id={city_id}&source=om")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload is not None
    assert payload["total"] == 1
    assert payload["count"] == 1
    assert payload["temperatures"] == [10.0]
    assert payload["labels_local"] == ["2026-01-01 13:00 +1"]
    assert payload["labels_utc"] == ["2026-01-01 12:00 +0"]
    assert payload["local_day"] == "2026-01-01"
    assert payload["has_older"] is False
    assert payload["has_newer"] is False


def test_city_chart_data_invalid_source(auth_client) -> None:
    with auth_client.application.app_context():
        city = City(name="Paris", country="France")
        db.session.add(city)
        db.session.commit()
        city_id = city.id

    response = auth_client.get(f"/admin/admin_cities/chart-data/?id={city_id}&source=invalid")
    assert response.status_code == 400


def test_city_detail_table_and_charts_views(auth_client) -> None:
    with auth_client.application.app_context():
        city = City(name="Berlin", country="Germany")
        db.session.add(city)
        db.session.flush()
        db.session.add(
            OmWeatherRecord(
                city_id=city.id,
                recorded_at=datetime(2026, 1, 1, 12, 0),
                observed_at_local=datetime(2026, 1, 1, 13, 0),
                timezone="Europe/Berlin",
                temperature_c=10.0,
                weather_code=1,
            )
        )
        db.session.commit()
        city_id = city.id

    table_response = auth_client.get(f"/admin/admin_cities/details/?id={city_id}&tab=om&view=table")
    assert table_response.status_code == 200
    assert (
        b'<table class="table table-sm table-striped weather-history-table">'
        in table_response.data
    )
    assert b"om-temperatureChart" not in table_response.data
    assert b"Table" in table_response.data
    assert b"Charts" in table_response.data

    charts_response = auth_client.get(
        f"/admin/admin_cities/details/?id={city_id}&tab=om&view=charts"
    )
    assert charts_response.status_code == 200
    assert b"om-temperatureChart" in charts_response.data
    assert (
        b'<table class="table table-sm table-striped weather-history-table">'
        not in charts_response.data
    )
    assert b"chart-data" in charts_response.data
    assert b"city-charts-panel" in charts_response.data
    assert b"chart-panel-older" in charts_response.data
    assert b"echarts.min.js" in charts_response.data


def test_city_detail_weather_history_pagination(auth_client) -> None:
    with auth_client.application.app_context():
        city = City(name="Paginated", country="Testland")
        db.session.add(city)
        db.session.flush()
        for hour in range(51):
            observed_at = datetime(2026, 1, 1) + timedelta(hours=hour)
            db.session.add(
                OmWeatherRecord(
                    city_id=city.id,
                    recorded_at=observed_at,
                    observed_at_local=observed_at,
                    timezone="UTC",
                    temperature_c=float(hour),
                    weather_code=0,
                )
            )
        db.session.commit()
        city_id = city.id

    latest_day = auth_client.get(f"/admin/admin_cities/details/?id={city_id}&tab=om&view=table")
    assert latest_day.status_code == 200
    assert latest_day.data.count(b'<tr class="weather-history-row"') == 3
    assert b"2026-01-03" in latest_day.data
    assert b"50.00" in latest_day.data
    assert b"weather-day-pagination" in latest_day.data

    previous_day = auth_client.get(
        f"/admin/admin_cities/details/?id={city_id}&tab=om&view=table&om_day=2026-01-02"
    )
    assert previous_day.status_code == 200
    assert previous_day.data.count(b'<tr class="weather-history-row"') == 24
    assert b"2026-01-02" in previous_day.data
    assert b"47.00" in previous_day.data

    chart_page = auth_client.get(f"/admin/admin_cities/chart-data/?id={city_id}&source=om")
    assert chart_page.status_code == 200
    chart_payload = chart_page.get_json()
    assert chart_payload is not None
    assert chart_payload["total"] == 51
    assert chart_payload["local_day"] == "2026-01-03"
    assert chart_payload["count"] == 3
    assert chart_payload["temperatures"] == [48.0, 49.0, 50.0]
    assert chart_payload["has_older"] is True
    assert len(chart_payload["day_links"]) == 3

    older_chart_page = auth_client.get(
        f"/admin/admin_cities/chart-data/?id={city_id}&source=om"
        f"&day={chart_payload['older_day']}"
    )
    older_payload = older_chart_page.get_json()
    assert older_payload is not None
    assert older_payload["local_day"] == "2026-01-02"
    assert older_payload["temperatures"][0] == 24.0
    assert older_payload["temperatures"][-1] == 47.0


def test_local_day_uses_observed_at_local_not_recorded_at_bounds(app) -> None:
    with app.app_context():
        city = City(name="Berlin", country="Germany")
        db.session.add(city)
        db.session.flush()
        db.session.add(
            OmWeatherRecord(
                city_id=city.id,
                recorded_at=datetime(2026, 6, 26, 23, 0),
                observed_at_local=datetime(2026, 6, 27, 1, 0),
                timezone="Europe/Berlin",
                temperature_c=10.0,
            )
        )
        db.session.commit()
        city_id = city.id

        window = get_weather_day_window(city_id, "om", local_day=date(2026, 6, 27))
        days = list_local_days_with_records(city_id, "om")

    assert days == [date(2026, 6, 27)]
    assert window is not None
    assert window.local_day == date(2026, 6, 27)
    assert window.count == 1

    with app.app_context():
        empty_request = get_weather_day_window(city_id, "om", local_day=date(2026, 6, 28))

    assert empty_request is not None
    assert empty_request.local_day == date(2026, 6, 27)
    assert empty_request.count == 1
