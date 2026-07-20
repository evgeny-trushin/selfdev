"""
Data models, constants, and enums for the Self-Development Organism system.
"""

import json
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



class Priority(Enum):
    CRITICAL = 1
    HIGH = 2
    MEDIUM = 3
    LOW = 4
    INFO = 5


class Layer(Enum):
    """Which layer of an end-to-end flow an issue belongs to (increment 0015).

    A user-facing issue may live purely in the UI, purely in the service, or
    span the client-service boundary. Naming the layer lets a prompt scope the
    verification work correctly instead of treating every file in isolation.
    """
    UI = "ui"
    SERVICE = "service"
    CROSS_LAYER = "cross-layer"
    UNKNOWN = "unknown"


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


# ---------------------------------------------------------------------------
# Layer classification (increment 0015): UI vs service vs cross-layer.
# ---------------------------------------------------------------------------

# Signal vocabularies used to decide which layer an issue belongs to. Kept
# deliberately small and evidence-driven: a hit means the path or issue text
# names something that lives at that layer.
_UI_PATH_HINTS = (
    "component", "components", "pages", "views", "view", "screen", "screens",
    "widget", "widgets", "frontend", "styles", "layout", "template",
)
_UI_EXT_HINTS = (
    ".jsx", ".tsx", ".vue", ".svelte", ".html", ".htm", ".css", ".scss",
)
_UI_WORD_HINTS = (
    "layout", "render", "component", "button", "modal", "accessibility",
    "responsive", "loading state", "empty state", "error state", "copy",
    "label", "screen", "stylesheet", "keyboard",
)
_SERVICE_PATH_HINTS = (
    "service", "services", "api", "routes", "route", "controller",
    "controllers", "server", "backend", "handler", "handlers", "repository",
    "migrations", "migration", "endpoint", "endpoints",
)
_SERVICE_WORD_HINTS = (
    "endpoint", "route", "api", "status code", "status-code", "validation",
    "persistence", "query", "migration", "contract", "schema", "payload",
    "response", "request", "auth", "database", "background job", "dto",
)


def _matches_any(haystack: str, needles) -> bool:
    return any(needle in haystack for needle in needles)


def classify_layer(file_path: Optional[str] = None, text: str = "") -> "Layer":
    """Classify which end-to-end layer an issue belongs to (increment 0015).

    Combines path and issue-text signals to return one of:
      - ``Layer.UI``          — the issue lives only in the interface
      - ``Layer.SERVICE``     — the issue lives only behind the API boundary
      - ``Layer.CROSS_LAYER`` — both UI and service signals fire, so the flow
        crosses the client-service boundary and needs both sides verified
      - ``Layer.UNKNOWN``     — no layer signal, do not guess a scope

    UI and service signals firing together is the important case: it flags a
    boundary flow (schema/status/field-name drift) rather than an isolated
    file, per principle CSV.
    """
    path = (file_path or "").lower()
    haystack = f"{path} {(text or '').lower()}"

    ui = _matches_any(haystack, _UI_PATH_HINTS + _UI_WORD_HINTS)
    if path:
        ui = ui or any(path.endswith(ext) for ext in _UI_EXT_HINTS)
    service = _matches_any(haystack, _SERVICE_PATH_HINTS + _SERVICE_WORD_HINTS)

    if ui and service:
        return Layer.CROSS_LAYER
    if ui:
        return Layer.UI
    if service:
        return Layer.SERVICE
    return Layer.UNKNOWN


def _layer_verification(layer: "Layer", artifact: str):
    """Return (acceptance_criteria, expected_next_state, extra_tags) tailored to
    *layer* for the given *artifact* (a view/component name, route, or flow).

    Encodes the increment 0015 acceptance criteria as concrete, checkable
    verification steps for each scope.
    """
    if layer == Layer.UI:
        return (
            [
                f"Name the affected view/component ({artifact}) and the exact "
                "state transition to verify (empty/loading/success/"
                "validation-error/system-error)",
                "Confirm the UI explains backend failures clearly instead of "
                "leaking raw errors",
            ],
            f"The {artifact} view renders the correct state after the change "
            "(empty/loading/error/success verified)",
            ["layer:ui", "ui"],
        )
    if layer == Layer.SERVICE:
        return (
            [
                f"Name the route/contract/error path to inspect for {artifact}",
                "Verify request/response shape, status codes, validation, and "
                "persistence for that path",
            ],
            f"The service contract for {artifact} holds (status code and "
            "response shape verified)",
            ["layer:service", "service"],
        )
    if layer == Layer.CROSS_LAYER:
        return (
            [
                f"Inspect BOTH caller (client) and callee (service) for "
                f"{artifact} before deciding scope",
                "Not done until client behavior and service behavior agree — "
                "no schema drift, status-code mismatch, or field-name drift",
            ],
            f"Both client and service verified for {artifact}; the caller and "
            "callee contracts agree end-to-end",
            ["layer:cross-layer", "ui", "service"],
        )
    # UNKNOWN: no layer-specific scoping, prompt to collect a layer signal.
    return (
        [
            f"Determine which layer {artifact} belongs to (UI, service, or "
            "cross-layer) before scoping the fix",
        ],
        f"The layer for {artifact} is identified (UI, service, or cross-layer)",
        ["layer:unknown"],
    )


def make_layered_prompt(
    perspective: "Perspective",
    priority: "Priority",
    title: str,
    description: str,
    artifact: str,
    layer: "Layer" = None,
    file_path: Optional[str] = None,
    line_number: Optional[int] = None,
    text_signal: str = "",
    evaluative_evidence: Optional[str] = None,
    directive_evidence: Optional[str] = None,
    tags: Optional[List[str]] = None,
    reason: str = "",
) -> "Prompt":
    """Build a prompt scoped to a UI / service / cross-layer flow (increment 0015).

    If *layer* is not supplied it is inferred from *file_path* and *text_signal*
    via :func:`classify_layer`. The generated prompt records the layer (AC1),
    names the affected *artifact* and its verification steps (AC2/AC3), and — for
    cross-layer flows — requires both caller and callee to be verified before the
    flow is considered done (AC4).
    """
    if layer is None:
        layer = classify_layer(file_path, text_signal or f"{title} {description}")

    criteria, expected_next_state, layer_tags = _layer_verification(layer, artifact)

    return Prompt(
        perspective=perspective,
        priority=priority,
        title=f"[{layer.value}] {title}",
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
