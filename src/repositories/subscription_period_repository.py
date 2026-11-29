from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.subscription_cancellation import CancellationOutcome, SubscriptionCancellation
from src.models.subscription_charge import ChargeStatus, SubscriptionCharge
from src.models.subscription_period import SubscriptionPeriod
from src.repositories.transactions import execute_and_commit


class ApplyOutcome(StrEnum):
    """What `apply_charge` did (research R5)."""

    APPLIED = "applied"
    # Another request already applied or closed the charge: nothing changed.
    ALREADY_RESOLVED = "already_resolved"
    # The date `paid_until` moved after the caller read it: nothing changed, read it again.
    STALE = "stale"


class SubscriptionPeriodRepository:
    """All the persistence of the subscription periods, their charges (spec 010) and their cancellations
    (spec 015).

    The only layer that builds queries over `subscription_periods`, `subscription_charges` and
    `subscription_cancellations`. It holds
    no business rule: the Service computes the dates and the Repository writes them, in a way that makes
    the two things that must happen once — creating the period and applying a charge — happen once even
    with simultaneous requests. Every read refreshes the instances that the session already holds, so
    what the Service sees is what the database has stored.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, organization_id: UUID) -> SubscriptionPeriod | None:
        """The period of the organization, or `None` if it has not been consulted yet."""
        statement = (
            select(SubscriptionPeriod)
            .where(SubscriptionPeriod.organization_id == organization_id)
            .execution_options(populate_existing=True)
        )
        return (await self._session.scalars(statement)).one_or_none()

    async def create_if_absent(
        self, organization_id: UUID, started_at: datetime, trial_ends_at: datetime | None
    ) -> SubscriptionPeriod:
        """Create the period of an organization once and return the one that exists (FR-007).

        The primary key decides simultaneous first requests: one inserts, the others read the row that
        the winner wrote (the dates they computed are the same, but the winner's are the ones kept).
        """
        statement = (
            postgresql_insert(SubscriptionPeriod)
            .values(
                organization_id=organization_id,
                started_at=started_at,
                trial_ends_at=trial_ends_at,
            )
            .on_conflict_do_nothing(index_elements=[SubscriptionPeriod.organization_id])
        )
        try:
            await self._session.execute(statement)
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        period = await self.get(organization_id)
        if period is None:  # the row was inserted by this call or by the one that won
            raise RuntimeError("The period of the organization does not exist after creating it")
        return period

    async def list_pending(self, organization_id: UUID) -> list[SubscriptionCharge]:
        """The charges of the organization that are still unresolved, oldest first.

        They are returned detached from the session, as read-only snapshots. The Service keeps the list
        while it applies or closes the charges one by one, and when another request got there first
        `apply_charge` gives up with a rollback, which expires every instance that the session holds:
        reading an expired one needs I/O that cannot happen outside the session's greenlet. Nothing is
        ever written through these instances (every write is a statement of this Repository).
        """
        statement = (
            select(SubscriptionCharge)
            .where(
                SubscriptionCharge.organization_id == organization_id,
                SubscriptionCharge.status == ChargeStatus.PENDING,
            )
            .order_by(SubscriptionCharge.created_at, SubscriptionCharge.id)
            .execution_options(populate_existing=True)
        )
        charges = list((await self._session.scalars(statement)).all())
        for charge in charges:
            self._session.expunge(charge)
        return charges

    async def list_charges(
        self, organization_id: UUID, *, page: int, page_size: int, status: str | None = None
    ) -> tuple[list[SubscriptionCharge], int]:
        """A page of the charge history of the organization, most recent first (spec 012).

        Unlike `list_pending`, this is a plain read with no business meaning attached: it does not
        trigger a reconciliation with the payments API (the full period read already does that
        whenever the person visits the payment screen), so a charge can legitimately still show as
        `pending` here.

        `status` (spec 013), when given, filters server-side; `total`/`total_pages` then reflect the
        filtered count, not the organization's whole history.
        """
        conditions = [SubscriptionCharge.organization_id == organization_id]
        if status is not None:
            conditions.append(SubscriptionCharge.status == status)
        total = (
            await self._session.scalars(
                select(func.count()).select_from(SubscriptionCharge).where(*conditions)
            )
        ).one()
        statement = (
            select(SubscriptionCharge)
            .where(*conditions)
            .order_by(SubscriptionCharge.created_at.desc(), SubscriptionCharge.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .execution_options(populate_existing=True)
        )
        charges = list((await self._session.scalars(statement)).all())
        for charge in charges:
            self._session.expunge(charge)
        return charges, total

    async def find_pending(
        self,
        organization_id: UUID,
        settles_due_at: datetime,
        billing_period: str,
        amount: Decimal,
    ) -> SubscriptionCharge | None:
        """The unresolved charge with those conditions, if any (research R6)."""
        statement = (
            select(SubscriptionCharge)
            .where(
                SubscriptionCharge.organization_id == organization_id,
                SubscriptionCharge.settles_due_at == settles_due_at,
                SubscriptionCharge.billing_period == billing_period,
                SubscriptionCharge.amount == amount,
                SubscriptionCharge.status == ChargeStatus.PENDING,
            )
            .order_by(SubscriptionCharge.created_at, SubscriptionCharge.id)
            .limit(1)
            .execution_options(populate_existing=True)
        )
        return (await self._session.scalars(statement)).one_or_none()

    async def find_by_payment_id(self, payment_id: UUID) -> SubscriptionCharge | None:
        """The charge that registered that payment of the payments API, if any."""
        statement = (
            select(SubscriptionCharge)
            .where(SubscriptionCharge.payment_id == payment_id)
            .execution_options(populate_existing=True)
        )
        return (await self._session.scalars(statement)).one_or_none()

    async def count_resolved_with_terms(
        self,
        organization_id: UUID,
        settles_due_at: datetime,
        billing_period: str,
        amount: Decimal,
    ) -> int:
        """How many attempts with those conditions already ended: the next attempt is this + 1.

        Only the resolved ones (applied or closed) count, never the pending one. A pending charge is
        reused, not followed by another attempt, and counting it would let a request that read just
        before it was registered and counted just after it compute the next attempt: another key, so
        another payment in the payments API for the same period (research R6).
        """
        statement = select(func.count()).where(
            SubscriptionCharge.organization_id == organization_id,
            SubscriptionCharge.settles_due_at == settles_due_at,
            SubscriptionCharge.billing_period == billing_period,
            SubscriptionCharge.amount == amount,
            SubscriptionCharge.status != ChargeStatus.PENDING,
        )
        return int((await self._session.execute(statement)).scalar_one())

    async def add_charge(
        self,
        *,
        organization_id: UUID,
        payment_id: UUID,
        amount: Decimal,
        billing_period: str,
        settles_due_at: datetime,
        attempt: int,
        currency: str = "MXN",
        plan: str | None = None,
        concept: str | None = None,
        initiated_at: datetime | None = None,
    ) -> SubscriptionCharge:
        """Register a payment that the payments API created, as a pending charge, and commit.

        A payment that is already registered, or conditions and attempt that already exist, raise
        `UniqueViolationError` (with the name of the constraint); the organization must have a period
        (`ForeignKeyViolationError` otherwise). Any other failure is re-raised as it is.

        `plan` (spec 013) is a snapshot of the plan's name at this instant, stored as-is; `None` only
        when the caller does not know it (there is no such case in production, but tests may omit it).
        `concept` (spec 014) is the same snapshot idea, for the human-friendly text already sent to
        Pagos as its `description`.
        `initiated_at` (spec 015) is the instant of the Service's clock when it registered the charge (the
        grace of 72 hours depends on it); `None` leaves the database's own clock.
        """
        values: dict[str, object] = {
            "organization_id": organization_id,
            "payment_id": payment_id,
            "amount": amount,
            "currency": currency,
            "billing_period": billing_period,
            "settles_due_at": settles_due_at,
            "attempt": attempt,
            "plan": plan,
            "concept": concept,
        }
        if initiated_at is not None:
            values["initiated_at"] = initiated_at
        statement = insert(SubscriptionCharge).values(**values).returning(SubscriptionCharge.id)
        charge_id = await execute_and_commit(self._session, statement)
        if charge_id is None:  # an INSERT always returns its row
            raise RuntimeError("The INSERT of the charge returned no row")
        statement_reload = (
            select(SubscriptionCharge)
            .where(SubscriptionCharge.id == charge_id)
            .execution_options(populate_existing=True)
        )
        return (await self._session.scalars(statement_reload)).one()

    async def close_charge(
        self,
        charge_id: UUID,
        reason: str,
        resolved_at: datetime,
        *,
        payment_method: str | None = None,
    ) -> bool:
        """Close an unresolved charge without applying it and commit.

        Returns `False` when the charge is no longer pending (nothing changes): with simultaneous
        requests only one closes it.

        `payment_method` (spec 014) is set from what Pagos reported for the payment, when known
        (e.g. a rejected card still carries its method); `None` when it never got that far.
        """
        statement = (
            update(SubscriptionCharge)
            .where(
                SubscriptionCharge.id == charge_id,
                SubscriptionCharge.status == ChargeStatus.PENDING,
            )
            .values(
                status=ChargeStatus.CLOSED,
                closed_reason=reason,
                resolved_at=resolved_at,
                payment_method=payment_method,
            )
            .returning(SubscriptionCharge.id)
        )
        return await execute_and_commit(self._session, statement) is not None

    async def apply_charge(
        self,
        *,
        charge_id: UUID,
        organization_id: UUID,
        expected_paid_until: datetime | None,
        period_starts_at: datetime,
        period_ends_at: datetime,
        resolved_at: datetime,
        payment_method: str | None = None,
    ) -> ApplyOutcome:
        """Apply a charge: mark it applied and move `paid_until`, in one transaction (research R5).

        Two statements, both conditioned, nothing locked while the caller talked to the payments API:

        1. Claim the charge (`WHERE status = 'pending'`): only one of the requests that compete for it
           finds it pending, so a charge moves the date exactly once. Otherwise `ALREADY_RESOLVED`.
        2. Move `paid_until` to the end of the period, only if it still is what the caller read
           (compare-and-swap): the caller computed the period from that date. Otherwise `STALE`, and the
           claim of step 1 is undone too: the caller reads again and computes again.

        `payment_method` (spec 014) is set from what Pagos reported for the approved payment.

        3. Spec 015 (FR-012): end the cancellation in force of the organization, if any, as `paid`, in the
           same transaction: money received means that the account goes on, and the account can never be
           left paid and cancelled at once.
        """
        claim = (
            update(SubscriptionCharge)
            .where(
                SubscriptionCharge.id == charge_id,
                SubscriptionCharge.organization_id == organization_id,
                SubscriptionCharge.status == ChargeStatus.PENDING,
            )
            .values(
                status=ChargeStatus.APPLIED,
                period_starts_at=period_starts_at,
                period_ends_at=period_ends_at,
                resolved_at=resolved_at,
                payment_method=payment_method,
            )
            .returning(SubscriptionCharge.id)
        )
        move = (
            update(SubscriptionPeriod)
            .where(
                SubscriptionPeriod.organization_id == organization_id,
                SubscriptionPeriod.paid_until.is_not_distinct_from(expected_paid_until),
            )
            .values(paid_until=period_ends_at)
            .returning(SubscriptionPeriod.organization_id)
        )
        end_cancellation = (
            update(SubscriptionCancellation)
            .where(
                SubscriptionCancellation.organization_id == organization_id,
                SubscriptionCancellation.outcome == CancellationOutcome.ACTIVE,
            )
            .values(outcome=CancellationOutcome.PAID, resolved_at=resolved_at, resolved_by=None)
        )
        try:
            if (await self._session.execute(claim)).scalar_one_or_none() is None:
                await self._session.rollback()
                return ApplyOutcome.ALREADY_RESOLVED
            if (await self._session.execute(move)).scalar_one_or_none() is None:
                await self._session.rollback()
                return ApplyOutcome.STALE
            await self._session.execute(end_cancellation)
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return ApplyOutcome.APPLIED

    # --- spec 015: the cancellations ---

    async def get_active_cancellation(self, organization_id: UUID) -> SubscriptionCancellation | None:
        """The cancellation in force of the organization (scheduled or in effect), if any."""
        statement = (
            select(SubscriptionCancellation)
            .where(
                SubscriptionCancellation.organization_id == organization_id,
                SubscriptionCancellation.outcome == CancellationOutcome.ACTIVE,
            )
            .execution_options(populate_existing=True)
        )
        return (await self._session.scalars(statement)).one_or_none()

    async def create_cancellation(
        self,
        *,
        organization_id: UUID,
        requested_by: UUID | None,
        requested_at: datetime,
        cancels_at: datetime,
        reason: str | None,
    ) -> tuple[SubscriptionCancellation, bool]:
        """Register a cancellation in force and commit; returns it and whether this call created it.

        The unique partial index decides simultaneous requests (FR-010): one inserts, the others get the
        one that won, unchanged (`False`).
        """
        statement = (
            postgresql_insert(SubscriptionCancellation)
            .values(
                organization_id=organization_id,
                requested_by=requested_by,
                requested_at=requested_at,
                cancels_at=cancels_at,
                reason=reason,
            )
            .on_conflict_do_nothing(
                index_elements=[SubscriptionCancellation.organization_id],
                # A literal predicate: PostgreSQL only infers the partial index from the very same text.
                index_where=text("outcome = 'active'"),
            )
            .returning(SubscriptionCancellation.id)
        )
        try:
            created = (await self._session.execute(statement)).scalar_one_or_none() is not None
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        cancellation = await self.get_active_cancellation(organization_id)
        if cancellation is None:  # inserted by this call or by the one that won, and nothing ended it since
            raise RuntimeError("The cancellation in force does not exist after creating it")
        return cancellation, created

    async def resume_cancellation(
        self, cancellation_id: UUID, *, resolved_at: datetime, resolved_by: UUID | None
    ) -> bool:
        """End a cancellation in force as `resumed` and commit; `False` if it was no longer in force."""
        statement = (
            update(SubscriptionCancellation)
            .where(
                SubscriptionCancellation.id == cancellation_id,
                SubscriptionCancellation.outcome == CancellationOutcome.ACTIVE,
            )
            .values(outcome=CancellationOutcome.RESUMED, resolved_at=resolved_at, resolved_by=resolved_by)
            .returning(SubscriptionCancellation.id)
        )
        return await execute_and_commit(self._session, statement) is not None

    # --- spec 015: the periodic recalculation ---

    async def list_organization_ids(self, *, after: UUID | None = None, limit: int = 100) -> list[UUID]:
        """The organizations that have a period, in order of their identifier, after `after` (keyset)."""
        statement = select(SubscriptionPeriod.organization_id).order_by(SubscriptionPeriod.organization_id)
        if after is not None:
            statement = statement.where(SubscriptionPeriod.organization_id > after)
        return list((await self._session.scalars(statement.limit(limit))).all())

