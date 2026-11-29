"""The configuration of the account status and its start-up (spec 015, FR-018; research R9, R13, R15).

`ACCOUNT_RESTRICTIONS_START_AT` is mandatory; the four `AUTH0_*` of the service identity go all together
or none; without a service identity the service starts and warns; the background job starts and stops
with the application unless it is turned off. No message repeats a value. No PostgreSQL, no Auth0.
"""

import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.config import (
    SERVICE_IDENTITY_MISSING_WARNING,
    AccountStatusSettings,
    IntegrationSettings,
    get_account_status_settings,
    get_integration_settings,
    get_service_identity_settings,
)
from src.main import create_app, lifespan

ROOT = Path(__file__).resolve().parents[2]
SECRET = "SECRETO-M2M-NO-SE-MUESTRA"
IDENTITY = {
    "AUTH0_DOMAIN": "dev-maily.us.auth0.com",
    "AUTH0_AUDIENCE": "https://api.mailysoft.test",
    "AUTH0_M2M_CLIENT_ID": "client-id",
    "AUTH0_M2M_CLIENT_SECRET": SECRET,
}


@pytest.fixture(autouse=True)
def integration(monkeypatch: pytest.MonkeyPatch):
    """The addresses that every start-up needs (the autouse fixture of conftest sets the rest)."""
    monkeypatch.setitem(IntegrationSettings.model_config, "env_file", None)
    monkeypatch.setenv("USERS_API_BASE_URL", "http://users-api:8000")
    monkeypatch.setenv("CLINICS_API_BASE_URL", "http://clinics-api:8000")
    monkeypatch.setenv("PAGOS_API_BASE_URL", "http://pagos-api:8000")
    monkeypatch.delenv("PAGOS_API_SERVICE_TOKEN", raising=False)
    clear()
    yield
    clear()


def clear() -> None:
    for cached in (get_integration_settings, get_account_status_settings, get_service_identity_settings):
        cached.cache_clear()


async def start(app=None):
    async with lifespan(app or create_app()):
        return app


# --- the settings ---


def test_the_entry_into_force_is_read_in_utc(monkeypatch):
    monkeypatch.setenv("ACCOUNT_RESTRICTIONS_START_AT", "2026-12-01T00:00:00-06:00")

    settings = AccountStatusSettings()

    assert settings.account_restrictions_start_at == datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
    assert settings.account_status_job_enabled is False  # the tests turn it off
    assert (settings.account_status_recalculation_interval_seconds, settings.account_access_retry_interval_seconds) == (
        21600,
        300,
    )


@pytest.mark.parametrize("value", ["2026-12-01T00:00:00", "mañana", "2026-13-01T00:00:00Z"])
def test_an_entry_into_force_without_a_zone_or_not_a_date_is_refused(monkeypatch, value):
    monkeypatch.setenv("ACCOUNT_RESTRICTIONS_START_AT", value)

    with pytest.raises(ValidationError) as error:
        AccountStatusSettings()

    assert value not in str(error.value.errors(include_input=False))


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("ACCOUNT_STATUS_RECALCULATION_INTERVAL_SECONDS", "59"),
        ("ACCOUNT_STATUS_RECALCULATION_INTERVAL_SECONDS", "86401"),
        ("ACCOUNT_STATUS_RECALCULATION_INTERVAL_SECONDS", "3600.0"),
        ("ACCOUNT_ACCESS_RETRY_INTERVAL_SECONDS", "9"),
        ("ACCOUNT_ACCESS_RETRY_INTERVAL_SECONDS", "+60"),
    ],
)
def test_the_intervals_have_their_ranges(monkeypatch, variable, value):
    monkeypatch.setenv(variable, value)

    with pytest.raises(ValidationError):
        AccountStatusSettings()


# --- the start-up ---


async def test_without_the_entry_into_force_the_service_does_not_start(monkeypatch, caplog):
    monkeypatch.delenv("ACCOUNT_RESTRICTIONS_START_AT")
    clear()

    with pytest.raises(RuntimeError) as error:
        await start()

    assert "ACCOUNT_RESTRICTIONS_START_AT" in str(error.value)


async def test_an_invalid_entry_into_force_is_named_without_its_value(monkeypatch):
    monkeypatch.setenv("ACCOUNT_RESTRICTIONS_START_AT", "no-es-fecha-XYZ")
    clear()

    with pytest.raises(RuntimeError) as error:
        await start()

    assert "ACCOUNT_RESTRICTIONS_START_AT" in str(error.value)
    assert "no-es-fecha-XYZ" not in str(error.value)


async def test_only_some_of_the_service_identity_variables_stop_the_start_naming_the_missing_ones(monkeypatch):
    monkeypatch.setenv("AUTH0_DOMAIN", IDENTITY["AUTH0_DOMAIN"])
    monkeypatch.setenv("AUTH0_M2M_CLIENT_SECRET", SECRET)
    clear()

    with pytest.raises(RuntimeError) as error:
        await start()

    message = str(error.value)
    assert "AUTH0_AUDIENCE" in message and "AUTH0_M2M_CLIENT_ID" in message
    assert "AUTH0_DOMAIN" not in message
    assert SECRET not in message


async def test_an_invalid_auth0_domain_is_named(monkeypatch):
    for name, value in {**IDENTITY, "AUTH0_DOMAIN": "https://dev.auth0.com/"}.items():
        monkeypatch.setenv(name, value)
    clear()

    with pytest.raises(RuntimeError) as error:
        await start()

    assert "AUTH0_DOMAIN" in str(error.value)


async def test_without_a_service_identity_the_service_starts_and_warns(caplog):
    caplog.set_level(logging.WARNING)
    app = create_app()

    async with lifespan(app):
        assert app.state.service_token_provider is None

    assert SERVICE_IDENTITY_MISSING_WARNING in caplog.text


async def test_with_a_service_identity_the_provider_is_ready_and_nothing_is_asked_at_start_up(monkeypatch, caplog):
    for name, value in IDENTITY.items():
        monkeypatch.setenv(name, value)
    clear()
    caplog.set_level(logging.DEBUG)
    app = create_app()

    async with lifespan(app):
        provider = app.state.service_token_provider
        assert provider is not None
        assert provider._token is None  # no token is asked for until something needs it

    assert SERVICE_IDENTITY_MISSING_WARNING not in caplog.text
    assert SECRET not in caplog.text


async def test_the_job_starts_and_stops_with_the_application_when_it_is_on(monkeypatch):
    import src.main as main

    monkeypatch.setenv("ACCOUNT_STATUS_JOB_ENABLED", "true")
    clear()
    events = []

    class Job:
        def start(self):
            events.append("start")

        async def stop(self):
            events.append("stop")

    monkeypatch.setattr(main, "build_account_status_job", lambda client, tokens: Job())

    async with lifespan(create_app()):
        assert events == ["start"]

    assert events == ["start", "stop"]


async def test_the_job_does_not_start_when_it_is_off(monkeypatch):
    import src.main as main

    monkeypatch.setattr(main, "build_account_status_job", lambda client, tokens: pytest.fail("it started"))

    async with lifespan(create_app()):
        pass


# --- the documentation of the variables ---


def test_the_env_example_documents_the_new_variables():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")

    for name in (
        "ACCOUNT_RESTRICTIONS_START_AT",
        "ACCOUNT_STATUS_JOB_ENABLED",
        "ACCOUNT_STATUS_RECALCULATION_INTERVAL_SECONDS",
        "ACCOUNT_ACCESS_RETRY_INTERVAL_SECONDS",
        *IDENTITY,
        "AUTH0_M2M_TIMEOUT_SECONDS",
    ):
        assert name in text, name
    assert "ACCOUNT_RESTRICTIONS_START_AT=\n" in text  # mandatory: written without a value


def test_docker_compose_passes_the_new_variables_to_the_api():
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")

    for name in ("ACCOUNT_RESTRICTIONS_START_AT", "ACCOUNT_STATUS_JOB_ENABLED", *IDENTITY):
        assert f"{name}: ${{{name}" in text, name
