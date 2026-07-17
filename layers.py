"""
Layered UI and client-service analysis for the Self-Development Organism.

Increment 0015 (R15): a feature or a user-facing bug is an end-to-end flow,
not an isolated file. The symptom may originate in the UI layer (layout,
copy, state rendering), the client layer (data fetching, local state,
retries), the service layer (API contract, validation, persistence), or in a
boundary *mismatch* between those layers (schema drift, status-code drift,
field naming drift, stale assumptions).

This module lets the system:
  * classify an issue as UI-only, service-only, or cross-layer (AC1), and
  * build prompts that name the concrete evidence each layer requires — the
    affected view/component plus the state transition for UI (AC2); the
    route, contract, or error path for client-service (AC3); and, for
    cross-layer issues, acceptance criteria that stay open until *both*
    caller and callee behaviour are verified (AC4).

Principles: UIX (UI State Coverage), CSV (Client-Service Contract
Integrity), DTL (Detail Fidelity), NSF (Next-State Feedback).
"""

import re
from enum import Enum
from typing import List, Optional

from models import Perspective, Priority, Prompt


class Layer(Enum):
    """Which layer(s) of an end-to-end flow an issue touches."""
    UI = "ui"
    SERVICE = "service"
    CROSS_LAYER = "cross-layer"
    UNKNOWN = "unknown"


# ---------------------------------------------------------------------------
# Classification signals
# ---------------------------------------------------------------------------

# Word-boundary keywords that indicate the UI / client-facing layer.
_UI_KEYWORDS = (
    "ui", "ux", "view", "views", "screen", "screens", "page", "pages",
    "component", "components", "layout", "css", "style", "styles", "styling",
    "render", "rendered", "rendering", "button", "form", "modal", "dialog",
    "tooltip", "spinner", "responsive", "responsiveness", "accessibility",
    "a11y", "keyboard", "copy", "empty", "loading", "placeholder", "frontend",
    "front-end", "widget", "navbar", "sidebar", "dropdown", "toggle",
)

# Word-boundary keywords that indicate the client-service / backend layer.
_SERVICE_KEYWORDS = (
    "api", "endpoint", "endpoints", "route", "routes", "router", "handler",
    "controller", "service", "services", "backend", "back-end", "server",
    "request", "response", "payload", "database", "db", "query", "queries",
    "migration", "migrations", "schema", "dto", "contract", "validation",
    "validate", "persist", "persistence", "auth", "authentication",
    "authorization", "idempotency", "retry", "retries", "cache", "caching",
    "webhook", "cron", "worker", "job", "jobs", "status", "statuscode",
    "http", "rest", "graphql", "grpc",
)

# File extensions that strongly imply the UI layer.
_UI_EXTENSIONS = (".jsx", ".tsx", ".vue", ".svelte", ".css", ".scss",
                  ".less", ".html", ".htm")

# File extensions / directory names that strongly imply the service layer.
_SERVICE_EXTENSIONS = (".sql",)
_UI_DIR_HINTS = ("components", "component", "pages", "page", "views", "view",
                 "ui", "screens", "styles")
_SERVICE_DIR_HINTS = ("services", "service", "routes", "route", "api",
                      "controllers", "controller", "handlers", "server",
                      "backend", "migrations", "db")


def _tokens(text: str) -> set:
    """Lowercased alphanumeric word tokens from *text*."""
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def _path_parts(file_path: Optional[str]) -> List[str]:
    return [p for p in re.split(r"[\\/]+", (file_path or "").lower()) if p]


def _has_ui_signal(text: str, file_path: Optional[str] = None) -> bool:
    tokens = _tokens(text)
    if tokens.intersection(_UI_KEYWORDS):
        return True
    lowered = (file_path or "").lower()
    if any(lowered.endswith(ext) for ext in _UI_EXTENSIONS):
        return True
    parts = _path_parts(file_path)
    return any(part in _UI_DIR_HINTS for part in parts)


def _has_service_signal(text: str, file_path: Optional[str] = None) -> bool:
    tokens = _tokens(text)
    if tokens.intersection(_SERVICE_KEYWORDS):
        return True
    lowered = (file_path or "").lower()
    if any(lowered.endswith(ext) for ext in _SERVICE_EXTENSIONS):
        return True
    parts = _path_parts(file_path)
    return any(part in _SERVICE_DIR_HINTS for part in parts)


def classify_layer(text: str, file_path: Optional[str] = None) -> Layer:
    """Classify an issue as UI-only, service-only, cross-layer, or unknown.

    Satisfies AC1: given a description (and optional file path), decide
    whether the issue lives in the UI layer, the service layer, or straddles
    the boundary between them. When both UI and service signals are present
    the issue is CROSS_LAYER — the caller *and* the callee must be inspected
    before scope is decided (CSV, AC4).
    """
    ui = _has_ui_signal(text, file_path)
    service = _has_service_signal(text, file_path)
    if ui and service:
        return Layer.CROSS_LAYER
    if ui:
        return Layer.UI
    if service:
        return Layer.SERVICE
    return Layer.UNKNOWN


# ---------------------------------------------------------------------------
# Prompt factories
# ---------------------------------------------------------------------------

def make_ui_prompt(
    title: str,
    component: str,
    state_transition: str,
    description: Optional[str] = None,
    file_path: Optional[str] = None,
    perspective: "Perspective" = Perspective.USER,
    priority: "Priority" = Priority.HIGH,
    extra_criteria: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
) -> "Prompt":
    """Build a UI-layer prompt (AC2).

    The prompt names the affected view/component *and* the state transition
    that must be verified (empty -> loading -> success -> error), so the work
    is checked against concrete screens rather than a vague "improve UX".
    """
    body = description.strip() + " " if description else ""
    desc = (
        f"{body}Affected view/component: {component}. "
        f"State transition to verify: {state_transition}."
    )
    criteria = [
        f"Verify the state transition on {component}: {state_transition}",
        "Cover empty, loading, success, validation-error, and system-error states",
        "Confirm backend failures are explained in the UI, not leaked as raw errors",
    ]
    criteria.extend(extra_criteria or [])
    return Prompt(
        perspective=perspective,
        priority=priority,
        title=title,
        description=desc,
        file_path=file_path,
        evaluative_evidence=(
            f"UI state transition unverified on {component}: {state_transition}"
        ),
        directive_evidence=(
            f"Open {component} and exercise the transition '{state_transition}', "
            "capturing each rendered state"
        ),
        expected_next_state=(
            f"{component} renders every state of '{state_transition}' correctly"
        ),
        acceptance_criteria=criteria,
        tags=(tags or []) + ["ui", f"layer:{Layer.UI.value}"],
        reason=f"UI-layer issue on {component} (transition: {state_transition})",
    )


def make_client_service_prompt(
    title: str,
    route: Optional[str] = None,
    contract: Optional[str] = None,
    error_path: Optional[str] = None,
    description: Optional[str] = None,
    file_path: Optional[str] = None,
    perspective: "Perspective" = Perspective.SYSTEM,
    priority: "Priority" = Priority.HIGH,
    extra_criteria: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
) -> "Prompt":
    """Build a client-service prompt (AC3).

    The prompt names at least one concrete inspection target — the route, the
    contract (DTO/schema/status codes), or the error path — so the reviewer
    knows exactly where the caller and callee are expected to agree.

    Raises ValueError if none of route/contract/error_path is supplied, which
    would leave the prompt without a concrete artifact to inspect (DTL).
    """
    if not any([route, contract, error_path]):
        raise ValueError(
            "client-service prompt needs at least one of route, contract, "
            "or error_path to inspect"
        )
    targets = []
    if route:
        targets.append(f"route {route}")
    if contract:
        targets.append(f"contract {contract}")
    if error_path:
        targets.append(f"error path {error_path}")
    target_text = ", ".join(targets)

    body = description.strip() + " " if description else ""
    desc = f"{body}Inspect the {target_text} across the client-service boundary."

    criteria = [f"Inspect the {target_text}"]
    if route:
        criteria.append(
            f"Verify request/response shape and status codes for {route}"
        )
    if contract:
        criteria.append(
            f"Confirm client assumptions match the backend {contract} "
            "(no schema or field-name drift)"
        )
    if error_path:
        criteria.append(
            f"Exercise the error path {error_path} and confirm the failure "
            "is handled on both sides"
        )
    criteria.extend(extra_criteria or [])

    return Prompt(
        perspective=perspective,
        priority=priority,
        title=title,
        description=desc,
        file_path=file_path,
        evaluative_evidence=(
            f"Client-service agreement unverified on {target_text}"
        ),
        directive_evidence=f"Inspect caller and callee for {target_text}",
        expected_next_state=(
            f"Client and service agree on {target_text} "
            "(shape, status codes, error handling)"
        ),
        acceptance_criteria=criteria,
        tags=(tags or []) + ["client-service", f"layer:{Layer.SERVICE.value}"],
        reason=f"Client-service boundary issue: {target_text}",
    )


def make_cross_layer_prompt(
    title: str,
    component: str,
    state_transition: str,
    route: Optional[str] = None,
    contract: Optional[str] = None,
    error_path: Optional[str] = None,
    description: Optional[str] = None,
    file_path: Optional[str] = None,
    perspective: "Perspective" = Perspective.DEBUG,
    priority: "Priority" = Priority.HIGH,
    tags: Optional[List[str]] = None,
) -> "Prompt":
    """Build a cross-layer prompt (AC4).

    A cross-layer issue is *not* complete until both the caller (UI/client)
    and the callee (service) have been verified and shown to agree. The
    acceptance criteria encode that both-sides gate explicitly.
    """
    if not any([route, contract, error_path]):
        raise ValueError(
            "cross-layer prompt needs at least one service target "
            "(route, contract, or error_path)"
        )
    targets = []
    if route:
        targets.append(f"route {route}")
    if contract:
        targets.append(f"contract {contract}")
    if error_path:
        targets.append(f"error path {error_path}")
    target_text = ", ".join(targets)

    body = description.strip() + " " if description else ""
    desc = (
        f"{body}Cross-layer flow. Caller (UI): {component} — "
        f"transition '{state_transition}'. Callee (service): {target_text}."
    )
    criteria = [
        f"Verify caller (UI/client) behaviour: {component} handles "
        f"'{state_transition}' across empty/loading/success/error states",
        f"Verify callee (service) behaviour: {target_text} "
        "(shape, status codes, validation, persistence)",
        "Confirm the two layers agree — no schema, status-code, or "
        "field-naming drift between caller and callee",
        "Not done until BOTH caller and callee behaviour are verified",
    ]
    return Prompt(
        perspective=perspective,
        priority=priority,
        title=title,
        description=desc,
        file_path=file_path,
        evaluative_evidence=(
            f"Cross-layer flow unverified: caller {component} / callee {target_text}"
        ),
        directive_evidence=(
            f"Verify {component} ('{state_transition}') AND {target_text}; "
            "confirm they agree at the boundary"
        ),
        expected_next_state=(
            f"Both {component} and {target_text} verified and in agreement"
        ),
        acceptance_criteria=criteria,
        tags=(tags or []) + ["cross-layer", f"layer:{Layer.CROSS_LAYER.value}"],
        reason=(
            f"Cross-layer issue spanning {component} and {target_text}; "
            "both caller and callee must be verified"
        ),
    )


# ---------------------------------------------------------------------------
# Planning-prompt guidance block
# ---------------------------------------------------------------------------

def layered_analysis_guidance(text: str, file_path: Optional[str] = None) -> str:
    """Return a markdown 'LAYERED ANALYSIS' block for a planning prompt.

    Classifies the requirement (AC1) and emits a layer-tailored checklist so
    generated prompts explicitly cover UI details, client behaviour, service
    behaviour, and boundary mismatches. Cross-layer requirements are flagged
    as not-done-until-both-sides-verified (AC4).
    """
    layer = classify_layer(text, file_path)
    lines = [
        "## LAYERED ANALYSIS",
        "",
        f"Detected layer: **{layer.value}**. Treat this feature as an "
        "end-to-end flow, not an isolated file.",
        "",
    ]

    if layer in (Layer.UI, Layer.CROSS_LAYER, Layer.UNKNOWN):
        lines += [
            "### UI layer",
            "- Name the affected view/component and the state transition to verify.",
            "- Check layout, copy, responsiveness, accessibility, and keyboard behaviour.",
            "- Verify empty, loading, success, validation-error, and system-error states.",
            "- Ensure backend failures are explained in the UI, not leaked as raw errors.",
            "",
        ]
    if layer in (Layer.SERVICE, Layer.CROSS_LAYER, Layer.UNKNOWN):
        lines += [
            "### Client & service layers",
            "- Name the route, contract (DTO/schema), or error path to inspect.",
            "- Verify request/response shapes, status codes, retries, auth, and idempotency.",
            "- Confirm client assumptions match backend contracts, migrations, and persistence.",
            "",
        ]
    lines += [
        "### Boundary mismatches",
        "- Watch for schema drift, status-code mismatch, field-naming drift, and stale assumptions.",
    ]
    if layer == Layer.CROSS_LAYER:
        lines += [
            "",
            "> **Cross-layer issue:** not complete until BOTH caller (UI/client) "
            "and callee (service) behaviour are verified and shown to agree.",
        ]
    return "\n".join(lines)
