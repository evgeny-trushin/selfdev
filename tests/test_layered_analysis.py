"""Tests for layered UI and client-service analysis (increment 0015, R15)."""

import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from models import Perspective, Priority
from layered_analysis import (
    Layer,
    classify_layer,
    make_ui_prompt,
    make_client_service_prompt,
    make_cross_layer_prompt,
    build_layered_prompt,
)


class TestClassifyLayer(unittest.TestCase):
    """AC1: classify an issue as UI-only, service-only, or cross-layer."""

    def test_ui_only(self):
        self.assertEqual(
            classify_layer("The loading spinner never disappears on the page"),
            Layer.UI,
        )

    def test_service_only(self):
        self.assertEqual(
            classify_layer("The /orders endpoint fails schema validation"),
            Layer.SERVICE,
        )

    def test_cross_layer_when_both_sides_named(self):
        self.assertEqual(
            classify_layer(
                "The order view shows stale data because the /orders route "
                "returns a changed payload"
            ),
            Layer.CROSS_LAYER,
        )

    def test_client_plus_service_is_cross_layer(self):
        # A client-side fetch plus a backend route is a boundary problem.
        self.assertEqual(
            classify_layer("fetch retry against the /login endpoint loops"),
            Layer.CROSS_LAYER,
        )

    def test_default_to_ui_when_no_signal(self):
        # User-facing symptom with no explicit layer keyword -> UI default.
        self.assertEqual(classify_layer("something feels off"), Layer.UI)

    def test_file_path_participates_in_classification(self):
        self.assertEqual(
            classify_layer("value is wrong", file_path="src/api/routes.py"),
            Layer.SERVICE,
        )

    def test_word_boundary_avoids_false_positive(self):
        # "build" must not match the "ui" signal as a substring.
        self.assertEqual(classify_layer("the build failed"), Layer.UI)
        # ...and it is only UI because nothing else matched (the default),
        # not because "ui" was found inside "build":
        self.assertIsNone(
            __import__("layered_analysis")._first_match("the build failed", ("ui",))
        )


class TestUIPrompt(unittest.TestCase):
    """AC2: UI prompt names the view/component and the state transition."""

    def test_mentions_view_and_transition(self):
        prompt = make_ui_prompt("CheckoutView", "empty -> loading")
        self.assertEqual(prompt.perspective, Perspective.USER)
        self.assertIn("CheckoutView", prompt.title)
        self.assertIn("CheckoutView", prompt.expected_next_state)
        self.assertIn("empty -> loading", prompt.expected_next_state)
        # The state transition must appear in the acceptance criteria.
        joined = " ".join(prompt.acceptance_criteria)
        self.assertIn("empty -> loading", joined)
        self.assertIn("ui", prompt.tags)

    def test_carries_next_state_evidence_fields(self):
        prompt = make_ui_prompt("Dashboard", "error -> retry", file_path="ui/Dashboard.tsx")
        self.assertTrue(prompt.evaluative_evidence)
        self.assertTrue(prompt.directive_evidence)
        self.assertTrue(prompt.expected_next_state)
        self.assertEqual(prompt.file_path, "ui/Dashboard.tsx")


class TestClientServicePrompt(unittest.TestCase):
    """AC3: client-service prompt names route, contract, or error path."""

    def test_mentions_route_and_contract(self):
        prompt = make_client_service_prompt(
            "/api/orders", contract="OrderDTO", error_path="404 not found"
        )
        self.assertEqual(prompt.perspective, Perspective.SYSTEM)
        self.assertIn("/api/orders", prompt.title)
        self.assertIn("/api/orders", prompt.expected_next_state)
        joined = " ".join(prompt.acceptance_criteria)
        self.assertIn("/api/orders", joined)
        self.assertIn("404 not found", joined)
        self.assertIn("client-service", prompt.tags)

    def test_falls_back_to_contract_language(self):
        prompt = make_client_service_prompt("/health")
        self.assertIn("contract", prompt.description.lower())


class TestCrossLayerPrompt(unittest.TestCase):
    """AC4: cross-layer issue requires BOTH caller and callee verified."""

    def test_requires_both_caller_and_callee(self):
        prompt = make_cross_layer_prompt(
            "OrderView", "/api/orders", state_transition="submit -> success"
        )
        self.assertEqual(prompt.priority, Priority.HIGH)
        joined = " ".join(prompt.acceptance_criteria).lower()
        self.assertIn("caller", joined)
        self.assertIn("callee", joined)
        self.assertIn("both", joined)
        # Names both the view (caller) and route (callee).
        self.assertIn("OrderView", prompt.title)
        self.assertIn("/api/orders", prompt.title)
        self.assertIn("cross-layer", prompt.tags)

    def test_expected_next_state_covers_both_sides(self):
        prompt = make_cross_layer_prompt("OrderView", "/api/orders")
        self.assertIn("OrderView", prompt.expected_next_state)
        self.assertIn("/api/orders", prompt.expected_next_state)
        self.assertIn("AND", prompt.expected_next_state)


class TestBuildLayeredPrompt(unittest.TestCase):
    """The dispatcher classifies then produces the right layer's prompt."""

    def test_dispatch_ui(self):
        prompt = build_layered_prompt(
            "the loading spinner is stuck", view="HomeView",
            state_transition="loading -> success",
        )
        self.assertIn("ui", prompt.tags)
        self.assertIn("HomeView", prompt.title)

    def test_dispatch_service(self):
        prompt = build_layered_prompt(
            "the /orders endpoint returns an invalid schema", route="/orders",
        )
        self.assertIn("client-service", prompt.tags)
        self.assertIn("/orders", prompt.title)

    def test_dispatch_cross_layer(self):
        prompt = build_layered_prompt(
            "the order view breaks because the /orders route changed its payload",
            view="OrderView", route="/orders",
        )
        self.assertIn("cross-layer", prompt.tags)
        joined = " ".join(prompt.acceptance_criteria).lower()
        self.assertIn("both", joined)


if __name__ == "__main__":
    unittest.main()
