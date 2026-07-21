"""Tests for models: enums, data classes, and OrganismState."""

import json
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from models import (
    DevelopmentStage,
    Perspective,
    Priority,
    Prompt,
    Layer,
    FileAnalysis,
    OrganismState,
    make_collect_signal_prompt,
    make_layered_prompt,
    classify_layer,
    combine_layers,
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


class TestLayerClassification(unittest.TestCase):
    """Increment 0015, AC1: classify an artifact into its flow layer."""

    def test_ui_by_extension(self):
        self.assertEqual(classify_layer("components/Button.tsx"), Layer.UI)
        self.assertEqual(classify_layer("src/styles/app.css"), Layer.UI)
        self.assertEqual(classify_layer("Home.jsx"), Layer.UI)

    def test_ui_by_directory_hint(self):
        self.assertEqual(classify_layer("app/pages/home.py"), Layer.UI)
        self.assertEqual(classify_layer("views/dashboard.py"), Layer.UI)

    def test_client_layer(self):
        self.assertEqual(classify_layer("client/hooks/useUser.ts"), Layer.CLIENT)
        self.assertEqual(classify_layer("store/reducers/cart.js"), Layer.CLIENT)

    def test_service_layer(self):
        self.assertEqual(classify_layer("services/user_service.py"), Layer.SERVICE)
        self.assertEqual(classify_layer("server/controllers/auth.py"), Layer.SERVICE)
        self.assertEqual(classify_layer("api/routes.py"), Layer.SERVICE)

    def test_cross_layer_when_hints_disagree(self):
        # An artifact carrying both client and service hints spans the boundary.
        self.assertEqual(classify_layer("client/service_client.py"), Layer.CROSS_LAYER)

    def test_unknown_when_no_hint(self):
        self.assertEqual(classify_layer("utils/helpers.py"), Layer.UNKNOWN)
        self.assertEqual(classify_layer("README.md"), Layer.UNKNOWN)

    def test_unknown_for_empty_or_none(self):
        self.assertEqual(classify_layer(""), Layer.UNKNOWN)
        self.assertEqual(classify_layer(None), Layer.UNKNOWN)

    def test_windows_style_paths(self):
        self.assertEqual(classify_layer("src\\components\\Modal.tsx"), Layer.UI)


class TestCombineLayers(unittest.TestCase):
    """Increment 0015, AC1: an issue spanning artifacts collapses to one layer."""

    def test_disagreeing_layers_are_cross_layer(self):
        self.assertEqual(combine_layers([Layer.UI, Layer.SERVICE]), Layer.CROSS_LAYER)

    def test_agreeing_layers_keep_single_layer(self):
        self.assertEqual(combine_layers([Layer.SERVICE, Layer.SERVICE]), Layer.SERVICE)

    def test_explicit_cross_layer_propagates(self):
        self.assertEqual(combine_layers([Layer.CROSS_LAYER, Layer.UI]), Layer.CROSS_LAYER)

    def test_unknowns_collapse_to_unknown(self):
        self.assertEqual(combine_layers([Layer.UNKNOWN, Layer.UNKNOWN]), Layer.UNKNOWN)
        self.assertEqual(combine_layers([]), Layer.UNKNOWN)

    def test_unknown_is_ignored_when_a_known_layer_is_present(self):
        self.assertEqual(combine_layers([Layer.UNKNOWN, Layer.CLIENT]), Layer.CLIENT)


class TestMakeLayeredPrompt(unittest.TestCase):
    """Increment 0015, AC1-AC4: layer-aware prompts with layer-appropriate criteria."""

    def test_records_layer_and_tag(self):
        p = make_layered_prompt(
            perspective=Perspective.DEBUG,
            layer=Layer.SERVICE,
            title="issue",
            description="desc",
            route="POST /orders",
        )
        self.assertEqual(p.layer, "service")
        self.assertIn("layer:service", p.tags)

    def test_ui_prompt_names_component_and_state_transition(self):
        """AC2: UI prompts mention the view/component and the state transition."""
        p = make_layered_prompt(
            perspective=Perspective.USER,
            layer=Layer.UI,
            title="Empty cart shows nothing",
            description="desc",
            component="CartView",
            state_transition="the empty state",
        )
        joined = " ".join(p.acceptance_criteria)
        self.assertIn("CartView", joined)
        self.assertIn("empty state", joined)

    def test_client_prompt_names_route_and_error_path(self):
        """AC3: client prompts mention the route/contract/error path."""
        p = make_layered_prompt(
            perspective=Perspective.DEBUG,
            layer=Layer.CLIENT,
            title="Retry not firing",
            description="desc",
            route="GET /api/user",
        )
        joined = " ".join(p.acceptance_criteria)
        self.assertIn("GET /api/user", joined)
        self.assertIn("error path", joined)

    def test_service_prompt_names_route_and_contract(self):
        """AC3: service prompts mention the route/contract/error path."""
        p = make_layered_prompt(
            perspective=Perspective.DEBUG,
            layer=Layer.SERVICE,
            title="Validation missing",
            description="desc",
            route="POST /orders",
        )
        joined = " ".join(p.acceptance_criteria)
        self.assertIn("POST /orders", joined)
        self.assertTrue(any("validation" in c.lower() for c in p.acceptance_criteria))

    def test_cross_layer_requires_both_caller_and_callee(self):
        """AC4: cross-layer issues verify both caller and callee before done."""
        p = make_layered_prompt(
            perspective=Perspective.DEBUG,
            layer=Layer.CROSS_LAYER,
            title="Status code mismatch",
            description="desc",
            caller="fetchOrders() in cart client",
            callee="GET /orders handler",
        )
        joined = " ".join(p.acceptance_criteria).lower()
        self.assertIn("caller", joined)
        self.assertIn("callee", joined)
        self.assertIn("both client and service", joined)
        self.assertIn("cross-layer", p.tags)

    def test_custom_acceptance_criteria_override_defaults(self):
        p = make_layered_prompt(
            perspective=Perspective.DEBUG,
            layer=Layer.UI,
            title="x",
            description="d",
            acceptance_criteria=["only this"],
        )
        self.assertEqual(p.acceptance_criteria, ["only this"])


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
