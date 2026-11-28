"""Add persistent weather retry state and safer default polling interval.

Revision ID: 014_weather_retry_and_interval
Revises: 013_drop_log_tables
Create Date: 2026-11-28

"""

import sqlalchemy as sa
from alembic import op

revision = "014_weather_retry_and_interval"
down_revision = "013_drop_log_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cities", sa.Column("weather_retry_at", sa.DateTime(), nullable=True))
    op.add_column(
        "cities",
        sa.Column("weather_retry_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index(op.f("ix_cities_weather_retry_at"), "cities", ["weather_retry_at"])
    op.execute(
        sa.text(
            "UPDATE app_settings SET default_check_interval_minutes = 5 "
            "WHERE id = 1 AND default_check_interval_minutes = 1"
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE app_settings SET default_check_interval_minutes = 1 "
            "WHERE id = 1 AND default_check_interval_minutes = 5"
        )
    )
    op.drop_index(op.f("ix_cities_weather_retry_at"), table_name="cities")
    op.drop_column("cities", "weather_retry_attempts")
    op.drop_column("cities", "weather_retry_at")
