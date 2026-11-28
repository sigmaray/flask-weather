"""Track weather retry state separately for each provider.

Revision ID: 015_provider_weather_retries
Revises: 014_weather_retry_and_interval
Create Date: 2026-11-28

"""

import sqlalchemy as sa
from alembic import op

revision = "015_provider_weather_retries"
down_revision = "014_weather_retry_and_interval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cities", sa.Column("open_meteo_retry_at", sa.DateTime(), nullable=True))
    op.add_column(
        "cities",
        sa.Column("open_meteo_retry_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("cities", sa.Column("openweathermap_retry_at", sa.DateTime(), nullable=True))
    op.add_column(
        "cities",
        sa.Column(
            "openweathermap_retry_attempts",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.create_index(
        op.f("ix_cities_open_meteo_retry_at"), "cities", ["open_meteo_retry_at"]
    )
    op.create_index(
        op.f("ix_cities_openweathermap_retry_at"), "cities", ["openweathermap_retry_at"]
    )
    op.execute(
        sa.text(
            "UPDATE cities SET open_meteo_retry_at = weather_retry_at, "
            "open_meteo_retry_attempts = weather_retry_attempts, "
            "openweathermap_retry_at = weather_retry_at, "
            "openweathermap_retry_attempts = weather_retry_attempts "
            "WHERE weather_retry_at IS NOT NULL OR weather_retry_attempts > 0"
        )
    )
    op.execute(
        sa.text(
            "UPDATE app_settings SET default_check_interval_minutes = 5 "
            "WHERE id = 1 AND default_check_interval_minutes = 30"
        )
    )
    op.drop_index(op.f("ix_cities_weather_retry_at"), table_name="cities")
    op.drop_column("cities", "weather_retry_at")
    op.drop_column("cities", "weather_retry_attempts")


def downgrade() -> None:
    op.add_column("cities", sa.Column("weather_retry_at", sa.DateTime(), nullable=True))
    op.add_column(
        "cities",
        sa.Column("weather_retry_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index(op.f("ix_cities_weather_retry_at"), "cities", ["weather_retry_at"])
    op.execute(
        sa.text(
            "UPDATE cities SET weather_retry_at = CASE "
            "WHEN open_meteo_retry_at IS NULL THEN openweathermap_retry_at "
            "WHEN openweathermap_retry_at IS NULL THEN open_meteo_retry_at "
            "WHEN open_meteo_retry_at <= openweathermap_retry_at THEN open_meteo_retry_at "
            "ELSE openweathermap_retry_at END, "
            "weather_retry_attempts = CASE "
            "WHEN open_meteo_retry_attempts >= openweathermap_retry_attempts "
            "THEN open_meteo_retry_attempts ELSE openweathermap_retry_attempts END"
        )
    )
    op.drop_index(op.f("ix_cities_openweathermap_retry_at"), table_name="cities")
    op.drop_index(op.f("ix_cities_open_meteo_retry_at"), table_name="cities")
    op.drop_column("cities", "openweathermap_retry_attempts")
    op.drop_column("cities", "openweathermap_retry_at")
    op.drop_column("cities", "open_meteo_retry_attempts")
    op.drop_column("cities", "open_meteo_retry_at")
