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

# Tag marking a prompt as "collect signal first" rather than a speculative
# fix (feedback-driven prompt logic — principles NSF/DTL).
SIGNAL_COLLECTION_TAG = "collect-signal"

# A focused prompt keeps its acceptance criteria small so it maps to a single
# change or tightly related set of files (principle E1 — small mutations).
MAX_FOCUSED_CRITERIA = 5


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
    """A generated development prompt.

    Feedback-driven prompt logic (increment 0014) splits the grounding of a
    prompt into three distinct signals so agents focus on the exact corrective
    move instead of broad advice:

      - ``evaluative_evidence``:  what indicates success, failure, or
        non-progress (the observed current state — a failing test, an error,
        a metric, a file that broke).
      - ``directive_evidence``:   what hints at how the previous change or
        assumption was wrong (the suspected corrective direction).
      - ``expected_next_state``:  what observable artifact should change once
        the issue is fixed (the verification signal).
    """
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

    # ---- Feedback-driven prompt logic helpers (increment 0014) ----------

    def has_observed_artifact(self) -> bool:
        """AC1: reference at least one concrete observed artifact.

        True when the prompt points at a specific file/location *or* carries
        explicit evaluative evidence naming an observed state (test output,
        metric, log, diff, API response, …).
        """
        return bool(self.file_path) or bool((self.evaluative_evidence or "").strip())

    def distinguishes_evidence(self) -> bool:
        """AC2: distinguish current evidence, corrective direction, and
        expected verification state.

        True only when all three feedback signals are present and non-empty.
        """
        return all((
            bool((self.evaluative_evidence or "").strip()),
            bool((self.directive_evidence or "").strip()),
            bool((self.expected_next_state or "").strip()),
        ))

    def is_focused(self, max_criteria: int = MAX_FOCUSED_CRITERIA) -> bool:
        """AC3: stay small enough to map to a single focused change.

        A prompt is focused when it names a concrete observed artifact and
        keeps its acceptance criteria list small (principle E1).
        """
        return self.has_observed_artifact() and len(self.acceptance_criteria) <= max_criteria

    def is_signal_collection_prompt(self) -> bool:
        """AC4: identify a "collect signal first" prompt (vs a speculative fix)."""
        return SIGNAL_COLLECTION_TAG in self.tags

    @classmethod
    def collect_signal(
        cls,
        perspective: "Perspective",
        title: str,
        *,
        missing_signal: str,
        how_to_collect: str,
        expected_signal: str,
        priority: "Priority" = None,
        description: str = None,
        acceptance_criteria: List[str] = None,
        reason: str = None,
        file_path: Optional[str] = None,
        tags: List[str] = None,
    ) -> "Prompt":
        """Build a "collect signal first" prompt (AC4).

        When evidence is missing, the system should ask the agent to gather the
        observable signal first rather than guess at a fix. This factory shapes
        such a prompt: ``missing_signal`` becomes the evaluative evidence,
        ``how_to_collect`` the directive, and ``expected_signal`` the expected
        next state. The prompt is tagged so callers can distinguish it from a
        speculative fix via :meth:`is_signal_collection_prompt`.
        """
        prompt_tags = list(tags or [])
        if SIGNAL_COLLECTION_TAG not in prompt_tags:
            prompt_tags.append(SIGNAL_COLLECTION_TAG)
        return cls(
            perspective=perspective,
            priority=priority if priority is not None else Priority.INFO,
            title=title,
            description=description or f"Collect signal first: {missing_signal}",
            file_path=file_path,
            evaluative_evidence=missing_signal,
            directive_evidence=how_to_collect,
            expected_next_state=expected_signal,
            acceptance_criteria=list(acceptance_criteria or []),
            tags=prompt_tags,
            reason=reason or f"Missing evidence: {missing_signal}",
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
