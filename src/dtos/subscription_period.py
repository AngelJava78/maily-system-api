"""Responses of the subscription periods (spec 010, data-model.md section 6) and the request to cancel.

The fifteen fields of `SubscriptionPeriodRead` (the nine of spec 010 and the six of the account status of
spec 015) are mandatory: the key is always in the JSON, with its value or with `null` when there is no such
value (no trial, a charge that could not be verified, no cancellation in force). The dates are ISO 8601 in UTC with `Z`; the amounts are text with two decimals, like the
prices of the catalog. No field here can carry a token, the identifier of a payment or anything that
belongs to another API (FR-042).
"""

from datetime import UTC
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_serializer, field_validator

from src.messages import CANCELLATION_REASON_INVALID_MESSAGE

# [spec 016-positive-plan-prices] Every plan costs more than 0.00: there is no `no_charge` state.
PeriodStateName = Literal["trial", "current", "overdue"]
BillingPeriodName = Literal["monthly", "annual"]
# [spec 015-account-suspension-cancellation] The status of the account and the access that Usuarios applies.
AccountStatusName = Literal["active", "suspended", "cancelled"]
AccessName = Literal["full", "read_only", "blocked"]
CANCELLATION_REASON_MAX_LENGTH = 500


def _two_decimals(value: Decimal) -> str:
    """The amount as the catalog publishes its prices: text with exactly two decimals."""
    return format(value.quantize(Decimal("0.01")), "f")


class PlanRead(BaseModel):
    """The plan (subscription of the catalog) that the organization is billed on."""

    model_config = ConfigDict(
        json_schema_extra={"description": "El plan del catálogo con el que se cobra a la organización."}
    )

    id: int = Field(description="Identificador del plan en el catálogo de suscripciones.", examples=[3])
    name: str = Field(description="Nombre del plan.", examples=["Plan Individual"])


class SubscriptionPeriodRead(BaseModel):
    """The state of the subscription period of an organization."""

    model_config = ConfigDict(
        json_schema_extra={
            "description": (
                "Estado del periodo de una organización: en qué punto está su prueba, cuándo toca "
                "pagar y cuánto, y el estado de su cuenta: si opera normalmente, en solo lectura o sin "
                "acceso, y desde cuándo. Los quince campos siempre están presentes; los que no aplican "
                "valen `null`."
            )
        }
    )

    state: PeriodStateName = Field(
        description=(
            "`trial` (en prueba), `current` (al corriente) u `overdue` (vencida). Todo plan cuesta "
            "más que 0.00, así que siempre hay algo que pagar."
        ),
        examples=["trial"],
    )
    trial_ends_at: AwareDatetime | None = Field(
        description=(
            "Cuándo termina la prueba, en ISO 8601 con zona horaria UTC. `null` si el plan no "
            "tenía prueba."
        ),
        examples=["2026-12-04T15:30:00Z"],
    )
    payment_due_at: AwareDatetime = Field(
        description="Fecha del siguiente pago, en ISO 8601 con zona horaria UTC. Siempre presente.",
        examples=["2026-12-04T15:30:00Z"],
    )
    days_remaining: int = Field(
        description=(
            "Días que faltan para `payment_due_at`, redondeados hacia arriba: con `trial` y "
            "`current` vale 1 o más; con `overdue`, 0 o menos (`-5` son cinco días completos de "
            "atraso). Siempre presente."
        ),
        examples=[9],
    )
    subscription: PlanRead = Field(description="El plan vigente de la organización.")
    billing_period: BillingPeriodName = Field(
        description="Periodo de cobro que eligió la organización: `monthly` o `annual`.",
        examples=["monthly"],
    )
    amount: Decimal = Field(
        description=(
            "Importe del siguiente pago, en pesos mexicanos, como texto con dos decimales: el "
            "precio del catálogo para el plan y el periodo de cobro vigentes."
        ),
        examples=["499.00"],
    )
    currency: Literal["MXN"] = Field(description="Moneda del importe: siempre `MXN`.", examples=["MXN"])
    payment_in_progress: bool | None = Field(
        description=(
            "`true` si hay un cobro pendiente verificado en Pagos; `false` si no hay ninguno; "
            "`null` si hay cobros sin resolver que no se pudieron verificar porque Pagos no "
            "respondió."
        ),
        examples=[False],
    )
    account_status: AccountStatusName = Field(
        description=(
            "Estado de la cuenta ahora: `active` (opera normalmente), `suspended` (no pagó: solo "
            "lectura y, un mes después de la fecha de pago, sin acceso) o `cancelled` (el Dueño "
            "canceló y ya terminó lo pagado: sin acceso). De `suspended` y `cancelled` se vuelve "
            "pagando."
        ),
        examples=["active"],
    )
    access: AccessName = Field(
        description=(
            "Acceso que Usuarios aplica ahora a las personas de la organización: `full`, "
            "`read_only` o `blocked` (el Dueño conserva lo necesario para pagar)."
        ),
        examples=["full"],
    )
    read_only_from: AwareDatetime | None = Field(
        description=(
            "Desde cuándo la cuenta queda en solo lectura, en ISO 8601 con zona horaria UTC (puede "
            "estar en el futuro, para avisar con anticipación): la fecha de pago, o 72 horas después "
            "si había un cobro pendiente iniciado antes. Con una cancelación vigente es `cancels_at`."
        ),
        examples=["2026-12-01T18:00:00Z"],
    )
    blocked_from: AwareDatetime | None = Field(
        description=(
            "Desde cuándo la cuenta queda sin acceso, en ISO 8601 con zona horaria UTC: un mes "
            "calendario después de la fecha de pago. Con una cancelación vigente es `cancels_at`."
        ),
        examples=["2027-01-01T18:00:00Z"],
    )
    cancels_at: AwareDatetime | None = Field(
        description=(
            "Fecha de efecto de la cancelación vigente, en ISO 8601 con zona horaria UTC: cuando "
            "termina lo pagado (o la prueba), o el momento de la solicitud si no había nada pagado. "
            "`null` sin una cancelación vigente."
        ),
        examples=[None],
    )
    cancellation_reason: str | None = Field(
        description=(
            "Motivo que escribió el Dueño al cancelar. `null` sin una cancelación vigente o si no "
            "escribió ninguno."
        ),
        examples=[None],
    )

    @field_validator("trial_ends_at", "payment_due_at", "read_only_from", "blocked_from", "cancels_at")
    @classmethod
    def _in_utc(cls, value: AwareDatetime | None) -> AwareDatetime | None:
        return None if value is None else value.astimezone(UTC)

    @field_serializer("amount")
    def _amount_with_two_decimals(self, value: Decimal) -> str:
        return _two_decimals(value)


class SubscriptionPaymentRead(BaseModel):
    """The payment that was started: where to take the person to pay it."""

    model_config = ConfigDict(
        json_schema_extra={
            "description": "El pago que se inició: la dirección del checkout y lo que se va a pagar."
        }
    )

    checkout_url: str = Field(
        description="Dirección del checkout de Pagos a la que la aplicación lleva a la persona.",
        examples=["https://www.mercadopago.com.mx/checkout/v1/redirect?pref_id=123456789-abc"],
    )
    amount: Decimal = Field(
        description="Importe del cobro, en pesos mexicanos, como texto con dos decimales.",
        examples=["499.00"],
    )
    currency: Literal["MXN"] = Field(description="Moneda del importe: siempre `MXN`.", examples=["MXN"])
    billing_period: BillingPeriodName = Field(
        description="Duración del periodo que cubrirá el pago: `monthly` o `annual`.",
        examples=["monthly"],
    )

    @field_serializer("amount")
    def _amount_with_two_decimals(self, value: Decimal) -> str:
        return _two_decimals(value)


# --- spec 012: the history of charges ---

ChargeStatusName = Literal["pending", "applied", "closed"]
ClosedReasonName = Literal["rejected", "cancelled", "inconsistent", "refunded"]
ChargePaymentMethodName = Literal["card", "oxxo", "transfer"]


class SubscriptionChargeRead(BaseModel):
    """One charge of the history of an organization (spec 012): never its `payment_id`, `attempt`
    nor `resolved_at` (internal to the reconciliation, not something the person needs to see)."""

    model_config = ConfigDict(
        json_schema_extra={
            "description": (
                "Un cobro del historial: pagado, pendiente o cerrado. `closed_reason` está presente "
                "solo cuando `status` es `closed`; `period_starts_at` y `period_ends_at`, solo cuando "
                "es `applied`; en cualquier otro caso valen `null`."
            )
        }
    )

    id: UUID = Field(description="Identificador del cobro.", examples=["6b1b1e2a-7c9d-4e2a-9c3e-1a2b3c4d5e70"])
    status: ChargeStatusName = Field(
        description="`pending` (sin resolver), `applied` (aplicado) o `closed` (cerrado sin aplicarse).",
        examples=["applied"],
    )
    closed_reason: ClosedReasonName | None = Field(
        description=(
            "Por qué se cerró sin aplicarse: `rejected`, `cancelled`, `inconsistent` o `refunded`. "
            "`null` salvo cuando `status` es `closed`."
        ),
        examples=[None],
    )
    amount: Decimal = Field(
        description="Importe del cobro, en pesos mexicanos, como texto con dos decimales.",
        examples=["499.00"],
    )
    currency: Literal["MXN"] = Field(description="Moneda del importe: siempre `MXN`.", examples=["MXN"])
    billing_period: BillingPeriodName = Field(
        description="Periodo de cobro con el que se generó: `monthly` o `annual`.", examples=["monthly"]
    )
    plan: str | None = Field(
        description=(
            "Nombre del plan vigente cuando se generó el cobro (spec 013), como una foto: un cambio "
            "posterior de nombre del plan no reescribe este valor. `null` en los cobros creados antes "
            "de que este campo existiera."
        ),
        examples=["Titán"],
    )
    concept: str | None = Field(
        description=(
            "Concepto amigable del cobro, como una foto (spec 014): el mismo texto que se le manda a "
            "Pagos. `null` en los cobros creados antes de que este campo existiera."
        ),
        examples=["Suscripción Titán — mensual"],
    )
    payment_method: ChargePaymentMethodName | None = Field(
        description=(
            "Con qué se pagó: `card` (tarjeta), `oxxo` (efectivo) o `transfer` (transferencia o "
            "depósito bancario, SPEI). `null` mientras el cobro sigue `pending`, si Pagos no lo "
            "reportó, o en los cobros resueltos antes de que este campo existiera (spec 014)."
        ),
        examples=["card"],
    )
    period_starts_at: AwareDatetime | None = Field(
        description=(
            "Inicio del periodo que cubrió el pago, en ISO 8601 con zona horaria UTC. `null` salvo "
            "cuando `status` es `applied`."
        ),
        examples=["2026-10-19T12:00:00Z"],
    )
    period_ends_at: AwareDatetime | None = Field(
        description=(
            "Fin del periodo que cubrió el pago, en ISO 8601 con zona horaria UTC. `null` salvo "
            "cuando `status` es `applied`."
        ),
        examples=["2026-11-19T12:00:00Z"],
    )
    created_at: AwareDatetime = Field(
        description="Cuándo se creó el cobro, en ISO 8601 con zona horaria UTC.",
        examples=["2026-10-19T11:58:03Z"],
    )

    @field_validator("period_starts_at", "period_ends_at", "created_at")
    @classmethod
    def _in_utc(cls, value: AwareDatetime | None) -> AwareDatetime | None:
        return None if value is None else value.astimezone(UTC)

    @field_serializer("amount")
    def _amount_with_two_decimals(self, value: Decimal) -> str:
        return _two_decimals(value)


class SubscriptionChargesPageRead(BaseModel):
    """A page of the history of charges (spec 012): the total goes in the body, not a header, because
    the frontend that consumes this operation cannot read response headers (pedido, research R2)."""

    model_config = ConfigDict(
        json_schema_extra={"description": "Una página del historial de cobros de la organización."}
    )

    items: list[SubscriptionChargeRead] = Field(description="Los cobros de esta página, del más reciente al más antiguo.")
    total: int = Field(description="Cuántos cobros tiene la organización en total.", examples=[1], ge=0)
    page: int = Field(description="Número de página que se pidió (1 es la primera).", examples=[1], ge=1)
    page_size: int = Field(description="Cuántos cobros hay como máximo en una página.", examples=[10], ge=1)
    total_pages: int = Field(description="Cuántas páginas hay en total.", examples=[1], ge=0)


# --- spec 015: the request to cancel ---


class SubscriptionCancellationCreate(BaseModel):
    """The optional body of `POST …/cancellation` (spec 015, FR-007): a free-text reason, nothing else."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        json_schema_extra={
            "description": (
                "Datos opcionales para cancelar: el motivo. No se admiten campos desconocidos; sin "
                "cuerpo o con `{}` se cancela sin motivo."
            )
        },
    )

    reason: str | None = Field(
        default=None,
        min_length=1,
        max_length=CANCELLATION_REASON_MAX_LENGTH,
        description=(
            "Motivo de la cancelación, de 1 a 500 caracteres sin contar los espacios de los extremos "
            "(se guarda sin ellos). Opcional: `null` o ausente es «sin motivo»."
        ),
        examples=["Cerramos la clínica a fin de año."],
    )
