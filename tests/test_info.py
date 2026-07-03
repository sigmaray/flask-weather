from __future__ import annotations

from datetime import datetime

from flask.testing import FlaskClient

from app.extensions import db
from app.models import City, OmWeatherRecord, OwmWeatherRecord
from app.services.archive_info import get_weather_archive_info


def test_info_page_requires_auth(client: FlaskClient) -> None:
    response = client.get("/admin/info/")
    assert response.status_code == 302
    assert "/auth/login" in response.location


def test_info_page_empty(auth_client: FlaskClient) -> None:
    response = auth_client.get("/admin/info/")
    assert response.status_code == 200
    assert b"Database overview" in response.data
    assert b">Cities</td>" in response.data or b">Cities<" in response.data
    assert b">0</td>" in response.data
    assert b"Open-Meteo weather records" in response.data
    assert b"OpenWeatherMap weather records" in response.data


def test_info_page_shows_counts_and_dates(auth_client: FlaskClient) -> None:
    with auth_client.application.app_context():
        city = City(name="Berlin", country="Germany")
        db.session.add(city)
        db.session.flush()
        db.session.add(
            OmWeatherRecord(
                city_id=city.id,
                recorded_at=datetime(2026, 1, 1, 8, 0),
                observed_at_local=datetime(2026, 1, 1, 9, 0),
                timezone="Europe/Berlin",
                temperature_c=5.0,
            )
        )
        db.session.add(
            OmWeatherRecord(
                city_id=city.id,
                recorded_at=datetime(2026, 1, 2, 12, 0),
                observed_at_local=datetime(2026, 1, 2, 13, 0),
                timezone="Europe/Berlin",
                temperature_c=7.0,
            )
        )
        db.session.add(
            OwmWeatherRecord(
                city_id=city.id,
                recorded_at=datetime(2026, 2, 1, 10, 0),
                observed_at=datetime(2026, 2, 1, 10, 0),
                temperature_c=3.0,
            )
        )
        db.session.add(
            OwmWeatherRecord(
                city_id=city.id,
                recorded_at=datetime(2026, 2, 3, 18, 30),
                observed_at=datetime(2026, 2, 3, 18, 30),
                temperature_c=4.0,
            )
        )
        db.session.commit()

    response = auth_client.get("/admin/info/")
    assert response.status_code == 200
    text = response.get_data(as_text=True)
    assert ">1</td>" in text
    assert ">2</td>" in text
    assert "2026-01-01 08:00:00" in text
    assert "2026-01-02 12:00:00" in text
    assert "2026-02-01 10:00:00" in text
    assert "2026-02-03 18:30:00" in text


def test_get_weather_archive_info(auth_client: FlaskClient) -> None:
    with auth_client.application.app_context():
        city = City(name="Paris", country="France")
        db.session.add(city)
        db.session.flush()
        db.session.add(
            OmWeatherRecord(
                city_id=city.id,
                recorded_at=datetime(2026, 3, 1, 0, 0),
                temperature_c=10.0,
            )
        )
        db.session.commit()

        info = get_weather_archive_info()

    assert info.cities_count == 1
    assert info.om_weather_records.count == 1
    assert info.om_weather_records.oldest == datetime(2026, 3, 1, 0, 0)
    assert info.om_weather_records.newest == datetime(2026, 3, 1, 0, 0)
    assert info.owm_weather_records.count == 0
    assert info.owm_weather_records.oldest is None
    assert info.owm_weather_records.newest is None
