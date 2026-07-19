"""
Diagnostic perspective analyzers for the Self-Development Organism system.
Analytics (trends/patterns) and Debug (issues/TODOs) perspectives.
"""

import re
from pathlib import Path
from typing import Dict, List, Tuple

from models import (
    OrganismState,
    Perspective,
    Priority,
    Prompt,
    ANALYZABLE_DIRS,
    make_collect_signal_prompt,
    make_infrastructure_prompt,
)
from perspectives import PerspectiveAnalyzer
from infrastructure import InfrastructureAnalyzer


def _has_concrete_detail(text: str) -> bool:
    """True when *text* names a specific measurement (a digit) rather than
    a bare label. Used to detect issues that lack the evidence needed for
    an actionable fix prompt (increment 0014, AC4)."""
    return bool(re.search(r'\d', text))


class AnalyticsPerspective(PerspectiveAnalyzer):
    """Analyzes trends and patterns"""

    def get_perspective(self) -> Perspective:
        return Perspective.ANALYTICS

    def analyze(self) -> Tuple[Dict[str, float], List[Prompt]]:
        prompts = []

        history = self.state.fitness_history

        if len(history) < 2:
            return {
                "feature_adoption": 0.5,
                "user_retention": 0.5,
                "error_rate_trends": 0.5,
                "usage_patterns": 0.5
            }, [Prompt(
                perspective=Perspective.ANALYTICS,
                priority=Priority.INFO,
                title="Insufficient history for trend analysis",
                description="Run more generations to enable trend analysis.",
                evaluative_evidence=f"Fitness history contains only {len(history)} entries (needs >=2)",
                directive_evidence="Run the development cycle multiple times to collect metrics",
                expected_next_state="History array has >= 2 completed generations",
                acceptance_criteria=[
                    "Complete at least 2 generations to build fitness history",
                    "Run ./todo.sh after each increment to record metrics"
                ],
                reason="Fitness history has fewer than 2 entries"
            )]

        older = history[:-5]
        recent = history[-5:]
        if len(recent) >= 2 and len(older) >= 1:
            avg_recent = sum(h.get("overall", 0.5) for h in recent) / len(recent)
            avg_older = sum(h.get("overall", 0.5) for h in older) / len(older)

            trend = avg_recent - avg_older

            if trend < -0.1:
                prompts.append(Prompt(
                    perspective=Perspective.ANALYTICS,
                    priority=Priority.HIGH,
                    title="Fitness declining",
                    description=f"Average fitness dropped by {abs(trend):.2f} over recent generations.",
                    metric_current=avg_recent,
                    metric_target=avg_older,
                    evaluative_evidence=f"Average fitness dropped from {avg_older:.2f} to {avg_recent:.2f} (trend {trend:+.2f})",
                    directive_evidence="Review recent commits to identify regression sources",
                    expected_next_state="Subsequent fitness trends return to positive or zero",
                    acceptance_criteria=[
                        "Review recent changes",
                        "Identify regression sources",
                        "Prioritize stability over features"
                    ],
                    reason=f"Fitness trend is {trend:+.2f}, below -0.1 threshold"
                ))
            elif trend > 0.1:
                prompts.append(Prompt(
                    perspective=Perspective.ANALYTICS,
                    priority=Priority.INFO,
                    title="Positive fitness trend",
                    description=f"Fitness improved by {trend:.2f}. Keep current trajectory.",
                    evaluative_evidence=f"Fitness improved by {trend:+.2f}",
                    directive_evidence="Review positive changes for best practices",
                    expected_next_state="Sustained fitness improvement in future metrics",
                    acceptance_criteria=[
                        "Continue current development approach",
                        "Monitor for sustained improvement"
                    ],
                    tags=["positive", "trend"],
                    reason=f"Fitness trend is {trend:+.2f}, above +0.1 threshold"
                ))

        commits = self.git_analyzer.get_recent_commits()
        if commits:
            fix_commits = sum(1 for c in commits if "fix" in c["message"].lower())
            if fix_commits > len(commits) * 0.5:
                prompts.append(Prompt(
                    perspective=Perspective.ANALYTICS,
                    priority=Priority.MEDIUM,
                    title="High bug fix rate detected",
                    description=f"{fix_commits}/{len(commits)} recent commits are fixes.",
                    evaluative_evidence=f"{fix_commits} out of {len(commits)} recent commits contain 'fix'",
                    directive_evidence="Review test coverage and bug introduction rate",
                    expected_next_state="Bug fix ratio drops below 50% in subsequent commits",
                    acceptance_criteria=[
                        "Improve test coverage",
                        "Add pre-commit hooks",
                        "Review development process"
                    ],
                    reason=f"Bug-fix ratio {fix_commits}/{len(commits)} exceeds 50% threshold"
                ))

        # Infrastructure / observability gaps influence analytics prioritization
        # (increment 0016, AC3): when readiness is missing while trends already
        # need attention, escalate closing those gaps ahead of new features.
        infra = InfrastructureAnalyzer(self.root_dir, self.code_analyzer)
        if infra.has_gaps():
            infra_count = len(infra.system_prompts())
            obs_count = len(infra.observability_prompts())
            escalate = any(
                "declining" in p.title.lower() or "fix rate" in p.title.lower()
                for p in prompts
            )
            trend_note = (
                " while fitness trends already need attention" if escalate else ""
            )
            prompts.append(make_infrastructure_prompt(
                perspective=Perspective.ANALYTICS,
                title="Prioritize infrastructure and observability readiness",
                risk_surface="deployment",
                evaluative_evidence=(
                    f"{infra_count} infrastructure and {obs_count} observability "
                    f"gaps were detected{trend_note}."
                ),
                directive_evidence=(
                    "Close deploy, configuration and observability gaps before "
                    "adding features so future regressions are diagnosable in "
                    "production."
                ),
                runtime_evidence=(
                    "deploy health, structured logs and success/failure metrics "
                    "are available to explain the next fitness change"
                ),
                priority=Priority.HIGH if escalate else Priority.MEDIUM,
                tags=["analytics", "prioritization"],
            ))

        fitness = 1.0
        for prompt in prompts:
            if prompt.priority == Priority.HIGH:
                fitness -= 0.3
            elif prompt.priority == Priority.MEDIUM:
                fitness -= 0.15
        fitness = max(0.1, fitness)
        return {
            "feature_adoption": 1.0,
            "user_retention": 1.0,
            "error_rate_trends": fitness,
            "usage_patterns": 1.0
        }, prompts


class DebugPerspective(PerspectiveAnalyzer):
    """Analyzes for bugs and issues"""

    def get_perspective(self) -> Perspective:
        return Perspective.DEBUG

    def analyze(self) -> Tuple[Dict[str, float], List[Prompt]]:
        prompts = []
        analyses = self.code_analyzer.get_all_analyses()

        all_issues = []
        for analysis in analyses.values():
            for issue in analysis.issues:
                all_issues.append((analysis.path, issue))

        for file_path, issue_text in all_issues:
            if not _has_concrete_detail(issue_text):
                # No line/measurement behind the flag (e.g. a bare parse
                # failure) — ask to collect the exact evidence first rather
                # than guessing at a fix.
                prompts.append(make_collect_signal_prompt(
                    perspective=Perspective.DEBUG,
                    title=f"unconfirmed issue in {file_path}",
                    missing_evidence=(
                        f"CodeAnalyzer flagged '{issue_text}' in {file_path} "
                        "without a specific line or message"
                    ),
                    how_to_collect=(
                        f"Run `python -m py_compile {file_path}` to capture "
                        "the exact error message and line number"
                    ),
                    expected_next_state=(
                        f"py_compile output for {file_path} names the precise "
                        "error (or succeeds)"
                    ),
                    file_path=file_path,
                    tags=["code-quality"],
                ))
                continue
            prompts.append(Prompt(
                perspective=Perspective.DEBUG,
                priority=Priority.MEDIUM,
                title=f"Code issue in {file_path}",
                description=issue_text,
                file_path=file_path,
                evaluative_evidence=f"CodeAnalyzer found issue: '{issue_text}' in {file_path}",
                directive_evidence=f"Resolve the issue in {file_path}",
                expected_next_state=f"CodeAnalyzer reports 0 issues for {file_path}",
                acceptance_criteria=["Resolve the reported code quality issue"],
                tags=["code-quality"],
                reason=f"Static analysis detected issue in {file_path}"
            ))

        todos = self._find_todo_comments()
        self._generate_todo_prompts(todos, prompts)

        uncommitted = self.git_analyzer.get_uncommitted_changes()
        if uncommitted:
            prompts.append(Prompt(
                perspective=Perspective.DEBUG,
                priority=Priority.MEDIUM,
                title="Uncommitted changes detected",
                description=f"{len(uncommitted)} files have uncommitted changes.",
                evaluative_evidence=f"git status shows {len(uncommitted)} uncommitted files",
                directive_evidence="Review changes and run git commit",
                expected_next_state="git status working tree is clean",
                acceptance_criteria=[
                    "Review and commit changes",
                    "Or stash if work in progress"
                ],
                reason=f"{len(uncommitted)} modified files not yet committed"
            ))

        # Observability gaps: service/network code without structured logging,
        # metrics or correlation IDs cannot be debugged in production
        # (increment 0016, AC3). These also lower the infrastructure_drift score.
        infra = InfrastructureAnalyzer(self.root_dir, self.code_analyzer)
        obs_prompts = infra.observability_prompts(perspective=Perspective.DEBUG)
        prompts.extend(obs_prompts)

        issue_count = len(all_issues) + len(todos)
        max_issues = 20
        fitness = max(0.1, 1 - (issue_count / max_issues))

        return {
            "error_count": fitness,
            "broken_integrations": 1.0,
            "stale_data": 1.0,
            "deployment_failures": 1.0,
            "infrastructure_drift": infra.observability_score()
        }, prompts

    def _find_todo_comments(self) -> List[dict]:
        """Scan source directories for TODO/FIXME comments, skipping test files"""
        todo_pattern = re.compile(r'#\s*(TODO|FIXME|XXX|HACK|BUG)[\s:]*(.*)', re.IGNORECASE)
        todos = []

        analyses = self.code_analyzer.get_all_analyses()
        for file_path_str in analyses.keys():
            file_path = self.root_dir / file_path_str
            if not file_path.exists():
                continue
            # Skip test files — markers inside them are test fixtures, not real issues
            if file_path.name.startswith("test_") or "/tests/" in str(file_path):
                continue
            try:
                content = file_path.read_text()
                for i, line in enumerate(content.splitlines(), 1):
                    match = todo_pattern.search(line)
                    if match:
                        todos.append({
                            "file": str(file_path.relative_to(self.root_dir)),
                            "line": i,
                            "type": match.group(1).upper(),
                            "text": match.group(2).strip()
                        })
            except Exception:
                continue

        return todos

    def _generate_todo_prompts(self, todos: List[dict], prompts: List[Prompt]):
        """Generate prompts for found TODO/FIXME comments"""
        for todo in todos[:10]:
            if not todo["text"]:
                # The marker carries no description — nothing to act on yet.
                prompts.append(make_collect_signal_prompt(
                    perspective=Perspective.DEBUG,
                    title=f"{todo['type']} at {todo['file']}:{todo['line']} has no description",
                    missing_evidence=(
                        f"{todo['type']} comment at {todo['file']}:{todo['line']} "
                        "carries no description text"
                    ),
                    how_to_collect=(
                        f"Open {todo['file']}:{todo['line']} and read the "
                        "surrounding code to capture what the marker refers to"
                    ),
                    expected_next_state=(
                        f"The comment at {todo['file']}:{todo['line']} states "
                        "a concrete issue (or is removed if no longer relevant)"
                    ),
                    file_path=todo["file"],
                    line_number=todo["line"],
                    tags=[todo["type"].lower()],
                ))
                continue
            priority = Priority.HIGH if todo["type"] in ["FIXME", "BUG"] else Priority.MEDIUM
            prompts.append(Prompt(
                perspective=Perspective.DEBUG,
                priority=priority,
                title=f"{todo['type']}: {todo['text'][:50]}",
                description=f"Found in {todo['file']}:{todo['line']}",
                file_path=todo["file"],
                line_number=todo["line"],
                evaluative_evidence=f"Found {todo['type']} comment at {todo['file']}:{todo['line']}",
                directive_evidence=f"Resolve the issue detailed in the comment: '{todo['text']}'",
                expected_next_state=f"The comment at {todo['file']}:{todo['line']} is resolved and removed",
                acceptance_criteria=[
                    f"Address the {todo['type']} comment",
                    "Remove or update the comment after resolution"
                ],
                tags=[todo["type"].lower()],
                reason=f"{todo['type']} comment found at {todo['file']}:{todo['line']}"
            ))
