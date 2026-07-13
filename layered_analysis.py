"""
Layered UI and Client-Service analysis (increment 0015, R15).

Selfdev analyzes user-facing features as end-to-end flows, not isolated
files. A single symptom may live in the UI layer, in client-side network
behaviour, in the service layer, or in a mismatch across the client-service
boundary. This module classifies an issue into one of those layers and
builds prompts that name the concrete artifact and the next observable state
each layer must verify.

Acceptance criteria satisfied here:
- AC1: ``classify_layer`` decides UI-only / service-only / cross-layer.
- AC2: ``make_ui_prompt`` names the affected view/component and the state
  transition to verify.
- AC3: ``make_client_service_prompt`` names the route, contract, or error
  path to inspect.
- AC4: ``make_cross_layer_prompt`` is not complete until BOTH caller and
  callee behaviour are verified.

Related principles: UIX, CSV, DTL, NSF.
"""

import re
from enum import Enum
from typing import List, Optional

from models import Prompt, Perspective, Priority


class Layer(Enum):
    """The layer an issue lives in (increment 0015, AC1)."""
    UI = "ui"
    SERVICE = "service"
    CROSS_LAYER = "cross-layer"


# Keyword signals used to classify an issue. UI and client keywords point at
# the frontend; service keywords point at the backend. When both a frontend
# signal and a service signal appear, the issue spans the client-service
# boundary and is treated as cross-layer.
_UI_SIGNALS = (
    "ui", "view", "screen", "page", "component", "layout", "css", "style",
    "button", "modal", "form", "render", "accessibility", "aria",
    "responsive", "empty state", "loading state", "error state",
    "success state", "copy", "label", "spinner", "placeholder",
)
_CLIENT_SIGNALS = (
    "fetch", "request", "axios", "xhr", "retry", "optimistic", "usestate",
    "useeffect", "client state", "network", "polling", "debounce",
)
_SERVICE_SIGNALS = (
    "route", "endpoint", "controller", "handler", "api", "contract",
    "validation", "schema", "migration", "database", "persistence",
    "dto", "status code", "backend", "sql", "business rule",
    "background job", "server", "payload",
)


def _first_match(text: str, signals) -> Optional[str]:
    """Return the first signal that appears in *text* as a whole word.

    Word boundaries stop short tokens (e.g. ``ui``) from matching inside
    unrelated words (e.g. ``build``).
    """
    for sig in signals:
        if re.search(r"\b" + re.escape(sig) + r"\b", text):
            return sig
    return None


def classify_layer(issue_text: str, file_path: Optional[str] = None) -> Layer:
    """Classify an issue as UI-only, service-only, or cross-layer (AC1).

    Combines the issue description with an optional *file_path*. A frontend
    signal (UI or client) together with a service signal means the issue
    crosses the client-service boundary. When only one side fires, that side
    wins. When nothing matches, the symptom is assumed user-facing and
    defaults to the UI layer.
    """
    haystack = (issue_text or "").lower()
    if file_path:
        haystack += " " + file_path.lower()

    frontend = bool(
        _first_match(haystack, _UI_SIGNALS)
        or _first_match(haystack, _CLIENT_SIGNALS)
    )
    service = bool(_first_match(haystack, _SERVICE_SIGNALS))

    if frontend and service:
        return Layer.CROSS_LAYER
    if service:
        return Layer.SERVICE
    return Layer.UI


def make_ui_prompt(
    view: str,
    state_transition: str,
    description: Optional[str] = None,
    *,
    file_path: Optional[str] = None,
    priority: Priority = Priority.MEDIUM,
) -> Prompt:
    """Build a UI-layer prompt (AC2).

    Names the affected *view*/component and the *state_transition* that must
    be verified, and links the change to the next observable UI state.
    """
    return Prompt(
        perspective=Perspective.USER,
        priority=priority,
        title=f"Verify UI state in {view}",
        description=(
            description
            or f"Verify the '{state_transition}' state transition in {view}."
        ),
        file_path=file_path,
        evaluative_evidence=(
            f"UI issue in {view}; the '{state_transition}' transition is "
            "unverified"
        ),
        directive_evidence=(
            f"Inspect {view} and drive the '{state_transition}' transition"
        ),
        expected_next_state=(
            f"{view} renders the expected result after the "
            f"'{state_transition}' transition"
        ),
        acceptance_criteria=[
            f"Confirm {view} handles the '{state_transition}' transition",
            "Check empty, loading, error, and success states",
        ],
        tags=["layered", "ui"],
        reason=f"Issue classified as UI-only in {view}",
    )


def make_client_service_prompt(
    route: str,
    contract: Optional[str] = None,
    error_path: Optional[str] = None,
    description: Optional[str] = None,
    *,
    file_path: Optional[str] = None,
    priority: Priority = Priority.MEDIUM,
) -> Prompt:
    """Build a client-service (boundary) prompt (AC3).

    Names the *route* and the *contract* or *error_path* to inspect so the
    prompt points at a concrete request/response shape rather than a vague
    "check the API" request.
    """
    focus = contract or error_path or "the response contract"
    return Prompt(
        perspective=Perspective.SYSTEM,
        priority=priority,
        title=f"Verify contract for {route}",
        description=description or f"Inspect {route} and {focus}.",
        file_path=file_path,
        evaluative_evidence=(
            f"Client-service issue on route {route}; {focus} may be wrong"
        ),
        directive_evidence=f"Inspect the {route} handler and {focus}",
        expected_next_state=(
            f"{route} returns the agreed contract and the error path is "
            "handled"
        ),
        acceptance_criteria=[
            f"Verify request/response shape for {route}",
            f"Check the error path: {error_path or 'non-2xx responses'}",
        ],
        tags=["layered", "client-service"],
        reason=f"Issue classified as service/boundary on route {route}",
    )


def make_cross_layer_prompt(
    view: str,
    route: str,
    state_transition: Optional[str] = None,
    contract: Optional[str] = None,
    *,
    file_path: Optional[str] = None,
    priority: Priority = Priority.HIGH,
) -> Prompt:
    """Build a cross-layer prompt (AC4).

    A cross-layer issue is not complete until BOTH the caller (UI/client) and
    the callee (service) behaviour are verified. That requirement is encoded
    explicitly in the acceptance criteria so an agent cannot close the issue
    after fixing only one side.
    """
    transition = state_transition or "the affected state transition"
    return Prompt(
        perspective=Perspective.USER,
        priority=priority,
        title=f"Cross-layer: {view} <-> {route}",
        description=(
            f"Symptom in {view} may originate in {route}. Verify both the "
            "caller and the callee before closing."
        ),
        file_path=file_path,
        evaluative_evidence=(
            f"UI symptom in {view} paired with service route {route}"
        ),
        directive_evidence=(
            f"Trace {view}'s '{transition}' through the call to {route} and "
            "back"
        ),
        expected_next_state=(
            f"{view} shows the correct result AND {route} returns the agreed "
            f"contract{f' ({contract})' if contract else ''}"
        ),
        acceptance_criteria=[
            f"Caller verified: {view} handles the '{transition}' and renders "
            "success and error states correctly",
            f"Callee verified: {route} returns the agreed contract and "
            "status codes",
            "Cross-layer issue is complete ONLY when BOTH caller and callee "
            "are verified",
        ],
        tags=["layered", "cross-layer"],
        reason="Issue spans the client-service boundary (cross-layer)",
    )


def build_layered_prompt(
    issue_text: str,
    *,
    view: Optional[str] = None,
    route: Optional[str] = None,
    state_transition: Optional[str] = None,
    contract: Optional[str] = None,
    error_path: Optional[str] = None,
    file_path: Optional[str] = None,
) -> Prompt:
    """Classify *issue_text* and dispatch to the matching layer builder.

    This is the single entry point the rest of the system uses: it first
    decides the layer (AC1) and then produces a prompt whose evidence and
    acceptance criteria are shaped for that layer (AC2-AC4).
    """
    layer = classify_layer(issue_text, file_path)
    if layer is Layer.UI:
        return make_ui_prompt(
            view or file_path or "the affected view",
            state_transition or "the affected state transition",
            description=issue_text,
            file_path=file_path,
        )
    if layer is Layer.SERVICE:
        return make_client_service_prompt(
            route or file_path or "the affected route",
            contract=contract,
            error_path=error_path,
            description=issue_text,
            file_path=file_path,
        )
    return make_cross_layer_prompt(
        view or file_path or "the affected view",
        route or "the affected route",
        state_transition=state_transition,
        contract=contract,
        file_path=file_path,
    )
