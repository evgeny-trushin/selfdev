"""Tests for plan.py — inc_token, adhoc_increment, prompt assembly, CLI."""

import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import plan  # noqa: E402


class IncTokenTests(unittest.TestCase):
    def test_numbered_increment_returns_zero_padded_number(self):
        inc = {"number": 14, "title": "anything"}
        self.assertEqual(plan.inc_token(inc), "0014")

    def test_numbered_increment_pads_single_digit(self):
        inc = {"number": 3, "title": "anything"}
        self.assertEqual(plan.inc_token(inc), "0003")

    def test_adhoc_with_title_uses_slug(self):
        inc = {"number": None, "title": "Design Dark Mode Toggle"}
        self.assertEqual(plan.inc_token(inc), "design_dark_mode_toggle")

    def test_adhoc_with_empty_title_falls_back_to_adhoc(self):
        inc = {"number": None, "title": ""}
        self.assertEqual(plan.inc_token(inc), "adhoc")

    def test_adhoc_truncates_long_titles_to_40_chars(self):
        inc = {"number": None, "title": "a" * 100}
        self.assertEqual(plan.inc_token(inc), "a" * 40)


class AdhocIncrementTests(unittest.TestCase):
    def test_shape_matches_parse_increment_keys(self):
        inc = plan.adhoc_increment("Design dark mode toggle")
        self.assertEqual(
            set(inc.keys()),
            {"number", "status", "title", "description",
             "principles", "acceptance_criteria", "raw", "path"},
        )

    def test_number_is_none_status_is_adhoc(self):
        inc = plan.adhoc_increment("anything")
        self.assertIsNone(inc["number"])
        self.assertEqual(inc["status"], "adhoc")
        self.assertIsNone(inc["path"])

    def test_title_truncates_to_60_chars(self):
        inc = plan.adhoc_increment("x" * 200)
        self.assertEqual(inc["title"], "x" * 60)

    def test_description_preserves_full_text(self):
        text = "Fix flaky upload test that intermittently hangs on CI"
        inc = plan.adhoc_increment(text)
        self.assertEqual(inc["description"], text)

    def test_strips_surrounding_whitespace(self):
        inc = plan.adhoc_increment("  design X  \n")
        self.assertEqual(inc["description"], "design X")
        self.assertEqual(inc["title"], "design X")

    def test_principles_and_criteria_default_empty(self):
        inc = plan.adhoc_increment("anything")
        self.assertEqual(inc["principles"], [])
        self.assertEqual(inc["acceptance_criteria"], [])


class TokenisedPathsTests(unittest.TestCase):
    def _inc(self, number=None, title="design X"):
        return {
            "number": number, "title": title, "description": title,
            "principles": [], "acceptance_criteria": ["the change is visible"],
            "raw": title, "path": None, "status": "adhoc" if number is None else "todo",
        }

    def test_state_before_numbered_uses_zero_padded_token(self):
        out = plan.state_before(self._inc(number=14))
        self.assertIn("/tmp/plan_before_0014.png", out)
        self.assertNotIn("{inc[", out)

    def test_state_before_adhoc_uses_slug_token(self):
        out = plan.state_before(self._inc(title="Design Dark Mode"))
        self.assertIn("/tmp/plan_before_design_dark_mode.png", out)

    def test_state_after_diff_line_is_substituted(self):
        out = plan.state_after(self._inc(number=14))
        # The diff line must contain real paths, never literal "{inc['number']:04d}".
        self.assertIn("/tmp/plan_before_0014.png", out)
        self.assertIn("/tmp/plan_after_0014.png", out)
        self.assertNotIn("{inc['number']", out)

    def test_verification_gate_paths_are_substituted(self):
        out = plan.verification_gates(self._inc(number=14))
        self.assertIn("/tmp/plan_before_0014.png", out)
        self.assertIn("/tmp/plan_after_0014.png", out)

    def test_tdd_plan_numbered_uses_increment_prefix(self):
        out = plan.tdd_plan(self._inc(number=14, title="Add Cache"))
        self.assertIn("tests/test_increment_0014_add_cache.py", out)

    def test_tdd_plan_adhoc_drops_increment_prefix(self):
        out = plan.tdd_plan(self._inc(title="Add Cache"))
        self.assertIn("tests/test_add_cache.py", out)
        self.assertNotIn("test_increment_", out)


class IncrementFilePatternTests(unittest.TestCase):
    def _write_increment(self, todo_dir: Path, filename: str) -> Path:
        path = todo_dir / filename
        path.write_text(
            "# Pattern Increment\n\n"
            "## Description\n"
            "Implement pattern increment.\n\n"
            "## Acceptance Criteria\n"
            "- [ ] Pattern increment works\n",
            encoding="utf-8",
        )
        return path

    def test_current_todo_accepts_any_todo_file_with_one_to_four_digit_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            todo_dir = Path(tmp) / "todo"
            todo_dir.mkdir()
            self._write_increment(todo_dir, "work-10-todo-later.md")
            self._write_increment(todo_dir, "work-2-todo-sooner.md")
            with patch.object(plan, "TODO_DIR", todo_dir):
                current = plan.current_todo()
        self.assertIsNotNone(current)
        self.assertEqual(current.name, "work-2-todo-sooner.md")

    def test_find_increment_accepts_one_to_four_digit_done_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            todo_dir = Path(tmp) / "todo"
            todo_dir.mkdir()
            self._write_increment(todo_dir, "work-3-done-feature.md")
            with patch.object(plan, "TODO_DIR", todo_dir):
                found = plan.find_increment(3)
        self.assertIsNotNone(found)
        self.assertEqual(found.name, "work-3-done-feature.md")

    def test_parse_increment_accepts_custom_done_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            todo_dir = Path(tmp) / "todo"
            todo_dir.mkdir()
            path = self._write_increment(todo_dir, "work-7-done-feature.md")
            parsed = plan.parse_increment(path)
        self.assertEqual(parsed["number"], 7)
        self.assertEqual(parsed["status"], "done")


class BuildPromptTests(unittest.TestCase):
    def _conventions(self):
        return {"X1": "# X1 principle body"}

    def _numbered(self):
        return {
            "number": 14, "status": "todo",
            "title": "Add cache layer",
            "description": "Add an in-memory cache layer in front of the API.",
            "principles": [], "acceptance_criteria": ["cache hits are logged"],
            "raw": "", "path": Path("/tmp/fake.md"),
        }

    def _adhoc(self):
        return plan.adhoc_increment("Design dark mode toggle")

    def test_numbered_header_includes_padded_number(self):
        out = plan.build_plan_prompt(self._numbered(), self._conventions())
        self.assertIn("# PLANNING PROMPT — Increment 0014", out)
        self.assertNotIn("# PLANNING PROMPT — Ad-hoc", out)

    def test_adhoc_header_says_ad_hoc(self):
        out = plan.build_plan_prompt(self._adhoc(), self._conventions())
        self.assertIn("# PLANNING PROMPT — Ad-hoc requirement", out)
        self.assertNotIn("Increment 0000", out)

    def test_opening_directive_present_in_both_modes(self):
        directive = "Read the conventions below once, then apply them."
        self.assertIn(directive, plan.build_plan_prompt(self._numbered(), self._conventions()))
        self.assertIn(directive, plan.build_plan_prompt(self._adhoc(), self._conventions()))

    def test_behavioral_guardrails_are_included_without_repeating_tdd_plan(self):
        out = plan.build_plan_prompt(self._numbered(), self._conventions())
        self.assertIn("## BEHAVIORAL GUARDRAILS", out)
        self.assertIn("Surface assumptions, ambiguity, and tradeoffs before editing.", out)
        self.assertIn("Choose the minimum code path that satisfies the requirement.", out)
        self.assertIn("Touch only lines that trace directly to the request.", out)
        self.assertIn(
            "Use the acceptance criteria plus the TDD and verification gates below as the success contract.",
            out,
        )
        self.assertEqual(out.count("Do not write production code before a failing test."), 1)

    def test_layered_analysis_section_present_in_numbered_prompt(self):
        out = plan.build_plan_prompt(self._numbered(), self._conventions())
        # "Add an in-memory cache layer in front of the API" is a service flow.
        self.assertIn("## LAYERED ANALYSIS", out)
        self.assertIn("Detected layer: **service**", out)

    def test_layered_analysis_section_present_in_queue_free_prompt(self):
        out = plan.build_queue_free_plan_prompt(
            "The submit button shows success even when the API returns an error"
        )
        self.assertIn("## LAYERED ANALYSIS", out)
        self.assertIn("Detected layer: **cross-layer**", out)

    def test_adhoc_requirement_note_present_only_in_adhoc(self):
        note = "Ad-hoc requirement (not tied to a numbered increment)"
        self.assertIn(note, plan.build_plan_prompt(self._adhoc(), self._conventions()))
        self.assertNotIn(note, plan.build_plan_prompt(self._numbered(), self._conventions()))

    def test_numbered_commit_section_uses_increment_template(self):
        out = plan.build_plan_prompt(self._numbered(), self._conventions())
        self.assertIn('git commit -m "increment 0014: add cache layer"', out)
        self.assertIn("./todo.sh", out)

    def test_adhoc_commit_section_uses_conventional_placeholder(self):
        out = plan.build_plan_prompt(self._adhoc(), self._conventions())
        self.assertIn('git commit -m "<type>(<scope>): <one-line summary>"', out)
        # The trailing "advance to the next increment" line is dropped in ad-hoc mode
        # (./todo.sh may still appear elsewhere as a fallback diff example).
        self.assertNotIn("verify and advance to the next increment", out)
        self.assertNotIn('increment 0000', out)


class QueueFreePromptTests(unittest.TestCase):
    def test_default_goal_uses_model_and_summary_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            todo_dir = Path(tmp) / "todo"
            todo_dir.mkdir()
            (todo_dir / "increment_0008_todo_current.md").write_text(
                "# Current\n", encoding="utf-8"
            )

            with patch.object(plan, "TODO_DIR", todo_dir):
                out = plan.build_queue_free_plan_prompt()

        lines = [line for line in out.splitlines() if line.strip()]

        self.assertEqual(
            lines[2],
            "As a result of execution, create the next todo increment file at "
            f"`{todo_dir / 'increment_0009_todo_#OUTPUT_THE_MODEL#_#OUTPUT_THE_SHORT_SUMMARY#.md'}`.",
        )

    def test_prompt_starts_with_exact_next_todo_filepath_goal(self):
        with tempfile.TemporaryDirectory() as tmp:
            todo_dir = Path(tmp) / "todo"
            todo_dir.mkdir()
            (todo_dir / "increment_0007_done_previous.md").write_text(
                "# Previous\n", encoding="utf-8"
            )
            (todo_dir / "increment_0008_todo_current.md").write_text(
                "# Current\n", encoding="utf-8"
            )

            with patch.object(plan, "TODO_DIR", todo_dir):
                out = plan.build_queue_free_plan_prompt("Add dark mode toggle")

        lines = [line for line in out.splitlines() if line.strip()]

        self.assertEqual(lines[0], "# PLANNING PROMPT")
        self.assertEqual(lines[1], "## GOAL")
        self.assertEqual(
            lines[2],
            "As a result of execution, create the next todo increment file at "
            f"`{todo_dir / 'increment_0009_todo_add_dark_mode_toggle.md'}`.",
        )


class CLITests(unittest.TestCase):
    def _run_main(self, argv):
        buf_out, buf_err = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["plan.py", *argv]), \
             patch("sys.stdout", buf_out), patch("sys.stderr", buf_err):
            try:
                plan.main()
            except SystemExit as e:
                return buf_out.getvalue(), buf_err.getvalue(), e.code
        return buf_out.getvalue(), buf_err.getvalue(), 0

    def test_freeform_args_trigger_adhoc_mode(self):
        out, err, code = self._run_main(["design", "dark", "mode", "toggle"])
        self.assertIn("# PLANNING PROMPT", out)
        self.assertIn("design dark mode toggle", out)
        self.assertNotIn("Ad-hoc requirement", out)
        self.assertNotIn("tests/test_", out)
        self.assertNotIn("Todo increments", out)
        self.assertEqual(code, 0)

    def test_increment_plus_freeform_warns_and_uses_queue_free_prompt(self):
        out, err, code = self._run_main(["--increment=14", "design", "X"])
        self.assertIn("# PLANNING PROMPT", out)
        self.assertIn("design X", out)
        self.assertNotIn("Increment 0014", out)
        self.assertNotIn("tests/test_", out)
        self.assertIn("ignoring --increment", err.lower())
        self.assertEqual(code, 0)

    def test_increment_without_freeform_is_rejected_without_increment_output(self):
        out, err, code = self._run_main(["--increment=14"])
        self.assertEqual(out, "")
        self.assertIn("increment selection belongs to todo.sh", err)
        self.assertNotIn("Increment 0014", err)
        self.assertEqual(code, 2)

    def test_all_principles_flag_unchanged(self):
        out, _, code = self._run_main(["--all-principles"])
        self.assertIn("## PROJECT CONVENTIONS", out)
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
