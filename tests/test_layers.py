"""Tests for layered UI and client-service flow analysis (increment 0015)."""

import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from models import Layer, Priority
from layers import (
    classify_layer,
    classify_flow,
    LayeredFlowAnalyzer,
)


class TestClassifyLayer(unittest.TestCase):

    def test_ui_by_extension(self):
        self.assertEqual(classify_layer("src/UserList.tsx"), Layer.UI)
        self.assertEqual(classify_layer("styles/main.css"), Layer.UI)
        self.assertEqual(classify_layer("app/Home.vue"), Layer.UI)

    def test_ui_by_keyword(self):
        self.assertEqual(classify_layer("src/components/user_list.js"), Layer.UI)
        self.assertEqual(classify_layer("pages/dashboard.js"), Layer.UI)

    def test_client_by_keyword(self):
        self.assertEqual(classify_layer("src/client/session.js"), Layer.CLIENT)
        self.assertEqual(classify_layer("src/hooks/use_orders.js"), Layer.CLIENT)
        self.assertEqual(classify_layer("store/cart.js"), Layer.CLIENT)

    def test_service_by_keyword(self):
        self.assertEqual(classify_layer("api/routes/orders.py"), Layer.SERVICE)
        self.assertEqual(classify_layer("server/controllers/auth.py"), Layer.SERVICE)
        self.assertEqual(classify_layer("app/models/user.py"), Layer.SERVICE)

    def test_service_wins_over_client_when_both_present(self):
        # A file living under an api route is service-side even if "client"
        # appears in the path.
        self.assertEqual(classify_layer("api/client_routes.py"), Layer.SERVICE)

    def test_unknown_when_no_signal(self):
        self.assertEqual(classify_layer("README.md"), Layer.UNKNOWN)
        self.assertEqual(classify_layer(""), Layer.UNKNOWN)

    def test_extension_beats_keyword(self):
        # .tsx wins even under a server/ directory.
        self.assertEqual(classify_layer("server/AdminPanel.tsx"), Layer.UI)


class TestClassifyFlow(unittest.TestCase):
    """AC1: flows identified as UI-only, service-only, or cross-layer."""

    def test_ui_only(self):
        self.assertEqual(
            classify_flow(["src/components/Cart.tsx", "styles/cart.css"]),
            Layer.UI,
        )

    def test_service_only(self):
        self.assertEqual(
            classify_flow(["api/routes/cart.py", "app/models/cart.py"]),
            Layer.SERVICE,
        )

    def test_cross_layer_ui_and_service(self):
        self.assertEqual(
            classify_flow(["src/components/Cart.tsx", "api/routes/cart.py"]),
            Layer.CROSS_LAYER,
        )

    def test_cross_layer_client_and_service(self):
        self.assertEqual(
            classify_flow(["src/hooks/use_cart.js", "server/controllers/cart.py"]),
            Layer.CROSS_LAYER,
        )

    def test_unknown_flow(self):
        self.assertEqual(classify_flow(["README.md", "LICENSE"]), Layer.UNKNOWN)
        self.assertEqual(classify_flow([]), Layer.UNKNOWN)


class TestBuildPrompt(unittest.TestCase):

    def setUp(self):
        self.analyzer = LayeredFlowAnalyzer()

    def test_ui_prompt_mentions_view_and_transition(self):
        """AC2: UI prompts name the view/component and the state transition."""
        p = self.analyzer.build_prompt(
            ["src/components/Cart.tsx"],
            state_transition="loading -> error",
        )
        self.assertIn(Layer.UI.value, p.tags)
        self.assertIn("Cart.tsx", p.description)
        self.assertIn("loading -> error", p.description)
        # The evidence explicitly carries both required elements.
        self.assertIn("Cart.tsx", p.evaluative_evidence)
        self.assertIn("loading -> error", p.evaluative_evidence)

    def test_service_prompt_mentions_route_and_error_path(self):
        """AC3: client-service prompts name the route/contract/error path."""
        p = self.analyzer.build_prompt(
            ["api/routes/orders.py"],
            boundary_symptom="500 on empty cart",
        )
        self.assertIn(Layer.SERVICE.value, p.tags)
        self.assertIn("orders.py", p.description)
        self.assertIn("500 on empty cart", p.description)
        self.assertIn("orders.py", p.evaluative_evidence)

    def test_cross_layer_prompt_requires_both_sides(self):
        """AC4: cross-layer issues need both caller and callee verified."""
        p = self.analyzer.build_prompt(
            ["src/components/Cart.tsx", "api/routes/cart.py"],
        )
        self.assertIn(Layer.CROSS_LAYER.value, p.tags)
        self.assertEqual(p.priority, Priority.HIGH)
        # Both the caller and callee are named.
        self.assertIn("Cart.tsx", p.description)
        self.assertIn("cart.py", p.description)
        # Acceptance criteria demand verifying BOTH sides.
        joined = " ".join(p.acceptance_criteria).lower()
        self.assertIn("caller", joined)
        self.assertIn("callee", joined)
        # Not complete until both verified.
        self.assertIn("not complete until both", p.description.lower())

    def test_empty_paths_returns_none(self):
        self.assertIsNone(self.analyzer.build_prompt([]))

    def test_unknown_flow_returns_none(self):
        self.assertIsNone(self.analyzer.build_prompt(["README.md"]))

    def test_analyzer_delegates_classification(self):
        self.assertEqual(
            self.analyzer.classify_layer("api/routes/x.py"), Layer.SERVICE
        )
        self.assertEqual(
            self.analyzer.classify_flow(
                ["src/components/X.tsx", "api/routes/x.py"]
            ),
            Layer.CROSS_LAYER,
        )


if __name__ == "__main__":
    unittest.main()
