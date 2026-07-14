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
    """The architectural layer a file, issue, or flow belongs to.

    Used by increment 0015 to analyze features as end-to-end flows instead
    of isolated files: a user-facing issue may live in the UI, in client
    state/network behavior, in service logic, or in a mismatch across the
    boundary between them.
    """
    UI = "ui"                    # views, components, styles, screens
    CLIENT = "client"            # data fetching, local state, retries
    SERVICE = "service"          # routes, contracts, persistence, jobs
    CROSS_LAYER = "cross-layer"  # spans the client-service boundary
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


def make_ui_layer_prompt(
    view: str,
    state_transition: str,
    title: Optional[str] = None,
    perspective: "Perspective" = Perspective.USER,
    priority: "Priority" = Priority.MEDIUM,
    file_path: Optional[str] = None,
    line_number: Optional[int] = None,
    acceptance_criteria: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
) -> "Prompt":
    """Build a UI-only layer prompt (increment 0015, AC1/AC2).

    The prompt always names the affected *view* or component and the
    *state_transition* that must be verified (e.g. ``empty -> loading ->
    error``) so the reader can exercise the exact interface behaviour.
    """
    return Prompt(
        perspective=perspective,
        priority=priority,
        title=title or f"UI layer: verify {view}",
        description=(
            f"UI-only issue in {view}. Verify the '{state_transition}' "
            "state transition (check empty, loading, error, and success states)."
        ),
        file_path=file_path,
        line_number=line_number,
        evaluative_evidence=(
            f"Affected view/component: {view}; "
            f"state transition to verify: {state_transition}"
        ),
        directive_evidence=(
            f"Open {view} and exercise the '{state_transition}' transition, "
            "checking layout, copy, accessibility, and error rendering"
        ),
        expected_next_state=(
            f"{view} renders correctly through the '{state_transition}' transition"
        ),
        acceptance_criteria=acceptance_criteria or [
            f"Verify {view} handles the '{state_transition}' transition",
            "Check empty, loading, error, and success states",
        ],
        tags=(tags or []) + [Layer.UI.value, "layer"],
        reason=f"UI-layer issue localized to {view}",
    )


def make_client_service_prompt(
    route: str,
    contract: Optional[str] = None,
    error_path: Optional[str] = None,
    title: Optional[str] = None,
    perspective: "Perspective" = Perspective.SYSTEM,
    priority: "Priority" = Priority.MEDIUM,
    file_path: Optional[str] = None,
    line_number: Optional[int] = None,
    acceptance_criteria: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
) -> "Prompt":
    """Build a client-service (service-side) layer prompt (increment 0015, AC1/AC3).

    The prompt always names the *route*, and where known the *contract*
    (DTO/schema) and the *error_path* to inspect, so the client-service
    boundary can be verified for shape, status code, and error handling.
    """
    contract_desc = f" against contract '{contract}'" if contract else ""
    error_desc = error_path or "the error"
    return Prompt(
        perspective=perspective,
        priority=priority,
        title=title or f"Client-service layer: verify {route}",
        description=(
            f"Service-only issue on route {route}. Inspect the request/response "
            f"shape{contract_desc} and {error_desc} path."
        ),
        file_path=file_path,
        line_number=line_number,
        evaluative_evidence=(
            f"Route: {route}; contract: {contract or 'unspecified'}; "
            f"error path: {error_path or 'unspecified'}"
        ),
        directive_evidence=(
            f"Verify request/response shape and status codes for {route}"
            f"{contract_desc}, and trace {error_desc} path"
        ),
        expected_next_state=(
            f"Client and service agree on the contract for {route}"
        ),
        acceptance_criteria=acceptance_criteria or [
            f"Verify request/response shape and status codes for {route}",
            f"Inspect {error_desc} path and error handling",
        ],
        tags=(tags or []) + [Layer.SERVICE.value, "layer"],
        reason=f"Client-service issue localized to route {route}",
    )


def make_cross_layer_prompt(
    caller: str,
    callee: str,
    title: Optional[str] = None,
    perspective: "Perspective" = Perspective.DEBUG,
    priority: "Priority" = Priority.HIGH,
    boundary_symptom: Optional[str] = None,
    file_path: Optional[str] = None,
    line_number: Optional[int] = None,
    acceptance_criteria: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
) -> "Prompt":
    """Build a cross-layer flow prompt (increment 0015, AC1/AC4).

    A cross-layer issue spans the client-service boundary. It is not
    considered complete until BOTH the *caller* (client/UI) and the
    *callee* (service) behaviour are verified, so both appear in the
    acceptance criteria. *boundary_symptom* names the suspected mismatch
    (schema drift, status-code mismatch, field naming drift, stale
    assumption) when known.
    """
    symptom = boundary_symptom or "a boundary mismatch (schema, status code, or field naming drift)"
    return Prompt(
        perspective=perspective,
        priority=priority,
        title=title or f"Cross-layer flow: {caller} <-> {callee}",
        description=(
            f"Cross-layer flow spanning caller {caller} (client/UI) and callee "
            f"{callee} (service). Suspected: {symptom}. Not complete until BOTH "
            "caller and callee behaviour are verified and their contract agrees."
        ),
        file_path=file_path,
        line_number=line_number,
        evaluative_evidence=(
            f"Caller (client/UI): {caller}; callee (service): {callee}; "
            f"suspected boundary issue: {symptom}"
        ),
        directive_evidence=(
            f"Inspect both {caller} and {callee}; compare the request the caller "
            "sends with what the callee expects for schema, status code, and "
            "field-naming drift"
        ),
        expected_next_state=(
            f"Both {caller} and {callee} are verified and their contract agrees"
        ),
        acceptance_criteria=acceptance_criteria or [
            f"Verify caller (client/UI) behaviour in {caller}",
            f"Verify callee (service) behaviour in {callee}",
            "Confirm the contract between caller and callee agrees",
        ],
        tags=(tags or []) + [Layer.CROSS_LAYER.value, "layer"],
        reason=f"Cross-layer flow between {caller} and {callee} needs both sides verified",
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
