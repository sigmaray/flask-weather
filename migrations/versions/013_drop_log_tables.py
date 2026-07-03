"""Drop weather API and app error log tables (moved to Redis)

Revision ID: 013_drop_log_tables
Revises: 012_log_tables
Create Date: 2026-07-03

"""

from alembic import op

revision = "013_drop_log_tables"
down_revision = "012_log_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index(op.f("ix_app_error_logs_timestamp"), table_name="app_error_logs")
    op.drop_table("app_error_logs")
    op.drop_index(
        op.f("ix_weather_api_request_logs_timestamp"),
        table_name="weather_api_request_logs",
    )
    op.drop_table("weather_api_request_logs")


def downgrade() -> None:
    import sqlalchemy as sa

    op.create_table(
        "weather_api_request_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("timestamp", sa.DateTime(), nullable=False),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("client_headers", sa.JSON(), nullable=False),
        sa.Column("server_headers", sa.JSON(), nullable=False),
        sa.Column("response_body", sa.Text(), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_weather_api_request_logs_timestamp"),
        "weather_api_request_logs",
        ["timestamp"],
        unique=False,
    )

    op.create_table(
        "app_error_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("timestamp", sa.DateTime(), nullable=False),
        sa.Column("source", sa.String(length=128), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("exception_type", sa.String(length=128), nullable=True),
        sa.Column("traceback", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_app_error_logs_timestamp"),
        "app_error_logs",
        ["timestamp"],
        unique=False,
    )
