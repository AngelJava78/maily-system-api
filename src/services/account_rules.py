"""The pure rules of the account status (spec 015, research R1).

Functions of dates only: no I/O, no clock, no database. The Service reads the world (the payment date of
the period, the pending charges, the cancellation in force, the entry into force) and hands the values to
these functions, so the rules that decide when an account becomes read only, blocked or cancelled can be
tested with a table of dates and no doubles.

Every date is an aware `datetime` in UTC. The grace is 72 hours; the month is a calendar month with the
rule of FR-030 of spec 010 (`billing_rules.add_months`).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from src.services.billing_rules import add_months

# FR-003: with a charge started before the payment date, the account keeps operating up to 72 hours.
GRACE = timedelta(hours=72)

AccountStatus = Literal["active", "suspended", "cancelled"]
AccessLevel = Literal["full", "read_only", "blocked"]
RestrictionReason = Literal["non_payment", "cancelled"]


@dataclass(frozen=True, slots=True)
class AccountAccess:
    """The status of an account at one instant and the dates that the users API applies (FR-001)."""

    account_status: AccountStatus
    access: AccessLevel
    read_only_from: datetime | None
    blocked_from: datetime | None
    reason: RestrictionReason | None


def effective_due_at(due: datetime, restrictions_start_at: datetime) -> datetime:
    """`D'`: the payment date, never before the entry into force of the rule (FR-018, research R3).

    An organization whose payment date is earlier than the entry into force uses the entry into force
    instead, so nobody loses access before it; its payment date and the state of its period do not change.
    """
    return max(due, restrictions_start_at)


def has_grace(effective_due: datetime, pending_initiated: Iterable[datetime]) -> bool:
    """Whether a pending charge was started before `D'` (FR-003): only then is there a grace.

    A charge started on or after `D'` gives no grace (FR-006): the account is already restricted.
    """
    return any(initiated < effective_due for initiated in pending_initiated)


def non_payment_dates(effective_due: datetime, *, grace: bool) -> tuple[datetime, datetime]:
    """`read_only_from` and `blocked_from` without a cancellation (FR-003).

    Read only from `D'` (or 72 hours later with a grace); blocked one calendar month after `D'`, whatever
    the grace: the 72 hours only serve to complete a payment and never move the second date.
    """
    read_only_from = effective_due + GRACE if grace else effective_due
    return read_only_from, add_months(effective_due, 1)


def cancellation_effective_at(effective_due: datetime, now: datetime) -> datetime:
    """When a cancellation requested at `now` takes effect (FR-008, with `D'`).

    At `D'` if it is still in the future (what was paid, or the trial, has not ended); otherwise right away.
    """
    return effective_due if effective_due > now else now


def account_access(
    now: datetime,
    due: datetime,
    restrictions_start_at: datetime,
    pending_initiated: Iterable[datetime] = (),
    cancels_at: datetime | None = None,
) -> AccountAccess:
    """The status of the account at `now` (FR-004, FR-009).

    With a cancellation in force (`cancels_at`), both dates are `cancels_at`: `active`/`full` before it and
    `cancelled`/`blocked` from it on, without going through read only. Without one, the non-payment rule:
    `active`/`full` before `read_only_from`, `suspended`/`read_only` until `blocked_from` and
    `suspended`/`blocked` from then on. The reason travels with the dates, so it is set even while the
    account is still fully active (the users API applies the dates with its own clock, FR-017).
    """
    if cancels_at is not None:
        if now >= cancels_at:
            return AccountAccess("cancelled", "blocked", cancels_at, cancels_at, "cancelled")
        return AccountAccess("active", "full", cancels_at, cancels_at, "cancelled")
    effective_due = effective_due_at(due, restrictions_start_at)
    read_only_from, blocked_from = non_payment_dates(
        effective_due, grace=has_grace(effective_due, pending_initiated)
    )
    if now >= blocked_from:
        return AccountAccess("suspended", "blocked", read_only_from, blocked_from, "non_payment")
    if now >= read_only_from:
        return AccountAccess("suspended", "read_only", read_only_from, blocked_from, "non_payment")
    return AccountAccess("active", "full", read_only_from, blocked_from, "non_payment")
