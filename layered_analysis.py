"""
Layered UI and Client-Service analysis for the Self-Development Organism
(increment 0015, requirement R15).

Selfdev analyzes features as end-to-end flows, not isolated files. A
user-facing issue may live in the UI layer (layout/state rendering), the
client layer (data fetching, local state, retries, error rendering), the
service layer (API contract, validation, business rules, persistence), or a
mismatch across those boundaries.

This module classifies a detected issue by the layer(s) it touches and builds
prompts that:
  - identify whether the issue is UI-only, service-only, or cross-layer (AC1)
  - name the affected view/component and the state transition to verify (AC2)
  - name the route/contract/error path to inspect (AC3)
  - keep cross-layer issues open until BOTH caller (client) and callee
    (service) behaviour are verified (AC4)

Related principles:
  - UIX (how/UIX.md)  — UI state coverage: name the exact view/component + state
  - CSV (how/CSV.md)  — client-service contract integrity: name route/DTO/failure
  - DTL (how/DTL.md)  — detail fidelity: smallest useful unit of evidence
  - NSF (how/NSF.md)  — next-state feedback: what observable state proves the fix
"""

from enum import Enum
from pathlib import PurePosixPath
from typing import List, Optional, Sequence

from models import Perspective, Priority, Prompt


class Layer(Enum):
    """The layer of a feature flow an issue lives in."""
    UI = "ui"          # views, components, markup, styles
    CLIENT = "client"  # data fetching, local/global state, retries on the frontend
    SERVICE = "service"  # API contract, validation, business rules, persistence


# ---- Issue scope labels (AC1) ------------------------------------------------
UI_ONLY = "ui-only"
SERVICE_ONLY = "service-only"
CROSS_LAYER = "cross-layer"


# ---- Path-based classification heuristics ------------------------------------
# Frontend view / markup / style extensions are an unambiguous UI signal.
_UI_EXT_HINTS = {
    ".jsx", ".tsx", ".vue", ".svelte", ".html", ".htm",
    ".css", ".scss", ".sass", ".less",
}

_UI_DIR_HINTS = {
    "components", "component", "pages", "page", "views", "view",
    "ui", "screens", "screen", "widgets", "widget", "styles",
}
_CLIENT_DIR_HINTS = {
    "client", "hooks", "store", "stores", "state",
    "redux", "context", "queries", "mutations",
}
_SERVICE_DIR_HINTS = {
    "services", "service", "server", "api", "routes", "route",
    "controllers", "controller", "handlers", "handler",
    "models", "model", "repository", "repositories",
    "db", "database", "migrations", "backend", "domain",
}

# Filename hints are a weaker fallback; keep them specific to avoid collisions
# with unrelated names (e.g. "formatter").
_UI_NAME_HINTS = ("component", "view", "page", "screen", "modal", "widget")
_CLIENT_NAME_HINTS = ("client", "hook", "store", "fetcher", "http")
_SERVICE_NAME_HINTS = (
    "service", "controller", "route", "handler", "repository",
    "endpoint", "server",
)


def classify_layer(path: Optional[str]) -> Optional[Layer]:
    """Classify a single file *path* into a :class:`Layer`.

    Returns ``None`` when no confident signal is found — callers should then
    fall back to collecting more evidence rather than guessing a layer (DTL).
    """
    if not path:
        return None

    p = PurePosixPath(str(path).replace("\\", "/"))
    ext = p.suffix.lower()
    parts = {seg.lower() for seg in p.parts}
    stem = p.stem.lower()

    # Strongest signal: a frontend view/markup/style extension is always UI.
    if ext in _UI_EXT_HINTS:
        return Layer.UI

    # Directory hints, most-specific frontend layers before the service layer.
    if parts & _UI_DIR_HINTS:
        return Layer.UI
    if parts & _CLIENT_DIR_HINTS:
        return Layer.CLIENT
    if parts & _SERVICE_DIR_HINTS:
        return Layer.SERVICE

    # Filename hints as a last resort.
    if any(h in stem for h in _UI_NAME_HINTS):
        return Layer.UI
    if any(h in stem for h in _CLIENT_NAME_HINTS):
        return Layer.CLIENT
    if any(h in stem for h in _SERVICE_NAME_HINTS):
        return Layer.SERVICE

    return None


def classify_scope(layers: Sequence[Layer]) -> Optional[str]:
    """Reduce a set of touched *layers* to an issue scope label (AC1).

    - ``ui-only``     — only UI and/or client (frontend) layers are involved
    - ``service-only``— only the service (backend) layer is involved
    - ``cross-layer`` — the issue spans the client-service boundary

    Returns ``None`` when *layers* is empty (nothing to classify).
    """
    layer_set = set(layers)
    if not layer_set:
        return None
    has_service = Layer.SERVICE in layer_set
    has_frontend = bool(layer_set & {Layer.UI, Layer.CLIENT})
    if has_service and has_frontend:
        return CROSS_LAYER
    if has_service:
        return SERVICE_ONLY
    return UI_ONLY


def make_layered_prompt(
    perspective: Perspective,
    title: str,
    description: str,
    layers: Sequence[Layer],
    priority: Priority = Priority.MEDIUM,
    component: Optional[str] = None,
    state_transition: Optional[str] = None,
    route: Optional[str] = None,
    error_path: Optional[str] = None,
    file_path: Optional[str] = None,
    line_number: Optional[int] = None,
    evaluative_evidence: Optional[str] = None,
    directive_evidence: Optional[str] = None,
    acceptance_criteria: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
) -> Prompt:
    """Build a layer-aware prompt for an end-to-end flow issue (increment 0015).

    The generated prompt is tagged with its scope (``ui-only`` /
    ``service-only`` / ``cross-layer``) and each touched layer, and carries
    acceptance criteria that name the concrete artifact to verify per layer:

      - UI layers get a criterion naming the affected *component* and the
        *state_transition* that must be re-verified (AC2).
      - Client/service layers get a criterion naming the *route*/contract and
        *error_path* to inspect (AC3).
      - Cross-layer issues get an explicit criterion that the flow stays open
        until both the caller (client) and callee (service) are verified (AC4).
    """
    # Dedupe while preserving order.
    layer_list = list(dict.fromkeys(layers))
    if not layer_list:
        raise ValueError("make_layered_prompt requires at least one layer")

    scope = classify_scope(layer_list)
    criteria: List[str] = list(acceptance_criteria or [])
    verify_states: List[str] = []

    if Layer.UI in layer_list:
        comp = component or "the affected view/component"
        transition = state_transition or "empty → loading → success/error"
        criteria.append(
            f"UI: verify {comp} renders the '{transition}' state transition correctly"
        )
        verify_states.append(f"{comp} shows the correct '{transition}' states")

    if Layer.CLIENT in layer_list or Layer.SERVICE in layer_list:
        target = route or "the affected route/contract"
        path_hint = f" and the {error_path} error path" if error_path else ""
        criteria.append(
            f"Client-service: inspect {target}{path_hint} — confirm request/response "
            "shapes, status codes, and error handling agree"
        )
        verify_states.append(f"{target} contract holds on both sides")

    if scope == CROSS_LAYER:
        criteria.append(
            "Cross-layer: not complete until BOTH the caller (client) and the "
            "callee (service) behaviour are verified"
        )

    expected_next_state = "; ".join(verify_states) if verify_states else None

    scope_tags = [scope, "layered"] + [layer.value for layer in layer_list]
    all_tags = list(dict.fromkeys((tags or []) + scope_tags))

    return Prompt(
        perspective=perspective,
        priority=priority,
        title=title,
        description=description,
        file_path=file_path,
        line_number=line_number,
        evaluative_evidence=evaluative_evidence,
        directive_evidence=directive_evidence,
        expected_next_state=expected_next_state,
        acceptance_criteria=criteria,
        tags=all_tags,
        reason=(
            f"Issue classified as {scope} "
            f"(layers: {', '.join(layer.value for layer in layer_list)})"
        ),
    )
