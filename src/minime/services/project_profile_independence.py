"""Shared guard for project profile admission, separate from runtime authorship."""

from collections.abc import Mapping

from minime.config import OPENCODE_DEEPSEEK_MODEL_ALIASES
from minime.domain.models import ProjectAgentProfile
from minime.services.model_identity_service import CanonicalModelRegistry

_registry = CanonicalModelRegistry()
_routing_suffixes = {"free", "exact", "nitro", "extended", "beta", "floor", "thinking"}


def _model_identity(profile: ProjectAgentProfile) -> tuple[str, str]:
    model_id = profile.model_id.strip().lower()
    agent = profile.agent_id.strip().lower()
    if agent == "opencode":
        model_id = OPENCODE_DEEPSEEK_MODEL_ALIASES.get(model_id, model_id)
    if agent in {"agy", "antigravity"}:
        base, _, effort = model_id.rpartition("-")
        if effort in {"low", "medium", "high", "xhigh", "max"}:
            model_id = base
    if model_id.startswith("openrouter/"):
        model_id = model_id.removeprefix("openrouter/")
    if model_id.startswith("~") and "/" in model_id:
        model_id = model_id.removeprefix("~")
    while model_id.rpartition(":")[2] in _routing_suffixes and ":" in model_id:
        model_id = model_id.rpartition(":")[0]
    if "/" in model_id:
        vendor, model = model_id.rsplit("/", 1)
        pinned = _registry.normalize(model_id)
        if pinned:
            family, _, name = pinned.canonical_name.partition(":")
            return family, name
        return vendor, model
    pinned = _registry.normalize(model_id)
    if pinned:
        family, _, name = pinned.canonical_name.partition(":")
        return family, name
    return "", model_id


def validate_independent_project_profiles(profiles: Mapping[str, ProjectAgentProfile]) -> None:
    """Reject the same underlying model, not the transport used to call it."""
    reviewer = profiles.get("independent_review")
    if reviewer is None:
        return
    reviewer_vendor, reviewer_model = _model_identity(reviewer)
    for role in ("thinking", "execution"):
        author = profiles.get(role)
        if author is None:
            continue
        author_vendor, author_model = _model_identity(author)
        if not reviewer_model or not author_model or (
            reviewer_model == author_model
            and (not reviewer_vendor or not author_vendor or reviewer_vendor == author_vendor)
        ):
            raise ValueError(
                f"Independent reviewer cannot be the configured {role} author: "
                f"use a model distinct from the {role} author"
            )
