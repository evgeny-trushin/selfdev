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



class Priority(Enum):
    CRITICAL = 1
    HIGH = 2
    MEDIUM = 3
    LOW = 4
    INFO = 5


class Layer(Enum):
    """The end-to-end flow layer an issue belongs to (increment 0015).

    A user-facing issue may live purely in the UI, purely in the service, or
    span the boundary between them (schema drift, status-code mismatch, field
    naming drift, stale client assumptions)."""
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
# Layered flow analysis (increment 0015)
# ---------------------------------------------------------------------------

# File extensions that strongly imply a layer.
_UI_FILE_SUFFIXES = {".jsx", ".tsx", ".vue", ".svelte", ".html", ".htm",
                     ".css", ".scss", ".sass"}
_SERVICE_FILE_SUFFIXES = {".py", ".rb", ".go", ".java", ".rs", ".php", ".sql"}

# Keyword signals (matched on word boundaries, case-insensitive).
_UI_KEYWORDS = [
    "ui", "component", "view", "screen", "layout", "render", "button", "css",
    "styling", "accessibility", "a11y", "responsive", "loading state",
    "empty state", "error state", "success state", "spinner", "modal",
    "dropdown", "copy", "frontend", "page",
]
_SERVICE_KEYWORDS = [
    "route", "endpoint", "api", "controller", "handler", "schema", "migration",
    "query", "sql", "validation", "persistence", "status code", "http", "dto",
    "serializer", "background job", "database", "backend", "server", "contract",
    "500", "response",
]
_CROSS_KEYWORDS = [
    "mismatch", "drift", "boundary", "field naming", "stale", "cross-layer",
    "end-to-end", "caller and callee",
]


def _matches_any(text: str, keywords: List[str]) -> bool:
    return any(re.search(rf"\b{re.escape(k)}\b", text) for k in keywords)


def classify_layer(text: str, file_path: Optional[str] = None) -> "Layer":
    """Classify an issue into the flow layer it belongs to (increment 0015, AC1).

    Returns ``Layer.CROSS_LAYER`` when the issue shows both UI and service
    signals (or an explicit boundary keyword), ``Layer.UI`` or
    ``Layer.SERVICE`` for a single-layer issue, and ``Layer.UNKNOWN`` when
    there is no signal to classify on.
    """
    text_l = (text or "").lower()
    ui = _matches_any(text_l, _UI_KEYWORDS)
    service = _matches_any(text_l, _SERVICE_KEYWORDS)
    cross = _matches_any(text_l, _CROSS_KEYWORDS)

    if file_path:
        suffix = Path(file_path).suffix.lower()
        if suffix in _UI_FILE_SUFFIXES:
            ui = True
        elif suffix in _SERVICE_FILE_SUFFIXES:
            service = True

    if cross or (ui and service):
        return Layer.CROSS_LAYER
    if ui:
        return Layer.UI
    if service:
        return Layer.SERVICE
    return Layer.UNKNOWN


def make_layered_prompt(
    perspective: "Perspective",
    layer: "Layer",
    title: str,
    symptom: str,
    component: Optional[str] = None,
    state_transition: Optional[str] = None,
    route: Optional[str] = None,
    contract: Optional[str] = None,
    error_path: Optional[str] = None,
    priority: "Priority" = None,
    file_path: Optional[str] = None,
    line_number: Optional[int] = None,
    tags: Optional[List[str]] = None,
) -> "Prompt":
    """Build a prompt scoped to a UI / service / cross-layer flow (increment 0015).

    - UI prompts name the affected view/component and the state transition to
      verify (AC2).
    - Service prompts name the route, contract, or error path to inspect (AC3).
    - Cross-layer prompts are not "done" until BOTH caller (client) and callee
      (service) behavior are verified to agree (AC4).
    """
    tags = list(tags or [])
    tags.append(layer.value)
    criteria: List[str] = []
    directive_parts: List[str] = []

    if layer in (Layer.UI, Layer.CROSS_LAYER):
        comp = component or "the affected view/component"
        transition = state_transition or (
            "the affected state transition (empty/loading/success/error)"
        )
        directive_parts.append(f"Inspect {comp} and verify {transition}")
        criteria.append(f"Verify {comp} across {transition}")

    if layer in (Layer.SERVICE, Layer.CROSS_LAYER):
        parts = [p for p in (route, contract, error_path) if p]
        target = ", ".join(parts) if parts else (
            "the affected route/contract/error path"
        )
        directive_parts.append(f"Inspect {target}")
        criteria.append(f"Verify service behavior for {target}")

    if layer is Layer.CROSS_LAYER:
        criteria.append(
            "Not done until BOTH caller (client) and callee (service) "
            "behavior are verified to agree"
        )
        next_state = (
            "Both client and service behavior verified to agree across the boundary"
        )
    elif layer is Layer.UI:
        next_state = (
            f"{component or 'The view/component'} verified across "
            f"{state_transition or 'all UI states'}"
        )
    elif layer is Layer.SERVICE:
        next_state = (
            f"{route or contract or error_path or 'The route/contract'} "
            "verified to match the client contract"
        )
    else:
        next_state = None

    return Prompt(
        perspective=perspective,
        priority=priority if priority is not None else Priority.MEDIUM,
        title=title,
        description=symptom,
        file_path=file_path,
        line_number=line_number,
        evaluative_evidence=symptom,
        directive_evidence="; ".join(directive_parts) or "Inspect the affected layer",
        expected_next_state=next_state,
        acceptance_criteria=criteria,
        tags=tags,
        reason=f"Issue classified as {layer.value}",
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
