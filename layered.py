"""
Layered flow analysis for the Self-Development Organism system (increment 0015).

Features are end-to-end flows, not isolated files. A user-visible symptom may
originate in the UI layer (layout, copy, empty/loading/error/success states),
the client layer (data fetching, local state, retries, error rendering), the
service layer (route contract, validation, business rules, persistence,
background jobs), or in a *mismatch* between those layers (schema drift,
status-code mismatch, field-naming drift, stale assumptions).

This module can:
  * classify a detected issue as UI-only, service-only, or cross-layer
    (``classify_scope``) from file-path and text evidence, and
  * build prompts that name the concrete artifact (view/component,
    route/contract, error path) and the next state that must be verified
    (``make_ui_prompt``, ``make_client_service_prompt``,
    ``make_cross_layer_prompt``, ``build_layered_prompt``).

Cross-layer issues are only "done" once both caller (client) and callee
(service) behavior have been verified, so the cross-layer prompt encodes that
dual-verification requirement in its acceptance criteria.

See principles: UIX, CSV, DTL, NSF.
"""

import re
from enum import Enum
from typing import List, Optional, Set

from models import Perspective, Priority, Prompt


class Layer(Enum):
    """The three layers of an end-to-end feature flow."""
    UI = "ui"
    CLIENT = "client"
    SERVICE = "service"


class LayerScope(Enum):
    """Where an issue lives across the client-service boundary."""
    UI_ONLY = "ui-only"
    SERVICE_ONLY = "service-only"
    CROSS_LAYER = "cross-layer"
    UNKNOWN = "unknown"


# ---- Evidence signals -------------------------------------------------------
# Path components (directory or file-name fragments) and free-text keywords
# that hint at which layer an artifact belongs to. Matching is case-insensitive
# and substring-based, so "services/" and "UserService.py" both hit SERVICE.

_UI_PATH_HINTS = (
    "component", "components", "pages", "page", "views", "view", "ui",
    "screens", "screen", "widgets", "templates", "layouts",
)
_UI_EXT_HINTS = (".jsx", ".tsx", ".vue", ".svelte", ".html", ".css", ".scss")
_CLIENT_PATH_HINTS = (
    "client", "hooks", "store", "stores", "redux", "state", "frontend",
)
_SERVICE_PATH_HINTS = (
    "services", "service", "server", "api", "routes", "route", "controllers",
    "controller", "handlers", "handler", "repositories", "repository", "db",
    "database", "migrations", "migration", "jobs", "workers", "backend",
    "models", "schema", "schemas",
)

_UI_TEXT_HINTS = (
    "layout", "copy", "responsive", "accessibility", "a11y", "aria",
    "empty state", "loading", "spinner", "button", "modal", "screen", "view",
    "component", "render", "css", "style", "focus", "keyboard", "tooltip",
    "placeholder", "success state", "error state",
)
_CLIENT_TEXT_HINTS = (
    "fetch", "request", "retry", "retries", "optimistic", "cache", "caching",
    "useeffect", "usequery", "usestate", "axios", "network", "debounce",
    "polling", "local state", "client",
)
_SERVICE_TEXT_HINTS = (
    "endpoint", "route", "controller", "validation", "business rule",
    "persistence", "persist", "database", "migration", "dto", "background job",
    "queue", "worker", "api contract", "status code", "server", "schema",
)

# Boundary-mismatch phrases force a cross-layer classification: the defect is
# in the *agreement* between layers, so both sides must be inspected.
_BOUNDARY_TEXT_HINTS = (
    "schema drift", "status-code mismatch", "status code mismatch",
    "field naming", "field-naming", "contract mismatch", "stale assumption",
    "boundary mismatch", "mismatch between", "type mismatch", "payload mismatch",
)


def _norm(text: Optional[str]) -> str:
    return (text or "").lower()


def _path_hits(path: str, hints) -> bool:
    # Split the path into components so "state" matches "src/state/foo.py"
    # but not "src/mystateful.py".
    parts = re.split(r"[\\/]", path)
    tokens = set()
    for part in parts:
        tokens.add(part)
        tokens.update(re.split(r"[._\-]", part))
    return any(hint in tokens for hint in hints)


def _text_hits(text: str, hints) -> bool:
    return any(hint in text for hint in hints)


def has_boundary_signal(text: Optional[str]) -> bool:
    """True when *text* describes a boundary mismatch between layers."""
    return _text_hits(_norm(text), _BOUNDARY_TEXT_HINTS)


def detect_layers(file_path: Optional[str] = None,
                  text: Optional[str] = None) -> Set[Layer]:
    """Return the set of layers implicated by *file_path* and *text* evidence."""
    path = _norm(file_path)
    body = _norm(text)
    layers: Set[Layer] = set()

    if path:
        if _path_hits(path, _UI_PATH_HINTS) or any(path.endswith(e) for e in _UI_EXT_HINTS):
            layers.add(Layer.UI)
        if _path_hits(path, _CLIENT_PATH_HINTS):
            layers.add(Layer.CLIENT)
        if _path_hits(path, _SERVICE_PATH_HINTS):
            layers.add(Layer.SERVICE)

    if body:
        if _text_hits(body, _UI_TEXT_HINTS):
            layers.add(Layer.UI)
        if _text_hits(body, _CLIENT_TEXT_HINTS):
            layers.add(Layer.CLIENT)
        if _text_hits(body, _SERVICE_TEXT_HINTS):
            layers.add(Layer.SERVICE)

    return layers


def classify_scope(file_path: Optional[str] = None,
                   text: Optional[str] = None) -> LayerScope:
    """Classify an issue as UI-only, service-only, or cross-layer (AC1).

    A boundary-mismatch phrase (e.g. "schema drift") always yields
    ``CROSS_LAYER`` because the defect lives in the agreement between layers.
    Otherwise the scope follows which layers the evidence touches: only UI ->
    UI-only, only client/service -> service-only, both -> cross-layer. When no
    layer signal is present the scope is ``UNKNOWN`` (collect more evidence).
    """
    if has_boundary_signal(text):
        return LayerScope.CROSS_LAYER

    layers = detect_layers(file_path, text)
    has_ui = Layer.UI in layers
    has_backend = Layer.CLIENT in layers or Layer.SERVICE in layers

    if has_ui and has_backend:
        return LayerScope.CROSS_LAYER
    if has_ui:
        return LayerScope.UI_ONLY
    if has_backend:
        return LayerScope.SERVICE_ONLY
    return LayerScope.UNKNOWN


# ---- Prompt factories -------------------------------------------------------

def make_ui_prompt(
    title: str,
    component: str,
    state_transition: str,
    perspective: Perspective = Perspective.USER,
    priority: Priority = Priority.MEDIUM,
    file_path: Optional[str] = None,
    line_number: Optional[int] = None,
    tags: Optional[List[str]] = None,
) -> Prompt:
    """Build a UI-layer prompt (AC2).

    Names the affected *component* (view/component) and the *state_transition*
    that must be verified — empty/loading/error/success — so the prompt zooms
    to a concrete screen and observable next state rather than a vague
    "improve UX" request.
    """
    return Prompt(
        perspective=perspective,
        priority=priority,
        title=title,
        description=(
            f"UI issue in {component}: verify the '{state_transition}' state "
            "transition (check layout, copy, responsiveness, accessibility, "
            "and the empty/loading/error/success states)."
        ),
        file_path=file_path,
        line_number=line_number,
        evaluative_evidence=(
            f"{component} does not correctly handle the '{state_transition}' "
            "state transition"
        ),
        directive_evidence=(
            f"Inspect {component} and correct how it renders the "
            f"'{state_transition}' transition"
        ),
        expected_next_state=(
            f"{component} renders correctly through the '{state_transition}' "
            "transition across empty/loading/error/success states"
        ),
        acceptance_criteria=[
            f"Confirm {component} handles the '{state_transition}' transition",
            "Verify empty, loading, error, and success states render correctly",
            "Check layout, copy, responsiveness, and accessibility",
        ],
        tags=(tags or []) + ["ui", LayerScope.UI_ONLY.value],
        reason=f"UI-only issue in {component} ({state_transition})",
    )


def make_client_service_prompt(
    title: str,
    route: str,
    contract: Optional[str] = None,
    error_path: Optional[str] = None,
    perspective: Perspective = Perspective.DEBUG,
    priority: Priority = Priority.MEDIUM,
    file_path: Optional[str] = None,
    line_number: Optional[int] = None,
    tags: Optional[List[str]] = None,
) -> Prompt:
    """Build a client-service prompt (AC3).

    Names the *route* and at least one of the *contract* (request/response
    shape, DTO, schema) or *error_path* (status code / failure mode) to
    inspect, so the prompt points at a concrete boundary rather than a whole
    subsystem.
    """
    focus_bits = []
    if contract:
        focus_bits.append(f"contract '{contract}'")
    if error_path:
        focus_bits.append(f"error path '{error_path}'")
    if not focus_bits:
        focus_bits.append("request/response contract and error path")
    focus = " and ".join(focus_bits)

    criteria = [f"Inspect the {route} route and its {focus}"]
    if contract:
        criteria.append(
            f"Confirm request/response shapes match the '{contract}' contract"
        )
    if error_path:
        criteria.append(
            f"Confirm the '{error_path}' failure is handled with the right "
            "status code and message"
        )

    return Prompt(
        perspective=perspective,
        priority=priority,
        title=title,
        description=(
            f"Client-service issue on route {route}: inspect the {focus}."
        ),
        file_path=file_path,
        line_number=line_number,
        evaluative_evidence=(
            f"Route {route} disagrees with its {focus}"
        ),
        directive_evidence=(
            f"Inspect the {route} route and align the {focus}"
        ),
        expected_next_state=(
            f"Route {route} returns the expected shape and status code for "
            "the affected case"
        ),
        acceptance_criteria=criteria,
        tags=(tags or []) + ["client-service", LayerScope.SERVICE_ONLY.value],
        reason=f"Service-only issue on route {route}",
    )


def make_cross_layer_prompt(
    title: str,
    component: str,
    route: str,
    perspective: Perspective = Perspective.DEBUG,
    priority: Priority = Priority.HIGH,
    file_path: Optional[str] = None,
    line_number: Optional[int] = None,
    tags: Optional[List[str]] = None,
) -> Prompt:
    """Build a cross-layer prompt (AC4).

    A cross-layer issue spans a UI *component* (the caller/callee's client
    side) and a service *route* (the callee). It is only "done" once BOTH the
    caller (client) and callee (service) behavior have been verified to agree,
    so that requirement is encoded in the acceptance criteria and the expected
    next state.
    """
    return Prompt(
        perspective=perspective,
        priority=priority,
        title=title,
        description=(
            f"Cross-layer issue: {component} (client) <-> {route} (service). "
            "Inspect both caller and callee for schema drift, status-code "
            "mismatch, and field-naming drift before deciding scope."
        ),
        file_path=file_path,
        line_number=line_number,
        evaluative_evidence=(
            f"Symptom in {component} may originate in {component} (client) or "
            f"{route} (service) — the two do not observably agree"
        ),
        directive_evidence=(
            f"Inspect both {component} (caller) and {route} (callee); compare "
            "the client's assumptions against the service contract"
        ),
        expected_next_state=(
            f"Both {component} (client) and {route} (service) observably agree "
            "on the contract for this flow"
        ),
        acceptance_criteria=[
            f"Verify caller (client) behavior in {component}",
            f"Verify callee (service) behavior for route {route}",
            "Check for schema drift, status-code mismatch, and field-naming "
            "drift across the boundary",
            "Do NOT mark complete until both caller and callee are verified to "
            "agree",
        ],
        tags=(tags or []) + [LayerScope.CROSS_LAYER.value],
        reason=f"Cross-layer issue spanning {component} and {route}",
    )


def build_layered_prompt(
    title: str,
    file_path: Optional[str] = None,
    text: Optional[str] = None,
    component: Optional[str] = None,
    route: Optional[str] = None,
    state_transition: str = "loading/error/success",
    contract: Optional[str] = None,
    error_path: Optional[str] = None,
    perspective: Perspective = Perspective.DEBUG,
    priority: Optional[Priority] = None,
    line_number: Optional[int] = None,
    tags: Optional[List[str]] = None,
) -> Prompt:
    """Classify an issue's layer scope and build the matching prompt (AC1-4).

    Dispatches to :func:`make_ui_prompt`, :func:`make_client_service_prompt`,
    or :func:`make_cross_layer_prompt` based on :func:`classify_scope`. When the
    scope is ``UNKNOWN`` the returned prompt is tagged ``layer:unknown`` so the
    caller can decide to collect more evidence rather than guess a layer.

    The concrete artifacts (*component*, *route*) fall back to *file_path* when
    not supplied, so a bare (file, text) pair still yields a layer-tagged prompt.
    """
    scope = classify_scope(file_path, text)
    component = component or file_path or "the affected view"
    route = route or file_path or "the affected route"

    if scope is LayerScope.UI_ONLY:
        return make_ui_prompt(
            title=title,
            component=component,
            state_transition=state_transition,
            perspective=perspective,
            priority=priority or Priority.MEDIUM,
            file_path=file_path,
            line_number=line_number,
            tags=tags,
        )
    if scope is LayerScope.SERVICE_ONLY:
        return make_client_service_prompt(
            title=title,
            route=route,
            contract=contract,
            error_path=error_path,
            perspective=perspective,
            priority=priority or Priority.MEDIUM,
            file_path=file_path,
            line_number=line_number,
            tags=tags,
        )
    if scope is LayerScope.CROSS_LAYER:
        return make_cross_layer_prompt(
            title=title,
            component=component,
            route=route,
            perspective=perspective,
            priority=priority or Priority.HIGH,
            file_path=file_path,
            line_number=line_number,
            tags=tags,
        )

    # UNKNOWN — not enough evidence to place the issue on a layer.
    return Prompt(
        perspective=perspective,
        priority=priority or Priority.INFO,
        title=title,
        description=(
            f"Could not determine the layer for '{title}'. Collect evidence "
            "(affected view/component, route, or error path) before deciding "
            "whether this is a UI, client, or service issue."
        ),
        file_path=file_path,
        line_number=line_number,
        evaluative_evidence="No UI, client, or service signal in the evidence",
        directive_evidence=(
            "Identify the affected view/component, route/contract, or error "
            "path so the issue can be placed on a layer"
        ),
        expected_next_state=(
            "The issue is classified as UI-only, service-only, or cross-layer"
        ),
        acceptance_criteria=[
            "Collect the affected view/component, route, or error path",
        ],
        tags=(tags or []) + ["layer:unknown"],
        reason="Layer scope could not be determined from available evidence",
    )
