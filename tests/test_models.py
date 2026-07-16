"""Tests for models: enums, data classes, and OrganismState."""

import json
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from models import (
    DevelopmentStage,
    Layer,
    Perspective,
    Priority,
    Prompt,
    FileAnalysis,
    OrganismState,
    classify_layer,
    make_collect_signal_prompt,
    make_layered_prompt,
)


class TestEnums(unittest.TestCase):

    def test_development_stages(self):
        self.assertEqual(DevelopmentStage.EMBRYONIC.value, "embryonic")
        self.assertEqual(DevelopmentStage.GROWTH.value, "growth")
        self.assertEqual(DevelopmentStage.MATURATION.value, "maturation")
        self.assertEqual(DevelopmentStage.HOMEOSTASIS.value, "homeostasis")

    def test_perspectives(self):
        self.assertEqual(len(Perspective), 5)
        values = [p.value for p in Perspective]
        self.assertIn("user", values)
        self.assertIn("test", values)
        self.assertIn("system", values)
        self.assertIn("analytics", values)
        self.assertIn("debug", values)

    def test_priority_ordering(self):
        self.assertLess(Priority.CRITICAL.value, Priority.HIGH.value)
        self.assertLess(Priority.HIGH.value, Priority.MEDIUM.value)
        self.assertLess(Priority.MEDIUM.value, Priority.LOW.value)
        self.assertLess(Priority.LOW.value, Priority.INFO.value)


class TestPromptDataclass(unittest.TestCase):

    def test_prompt_creation_minimal(self):
        p = Prompt(
            perspective=Perspective.USER,
            priority=Priority.HIGH,
            title="Test prompt",
            description="A test description",
        )
        self.assertEqual(p.perspective, Perspective.USER)
        self.assertEqual(p.priority, Priority.HIGH)
        self.assertIsNone(p.file_path)
        self.assertIsNone(p.line_number)
        self.assertEqual(p.acceptance_criteria, [])
        self.assertEqual(p.tags, [])

    def test_prompt_creation_full(self):
        p = Prompt(
            perspective=Perspective.SYSTEM,
            priority=Priority.CRITICAL,
            title="Refactor module",
            description="Module too complex",
            file_path="src/module.py",
            line_number=42,
            metric_current=15.0,
            metric_target=10.0,
            evaluative_evidence="High cyclomatic complexity",
            directive_evidence="Extract logic",
            expected_next_state="Complexity is <= 10.0",
            acceptance_criteria=["Reduce complexity"],
            tags=["refactoring"],
        )
        self.assertEqual(p.file_path, "src/module.py")
        self.assertEqual(p.line_number, 42)
        self.assertEqual(p.metric_current, 15.0)
        self.assertEqual(p.evaluative_evidence, "High cyclomatic complexity")
        self.assertEqual(p.directive_evidence, "Extract logic")
        self.assertEqual(p.expected_next_state, "Complexity is <= 10.0")
        self.assertIn("Reduce complexity", p.acceptance_criteria)


class TestCollectSignalPrompt(unittest.TestCase):
    """Increment 0014, AC4: missing evidence -> collect-signal prompt, not a guess."""

    def test_returns_info_priority_prompt(self):
        p = make_collect_signal_prompt(
            perspective=Perspective.DEBUG,
            title="unconfirmed issue in module.py",
            missing_evidence="CodeAnalyzer flagged 'Syntax error in file' with no line",
            how_to_collect="Run `python -m py_compile module.py`",
            expected_next_state="py_compile output names the precise error",
            file_path="module.py",
        )
        self.assertEqual(p.priority, Priority.INFO)
        self.assertEqual(p.perspective, Perspective.DEBUG)
        self.assertIn("collect-signal", p.tags)

    def test_evidence_fields_carry_missing_and_collection_hint(self):
        p = make_collect_signal_prompt(
            perspective=Perspective.DEBUG,
            title="blank marker",
            missing_evidence="Comment carries no description text",
            how_to_collect="Open the file and read the surrounding code",
            expected_next_state="The comment states a concrete issue",
        )
        self.assertEqual(p.evaluative_evidence, "Comment carries no description text")
        self.assertEqual(p.directive_evidence, "Open the file and read the surrounding code")
        self.assertEqual(p.expected_next_state, "The comment states a concrete issue")
        # No evidence collected yet -> acceptance criteria defaults to the collection step itself
        self.assertEqual(p.acceptance_criteria, ["Open the file and read the surrounding code"])

    def test_extra_tags_are_preserved_alongside_collect_signal(self):
        p = make_collect_signal_prompt(
            perspective=Perspective.DEBUG,
            title="x",
            missing_evidence="x",
            how_to_collect="x",
            expected_next_state="x",
            tags=["fixme"],
        )
        self.assertIn("fixme", p.tags)
        self.assertIn("collect-signal", p.tags)


class TestClassifyLayer(unittest.TestCase):
    """Increment 0015, AC1: identify UI-only, service-only, or cross-layer."""

    def test_ui_keyword_classifies_as_ui(self):
        self.assertEqual(
            classify_layer("fix the loading spinner in the UserList component"),
            Layer.UI,
        )

    def test_service_keyword_classifies_as_service(self):
        self.assertEqual(
            classify_layer("the /api/users route returns a 500 response"),
            Layer.SERVICE,
        )

    def test_both_signals_classify_as_cross_layer(self):
        self.assertEqual(
            classify_layer("the dropdown component renders stale data from the api route"),
            Layer.CROSS_LAYER,
        )

    def test_explicit_boundary_keyword_classifies_as_cross_layer(self):
        self.assertEqual(
            classify_layer("status-code mismatch between client and server"),
            Layer.CROSS_LAYER,
        )

    def test_no_signal_classifies_as_unknown(self):
        self.assertEqual(classify_layer("rename this variable"), Layer.UNKNOWN)

    def test_ui_file_suffix_biases_ui(self):
        self.assertEqual(classify_layer("fix this", "src/App.tsx"), Layer.UI)

    def test_service_file_suffix_biases_service(self):
        self.assertEqual(classify_layer("fix this", "src/handler.py"), Layer.SERVICE)

    def test_word_boundary_avoids_false_positive(self):
        # "view" must not match inside "review"; "overview" alone is not a UI signal.
        self.assertEqual(classify_layer("write an overview of the review process"),
                         Layer.UNKNOWN)


class TestLayeredPrompt(unittest.TestCase):
    """Increment 0015: layer-scoped prompts (AC1-AC4)."""

    def test_ui_prompt_names_component_and_state_transition(self):
        # AC2: UI prompts mention the affected view/component and the
        # state transition that must be verified.
        p = make_layered_prompt(
            perspective=Perspective.DEBUG,
            layer=Layer.UI,
            title="Empty state missing on UserList",
            symptom="UserList shows nothing while loading",
            component="UserList",
            state_transition="loading -> empty",
        )
        self.assertIn("ui", p.tags)
        blob = " ".join(p.acceptance_criteria + [p.directive_evidence, p.expected_next_state])
        self.assertIn("UserList", blob)
        self.assertIn("loading -> empty", blob)

    def test_service_prompt_names_route_contract_error_path(self):
        # AC3: client-service prompts mention the route, contract, or error path.
        p = make_layered_prompt(
            perspective=Perspective.DEBUG,
            layer=Layer.SERVICE,
            title="500 on user creation",
            symptom="POST /api/users returns 500 on duplicate email",
            route="POST /api/users",
            contract="UserCreateDTO",
            error_path="duplicate-email validation",
        )
        self.assertIn("service", p.tags)
        blob = " ".join(p.acceptance_criteria + [p.directive_evidence])
        self.assertIn("POST /api/users", blob)
        self.assertIn("UserCreateDTO", blob)
        self.assertIn("duplicate-email validation", blob)

    def test_cross_layer_prompt_requires_caller_and_callee_verification(self):
        # AC4: cross-layer issues are not complete until BOTH caller and
        # callee behavior are verified.
        p = make_layered_prompt(
            perspective=Perspective.DEBUG,
            layer=Layer.CROSS_LAYER,
            title="Field naming drift on user profile",
            symptom="client reads user.name but api returns full_name",
            component="ProfileCard",
            route="GET /api/user",
        )
        self.assertIn("cross-layer", p.tags)
        criteria_blob = " ".join(p.acceptance_criteria).lower()
        self.assertIn("caller", criteria_blob)
        self.assertIn("callee", criteria_blob)
        self.assertIn("agree", p.expected_next_state.lower())

    def test_layer_tag_is_always_present(self):
        # AC1: the prompt records which layer it belongs to.
        for layer in (Layer.UI, Layer.SERVICE, Layer.CROSS_LAYER):
            p = make_layered_prompt(
                perspective=Perspective.DEBUG,
                layer=layer,
                title="x",
                symptom="y",
            )
            self.assertIn(layer.value, p.tags)


class TestFileAnalysis(unittest.TestCase):

    def test_file_analysis_defaults(self):
        fa = FileAnalysis(
            path="test.py",
            lines=100,
            functions=5,
            classes=1,
            imports=3,
            complexity=5.0,
            has_tests=False,
        )
        self.assertEqual(fa.issues, [])
        self.assertFalse(fa.has_tests)


class TestOrganismState(unittest.TestCase):

    def test_default_state(self):
        state = OrganismState()
        self.assertEqual(state.generation, 0)
        self.assertEqual(state.development_stage, "embryonic")
        self.assertEqual(state.fitness_scores, {})
        self.assertEqual(state.fitness_history, [])

    def test_get_stage_embryonic(self):
        state = OrganismState(generation=0)
        self.assertEqual(state.get_stage(), DevelopmentStage.EMBRYONIC)
        state.generation = 3
        self.assertEqual(state.get_stage(), DevelopmentStage.EMBRYONIC)

    def test_get_stage_growth(self):
        state = OrganismState(generation=4)
        self.assertEqual(state.get_stage(), DevelopmentStage.GROWTH)
        state.generation = 10
        self.assertEqual(state.get_stage(), DevelopmentStage.GROWTH)

    def test_get_stage_maturation(self):
        state = OrganismState(generation=11)
        self.assertEqual(state.get_stage(), DevelopmentStage.MATURATION)
        state.generation = 20
        self.assertEqual(state.get_stage(), DevelopmentStage.MATURATION)

    def test_get_stage_homeostasis(self):
        state = OrganismState(generation=21)
        self.assertEqual(state.get_stage(), DevelopmentStage.HOMEOSTASIS)
        state.generation = 100
        self.assertEqual(state.get_stage(), DevelopmentStage.HOMEOSTASIS)

    def test_save_and_load(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            path = Path(f.name)
        try:
            state = OrganismState(generation=5)
            state.fitness_scores = {"user": 0.8, "test": 0.6}
            state.save(path)

            loaded = OrganismState.load(path)
            self.assertEqual(loaded.generation, 5)
            self.assertAlmostEqual(loaded.fitness_scores["user"], 0.8)
            self.assertAlmostEqual(loaded.fitness_scores["test"], 0.6)
            self.assertNotEqual(loaded.last_updated, "")
        finally:
            path.unlink()

    def test_load_missing_file(self):
        path = Path("/tmp/nonexistent_state_test.json")
        state = OrganismState.load(path)
        self.assertEqual(state.generation, 0)
        self.assertNotEqual(state.created_at, "")

    def test_load_corrupted_file(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            f.write("not valid json{{{")
            path = Path(f.name)
        try:
            state = OrganismState.load(path)
            self.assertEqual(state.generation, 0)
        finally:
            path.unlink()


if __name__ == "__main__":
    unittest.main()
