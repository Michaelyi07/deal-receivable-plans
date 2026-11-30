"""S2-CRM deal-API stub — swap point documented in README.

The real CRM core-object API is another work order. This stub records calls and
returns a generated fictional deal id; no amount is ever computed here.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field


@dataclass
class CrmCall:
    method: str
    payload: dict


class CrmDealApiStub:
    """Records every create call; `fail_next` injects a failure for retry tests."""

    def __init__(self) -> None:
        self.calls: list[CrmCall] = []
        self.fail_next = 0

    def create_deal(self, payload: dict) -> uuid.UUID:
        self.calls.append(CrmCall("create_deal", dict(payload)))
        if self.fail_next > 0:
            self.fail_next -= 1
            raise RuntimeError("injected CRM deal-API failure")
        return uuid.uuid4()
