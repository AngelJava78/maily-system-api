"""Client of the clinics API: how many clinics have each subscription, which clinic/plan/cycle a
clinic subscription is, and the organization of a person.

Contracts (the counts and the clinic subscriptions are proposals of this repository, Clinics does
not exist yet as a real service): `specs/001-subscriptions-api/contracts/clinics-api-integration.md`
(counts), `specs/010-cobro-real-suscripciones/contracts/clinics-api-integration.md` (clinic
subscriptions) and `specs/010-subscription-periods/contracts/clinics-api-integration.md` (the
organization: its plan, its billing period and its creation), and since spec 015 the list of
organizations for the periodic recalculation. All of it belongs to another system:
read on every use, never stored. Anything that is not exactly the expected answer is "unavailable"
(or, for a clinic subscription or an organization, "not found") and never invented; the caller
decides how to degrade or react.
"""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import httpx

from src.integrations.errors import ClinicsApiNotFound, ClinicsApiUnavailable, OrganizationNotFound

logger = logging.getLogger(__name__)

COUNTS_PATH = "/api/v1/clinics/subscription-counts"
CLINIC_SUBSCRIPTIONS_PATH = "/api/v1/clinics/clinic-subscriptions"
ORGANIZATIONS_PATH = "/api/v1/organizations"
# Spec 015 (research R11): the page size of the listing and a safety limit of pages.
ORGANIZATIONS_PAGE_SIZE = 100
MAX_ORGANIZATION_PAGES = 1000
_BILLING_CYCLES = ("monthly", "annual")
BILLING_PERIODS = ("monthly", "annual")


@dataclass(frozen=True, slots=True)
class ClinicSubscriptionInfo:
    """What Clinics reports about one clinic subscription (research R6): only what this service
    needs to charge it. Never persisted; read fresh on every charge (Principle IX)."""

    tenant_id: str
    subscription_id: int
    billing_cycle: str


@dataclass(frozen=True, slots=True)
class OrganizationRecord:
    """The four things that the subscription periods take from an organization (spec 010, FR-003).

    `created_at` is aware and in UTC. `billing_period` is `monthly` or `annual`: the clinics API stores
    it but does not publish it yet, so an answer without it is "unavailable" (never a default).
    """

    id: UUID
    subscription_id: int
    billing_period: str
    created_at: datetime


class ClinicsApiClient:
    def __init__(
        self, http_client: httpx.AsyncClient, base_url: str, timeout_seconds: float
    ) -> None:
        self._http = http_client
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds

    async def get_counts(
        self, token: str, subscription_ids: Sequence[int] | None = None
    ) -> dict[int, int]:
        """Clinics per subscription, only for the ones that have at least one.

        Without `subscription_ids` it answers for every subscription; with them, only for those. A
        subscription that does not appear has no clinics (the API answered, so the zero is true).
        Raises `ClinicsApiUnavailable` for any failure or unexpected answer.
        """
        requested = None if subscription_ids is None else list(subscription_ids)
        if requested is not None and not requested:
            return {}
        params = [("subscription_id", i) for i in requested] if requested else None

        try:
            # The time limit covers the whole call; `httpx` only limits each phase separately.
            async with asyncio.timeout(self._timeout):
                response = await self._http.get(
                    f"{self._base_url}{COUNTS_PATH}",
                    params=params,
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
        except (httpx.HTTPError, TimeoutError) as error:
            # Only the kind of failure is logged: never the token, the address or the body.
            logger.warning("Clinics API request failed (%s)", type(error).__name__)
            raise ClinicsApiUnavailable from None

        if response.status_code != 200:
            logger.warning("Clinics API unavailable (status %s)", response.status_code)
            raise ClinicsApiUnavailable

        try:
            data = response.json()
        except ValueError:
            logger.warning("Clinics API answered a body that is not JSON")
            raise ClinicsApiUnavailable from None
        return self._parse(data, requested)

    async def get_organization(self, token: str, organization_id: UUID) -> OrganizationRecord:
        """The organization that the person of `token` is the owner of (spec 010, research R9).

        The clinics API only lets the owner of an organization read it, so a valid answer proves that the
        person is its owner. Raises `OrganizationNotFound` only for a 404 with the code `not_found` (the
        organization does not exist or is not the person's own: the API does not tell them apart) and
        `ClinicsApiUnavailable` for anything else that is not exactly the expected answer.
        """
        try:
            # The time limit covers the whole call; `httpx` only limits each phase separately.
            async with asyncio.timeout(self._timeout):
                response = await self._http.get(
                    f"{self._base_url}{ORGANIZATIONS_PATH}/{organization_id}",
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
        except (httpx.HTTPError, TimeoutError) as error:
            # Only the kind of failure is logged: never the token, the address or the body.
            logger.warning("Clinics API request failed (%s)", type(error).__name__)
            raise ClinicsApiUnavailable from None

        if response.status_code == 404 and self._says_not_found(response):
            raise OrganizationNotFound
        if response.status_code != 200:
            logger.warning("Clinics API unavailable (status %s)", response.status_code)
            raise ClinicsApiUnavailable

        try:
            data = response.json()
        except ValueError:
            logger.warning("Clinics API answered a body that is not JSON")
            raise ClinicsApiUnavailable from None
        return self._parse_organization(data, organization_id)

    async def list_organization_ids(self, token: str) -> list[UUID]:
        """Every organization of the clinics API, by its identifier (spec 015, research R11).

        `token` is the token of this service's own identity: the clinics API only lists organizations to
        a System role with `organizations:read` (`GET /api/v1/organizations`, `list_organizations`). Asks
        page after page (100 each) until it has the `total` that the API reports. Raises
        `ClinicsApiUnavailable` for any failure or answer that is not exactly the expected one.
        """
        identifiers: list[UUID] = []
        seen: set[UUID] = set()
        for page in range(1, MAX_ORGANIZATION_PAGES + 1):
            data = await self._get_json(
                ORGANIZATIONS_PATH, token, params={"page": page, "limit": ORGANIZATIONS_PAGE_SIZE}
            )
            items, total = self._parse_organization_page(data, page)
            for identifier in items:
                if identifier not in seen:
                    seen.add(identifier)
                    identifiers.append(identifier)
            if not items or len(identifiers) >= total or page * ORGANIZATIONS_PAGE_SIZE >= total:
                return identifiers
        logger.warning("Clinics API listed more pages of organizations than the safety limit")
        raise ClinicsApiUnavailable

    async def _get_json(self, path: str, token: str, *, params: dict[str, int] | None = None) -> object:
        try:
            async with asyncio.timeout(self._timeout):
                response = await self._http.get(
                    f"{self._base_url}{path}",
                    params=params,
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
        except (httpx.HTTPError, TimeoutError) as error:
            logger.warning("Clinics API request failed (%s)", type(error).__name__)
            raise ClinicsApiUnavailable from None
        if response.status_code != 200:
            logger.warning("Clinics API unavailable (status %s)", response.status_code)
            raise ClinicsApiUnavailable
        try:
            return response.json()
        except ValueError:
            logger.warning("Clinics API answered a body that is not JSON")
            raise ClinicsApiUnavailable from None

    @staticmethod
    def _parse_organization_page(data: object, page: int) -> tuple[list[UUID], int]:
        items = data.get("items") if isinstance(data, dict) else None
        total = data.get("total") if isinstance(data, dict) else None
        answered_page = data.get("page") if isinstance(data, dict) else None
        # `bool` is an `int` in Python: exclude it explicitly.
        if (
            not isinstance(items, list)
            or type(total) is not int
            or total < 0
            or type(answered_page) is not int
            or answered_page != page
        ):
            logger.warning("Clinics API answered an unexpected page of organizations")
            raise ClinicsApiUnavailable
        identifiers = []
        for item in items:
            identifier = item.get("id") if isinstance(item, dict) else None
            try:
                identifiers.append(UUID(identifier) if isinstance(identifier, str) else None)
            except ValueError:
                identifiers.append(None)
        if any(identifier is None for identifier in identifiers):
            logger.warning("Clinics API answered an unexpected organization in a page")
            raise ClinicsApiUnavailable
        return identifiers, total  # type: ignore[return-value]

    @staticmethod
    def _says_not_found(response: httpx.Response) -> bool:
        """Whether a 404 is «that organization is not there»: only the code `not_found` says so."""
        try:
            body = response.json()
        except ValueError:
            return False
        return isinstance(body, dict) and body.get("code") == "not_found"

    @staticmethod
    def _parse_organization(data: object, organization_id: UUID) -> OrganizationRecord:
        unavailable = ClinicsApiUnavailable()
        if not isinstance(data, dict):
            logger.warning("Clinics API answered an unexpected body")
            raise unavailable

        identifier = data.get("id")
        subscription_id = data.get("subscription_id")
        billing_period = data.get("billing_period")
        created_at_text = data.get("created_at")
        try:
            answered_id = UUID(identifier) if isinstance(identifier, str) else None
            created_at = (
                datetime.fromisoformat(created_at_text) if isinstance(created_at_text, str) else None
            )
        except ValueError:
            answered_id = created_at = None

        # `bool` is an `int` in Python: exclude it explicitly.
        valid = (
            answered_id == organization_id
            and type(subscription_id) is int
            and subscription_id >= 1
            and billing_period in BILLING_PERIODS
            and created_at is not None
            and created_at.utcoffset() is not None
        )
        if not valid:
            logger.warning("Clinics API answered an unexpected organization")
            raise unavailable
        return OrganizationRecord(
            id=organization_id,
            subscription_id=subscription_id,
            billing_period=billing_period,
            created_at=created_at.astimezone(UTC),
        )

    @staticmethod
    def _parse(data: object, requested: list[int] | None) -> dict[int, int]:
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            logger.warning("Clinics API answered an unexpected body")
            raise ClinicsApiUnavailable

        counts: dict[int, int] = {}
        for item in items:
            if not isinstance(item, dict):
                raise ClinicsApiUnavailable
            subscription_id = item.get("subscription_id")
            count = item.get("clinics_count")
            # `bool` is an `int` in Python: exclude it explicitly.
            valid = (
                type(subscription_id) is int
                and subscription_id >= 1
                and type(count) is int
                and count >= 1
                and subscription_id not in counts
                and (requested is None or subscription_id in requested)
            )
            if not valid:
                logger.warning("Clinics API answered an unexpected item")
                raise ClinicsApiUnavailable
            counts[subscription_id] = count
        return counts

    async def get_clinic_subscription(
        self, token: str, clinic_subscription_id: str
    ) -> ClinicSubscriptionInfo:
        """The clinic/plan/cycle of one clinic subscription (research R6), as reported by Clinics.

        Raises `ClinicsApiNotFound` when it does not exist, is cancelled, or belongs to another
        organization than `token`'s (indistinguishable, FR-003), and `ClinicsApiUnavailable` for
        any other failure or unexpected answer (fail closed, this is the core of a write).
        """
        try:
            async with asyncio.timeout(self._timeout):
                response = await self._http.get(
                    f"{self._base_url}{CLINIC_SUBSCRIPTIONS_PATH}/{clinic_subscription_id}",
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
        except (httpx.HTTPError, TimeoutError) as error:
            logger.warning("Clinics API clinic-subscription request failed (%s)", type(error).__name__)
            raise ClinicsApiUnavailable from None

        if response.status_code == 404:
            raise ClinicsApiNotFound
        if response.status_code != 200:
            logger.warning(
                "Clinics API unavailable for clinic-subscription (status %s)", response.status_code
            )
            raise ClinicsApiUnavailable

        try:
            data = response.json()
        except ValueError:
            logger.warning("Clinics API answered a body that is not JSON for clinic-subscription")
            raise ClinicsApiUnavailable from None
        return self._parse_clinic_subscription(data)

    @staticmethod
    def _parse_clinic_subscription(data: object) -> ClinicSubscriptionInfo:
        if not isinstance(data, dict):
            raise ClinicsApiUnavailable
        tenant_id, subscription_id, billing_cycle = (
            data.get("tenant_id"),
            data.get("subscription_id"),
            data.get("billing_cycle"),
        )
        valid = (
            isinstance(tenant_id, str)
            and type(subscription_id) is int
            and subscription_id >= 1
            and billing_cycle in _BILLING_CYCLES
        )
        if not valid:
            logger.warning("Clinics API answered an unexpected clinic-subscription body")
            raise ClinicsApiUnavailable
        return ClinicSubscriptionInfo(
            tenant_id=tenant_id, subscription_id=subscription_id, billing_cycle=billing_cycle
        )
