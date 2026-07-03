from __future__ import annotations

from datetime import datetime, timedelta

from flask.testing import FlaskClient

from app.extensions import db
from app.models import City, OmWeatherRecord
from app.services.city_charts import CHART_WINDOW_HOURS, chart_time_labels, get_city_chart_data


def test_chart_time_labels() -> None:
    om_record = OmWeatherRecord(
        city_id=1,
        recorded_at=datetime(2026, 1, 1, 12, 0),
        observed_at_local=datetime(2026, 1, 1, 13, 0),
        timezone="Europe/Berlin",
        temperature_c=10.0,
    )
    assert chart_time_labels(om_record) == ("2026-01-01 13:00", "2026-01-01 12:00")

    om_record_no_local = OmWeatherRecord(
        city_id=1,
        recorded_at=datetime(2026, 1, 1, 12, 0),
        temperature_c=10.0,
    )
    assert chart_time_labels(om_record_no_local) == (None, "2026-01-01 12:00")


def test_get_city_chart_data_last_24_hours(app) -> None:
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
            end=latest_window["older_end"],
        )

    assert latest_window["window_hours"] == CHART_WINDOW_HOURS
    assert latest_window["count"] == 24
    assert latest_window["temperatures"][0] == 6.0
    assert latest_window["temperatures"][-1] == 29.0
    assert latest_window["has_older"] is True
    assert latest_window["has_newer"] is False
    assert latest_window["window_end"] == "2026-01-02T05:00:00"

    assert older_window["count"] == 6
    assert older_window["temperatures"][0] == 0.0
    assert older_window["temperatures"][-1] == 5.0
    assert older_window["has_older"] is False
    assert older_window["has_newer"] is True


def test_city_chart_data_requires_auth(client: FlaskClient) -> None:
    response = client.get("/admin/admin_cities/chart-data/?id=1&source=om")
    assert response.status_code == 302
    assert "/auth/login" in response.location


def test_city_chart_data_api(auth_client: FlaskClient) -> None:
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
    assert payload["labels_local"] == ["2026-01-01 13:00"]
    assert payload["labels_utc"] == ["2026-01-01 12:00"]
    assert payload["has_older"] is False
    assert payload["has_newer"] is False


def test_city_chart_data_invalid_source(auth_client: FlaskClient) -> None:
    with auth_client.application.app_context():
        city = City(name="Paris", country="France")
        db.session.add(city)
        db.session.commit()
        city_id = city.id

    response = auth_client.get(f"/admin/admin_cities/chart-data/?id={city_id}&source=invalid")
    assert response.status_code == 400


def test_city_detail_table_and_charts_views(auth_client: FlaskClient) -> None:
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
    assert b"CHART_WINDOW_HOURS = 24" in charts_response.data


def test_city_detail_weather_history_pagination(auth_client: FlaskClient) -> None:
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

    page1 = auth_client.get(f"/admin/admin_cities/details/?id={city_id}&tab=om&view=table")
    assert page1.status_code == 200
    assert page1.data.count(b'<tr class="weather-history-row"') == 50
    assert b"Page 1 of 2" in page1.data
    assert "1–50 of 51 records".encode() in page1.data

    page2 = auth_client.get(
        f"/admin/admin_cities/details/?id={city_id}&tab=om&view=table&om_page=2"
    )
    assert page2.status_code == 200
    assert page2.data.count(b'<tr class="weather-history-row"') == 1
    assert b"Page 2 of 2" in page2.data
    assert "51–51 of 51 records".encode() in page2.data
    assert b"0.00" in page2.data

    chart_page = auth_client.get(f"/admin/admin_cities/chart-data/?id={city_id}&source=om")
    assert chart_page.status_code == 200
    chart_payload = chart_page.get_json()
    assert chart_payload is not None
    assert chart_payload["total"] == 51
    assert chart_payload["count"] == 24
    assert chart_payload["temperatures"][0] == 27.0
    assert chart_payload["temperatures"][-1] == 50.0
    assert chart_payload["has_older"] is True

    older_chart_page = auth_client.get(
        f"/admin/admin_cities/chart-data/?id={city_id}&source=om"
        f"&end={chart_payload['older_end']}"
    )
    older_payload = older_chart_page.get_json()
    assert older_payload is not None
    assert older_payload["temperatures"][0] == 3.0
    assert older_payload["temperatures"][-1] == 26.0
