"""Tests for increment 0014: Feedback-Driven Prompt Logic.

Verifies the four acceptance criteria of the increment against both the
``Prompt`` model helpers and the real perspective analyzers:

  AC1. Prompt logic can reference at least one concrete observed artifact.
  AC2. Prompts distinguish current evidence, suspected corrective direction,
       and expected verification state.
  AC3. Prompts stay small enough to map to a single focused change.
  AC4. Missing evidence produces a "collect signal first" prompt instead of a
       speculative fix prompt.
"""

import shutil
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from models import (
    OrganismState,
    Perspective,
    Priority,
    Prompt,
    SIGNAL_COLLECTION_TAG,
    MAX_FOCUSED_CRITERIA,
)
from perspectives import TestPerspective, SystemPerspective
from user_perspective import UserPerspective
from diagnostics import AnalyticsPerspective, DebugPerspective


class TestPromptFeedbackHelpers(unittest.TestCase):
    """Unit tests for the feedback-driven prompt-logic helpers on Prompt."""

    def _grounded_prompt(self, **overrides):
        base = dict(
            perspective=Perspective.DEBUG,
            priority=Priority.MEDIUM,
            title="Fix parse error",
            description="Parser raised on line 12.",
            file_path="src/app.py",
            evaluative_evidence="pytest reports ValueError at src/app.py:12",
            directive_evidence="Guard the empty-input branch before parsing",
            expected_next_state="pytest passes with 0 failures for src/app.py",
            acceptance_criteria=["Add guard", "Test passes"],
        )
        base.update(overrides)
        return Prompt(**base)

    def test_has_observed_artifact_via_file_path(self):
        p = self._grounded_prompt(evaluative_evidence=None)
        self.assertTrue(p.has_observed_artifact())

    def test_has_observed_artifact_via_evaluative_evidence(self):
        p = self._grounded_prompt(file_path=None)
        self.assertTrue(p.has_observed_artifact())

    def test_has_observed_artifact_false_when_vague(self):
        p = self._grounded_prompt(file_path=None, evaluative_evidence="   ")
        self.assertFalse(p.has_observed_artifact())

    def test_distinguishes_evidence_requires_all_three(self):
        self.assertTrue(self._grounded_prompt().distinguishes_evidence())
        self.assertFalse(
            self._grounded_prompt(directive_evidence=None).distinguishes_evidence())
        self.assertFalse(
            self._grounded_prompt(expected_next_state="").distinguishes_evidence())

    def test_is_focused_true_for_small_grounded_prompt(self):
        self.assertTrue(self._grounded_prompt().is_focused())

    def test_is_focused_false_when_criteria_sprawl(self):
        many = [f"criterion {i}" for i in range(MAX_FOCUSED_CRITERIA + 1)]
        self.assertFalse(self._grounded_prompt(acceptance_criteria=many).is_focused())

    def test_is_focused_false_without_artifact(self):
        p = self._grounded_prompt(file_path=None, evaluative_evidence=None)
        self.assertFalse(p.is_focused())

    def test_collect_signal_is_signal_collection_prompt(self):
        p = Prompt.collect_signal(
            Perspective.ANALYTICS,
            "No test output yet",
            missing_signal="No test run recorded",
            how_to_collect="Run the test suite once",
            expected_signal="A test report exists",
        )
        self.assertTrue(p.is_signal_collection_prompt())
        self.assertIn(SIGNAL_COLLECTION_TAG, p.tags)
        # A collect-signal prompt still distinguishes the three feedback signals.
        self.assertTrue(p.distinguishes_evidence())
        self.assertEqual(p.priority, Priority.INFO)

    def test_regular_prompt_is_not_signal_collection(self):
        self.assertFalse(self._grounded_prompt().is_signal_collection_prompt())

    def test_collect_signal_does_not_duplicate_tag(self):
        p = Prompt.collect_signal(
            Perspective.ANALYTICS,
            "t",
            missing_signal="m",
            how_to_collect="h",
            expected_signal="e",
            tags=[SIGNAL_COLLECTION_TAG, "extra"],
        )
        self.assertEqual(p.tags.count(SIGNAL_COLLECTION_TAG), 1)
        self.assertIn("extra", p.tags)


class TestPerspectivePromptInvariants(unittest.TestCase):
    """AC1-AC3 over prompts emitted by the real perspective analyzers."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp())
        # A minimal project that triggers several prompt types:
        #  - no README.md          -> UserPerspective critical prompt
        #  - no test files         -> TestPerspective critical prompt
        #  - a source file w/ TODO -> DebugPerspective prompt
        src = self.tmp_dir / "src"
        src.mkdir()
        (src / "app.py").write_text(
            "# TODO: handle the empty-input case\n"
            "def run(x):\n"
            "    return x\n"
        )
        self.state = OrganismState()

    def tearDown(self):
        shutil.rmtree(self.tmp_dir)

    def _all_prompts(self):
        prompts = []
        for cls in (UserPerspective, TestPerspective, SystemPerspective,
                    AnalyticsPerspective, DebugPerspective):
            _metrics, ps = cls(self.tmp_dir, self.state).analyze()
            prompts.extend(ps)
        return prompts

    def test_prompts_are_generated(self):
        self.assertGreater(len(self._all_prompts()), 0)

    def test_ac1_every_prompt_references_observed_artifact(self):
        for p in self._all_prompts():
            with self.subTest(title=p.title):
                self.assertTrue(
                    p.has_observed_artifact(),
                    f"prompt '{p.title}' lacks a concrete observed artifact",
                )

    def test_ac2_every_prompt_distinguishes_evidence(self):
        for p in self._all_prompts():
            with self.subTest(title=p.title):
                self.assertTrue(
                    p.distinguishes_evidence(),
                    f"prompt '{p.title}' does not split evaluative/directive/"
                    f"expected evidence",
                )

    def test_ac3_every_prompt_is_focused(self):
        for p in self._all_prompts():
            with self.subTest(title=p.title):
                self.assertTrue(
                    p.is_focused(),
                    f"prompt '{p.title}' is not focused (no artifact or too "
                    f"many acceptance criteria)",
                )


class TestMissingEvidenceCollectSignal(unittest.TestCase):
    """AC4: missing evidence yields a collect-signal-first prompt."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp())
        self.state = OrganismState()

    def tearDown(self):
        shutil.rmtree(self.tmp_dir)

    def test_empty_history_produces_collect_signal_prompt(self):
        self.state.fitness_history = []
        _metrics, prompts = AnalyticsPerspective(self.tmp_dir, self.state).analyze()
        self.assertEqual(len(prompts), 1)
        prompt = prompts[0]
        # It is a collect-signal-first prompt, not a speculative fix.
        self.assertTrue(prompt.is_signal_collection_prompt())
        self.assertIn("Insufficient", prompt.title)
        # It still names the missing observable signal and its target state.
        self.assertTrue(prompt.has_observed_artifact())
        self.assertTrue(prompt.distinguishes_evidence())

    def test_sufficient_history_does_not_collect_signal(self):
        self.state.fitness_history = [
            {"overall": 0.5, "generation": 0},
            {"overall": 0.6, "generation": 1},
        ]
        _metrics, prompts = AnalyticsPerspective(self.tmp_dir, self.state).analyze()
        for p in prompts:
            self.assertFalse(p.is_signal_collection_prompt())


if __name__ == "__main__":
    unittest.main()
