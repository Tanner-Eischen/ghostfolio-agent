"""A true zero position has no weight. Never waive nonempty allocations."""

import pytest
from src.verification.constraints import ConstraintValidator


@pytest.mark.parametrize(
    ("updates", "row", "expected"),
    [
        ({}, {}, False),
        ({"total_value": 100}, {}, True),
        ({"cash_balance": 1}, {}, True),
        ({}, {"quantity": 1}, True),
        ({}, {"value": 1}, True),
        ({}, {"allocation_pct": 25}, True),
    ],
)
def test_zero_position_weight_guard(updates, row, expected):
    position = {"symbol": "VTI", "value": 0, "quantity": 0, "allocation_pct": 0, **row}
    data = {"total_value": 0, "currency": "USD", "holdings": [position], **updates}
    result = ConstraintValidator().validate_response(data, "portfolio")
    assert any("allocations sum" in v.message.lower() for v in result.violations) is expected
