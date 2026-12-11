"""The clinic-module keys this service still knows about on its own (spec 009, spec 017)."""

from src.clinic_modules import ALWAYS_INCLUDED_KEYS, PATIENTS_KEY, STAFF_KEY


def test_patients_key():
    assert PATIENTS_KEY == "patients"


def test_staff_key():
    assert STAFF_KEY == "staff"


def test_every_plan_always_includes_patients_and_staff():
    assert ALWAYS_INCLUDED_KEYS == frozenset({"patients", "staff"})
