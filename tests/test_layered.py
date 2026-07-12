"""Tests for layered flow analysis (increment 0015).

Covers layer classification (UI-only / service-only / cross-layer) and the
prompt factories that name the concrete artifact and the next state to verify.
"""

import shutil
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from models import OrganismState, Perspective, Priority
from layered import (
    Layer,
    LayerScope,
    detect_layers,
    classify_scope,
    has_boundary_signal,
    make_ui_prompt,
    make_client_service_prompt,
    make_cross_layer_prompt,
    build_layered_prompt,
)
from diagnostics import DebugPerspective
from analyzers import GitAnalyzer
from unittest.mock import MagicMock


def _mock_git_analyzer(**overrides):
    mock = MagicMock(spec=GitAnalyzer)
    mock.get_current_hash.return_value = "abc12345"
    mock.get_recent_commits.return_value = overrides.get("commits", [])
    mock.get_uncommitted_changes.return_value = overrides.get("uncommitted", [])
    mock.get_branch.return_value = "main"
    return mock


class TestDetectLayers(unittest.TestCase):

    def test_ui_path(self):
        self.assertIn(Layer.UI, detect_layers(file_path="src/components/Cart.py"))

    def test_ui_extension(self):
        self.assertIn(Layer.UI, detect_layers(file_path="src/widgets/Cart.tsx"))

    def test_client_path(self):
        self.assertIn(Layer.CLIENT, detect_layers(file_path="src/hooks/useCart.py"))

    def test_service_path(self):
        self.assertIn(Layer.SERVICE, detect_layers(file_path="services/cart_api.py"))

    def test_text_hints(self):
        layers = detect_layers(text="the loading spinner never renders after fetch retries")
        self.assertIn(Layer.UI, layers)
        self.assertIn(Layer.CLIENT, layers)

    def test_path_token_boundary(self):
        # "state" must match a real path component, not a substring of a name.
        self.assertNotIn(Layer.CLIENT, detect_layers(file_path="src/stateful_helpers.py"))
        self.assertIn(Layer.CLIENT, detect_layers(file_path="src/state/store.py"))

    def test_no_signal_empty(self):
        self.assertEqual(detect_layers(file_path="foo.py", text="nondescript"), set())


class TestClassifyScope(unittest.TestCase):
    """AC1: prompts can identify UI-only, service-only, or cross-layer."""

    def test_ui_only(self):
        self.assertEqual(
            classify_scope(file_path="src/components/Cart.py", text="button copy is wrong"),
            LayerScope.UI_ONLY,
        )

    def test_service_only(self):
        self.assertEqual(
            classify_scope(file_path="services/cart.py", text="validation rejects valid input"),
            LayerScope.SERVICE_ONLY,
        )

    def test_cross_layer_by_both_layers(self):
        self.assertEqual(
            classify_scope(
                file_path="src/components/Cart.py",
                text="the loading state never clears because the /cart endpoint returns 500",
            ),
            LayerScope.CROSS_LAYER,
        )

    def test_cross_layer_by_boundary_phrase(self):
        # A boundary-mismatch phrase forces cross-layer even from one file.
        self.assertEqual(
            classify_scope(file_path="services/cart.py", text="schema drift on the total field"),
            LayerScope.CROSS_LAYER,
        )

    def test_unknown(self):
        self.assertEqual(
            classify_scope(file_path="foo.py", text="something is off"),
            LayerScope.UNKNOWN,
        )

    def test_has_boundary_signal(self):
        self.assertTrue(has_boundary_signal("status-code mismatch between client and server"))
        self.assertFalse(has_boundary_signal("just a slow query"))


class TestUIPrompt(unittest.TestCase):
    """AC2: UI prompts mention the affected component and the state transition."""

    def test_mentions_component_and_transition(self):
        p = make_ui_prompt(
            title="Cart badge stuck spinning",
            component="CartBadge",
            state_transition="loading->success",
        )
        blob = " ".join([p.description, p.expected_next_state] + p.acceptance_criteria)
        self.assertIn("CartBadge", blob)
        self.assertIn("loading->success", blob)
        self.assertIn(LayerScope.UI_ONLY.value, p.tags)
        self.assertIn("ui", p.tags)

    def test_expected_next_state_present(self):
        p = make_ui_prompt("t", "Modal", "empty->loading")
        self.assertTrue(p.expected_next_state)
        self.assertIn("Modal", p.expected_next_state)


class TestClientServicePrompt(unittest.TestCase):
    """AC3: client-service prompts mention route, contract, or error path."""

    def test_mentions_route_and_contract(self):
        p = make_client_service_prompt(
            title="Cart total wrong",
            route="POST /api/cart",
            contract="CartDTO",
        )
        blob = " ".join([p.description] + p.acceptance_criteria)
        self.assertIn("POST /api/cart", blob)
        self.assertIn("CartDTO", blob)
        self.assertIn(LayerScope.SERVICE_ONLY.value, p.tags)

    def test_mentions_error_path(self):
        p = make_client_service_prompt(
            title="Checkout 500s",
            route="POST /checkout",
            error_path="payment declined",
        )
        blob = " ".join([p.description] + p.acceptance_criteria)
        self.assertIn("POST /checkout", blob)
        self.assertIn("payment declined", blob)

    def test_route_only_still_names_focus(self):
        p = make_client_service_prompt(title="t", route="/cart")
        self.assertIn("/cart", p.description)


class TestCrossLayerPrompt(unittest.TestCase):
    """AC4: cross-layer issues require both caller and callee verified."""

    def test_requires_both_sides_verified(self):
        p = make_cross_layer_prompt(
            title="Cart count mismatch",
            component="CartBadge",
            route="GET /api/cart",
        )
        criteria = " ".join(p.acceptance_criteria).lower()
        self.assertIn("caller", criteria)
        self.assertIn("callee", criteria)
        self.assertIn("client", criteria)
        self.assertIn("service", criteria)
        self.assertIn(LayerScope.CROSS_LAYER.value, p.tags)

    def test_priority_high(self):
        p = make_cross_layer_prompt("t", "Comp", "/route")
        self.assertEqual(p.priority, Priority.HIGH)

    def test_mentions_boundary_drift(self):
        p = make_cross_layer_prompt("t", "Comp", "/route")
        self.assertIn("drift", p.description.lower())


class TestBuildLayeredPrompt(unittest.TestCase):
    """AC1: build_layered_prompt classifies then dispatches to the right factory."""

    def test_ui_dispatch(self):
        p = build_layered_prompt(
            title="Copy wrong",
            file_path="src/components/Cart.py",
            text="button copy typo",
        )
        self.assertIn(LayerScope.UI_ONLY.value, p.tags)

    def test_service_dispatch(self):
        p = build_layered_prompt(
            title="Validation bug",
            file_path="services/cart.py",
            text="validation rejects valid input",
        )
        self.assertIn(LayerScope.SERVICE_ONLY.value, p.tags)

    def test_cross_layer_dispatch(self):
        p = build_layered_prompt(
            title="Cart drift",
            file_path="services/cart.py",
            text="schema drift on total field",
            component="CartBadge",
            route="GET /api/cart",
        )
        self.assertIn(LayerScope.CROSS_LAYER.value, p.tags)
        criteria = " ".join(p.acceptance_criteria).lower()
        self.assertIn("caller", criteria)
        self.assertIn("callee", criteria)

    def test_unknown_dispatch(self):
        p = build_layered_prompt(title="Mystery", file_path="foo.py", text="unclear")
        self.assertIn("layer:unknown", p.tags)


class TestDebugPerspectiveIntegration(unittest.TestCase):
    """AC1/AC4 live in the pipeline: DebugPerspective tags issues by layer."""

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp()
        self.state = OrganismState()

    def tearDown(self):
        shutil.rmtree(self.tmp_dir)

    def _make_analyzer(self):
        analyzer = DebugPerspective(Path(self.tmp_dir), self.state)
        analyzer.git_analyzer = _mock_git_analyzer()
        return analyzer

    def test_ui_file_todo_tagged_ui_only(self):
        comp = Path(self.tmp_dir) / "components"
        comp.mkdir()
        (comp / "cart_view.py").write_text(
            "# TODO: loading spinner never clears in the cart view\n"
        )
        metrics, prompts = self._make_analyzer().analyze()
        tagged = [p for p in prompts if LayerScope.UI_ONLY.value in p.tags]
        self.assertGreater(len(tagged), 0)

    def test_service_file_todo_tagged_service_only(self):
        svc = Path(self.tmp_dir) / "services"
        svc.mkdir()
        (svc / "cart_api.py").write_text(
            "# TODO: validation rejects a valid quantity on the route\n"
        )
        metrics, prompts = self._make_analyzer().analyze()
        tagged = [p for p in prompts if LayerScope.SERVICE_ONLY.value in p.tags]
        self.assertGreater(len(tagged), 0)

    def test_cross_layer_todo_gets_dual_verify_criterion(self):
        comp = Path(self.tmp_dir) / "components"
        comp.mkdir()
        (comp / "cart_view.py").write_text(
            "# FIXME: cart badge count wrong due to schema drift on /api/cart\n"
        )
        metrics, prompts = self._make_analyzer().analyze()
        cross = [p for p in prompts if LayerScope.CROSS_LAYER.value in p.tags]
        self.assertGreater(len(cross), 0)
        criteria = " ".join(cross[0].acceptance_criteria).lower()
        self.assertIn("caller", criteria)
        self.assertIn("callee", criteria)

    def test_non_file_prompt_not_tagged(self):
        # An uncommitted-changes prompt has no file_path; it must be skipped
        # without error.
        analyzer = self._make_analyzer()
        analyzer.git_analyzer = _mock_git_analyzer(uncommitted=["M x.py"])
        metrics, prompts = analyzer.analyze()
        uncommitted = [p for p in prompts if "uncommitted" in p.title.lower()]
        self.assertGreater(len(uncommitted), 0)
        for scope in LayerScope:
            self.assertNotIn(scope.value, uncommitted[0].tags)


if __name__ == "__main__":
    unittest.main()
