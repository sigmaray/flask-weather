"""Add indexes for city lookups and chronological weather history.

Revision ID: 016_composite_query_indexes
Revises: 015_provider_weather_retries
Create Date: 2026-11-28

"""

from alembic import op

revision = "016_composite_query_indexes"
down_revision = "015_provider_weather_retries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_cities_name_country", "cities", ["name", "country"])
    op.create_index(
        "ix_om_weather_records_city_recorded_at",
        "om_weather_records",
        ["city_id", "recorded_at"],
    )
    op.create_index(
        "ix_owm_weather_records_city_recorded_at",
        "owm_weather_records",
        ["city_id", "recorded_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_owm_weather_records_city_recorded_at", table_name="owm_weather_records")
    op.drop_index("ix_om_weather_records_city_recorded_at", table_name="om_weather_records")
    op.drop_index("ix_cities_name_country", table_name="cities")
