"""The only new message of the dashboard: the validation of `limit` (spec 003, error-catalog.md)."""

import pytest

from src import messages
from src.error_handlers import translate_validation_errors
from src.messages import ErrorCode

LIMIT_MESSAGE = "El parámetro «limit» debe ser un número entero mayor o igual que 1."


def error_of(error_type: str) -> dict:
    return {"type": error_type, "loc": ("query", "limit"), "msg": "invalid", "input": None}


def test_the_message_is_the_exact_text_of_the_catalog():
    assert messages.DASHBOARD_LIMIT_INVALID_MESSAGE == LIMIT_MESSAGE


# The Router raises `int_parsing`; `greater_than_equal` is what a declared `ge=1` would raise.
@pytest.mark.parametrize("error_type", ["int_parsing", "greater_than_equal"])
def test_an_invalid_limit_is_reported_on_the_limit_field_with_that_message(error_type):
    found = translate_validation_errors([error_of(error_type)], "dashboard")

    assert [(e.field, e.message) for e in found] == [("limit", LIMIT_MESSAGE)]


def test_each_resource_keeps_its_own_messages():
    found = translate_validation_errors([error_of("int_parsing")], "subscriptions")

    assert [e.message for e in found] != [LIMIT_MESSAGE]


def test_no_error_code_was_added():
    # spec 005 added 2 registry codes, spec 006-add-subscription-type added
    # subscription_type_not_found, spec 009 retired subscription_module_prerequisite_missing (net
    # 17); spec 010-cobro-real-suscripciones added 8 clinic-subscription/payments codes and
    # spec 010-subscription-periods added its 5 (one, payments_unavailable, shared by both). No
    # dashboard impact either way.
    # spec 016-positive-plan-prices removed nothing_to_charge (net 28); spec 015 added already_cancelled.
    assert len(ErrorCode) == 29
    assert ErrorCode.VALIDATION_ERROR.value == "validation_error"


def test_the_message_never_repeats_a_received_value():
    error = {**error_of("int_parsing"), "input": "valor-secreto-123"}

    found = translate_validation_errors([error], "dashboard")

    assert "valor-secreto-123" not in found[0].message
