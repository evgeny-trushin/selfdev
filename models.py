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


# Tag applied to prompts that name concrete observable evidence (a log line,
# metric, or health signal) that must exist after the fix (increment 0016, AC4).
RUNTIME_EVIDENCE_TAG = "runtime-evidence"


def make_infrastructure_prompt(
    perspective: "Perspective",
    title: str,
    risk_surface: str,
    evaluative_evidence: str,
    directive_evidence: str,
    runtime_evidence: str,
    priority: "Priority" = None,
    file_path: Optional[str] = None,
    acceptance_criteria: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
    reason: str = "",
) -> "Prompt":
    """Build an infrastructure-readiness prompt (increment 0016, R16).

    Infrastructure prompts cover environment, configuration, deployment and
    migration risks rather than pure source-code changes (AC1). *risk_surface*
    labels the single risk surface (e.g. ``"configuration"``, ``"deployment"``,
    ``"migration"``). *runtime_evidence* names what must be observable in logs,
    metrics or health signals after the fix and becomes ``expected_next_state``
    so every runtime-critical prompt carries a next-state proof (AC4).
    """
    base_criteria = list(acceptance_criteria) if acceptance_criteria else [directive_evidence]
    return Prompt(
        perspective=perspective,
        priority=priority or Priority.MEDIUM,
        title=title,
        description=(
            f"{evaluative_evidence} Treat this {risk_surface} gap as a "
            "first-class defect, not only a source-code change."
        ),
        file_path=file_path,
        evaluative_evidence=evaluative_evidence,
        directive_evidence=directive_evidence,
        expected_next_state=runtime_evidence,
        acceptance_criteria=base_criteria + [f"Confirm runtime evidence: {runtime_evidence}"],
        tags=(tags or []) + ["infrastructure", risk_surface, RUNTIME_EVIDENCE_TAG],
        reason=reason or f"Infrastructure {risk_surface} gap: {evaluative_evidence}",
    )


def make_observability_prompt(
    perspective: "Perspective",
    title: str,
    signal_kind: str,
    evaluative_evidence: str,
    directive_evidence: str,
    runtime_evidence: str,
    priority: "Priority" = None,
    file_path: Optional[str] = None,
    acceptance_criteria: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
    reason: str = "",
) -> "Prompt":
    """Build an observability prompt (increment 0016, R16).

    Observability prompts request structured logging, metrics, tracing or
    correlation identifiers for important flows (AC2). *runtime_evidence* names
    the log line, metric or trace that must exist after the change and becomes
    ``expected_next_state`` so the fix is provable in production (AC4).
    """
    default_criteria = list(acceptance_criteria) if acceptance_criteria else [
        "Add structured logs with stable field names",
        "Emit success, failure, latency and retry metrics",
        "Propagate a correlation or request identifier across the flow",
    ]
    return Prompt(
        perspective=perspective,
        priority=priority or Priority.MEDIUM,
        title=title,
        description=(
            f"{evaluative_evidence} A flow that cannot be understood in "
            "production is incomplete."
        ),
        file_path=file_path,
        evaluative_evidence=evaluative_evidence,
        directive_evidence=directive_evidence,
        expected_next_state=runtime_evidence,
        acceptance_criteria=default_criteria + [f"Confirm runtime evidence: {runtime_evidence}"],
        tags=(tags or []) + ["observability", signal_kind, RUNTIME_EVIDENCE_TAG],
        reason=reason or f"Observability {signal_kind} gap: {evaluative_evidence}",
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
