"""Temporary CI-02 negative control. Never merge."""

import pytest


@pytest.mark.contract
def test_quality_must_reject_invalid_contract():
    assert {"type": "integer"} == {"type": "string"}, "CI-02 negative control"
