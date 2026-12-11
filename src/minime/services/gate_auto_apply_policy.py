"""Explicit, fail-closed policy for deterministic single-option gate answers."""

from __future__ import annotations

from typing import Any


class GateAutoApplyPolicy:
    """Allow only validated Explore clarifications with no human authority involved."""

    POLICY_VERSION = "1"
    _ELIGIBLE_GATE_TYPES = frozenset({"explore_clarification"})

    @classmethod
    def option_to_apply(cls, payload: Any) -> str | None:
        if not isinstance(payload, dict):
            return None
        if payload.get("gate") not in cls._ELIGIBLE_GATE_TYPES:
            return None
        if (
            payload.get("deterministic") is not True
            or payload.get("requires_human_authorization") is not False
            or payload.get("requires_free_text") is not False
        ):
            return None
        options = payload.get("options")
        if not isinstance(options, list) or len(options) != 1:
            return None
        option = options[0]
        recommendation = payload.get("recommended_answer")
        if (
            not isinstance(option, str)
            or not option.strip()
            or not isinstance(recommendation, str)
            or recommendation.strip() != option.strip()
        ):
            return None
        return option.strip()
