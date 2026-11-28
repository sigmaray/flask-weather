from __future__ import annotations

import signal
import time
from datetime import datetime

import click
from flask import Flask

from app.extensions import db
from app.models import City, OmWeatherRecord, OwmWeatherRecord, User
from app.services.city_service import seed_test_cities
from app.services.user_service import clear_users_table, seed_admin_user


def _format_datetime(value: datetime | None) -> str:
    if value is None:
        return "-"
    return value.strftime("%Y-%m-%d %H:%M:%S")


def _format_table(headers: list[str], rows: list[list[str]]) -> str:
    widths = [len(header) for header in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))

    header_line = "  ".join(header.ljust(widths[index]) for index, header in enumerate(headers))
    separator = "  ".join("-" * width for width in widths)
    body = ["  ".join(cell.ljust(widths[index]) for index, cell in enumerate(row)) for row in rows]
    return "\n".join([header_line, separator, *body])


def register_cli(app: Flask) -> None:
    @app.cli.command("users-create")
    def users_create() -> None:
        """Create a user (login only via CLI, not UI registration)."""
        username = click.prompt("Login", type=str).strip()
        if not username:
            click.echo("Login cannot be empty.")
            raise SystemExit(1)

        if User.query.filter_by(username=username).first():
            click.echo(f"User {username!r} already exists.")
            raise SystemExit(1)

        password = click.prompt("Password", hide_input=True)
        confirm = click.prompt("Confirm password", hide_input=True)
        if password != confirm:
            click.echo("Passwords do not match.")
            raise SystemExit(1)
        if not password:
            click.echo("Password cannot be empty.")
            raise SystemExit(1)

        user = User(username=username)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        click.echo(f"User {username!r} created.")

    @app.cli.command("users-clear")
    @click.option("--yes", "-y", is_flag=True, help="Skip confirmation.")
    def users_clear(yes: bool) -> None:
        """Delete all users."""
        count = User.query.count()
        if count == 0:
            click.echo("No users to delete.")
            return

        if not yes and not click.confirm(f"Delete all {count} user(s)?"):
            click.echo("Aborted.")
            raise SystemExit(1)

        _, message = clear_users_table()
        click.echo(message)

    @app.cli.command("users-show")
    def users_show() -> None:
        """List all users."""
        users = User.query.order_by(User.id).all()
        if not users:
            click.echo("No users.")
            return

        rows = [
            [str(user.id), user.username, _format_datetime(user.created_at)] for user in users
        ]
        click.echo(_format_table(["ID", "Username", "Created"], rows))

    @app.cli.command("cities-seed")
    def cities_seed() -> None:
        """Create test cities for local development."""
        _, message = seed_test_cities()
        click.echo(message)

    @app.cli.command("cities-show")
    def cities_show() -> None:
        """List all cities."""
        cities = City.query.order_by(City.id).all()
        if not cities:
            click.echo("No cities.")
            return

        rows = []
        for city in cities:
            interval = (
                str(city.check_interval_minutes)
                if city.check_interval_minutes is not None
                else f"default ({city.effective_interval_minutes()})"
            )
            rows.append(
                [
                    str(city.id),
                    city.name or "-",
                    city.country or "-",
                    city.geocoded_name or "-",
                    f"{city.latitude:.4f}" if city.latitude is not None else "-",
                    f"{city.longitude:.4f}" if city.longitude is not None else "-",
                    interval,
                    _format_datetime(city.last_checked_at),
                    _format_datetime(city.created_at),
                ]
            )
        click.echo(
            _format_table(
                [
                    "ID",
                    "Name",
                    "Country",
                    "Geocoded",
                    "Lat",
                    "Lon",
                    "Interval",
                    "Last checked",
                    "Created",
                ],
                rows,
            )
        )

    @app.cli.command("users-seed")
    def users_seed() -> None:
        """Create a test user for local development (admin / admin)."""
        _, message = seed_admin_user()
        click.echo(message)

    @app.cli.command("fetch-weather")
    def fetch_weather() -> None:
        """Fetch weather for all cities that are due."""
        from app.services.weather import fetch_due_cities

        start = time.perf_counter()
        records = fetch_due_cities()
        elapsed = time.perf_counter() - start
        click.echo(f"Fetched weather for {len(records)} cities in {elapsed:.2f}s.")

    @app.cli.command("weather-dedupe")
    @click.option(
        "--provider",
        type=click.Choice(["open-meteo", "openweathermap", "all"]),
        default="all",
        show_default=True,
        help="Weather provider to inspect.",
    )
    @click.option(
        "--max-gap-minutes",
        type=click.IntRange(min=1),
        default=5,
        show_default=True,
        help="Maximum time between identical neighboring records in one run.",
    )
    @click.option("--apply", "apply_changes", is_flag=True, help="Delete redundant records.")
    @click.option("--yes", "skip_confirmation", is_flag=True, help="Skip delete confirmation.")
    def weather_dedupe(
        provider: str,
        max_gap_minutes: int,
        apply_changes: bool,
        skip_confirmation: bool,
    ) -> None:
        """Find redundant neighboring weather records; deletion is opt-in."""
        from datetime import timedelta

        from app.services.weather_dedupe import (
            delete_weather_records,
            find_redundant_weather_records,
        )

        providers = ["open-meteo", "openweathermap"] if provider == "all" else [provider]
        candidates: dict[str, list[int]] = {}
        try:
            for provider_name in providers:
                click.echo(f"Scanning {provider_name}...")

                def report_scan(scanned: int, found: int, name: str = provider_name) -> None:
                    click.echo(
                        f"\rScanning {name}: {scanned:,} records checked, "
                        f"{found:,} redundant candidates",
                        nl=False,
                    )

                ids = find_redundant_weather_records(
                    provider_name,
                    timedelta(minutes=max_gap_minutes),
                    progress=report_scan,
                )
                click.echo()
                candidates[provider_name] = ids
                click.echo(f"{provider_name}: {len(ids)} redundant record(s) found.")

            if not apply_changes:
                click.echo("Dry run only. Use --apply to delete the redundant records.")
                return

            total_found = sum(map(len, candidates.values()))
            if not total_found:
                click.echo("No records to delete.")
                return
            if not skip_confirmation and not click.confirm(
                f"Delete {total_found} redundant weather record(s)?"
            ):
                click.echo("Aborted.")
                return

            for provider_name, ids in candidates.items():
                click.echo(f"Deleting {provider_name}...")

                def report_deletion(
                    processed: int,
                    total: int,
                    name: str = provider_name,
                ) -> None:
                    click.echo(
                        f"\rDeleting {name}: {processed:,}/{total:,} candidates processed",
                        nl=False,
                    )

                deleted = delete_weather_records(
                    provider_name,
                    ids,
                    progress=report_deletion,
                )
                click.echo()
                click.echo(f"{provider_name}: deleted {deleted} record(s).")
        except KeyboardInterrupt:
            db.session.rollback()
            click.echo()
            click.echo(
                "Interrupted. The current transaction was rolled back; deletions committed "
                "for earlier providers, if any, remain in place."
            )
            raise click.exceptions.Exit(130) from None

    @app.cli.command("run-worker")
    @click.option(
        "--interval",
        default=60,
        show_default=True,
        help="Seconds between fetch cycles.",
    )
    @click.option(
        "--once",
        is_flag=True,
        help="Run a single fetch cycle and exit.",
    )
    def run_worker(interval: int, once: bool) -> None:
        """Run periodic weather fetching in a dedicated process."""
        from app.services.weather import fetch_due_cities

        if interval < 1:
            click.echo("Interval must be at least 1 second.")
            raise SystemExit(1)

        running = True

        def stop(_signum: int, _frame: object) -> None:
            nonlocal running
            running = False

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)

        if once:
            start = time.perf_counter()
            records = fetch_due_cities()
            elapsed = time.perf_counter() - start
            click.echo(f"Fetched weather for {len(records)} cities in {elapsed:.2f}s.")
            return

        click.echo(f"Weather worker started (interval={interval}s).")

        while running:
            start = time.perf_counter()
            records = fetch_due_cities()
            elapsed = time.perf_counter() - start
            click.echo(f"Fetched weather for {len(records)} cities in {elapsed:.2f}s.")

            for _ in range(interval):
                if not running:
                    break
                time.sleep(1)

        click.echo("Weather worker stopped.")

    @app.cli.command("om-weather-clear")
    @click.option("--yes", "-y", is_flag=True, help="Skip confirmation.")
    def om_weather_clear(yes: bool) -> None:
        """Delete all Open-Meteo weather records."""
        from app.services.weather import clear_om_weather_records

        count = OmWeatherRecord.query.count()
        if count == 0:
            click.echo("No Open-Meteo weather records to delete.")
            return

        if not yes and not click.confirm(f"Delete all {count} Open-Meteo weather record(s)?"):
            click.echo("Aborted.")
            raise SystemExit(1)

        _, message = clear_om_weather_records()
        click.echo(message)

    @app.cli.command("owm-weather-clear")
    @click.option("--yes", "-y", is_flag=True, help="Skip confirmation.")
    def owm_weather_clear(yes: bool) -> None:
        """Delete all OpenWeatherMap weather records."""
        from app.services.weather import clear_owm_weather_records

        count = OwmWeatherRecord.query.count()
        if count == 0:
            click.echo("No OpenWeatherMap weather records to delete.")
            return

        if not yes and not click.confirm(
            f"Delete all {count} OpenWeatherMap weather record(s)?"
        ):
            click.echo("Aborted.")
            raise SystemExit(1)

        _, message = clear_owm_weather_records()
        click.echo(message)
