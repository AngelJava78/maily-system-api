"""The pure rules of the account status (spec 015): the dates of the examples of the spec.

Payment date `D` = 2026-12-01T18:00:00Z; end of the grace with a charge in progress = 2026-12-04T18:00:00Z
(72 hours); no access from 2027-01-01T18:00:00Z (one calendar month). No doubles, no clock, no database.
"""

from datetime import UTC, datetime, timedelta

import pytest

from src.services.account_rules import (
    GRACE,
    AccountAccess,
    account_access,
    cancellation_effective_at,
    effective_due_at,
    has_grace,
    non_payment_dates,
)

D = datetime(2026, 12, 1, 18, 0, tzinfo=UTC)
GRACE_END = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)
BLOCKED = datetime(2027, 1, 1, 18, 0, tzinfo=UTC)
LONG_AGO = datetime(2020, 1, 1, tzinfo=UTC)  # an entry into force that plays no part


def at(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def test_the_grace_is_72_hours():
    assert GRACE == timedelta(hours=72)
    assert D + GRACE == GRACE_END


# --- FR-003: the two dates without a cancellation ---


def test_without_a_charge_in_progress_the_account_is_read_only_from_the_payment_date():
    assert non_payment_dates(D, grace=False) == (D, BLOCKED)


def test_with_a_charge_started_before_the_payment_date_read_only_waits_72_hours_but_blocked_does_not():
    assert non_payment_dates(D, grace=True) == (GRACE_END, BLOCKED)


@pytest.mark.parametrize(
    ("due", "blocked"),
    [
        ("2027-01-31T10:00:00Z", "2027-02-28T10:00:00Z"),  # the shorter month keeps its last day
        ("2028-01-31T10:00:00Z", "2028-02-29T10:00:00Z"),  # leap year
        ("2026-12-31T23:59:59Z", "2027-01-31T23:59:59Z"),
    ],
)
def test_the_month_is_a_calendar_month_with_the_rule_of_spec_010(due, blocked):
    assert non_payment_dates(at(due), grace=False)[1] == at(blocked)


def test_only_a_pending_charge_started_before_the_payment_date_gives_grace():
    assert has_grace(D, [at("2026-11-30T12:00:00Z")]) is True
    assert has_grace(D, [D]) is False  # started at the very instant: already due
    assert has_grace(D, [at("2026-12-10T00:00:00Z")]) is False  # FR-006: started after
    assert has_grace(D, []) is False
    assert has_grace(D, [at("2026-12-10T00:00:00Z"), at("2026-11-30T00:00:00Z")]) is True


# --- FR-004: the status at each instant (story 1) ---


@pytest.mark.parametrize(
    ("now", "status", "access"),
    [
        ("2026-11-30T18:00:00Z", "active", "full"),
        ("2026-12-01T17:59:59Z", "active", "full"),
        ("2026-12-01T18:00:00Z", "suspended", "read_only"),  # scenario 1: the exact instant
        ("2026-12-20T00:00:00Z", "suspended", "read_only"),
        ("2027-01-01T17:59:59Z", "suspended", "read_only"),
        ("2027-01-01T18:00:00Z", "suspended", "blocked"),  # scenario 7
        ("2027-06-01T00:00:00Z", "suspended", "blocked"),
    ],
)
def test_without_payment_the_account_is_suspended_on_its_payment_date_and_blocked_a_month_later(
    now, status, access
):
    result = account_access(at(now), D, LONG_AGO)

    assert result == AccountAccess(status, access, D, BLOCKED, "non_payment")


@pytest.mark.parametrize(
    ("now", "status", "access"),
    [
        ("2026-12-01T18:00:00Z", "active", "full"),  # scenario 2: still operating with the charge
        ("2026-12-04T17:59:59Z", "active", "full"),
        ("2026-12-04T18:00:00Z", "suspended", "read_only"),  # scenario 4: even if still pending
        ("2027-01-01T18:00:00Z", "suspended", "blocked"),  # the 72 hours do not move this date
    ],
)
def test_a_charge_started_before_the_payment_date_gives_at_most_72_hours(now, status, access):
    result = account_access(at(now), D, LONG_AGO, [at("2026-11-30T10:00:00Z")])

    assert result == AccountAccess(status, access, GRACE_END, BLOCKED, "non_payment")


def test_a_charge_started_after_the_payment_date_keeps_the_account_read_only():
    # Scenario 6 and FR-006: paying after D does not give the access back until the payment is applied.
    result = account_access(at("2026-12-10T12:00:00Z"), D, LONG_AGO, [at("2026-12-10T11:00:00Z")])

    assert (result.account_status, result.access, result.read_only_from) == ("suspended", "read_only", D)


def test_an_applied_payment_moves_both_dates_and_gives_the_access_back():
    # Scenario 8: approved on 2027-02-15T10:00:00Z, the new payment date is 2027-03-15T10:00:00Z.
    new_due = at("2027-03-15T10:00:00Z")
    result = account_access(at("2027-02-15T10:00:01Z"), new_due, LONG_AGO)

    assert result == AccountAccess(
        "active", "full", new_due, at("2027-04-15T10:00:00Z"), "non_payment"
    )


# --- FR-018: the entry into force ---


def test_the_effective_due_date_is_never_before_the_entry_into_force():
    start = at("2026-12-15T00:00:00Z")

    assert effective_due_at(D, start) == start
    assert effective_due_at(D, LONG_AGO) == D
    assert effective_due_at(D, D) == D


def test_an_organization_already_overdue_when_the_rule_starts_is_read_only_from_the_entry_into_force():
    start = at("2026-12-15T00:00:00Z")

    before = account_access(at("2026-12-14T23:59:59Z"), D, start)
    after = account_access(start, D, start)

    assert (before.account_status, before.access) == ("active", "full")  # nobody loses access before
    assert (after.account_status, after.access) == ("suspended", "read_only")
    assert (after.read_only_from, after.blocked_from) == (start, at("2027-01-15T00:00:00Z"))


def test_the_grace_compares_against_the_entry_into_force_too():
    start = at("2026-12-15T00:00:00Z")
    result = account_access(start, D, start, [at("2026-12-10T00:00:00Z")])

    assert (result.access, result.read_only_from) == ("full", start + GRACE)


# --- FR-008 and FR-009: the cancellation (story 2) ---


def test_a_cancellation_takes_effect_when_what_was_paid_ends():
    assert cancellation_effective_at(D, at("2026-11-20T10:00:00Z")) == D  # scenario 1


def test_without_anything_paid_the_cancellation_is_immediate():
    now = at("2026-12-05T10:00:00Z")

    assert cancellation_effective_at(D, now) == now  # scenario 6
    assert cancellation_effective_at(D, D) == D  # at the very instant: right away


def test_before_the_entry_into_force_a_cancellation_waits_for_it():
    # Research R3: an overdue organization that cancels before the rule starts is cancelled at its start.
    start = at("2026-12-15T00:00:00Z")
    now = at("2026-12-05T10:00:00Z")

    assert cancellation_effective_at(effective_due_at(D, start), now) == start


def test_a_scheduled_cancellation_keeps_the_account_fully_active_until_its_date():
    result = account_access(at("2026-11-25T00:00:00Z"), D, LONG_AGO, cancels_at=D)

    assert result == AccountAccess("active", "full", D, D, "cancelled")


def test_from_its_date_on_the_account_is_cancelled_and_blocked_without_read_only():
    # Scenario 2: cancelled/blocked straight away, both dates are cancels_at.
    for now in (D, at("2027-05-01T00:00:00Z")):
        assert account_access(now, D, LONG_AGO, cancels_at=D) == AccountAccess(
            "cancelled", "blocked", D, D, "cancelled"
        )


def test_a_cancellation_wins_over_the_grace_of_a_pending_charge():
    # Edge case «cancelar con un cobro en proceso»: the cancellation takes effect at cancels_at.
    result = account_access(D, D, LONG_AGO, [at("2026-11-30T00:00:00Z")], cancels_at=D)

    assert (result.account_status, result.access) == ("cancelled", "blocked")
