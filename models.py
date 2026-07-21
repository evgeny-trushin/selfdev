"""
Data models, constants, and enums for the Self-Development Organism system.
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional
from enum import Enum


# ==================== Constants ====================

SELFDEV_DIR = Path(__file__).resolve().parent
ROOT_DIR = SELFDEV_DIR.parent  # default: analyze the project (../), not selfdev itself
STATE_FILE = ROOT_DIR / "organism_state.json"
TODO_DIRNAME = "todo"
HOW_DIRNAME = "how"
TODO_DIR = ROOT_DIR / TODO_DIRNAME
HOW_DIR = ROOT_DIR / HOW_DIRNAME

# Directories to analyze
ANALYZABLE_DIRS = ["src", "components", "pages", "lib", "utils", "services"]
TEST_DIRS = ["tests", "__tests__", "test", "spec"]

# Default thresholds (overridable via selfdev_config.json)
COMPLEXITY_THRESHOLD = 10  # McCabe complexity
COVERAGE_TARGET = 80  # Percentage
MAX_FILE_LINES = 300
MAX_FUNCTION_LINES = 50


def load_config(root_dir: Path = None) -> dict:
    """Load configuration from selfdev_config.json, falling back to defaults."""
    defaults = {
        "complexity_threshold": COMPLEXITY_THRESHOLD,
        "coverage_target": COVERAGE_TARGET,
        "max_file_lines": MAX_FILE_LINES,
        "max_function_lines": MAX_FUNCTION_LINES,
        "analyzable_dirs": ANALYZABLE_DIRS,
        "test_dirs": TEST_DIRS,
        "prompt_templates": {},
    }
    if root_dir is None:
        root_dir = SELFDEV_DIR
    config_path = root_dir / "selfdev_config.json"
    if config_path.exists():
        try:
            with open(config_path, "r") as f:
                user_config = json.load(f)
            defaults.update(user_config)
        except (json.JSONDecodeError, TypeError, OSError):
            pass
    return defaults


# ==================== Enums ====================

class DevelopmentStage(Enum):
    EMBRYONIC = "embryonic"      # Generation 0-3
    GROWTH = "growth"            # Generation 4-10
    MATURATION = "maturation"    # Generation 11-20
    HOMEOSTASIS = "homeostasis"  # Generation 21+


class Perspective(Enum):
    USER = "user"
    TEST = "test"
    SYSTEM = "system"
    ANALYTICS = "analytics"
    DEBUG = "debug"


class Layer(Enum):
    """The end-to-end flow layer an issue belongs to (increment 0015).

    Features are analyzed as flows, not isolated files. A user-visible symptom
    may live in the UI, in client-side state/network behavior, in the service,
    or in a mismatch that spans the boundary between them.
    """
    UI = "ui"                    # views, components, layout, copy, UI states
    CLIENT = "client"            # data fetching, local state, retries, error rendering
    SERVICE = "service"          # API contract, validation, business rules, persistence
    CROSS_LAYER = "cross-layer"  # symptom spans the client-service boundary
    UNKNOWN = "unknown"          # layer could not be determined from the artifact



class Priority(Enum):
    CRITICAL = 1
    HIGH = 2
    MEDIUM = 3
    LOW = 4
    INFO = 5


# ==================== Data Classes ====================

@dataclass
class Prompt:
    """A generated development prompt"""
    perspective: Perspective
    priority: Priority
    title: str
    description: str
    file_path: Optional[str] = None
    line_number: Optional[int] = None
    metric_current: Optional[float] = None
    metric_target: Optional[float] = None
    evaluative_evidence: Optional[str] = None
    directive_evidence: Optional[str] = None
    expected_next_state: Optional[str] = None
    layer: Optional[str] = None
    acceptance_criteria: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    reason: str = ""


def make_collect_signal_prompt(
    perspective: "Perspective",
    title: str,
    missing_evidence: str,
    how_to_collect: str,
    expected_next_state: str,
    file_path: Optional[str] = None,
    line_number: Optional[int] = None,
    acceptance_criteria: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
) -> "Prompt":
    """Build a "collect signal first" prompt (increment 0014, AC4).

    Used instead of a speculative fix prompt when a detected issue has no
    concrete observed artifact (line number, message, command output) behind
    it yet. The prompt asks to capture that evidence before proposing a fix.
    """
    return Prompt(
        perspective=perspective,
        priority=Priority.INFO,
        title=f"Collect signal first: {title}",
        description=(
            f"{missing_evidence} No concrete evidence to act on yet — "
            "collect the signal before proposing a fix."
        ),
        file_path=file_path,
        line_number=line_number,
        evaluative_evidence=missing_evidence,
        directive_evidence=how_to_collect,
        expected_next_state=expected_next_state,
        acceptance_criteria=acceptance_criteria or [how_to_collect],
        tags=(tags or []) + ["collect-signal"],
        reason=f"Missing evidence: {missing_evidence}",
    )


# Path/extension heuristics for layer classification (increment 0015).
# Matched case-insensitively against the artifact's path segments and suffix.
_UI_EXTS = (".jsx", ".tsx", ".vue", ".svelte", ".html", ".css", ".scss", ".sass", ".styl")
_UI_HINTS = (
    "component", "components", "page", "pages", "view", "views", "ui",
    "screen", "screens", "widget", "widgets", "layout", "layouts", "template",
    "templates", "frontend", "styles", "stylesheet",
)
_CLIENT_HINTS = (
    "client", "hook", "hooks", "store", "stores", "redux", "reducer",
    "reducers", "context", "provider", "queries", "mutations", "apiclient",
    "api-client", "fetcher", "fetchers", "network",
)
_SERVICE_HINTS = (
    "service", "services", "server", "backend", "route", "routes", "router",
    "controller", "controllers", "handler", "handlers", "endpoint",
    "endpoints", "resolver", "resolvers", "repository", "repositories", "dao",
    "migration", "migrations", "schema", "schemas", "model", "models",
    "serializer", "serializers", "job", "jobs", "worker", "workers", "api",
)


def _path_segments(file_path: str):
    """Split *file_path* into lowercase, punctuation-free segments for matching."""
    lowered = file_path.lower().replace("\\", "/")
    segments = set()
    for part in lowered.split("/"):
        stem = part.rsplit(".", 1)[0] if "." in part else part
        for token in re.split(r"[^a-z0-9]+", stem):
            if token:
                segments.add(token)
    return segments


def classify_layer(file_path: Optional[str]) -> "Layer":
    """Classify a single artifact into the end-to-end flow layer it belongs to.

    Heuristic, path/extension based (increment 0015, AC1). A UI file extension
    always wins for the UI layer; otherwise the most specific directory/name
    hint decides. When an artifact carries hints from more than one layer
    (e.g. ``client/service_client.py``) it is treated as CROSS_LAYER. Returns
    UNKNOWN when nothing matches so callers can fall back to generic prompts.
    """
    if not file_path:
        return Layer.UNKNOWN

    suffix = ""
    name = file_path.replace("\\", "/").rsplit("/", 1)[-1]
    if "." in name:
        suffix = "." + name.rsplit(".", 1)[-1].lower()

    segments = _path_segments(file_path)
    is_ui = suffix in _UI_EXTS or bool(segments & set(_UI_HINTS))
    is_client = bool(segments & set(_CLIENT_HINTS))
    is_service = bool(segments & set(_SERVICE_HINTS))

    matched = [layer for layer, flag in (
        (Layer.UI, is_ui),
        (Layer.CLIENT, is_client),
        (Layer.SERVICE, is_service),
    ) if flag]

    if len(matched) > 1:
        return Layer.CROSS_LAYER
    if matched:
        return matched[0]
    return Layer.UNKNOWN


def combine_layers(layers) -> "Layer":
    """Reduce the layers touched by an issue into a single classification.

    Used when an issue spans several artifacts (increment 0015, AC1): if the
    known layers disagree, the issue is CROSS_LAYER; if they agree it keeps
    that single layer; UNKNOWN-only collapses to UNKNOWN.
    """
    known = {l for l in layers if l is not Layer.UNKNOWN and l is not None}
    if Layer.CROSS_LAYER in known or len(known) > 1:
        return Layer.CROSS_LAYER
    if len(known) == 1:
        return next(iter(known))
    return Layer.UNKNOWN


def _layer_acceptance_criteria(
    layer: "Layer",
    component: Optional[str],
    state_transition: Optional[str],
    route: Optional[str],
    caller: Optional[str],
    callee: Optional[str],
) -> List[str]:
    """Build layer-appropriate acceptance criteria for a layered prompt.

    - UI (AC2): name the affected view/component and the state transition to verify.
    - CLIENT/SERVICE (AC3): name the route/contract/error path to inspect.
    - CROSS_LAYER (AC4): require BOTH caller and callee behavior to be verified.
    """
    if layer is Layer.UI:
        target = component or "the affected view/component"
        transition = state_transition or "the empty, loading, error, and success states"
        return [
            f"Identify {target} — the affected view/component",
            f"Verify {transition} render correctly for {target}",
            "Confirm backend failures surface as clear UI messages, not raw errors",
        ]
    if layer is Layer.CLIENT:
        target = route or "the affected request"
        return [
            f"Inspect the route/contract and error path for {target}",
            "Verify data fetching, local state, optimistic updates, and retries",
            "Confirm error responses are rendered to the user, not swallowed",
        ]
    if layer is Layer.SERVICE:
        target = route or "the affected route"
        return [
            f"Inspect the route/contract and error path for {target}",
            "Verify validation, business rules, persistence, and background jobs",
            "Confirm status codes and error responses match the client contract",
        ]
    if layer is Layer.CROSS_LAYER:
        caller_desc = caller or "the client/caller side"
        callee_desc = callee or "the service/callee side"
        return [
            f"Verify caller behavior: {caller_desc}",
            f"Verify callee behavior: {callee_desc}",
            "Check for boundary mismatch: schema drift, status-code mismatch, "
            "or field-naming drift between the two layers",
            "Not done until both client and service behavior agree",
        ]
    return ["Verify the affected behavior end to end"]


def make_layered_prompt(
    perspective: "Perspective",
    layer: "Layer",
    title: str,
    description: str,
    file_path: Optional[str] = None,
    line_number: Optional[int] = None,
    component: Optional[str] = None,
    state_transition: Optional[str] = None,
    route: Optional[str] = None,
    caller: Optional[str] = None,
    callee: Optional[str] = None,
    evaluative_evidence: Optional[str] = None,
    directive_evidence: Optional[str] = None,
    expected_next_state: Optional[str] = None,
    priority: "Priority" = None,
    acceptance_criteria: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
    reason: str = "",
) -> "Prompt":
    """Build a layer-aware prompt that analyzes a feature as an end-to-end flow
    (increment 0015).

    The prompt records which layer the issue belongs to (AC1) and generates
    layer-appropriate acceptance criteria: UI prompts name the view/component
    and state transition (AC2); client/service prompts name the route/contract/
    error path (AC3); cross-layer prompts require both caller and callee to be
    verified before the flow is considered done (AC4).
    """
    criteria = acceptance_criteria or _layer_acceptance_criteria(
        layer, component, state_transition, route, caller, callee
    )
    layer_tags = [f"layer:{layer.value}"]
    if layer is Layer.CROSS_LAYER:
        layer_tags.append("cross-layer")
    return Prompt(
        perspective=perspective,
        priority=priority or Priority.MEDIUM,
        title=title,
        description=description,
        file_path=file_path,
        line_number=line_number,
        evaluative_evidence=evaluative_evidence,
        directive_evidence=directive_evidence,
        expected_next_state=expected_next_state,
        layer=layer.value,
        acceptance_criteria=criteria,
        tags=(tags or []) + layer_tags,
        reason=reason or f"Issue classified as {layer.value} layer",
    )


@dataclass
class FileAnalysis:
    """Analysis results for a single file"""
    path: str
    lines: int
    functions: int
    classes: int
    imports: int
    complexity: float
    has_tests: bool
    issues: List[str] = field(default_factory=list)


@dataclass
class OrganismState:
    """Current state of the self-developing organism"""
    generation: int = 0
    created_at: str = ""
    last_updated: str = ""
    development_stage: str = "embryonic"
    fitness_scores: Dict[str, float] = field(default_factory=dict)
    fitness_history: List[Dict] = field(default_factory=list)
    prompts_generated: int = 0
    prompts_completed: int = 0
    last_git_hash: str = ""
    last_increment_shown: int = 0

    @classmethod
    def load(cls, path: Path) -> "OrganismState":
        """Load state from file or create new"""
        if path.exists():
            try:
                with open(path, "r") as f:
                    data = json.load(f)
                # Filter to only known fields to avoid TypeError on unknown keys
                known_fields = {f.name for f in cls.__dataclass_fields__.values()}
                filtered = {k: v for k, v in data.items() if k in known_fields}
                return cls(**filtered)
            except (json.JSONDecodeError, TypeError, OSError):
                pass
        return cls(created_at=datetime.now(timezone.utc).isoformat())

    def save(self, path: Path) -> None:
        """Save state to file"""
        self.last_updated = datetime.now(timezone.utc).isoformat()
        try:
            with open(path, "w") as f:
                json.dump(asdict(self), f, indent=2)
        except OSError as e:
            print(f"Warning: Could not save state to {path}: {e}")

    def get_stage(self) -> DevelopmentStage:
        """Get current development stage based on generation"""
        if self.generation <= 3:
            return DevelopmentStage.EMBRYONIC
        elif self.generation <= 10:
            return DevelopmentStage.GROWTH
        elif self.generation <= 20:
            return DevelopmentStage.MATURATION
        else:
            return DevelopmentStage.HOMEOSTASIS
