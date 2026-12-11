"""The clinic-module keys this service still knows about on its own (spec 009, spec 017).

The catalog of clinic modules belongs entirely to the users API, not to this service
(Principle IX): this service has no fixed list of module keys and validates no dependency between
them (that rule was retired, spec 009). `patients` and `staff` are the only exceptions, because
they MUST always be included in every subscription regardless of what the request asks for
(`patients`: FR-017 of spec 004-correct-subscriptions-api; `staff`, «Personal»: FR-001 of spec
017-staff-always-included, every plan lets its owner have staff) — a guarantee this service makes
on its own, not one the users API enforces for it.
"""

PATIENTS_KEY = "patients"
STAFF_KEY = "staff"

ALWAYS_INCLUDED_KEYS: frozenset[str] = frozenset({PATIENTS_KEY, STAFF_KEY})
