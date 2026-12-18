"""Pre-send cumulative budget gate for individual OpenCode provider requests."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Awaitable, Callable


@dataclass(frozen=True)
class OpenCodeStageBudget:
    reservation_id: str
    canonical_model: str
    max_requests: int
    max_input_tokens: int
    max_output_tokens: int
    max_cost_usd: Decimal
    prompt_price_per_token: Decimal
    output_price_per_token: Decimal
    wire_model: str | None = None
    additional_cost_per_request: Decimal = Decimal("0")
    timeout_seconds: float = 120


@dataclass(frozen=True)
class BudgetGateDecision:
    allowed: bool
    reason: str
    request_number: int | None = None
    reserved_input_tokens: int = 0
    reserved_output_tokens: int = 0
    reserved_cost_usd: Decimal = Decimal("0")


class OpenCodeBudgetGate:
    """Atomically reserve a conservative upper bound before provider forwarding.

    Input-token estimation uses the byte length of the complete JSON body. Since
    every token must encode at least one input byte, this overestimates supported
    UTF-8 request payloads and fails closed for unsupported request shapes.
    Reservations are not released on timeout or transport failure because the
    provider may have received and billed the request.
    """

    def __init__(
        self,
        budget: OpenCodeStageBudget,
        *,
        durable_reserver: Callable[..., tuple[bool, str, int | None, int, int, Decimal] | None]
        | None = None,
    ) -> None:
        self.budget = budget
        self.durable_reserver = durable_reserver
        self._lock = asyncio.Lock()
        self._requests = 0
        self._input_tokens = 0
        self._output_tokens = 0
        self._cost = Decimal("0")
        self.request_log: list[object] = []

    async def reserve_before_send(self, body: bytes) -> tuple[BudgetGateDecision, dict | None]:
        try:
            payload = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return BudgetGateDecision(False, "REQUEST_BODY_INVALID"), None
        expected_model = self.budget.wire_model or self.budget.canonical_model
        if not isinstance(payload, dict) or payload.get("model") != expected_model:
            return BudgetGateDecision(False, "MODEL_IDENTITY_MISMATCH"), None
        if self._contains_multimodal(payload):
            return BudgetGateDecision(False, "UNSUPPORTED_MULTIMODAL_REQUEST"), None
        output_tokens = payload.get("max_completion_tokens", payload.get("max_tokens"))
        if type(output_tokens) is not int or output_tokens <= 0:
            return BudgetGateDecision(False, "OUTPUT_TOKEN_BOUND_MISSING"), None
        if output_tokens > self.budget.max_output_tokens:
            return BudgetGateDecision(False, "OUTPUT_TOKEN_BOUND_EXCEEDED"), None
        input_tokens = len(body)
        request_cost = (
            Decimal(input_tokens) * self.budget.prompt_price_per_token
            + Decimal(output_tokens) * self.budget.output_price_per_token
            + self.budget.additional_cost_per_request
        )
        if not request_cost.is_finite() or request_cost <= 0:
            return BudgetGateDecision(False, "VERIFIED_PRICE_INVALID"), None

        async with self._lock:
            if self.durable_reserver is not None:
                try:
                    durable = await asyncio.to_thread(
                        self.durable_reserver,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        amount_usd=request_cost,
                    )
                except Exception:
                    durable = None
                if durable is None:
                    return BudgetGateDecision(False, "DURABLE_STAGE_BUDGET_UNAVAILABLE"), None
                allowed, reason, request_number, used_input, used_output, used_cost = durable
                if not allowed:
                    return BudgetGateDecision(
                        False, reason, None, used_input, used_output, used_cost
                    ), None
                self._requests = max(self._requests, request_number or 0)
                self._input_tokens = used_input
                self._output_tokens = used_output
                self._cost = used_cost
                return (
                    BudgetGateDecision(
                        True, reason, request_number, used_input, used_output, used_cost
                    ),
                    payload,
                )
            request_number = self._requests + 1
            if request_number > self.budget.max_requests:
                return BudgetGateDecision(False, "REQUEST_COUNT_LIMIT_EXCEEDED"), None
            if self._input_tokens + input_tokens > self.budget.max_input_tokens:
                return BudgetGateDecision(False, "INPUT_TOKEN_LIMIT_EXCEEDED"), None
            if self._output_tokens + output_tokens > self.budget.max_output_tokens:
                return BudgetGateDecision(False, "OUTPUT_TOKEN_LIMIT_EXCEEDED"), None
            if self._cost + request_cost > self.budget.max_cost_usd:
                return BudgetGateDecision(False, "USD_LIMIT_EXCEEDED"), None
            # Commit the conservative reservation while holding one lock and
            # before the caller can invoke the transport.
            self._requests = request_number
            self._input_tokens += input_tokens
            self._output_tokens += output_tokens
            self._cost += request_cost
            return (
                BudgetGateDecision(
                    True,
                    "RESERVED_BEFORE_SEND",
                    request_number,
                    self._input_tokens,
                    self._output_tokens,
                    self._cost,
                ),
                payload,
            )

    async def forward(
        self,
        body: bytes,
        sender: Callable[[dict], Awaitable[bytes]],
    ) -> tuple[BudgetGateDecision, bytes | None]:
        decision, payload = await self.reserve_before_send(body)
        if not decision.allowed or payload is None:
            return decision, None
        try:
            async with asyncio.timeout(self.budget.timeout_seconds):
                response = await sender(payload)
        except TimeoutError:
            return BudgetGateDecision(False, "PROVIDER_REQUEST_TIMEOUT", decision.request_number,
                                      decision.reserved_input_tokens, decision.reserved_output_tokens,
                                      decision.reserved_cost_usd), None
        return decision, response

    @staticmethod
    def _contains_multimodal(value: object) -> bool:
        if isinstance(value, dict):
            if any(key in value for key in ("image_url", "input_audio", "audio_url", "video_url")):
                return True
            return any(OpenCodeBudgetGate._contains_multimodal(child) for child in value.values())
        if isinstance(value, list):
            return any(OpenCodeBudgetGate._contains_multimodal(child) for child in value)
        return False


def parse_decimal(value: Decimal | str | int | float) -> Decimal | None:
    """Normalize persisted verified price fields without accepting NaN/Infinity."""
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return result if result.is_finite() and result >= 0 else None
