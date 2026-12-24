"""Pure helpers of the approval state machine."""
from __future__ import annotations

from app.services.purchase_service import step_role


class _Flow:
    def __init__(self, steps):
        self.steps = steps


def test_step_role_reads_the_matching_step():
    flow = _Flow([{"step": 1, "role": "approver"}, {"step": 2, "role": "admin"}])
    assert step_role(flow, 1) == "approver"
    assert step_role(flow, 2) == "admin"


def test_step_role_is_none_for_unknown_or_malformed_steps():
    assert step_role(_Flow([]), 1) is None
    assert step_role(None, 1) is None
    assert step_role(_Flow([{"step": 1}]), 1) is None
    assert step_role(_Flow(["not-a-dict"]), 1) is None
    assert step_role(_Flow([{"step": 3, "role": "admin"}]), 1) is None
