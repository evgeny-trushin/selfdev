"""Tests for layered_analysis: UI / client / service layer classification and
layer-aware prompt generation (increment 0015, R15)."""

import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from models import Perspective, Priority
from layered_analysis import (
    Layer,
    classify_layer,
    classify_scope,
    make_layered_prompt,
    UI_ONLY,
    SERVICE_ONLY,
    CROSS_LAYER,
)


class TestClassifyLayer(unittest.TestCase):
    """AC1: an issue can be located in the UI, client, or service layer."""

    def test_ui_by_extension(self):
        self.assertEqual(classify_layer("src/Button.tsx"), Layer.UI)
        self.assertEqual(classify_layer("styles/main.css"), Layer.UI)
        self.assertEqual(classify_layer("app/Home.vue"), Layer.UI)

    def test_ui_by_directory(self):
        self.assertEqual(classify_layer("components/big.py"), Layer.UI)
        self.assertEqual(classify_layer("src/pages/dashboard.py"), Layer.UI)

    def test_client_by_directory(self):
        self.assertEqual(classify_layer("src/hooks/useOrders.py"), Layer.CLIENT)
        self.assertEqual(classify_layer("client/api.py"), Layer.CLIENT)
        self.assertEqual(classify_layer("store/cart.py"), Layer.CLIENT)

    def test_service_by_directory(self):
        self.assertEqual(classify_layer("services/user_service.py"), Layer.SERVICE)
        self.assertEqual(classify_layer("api/routes/orders.py"), Layer.SERVICE)
        self.assertEqual(classify_layer("backend/controllers/auth.py"), Layer.SERVICE)

    def test_service_by_name(self):
        self.assertEqual(classify_layer("lib/order_service.py"), Layer.SERVICE)
        self.assertEqual(classify_layer("lib/payment_handler.py"), Layer.SERVICE)

    def test_ui_extension_beats_service_directory(self):
        # A .tsx file inside a service dir is still a UI artifact.
        self.assertEqual(classify_layer("api/OrderList.tsx"), Layer.UI)

    def test_unknown_returns_none(self):
        self.assertIsNone(classify_layer("lib/formatter.py"))
        self.assertIsNone(classify_layer("utils/helpers.py"))
        self.assertIsNone(classify_layer(""))
        self.assertIsNone(classify_layer(None))


class TestClassifyScope(unittest.TestCase):
    """AC1: classify an issue as UI-only, service-only, or cross-layer."""

    def test_ui_only(self):
        self.assertEqual(classify_scope([Layer.UI]), UI_ONLY)
        self.assertEqual(classify_scope([Layer.CLIENT]), UI_ONLY)
        self.assertEqual(classify_scope([Layer.UI, Layer.CLIENT]), UI_ONLY)

    def test_service_only(self):
        self.assertEqual(classify_scope([Layer.SERVICE]), SERVICE_ONLY)

    def test_cross_layer(self):
        self.assertEqual(classify_scope([Layer.UI, Layer.SERVICE]), CROSS_LAYER)
        self.assertEqual(classify_scope([Layer.CLIENT, Layer.SERVICE]), CROSS_LAYER)

    def test_empty_returns_none(self):
        self.assertIsNone(classify_scope([]))


class TestMakeLayeredPrompt(unittest.TestCase):

    def test_ui_only_prompt_names_component_and_transition(self):
        """AC2: UI prompts mention the affected view/component and the state
        transition that must be verified."""
        p = make_layered_prompt(
            perspective=Perspective.USER,
            title="Empty cart shows blank screen",
            description="Cart view renders nothing when the list is empty.",
            layers=[Layer.UI],
            component="CartView",
            state_transition="empty",
            file_path="components/CartView.tsx",
        )
        self.assertIn(UI_ONLY, p.tags)
        self.assertIn("ui", p.tags)
        self.assertIn("layered", p.tags)
        joined = " ".join(p.acceptance_criteria)
        self.assertIn("CartView", joined)
        self.assertIn("empty", joined)
        # Next observable state is captured (NSF).
        self.assertIn("CartView", p.expected_next_state)

    def test_service_only_prompt_names_route_and_error_path(self):
        """AC3: client-service prompts mention the route/contract or error path
        to inspect."""
        p = make_layered_prompt(
            perspective=Perspective.DEBUG,
            title="Order creation returns 500",
            description="POST /orders fails validation silently.",
            layers=[Layer.SERVICE],
            route="POST /orders",
            error_path="validation-error",
        )
        self.assertIn(SERVICE_ONLY, p.tags)
        self.assertIn("service", p.tags)
        joined = " ".join(p.acceptance_criteria)
        self.assertIn("POST /orders", joined)
        self.assertIn("validation-error", joined)

    def test_cross_layer_requires_caller_and_callee(self):
        """AC4: cross-layer issues are not complete until both caller and callee
        behaviour are verified."""
        p = make_layered_prompt(
            perspective=Perspective.DEBUG,
            title="Field naming drift on checkout",
            description="Client sends 'zip', service expects 'postal_code'.",
            layers=[Layer.CLIENT, Layer.SERVICE],
            component="CheckoutForm",
            route="POST /checkout",
        )
        self.assertIn(CROSS_LAYER, p.tags)
        self.assertIn("client", p.tags)
        self.assertIn("service", p.tags)
        joined = " ".join(p.acceptance_criteria).lower()
        self.assertIn("caller", joined)
        self.assertIn("callee", joined)

    def test_defaults_when_details_missing(self):
        """A layer with no concrete artifact still yields a usable criterion
        (naming the generic view/route) rather than crashing."""
        p = make_layered_prompt(
            perspective=Perspective.USER,
            title="x",
            description="x",
            layers=[Layer.UI],
        )
        self.assertTrue(p.acceptance_criteria)
        self.assertIn("view/component", " ".join(p.acceptance_criteria))

    def test_extra_tags_and_criteria_are_preserved(self):
        p = make_layered_prompt(
            perspective=Perspective.DEBUG,
            title="x",
            description="x",
            layers=[Layer.SERVICE],
            route="GET /health",
            acceptance_criteria=["Pre-existing criterion"],
            tags=["regression"],
        )
        self.assertIn("regression", p.tags)
        self.assertIn("Pre-existing criterion", p.acceptance_criteria)

    def test_empty_layers_raises(self):
        with self.assertRaises(ValueError):
            make_layered_prompt(
                perspective=Perspective.DEBUG,
                title="x",
                description="x",
                layers=[],
            )

    def test_priority_is_configurable(self):
        p = make_layered_prompt(
            perspective=Perspective.DEBUG,
            title="x",
            description="x",
            layers=[Layer.SERVICE],
            priority=Priority.HIGH,
        )
        self.assertEqual(p.priority, Priority.HIGH)


if __name__ == "__main__":
    unittest.main()
