"""
Layered feature analysis for the Self-Development Organism system
(increment 0015).

Selfdev analyzes features as end-to-end flows rather than isolated files. A
user-facing issue may originate in one of several layers, or in the mismatch
between them:

- **UI layer**: layout, copy, responsiveness, accessibility, and the
  empty / loading / success / validation-error / system-error states.
- **client layer**: data fetching, local state, optimistic updates, retries,
  and how backend failures are rendered.
- **service layer**: API contract, validation, business rules, persistence,
  and background jobs.
- **cross-layer boundary**: schema drift, status-code mismatch, field-naming
  drift, and stale client assumptions about the service.

This module classifies an artifact (file path plus optional evidence text)
into a :class:`Layer` and builds prompts that carry the layer-specific
verification each related principle (UIX, CSV, DTL, NSF) requires. Prompts are
plain :class:`~models.Prompt` instances so they flow through the existing
formatter and fitness machinery unchanged.
"""

import re
from enum import Enum
from typing import List, Optional

from models import Perspective, Priority, Prompt


class Layer(Enum):
    """The layer a feature issue originates in.

    ``CROSS`` marks an issue that spans the client-service boundary — it is not
    considered resolved until behaviour on *both* sides is verified (see
    principle CSV and increment 0015 AC4).
    """

    UI = "ui"
    CLIENT = "client"
    SERVICE = "service"
    CROSS = "cross"
    UNKNOWN = "unknown"


# ---- Classification heuristics -------------------------------------------

# File suffixes / path segments that mark front-of-glass UI artifacts.
_UI_SUFFIXES = (".jsx", ".tsx", ".vue", ".svelte", ".html", ".css", ".scss", ".less")
_UI_PATH_SEGMENTS = ("components", "component", "pages", "views", "ui", "templates", "styles")
_UI_KEYWORDS = (
    "component", "render", "layout", "css", "aria", "accessibility",
    "button", "modal", "screen", "viewport", "responsive", "empty state",
    "loading state", "error state", "success state", "copy",
)

# Client layer: data fetching / local state / network behaviour on the caller.
_CLIENT_PATH_SEGMENTS = ("client", "hooks", "store", "state", "redux", "api-client")
_CLIENT_KEYWORDS = (
    "fetch(", "axios", "xmlhttprequest", "usequery", "usemutation", "useeffect",
    "api call", "request(", "retry", "optimistic", "dispatch", "reducer",
    "loading spinner", "abortcontroller",
)

# Service layer: API contract / validation / persistence on the callee.
_SERVICE_PATH_SEGMENTS = (
    "api", "routes", "route", "controllers", "controller", "server",
    "services", "service", "handlers", "handler", "models", "migrations", "db",
)
_SERVICE_KEYWORDS = (
    "endpoint", "@app.route", "@router", "sql", "insert into", "update table",
    "validate", "validation", "persistence", "migration", "dto", "controller",
    "background job", "queue", "serializer", "database",
)

# Boundary-mismatch signals: the issue is explicitly about the client and the
# service disagreeing, so it is cross-layer no matter where it was spotted.
_MISMATCH_KEYWORDS = (
    "mismatch", "schema drift", "status code", "status-code", "field naming",
    "field-naming", "naming drift", "contract", "stale assumption",
    "stale client", "drift", "does not match", "doesn't match", "out of sync",
)


def _matches(haystack: str, needles) -> bool:
    return any(n in haystack for n in needles)


def _ui_signal(path: str, text: str) -> bool:
    if path.endswith(_UI_SUFFIXES):
        return True
    segments = re.split(r"[\\/]", path.lower())
    if _matches_segment(segments, _UI_PATH_SEGMENTS):
        return True
    return _matches(text, _UI_KEYWORDS)


def _client_signal(path: str, text: str) -> bool:
    segments = re.split(r"[\\/]", path.lower())
    if _matches_segment(segments, _CLIENT_PATH_SEGMENTS):
        return True
    return _matches(text, _CLIENT_KEYWORDS)


def _service_signal(path: str, text: str) -> bool:
    segments = re.split(r"[\\/]", path.lower())
    if _matches_segment(segments, _SERVICE_PATH_SEGMENTS):
        return True
    return _matches(text, _SERVICE_KEYWORDS)


def _mismatch_signal(text: str) -> bool:
    return _matches(text, _MISMATCH_KEYWORDS)


def _matches_segment(segments: List[str], needles) -> bool:
    """True when any path segment equals one of *needles* (exact segment match,
    so ``service`` matches ``services/`` but not ``microservice_notes.py``)."""
    seg_set = set(segments)
    if any(n in seg_set for n in needles):
        return True
    # Also match a segment stem, e.g. ``user_service.py`` -> ``user_service``.
    stems = {s.rsplit(".", 1)[0] for s in segments}
    return any(
        stem == n or stem.endswith("_" + n) or stem.startswith(n + "_")
        for stem in stems for n in needles
    )


def classify_layer(file_path: Optional[str] = None, text: str = "") -> Layer:
    """Classify an issue into a :class:`Layer` from its file path and evidence.

    Increment 0015 AC1: distinguishes UI-only, client-only, service-only, and
    cross-layer issues. An issue is ``CROSS`` when it carries an explicit
    boundary-mismatch signal, or when it shows both a front-end (UI or client)
    signal *and* a service signal — those cannot be verified from one side
    alone.
    """
    path = (file_path or "").strip()
    body = (text or "").lower()

    ui = _ui_signal(path, body)
    client = _client_signal(path, body)
    service = _service_signal(path, body)
    frontend = ui or client

    if _mismatch_signal(body) or (frontend and service):
        return Layer.CROSS
    if ui:
        return Layer.UI
    if client:
        return Layer.CLIENT
    if service:
        return Layer.SERVICE
    return Layer.UNKNOWN


# ---- Layer-aware prompt factories ----------------------------------------

# The state transitions the UI must be verified across (principle UIX).
UI_STATES = ["empty", "loading", "success", "validation-error", "system-error"]


def make_ui_prompt(
    component: str,
    state_transition: str,
    symptom: str,
    *,
    perspective: "Perspective" = Perspective.USER,
    priority: "Priority" = Priority.MEDIUM,
    file_path: Optional[str] = None,
    line_number: Optional[int] = None,
    extra_criteria: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
) -> "Prompt":
    """Build a UI-layer prompt (increment 0015 AC2).

    The prompt names both the affected *component*/view and the
    *state_transition* that must be verified, so the fix is checked against a
    concrete on-screen state rather than a vague "improve UX" request.
    """
    description = (
        f"UI issue in {component}: {symptom}. Verify the "
        f"'{state_transition}' state transition renders correctly."
    )
    criteria = [
        f"Reproduce '{symptom}' on {component}",
        f"Verify the '{state_transition}' state transition on {component}",
        "Confirm empty, loading, success, and error states all render",
    ]
    if extra_criteria:
        criteria.extend(extra_criteria)
    return Prompt(
        perspective=perspective,
        priority=priority,
        title=f"UI [{component}]: {symptom}",
        description=description,
        file_path=file_path,
        line_number=line_number,
        evaluative_evidence=f"{component} shows: {symptom}",
        directive_evidence=(
            f"Inspect {component} and drive the '{state_transition}' transition"
        ),
        expected_next_state=(
            f"{component} renders correctly through the '{state_transition}' "
            "transition across empty/loading/success/error states"
        ),
        acceptance_criteria=criteria,
        tags=(tags or []) + [Layer.UI.value],
        reason=f"Issue classified as UI-layer, affecting {component}",
    )


def make_client_service_prompt(
    symptom: str,
    *,
    route: Optional[str] = None,
    contract: Optional[str] = None,
    error_path: Optional[str] = None,
    perspective: "Perspective" = Perspective.DEBUG,
    priority: "Priority" = Priority.MEDIUM,
    file_path: Optional[str] = None,
    line_number: Optional[int] = None,
    extra_criteria: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
) -> "Prompt":
    """Build a client-service prompt (increment 0015 AC3).

    At least one of *route*, *contract*, or *error_path* must be supplied so the
    prompt names the exact integration point to inspect (principle CSV). Raises
    ``ValueError`` if none is given — a client-service prompt with no boundary
    reference is not actionable.
    """
    if not any((route, contract, error_path)):
        raise ValueError(
            "make_client_service_prompt requires at least one of "
            "route, contract, or error_path to name the boundary to inspect"
        )

    targets = []
    if route:
        targets.append(f"route {route}")
    if contract:
        targets.append(f"contract {contract}")
    if error_path:
        targets.append(f"error path {error_path}")
    target_str = ", ".join(targets)

    criteria = [
        f"Inspect the {target_str}",
        "Verify request/response shapes and status codes agree",
        "Verify error handling and retries on the client match the service",
    ]
    if extra_criteria:
        criteria.extend(extra_criteria)

    return Prompt(
        perspective=perspective,
        priority=priority,
        title=f"Client-Service: {symptom}",
        description=(
            f"Client-service issue: {symptom}. Inspect the {target_str}."
        ),
        file_path=file_path,
        line_number=line_number,
        evaluative_evidence=f"{symptom} observed at {target_str}",
        directive_evidence=f"Check both caller and callee behaviour at the {target_str}",
        expected_next_state=(
            f"Client and service agree at the {target_str} "
            "(matching shapes, status codes, and error handling)"
        ),
        acceptance_criteria=criteria,
        tags=(tags or []) + [Layer.SERVICE.value],
        reason=f"Issue references a client-service boundary: {target_str}",
    )


def make_cross_layer_prompt(
    symptom: str,
    caller: str,
    callee: str,
    *,
    perspective: "Perspective" = Perspective.DEBUG,
    priority: "Priority" = Priority.HIGH,
    file_path: Optional[str] = None,
    line_number: Optional[int] = None,
    extra_criteria: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
) -> "Prompt":
    """Build a cross-layer prompt (increment 0015 AC4).

    A cross-layer issue is *not* considered complete until behaviour on both
    the *caller* and the *callee* is verified. The acceptance criteria encode
    that both-sides requirement explicitly so an agent cannot close the issue
    after fixing only one half of the boundary.
    """
    criteria = [
        f"Verify caller behaviour: {caller}",
        f"Verify callee behaviour: {callee}",
        f"Confirm {caller} and {callee} agree before marking done",
    ]
    if extra_criteria:
        criteria.extend(extra_criteria)

    return Prompt(
        perspective=perspective,
        priority=priority,
        title=f"Cross-layer: {symptom}",
        description=(
            f"Cross-layer issue spanning {caller} (caller) and {callee} "
            f"(callee): {symptom}. Both sides must be verified."
        ),
        file_path=file_path,
        line_number=line_number,
        evaluative_evidence=f"{symptom} spans {caller} and {callee}",
        directive_evidence=(
            f"Inspect and reconcile both {caller} and {callee}; a fix on one "
            "side alone is a no-op if the other still disagrees"
        ),
        expected_next_state=(
            f"Both {caller} (caller) and {callee} (callee) are verified and "
            "agree on shapes, status codes, and error handling"
        ),
        acceptance_criteria=criteria,
        tags=(tags or []) + ["cross-layer", Layer.CROSS.value],
        reason=(
            f"Issue spans the {caller}<->{callee} boundary; incomplete until "
            "both caller and callee are verified"
        ),
    )
