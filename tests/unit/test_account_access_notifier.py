"""The Notifier of the account access (spec 015, FR-014, FR-015; research R8), with in-memory doubles."""

import logging
import uuid
from datetime import timedelta

from src.services.account_access_notifier import AccountAccessNotifier
from src.services.account_rules import AccountAccess
from tests.account_support import SERVICE_TOKEN, FakeNotifications, FakeTokens, FakeUsersAccess, at
from tests.health_support import FakeClock

ORG = uuid.UUID("0f4e2b9a-6d1c-4f7e-9a3b-5c8d7e6f1a2b")
OTHER = uuid.UUID("1f4e2b9a-6d1c-4f7e-9a3b-5c8d7e6f1a2b")
D = at("2026-12-01T18:00:00Z")
BLOCKED = at("2027-01-01T18:00:00Z")
ACTIVE = AccountAccess("active", "full", D, BLOCKED, "non_payment")
CANCELLED = AccountAccess("active", "full", D, D, "cancelled")


def notifier(*, identity: bool = True):
    notifications, users, tokens = FakeNotifications(), FakeUsersAccess(), FakeTokens() if identity else None
    clock = FakeClock(at("2026-11-20T10:00:00Z"))
    return AccountAccessNotifier(notifications, users, tokens, clock), notifications, users, tokens, clock


async def test_a_new_computation_is_recorded_and_sent_with_the_service_token():
    subject, notifications, users, _, clock = notifier()

    assert await subject.sync(ORG, ACTIVE) is True

    assert users.calls == [
        {
            "token": SERVICE_TOKEN,
            "tenant_id": ORG,
            "read_only_from": D,
            "blocked_from": BLOCKED,
            "reason": "non_payment",
            "computed_at": clock.now(),
        }
    ]
    assert notifications.rows[ORG].status == "confirmed"


async def test_the_same_values_are_neither_recorded_again_nor_sent():
    subject, notifications, users, _, clock = notifier()
    await subject.sync(ORG, ACTIVE)
    computed_at = notifications.rows[ORG].computed_at
    clock.advance(3600)

    assert await subject.sync(ORG, ACTIVE) is False

    assert len(users.calls) == 1
    assert notifications.rows[ORG].computed_at == computed_at  # repeating keeps the first instant


async def test_a_change_is_sent_with_a_newer_computed_at():
    subject, notifications, users, _, clock = notifier()
    await subject.sync(ORG, ACTIVE)
    clock.advance(60)

    await subject.sync(ORG, CANCELLED)

    assert [call["reason"] for call in users.calls] == ["non_payment", "cancelled"]
    assert users.calls[1]["computed_at"] > users.calls[0]["computed_at"]


async def test_two_computations_at_the_same_instant_still_grow_the_computed_at():
    subject, _, users, _, _ = notifier()
    await subject.sync(ORG, ACTIVE)

    await subject.sync(ORG, CANCELLED)  # the clock did not move

    assert users.calls[1]["computed_at"] == users.calls[0]["computed_at"] + timedelta(microseconds=1)


async def test_a_failed_delivery_stays_pending_counts_the_attempt_and_the_retry_confirms_it(caplog):
    subject, notifications, users, _, _ = notifier()
    users.fail_with = FakeUsersAccess.unavailable()
    caplog.set_level(logging.WARNING)

    assert await subject.sync(ORG, ACTIVE) is False

    assert (notifications.rows[ORG].status, notifications.rows[ORG].attempts) == ("pending", 1)
    assert SERVICE_TOKEN not in caplog.text
    users.fail_with = None
    assert await subject.retry_pending() == 1
    assert notifications.rows[ORG].status == "confirmed"
    assert len(users.calls) == 2


async def test_a_refused_token_is_forgotten_so_the_next_attempt_asks_auth0_again():
    subject, notifications, users, tokens, _ = notifier()
    users.fail_with = FakeUsersAccess.refused(401)

    await subject.sync(ORG, ACTIVE)

    assert tokens.forgotten == 1
    assert notifications.rows[ORG].status == "pending"


async def test_a_403_or_a_422_keeps_the_notification_pending_without_forgetting_the_token():
    for status in (403, 422):
        subject, notifications, users, tokens, _ = notifier()
        users.fail_with = FakeUsersAccess.refused(status)

        await subject.sync(ORG, ACTIVE)

        assert (notifications.rows[ORG].status, tokens.forgotten) == ("pending", 0)


async def test_without_a_token_from_auth0_the_notification_stays_pending():
    subject, notifications, users, tokens, _ = notifier()
    tokens.fail = True

    assert await subject.sync(ORG, ACTIVE) is False

    assert users.calls == []
    assert (notifications.rows[ORG].status, notifications.rows[ORG].attempts) == ("pending", 1)


async def test_without_a_service_identity_nothing_is_sent_and_nothing_is_retried():
    subject, notifications, users, _, _ = notifier(identity=False)

    await subject.sync(ORG, ACTIVE)

    assert users.calls == []
    assert (notifications.rows[ORG].status, notifications.rows[ORG].attempts) == ("pending", 0)
    assert await subject.retry_pending() == 0


async def test_the_retry_sends_every_pending_one_and_leaves_the_confirmed_alone():
    subject, notifications, users, _, _ = notifier()
    users.fail_with = FakeUsersAccess.unavailable()
    await subject.sync(ORG, ACTIVE)
    await subject.sync(OTHER, CANCELLED)
    users.fail_with = None

    assert await subject.retry_pending() == 2
    assert await subject.retry_pending() == 0  # nothing pending any more
    assert {row.status for row in notifications.rows.values()} == {"confirmed"}


async def test_a_delivery_only_confirms_the_computation_that_it_carried():
    # A newer computation arrives while the older one is being sent: the older answer confirms nothing.
    notifications = FakeNotifications()
    stored = await notifications.record(
        ORG, read_only_from=D, blocked_from=BLOCKED, reason="non_payment", computed_at=at("2026-11-20T10:00:00Z")
    )
    await notifications.record(
        ORG, read_only_from=D, blocked_from=D, reason="cancelled", computed_at=at("2026-11-20T10:00:01Z")
    )

    assert await notifications.confirm(ORG, stored.computed_at, at("2026-11-20T10:00:02Z")) is False
    assert notifications.rows[ORG].status == "pending"
