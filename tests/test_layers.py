"""Tests for layered feature analysis (increment 0015).

Covers:
- classify_layer: UI-only, client-only, service-only, cross-layer, unknown (AC1)
- make_ui_prompt: names component and state transition (AC2)
- make_client_service_prompt: names route/contract/error path (AC3)
- make_cross_layer_prompt: requires both caller and callee verification (AC4)
"""

import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from models import Perspective, Priority
from layers import (
    Layer,
    classify_layer,
    make_ui_prompt,
    make_client_service_prompt,
    make_cross_layer_prompt,
    UI_STATES,
)


class TestClassifyLayer(unittest.TestCase):
    """AC1: prompts can identify whether an issue is UI-only, service-only,
    client-only, or cross-layer."""

    def test_ui_by_suffix(self):
        self.assertEqual(classify_layer("src/components/Button.tsx"), Layer.UI)
        self.assertEqual(classify_layer("styles/main.css"), Layer.UI)

    def test_ui_by_path_segment(self):
        self.assertEqual(classify_layer("app/pages/home.py", "tweak layout"), Layer.UI)

    def test_ui_by_keyword(self):
        self.assertEqual(
            classify_layer("misc.py", "the loading state never clears"), Layer.UI
        )

    def test_client_by_path_segment(self):
        self.assertEqual(classify_layer("src/client/users.ts"), Layer.CLIENT)

    def test_client_by_keyword(self):
        self.assertEqual(
            classify_layer("app.py", "the fetch( call needs a retry"), Layer.CLIENT
        )

    def test_service_by_path_segment(self):
        self.assertEqual(classify_layer("api/routes/users.py"), Layer.SERVICE)
        self.assertEqual(classify_layer("src/handler.py", "refactor this handler"), Layer.SERVICE)

    def test_service_by_keyword(self):
        self.assertEqual(
            classify_layer("app.py", "add validation to the endpoint"), Layer.SERVICE
        )

    def test_service_stem_match(self):
        self.assertEqual(classify_layer("app/user_service.py"), Layer.SERVICE)

    def test_cross_by_mismatch_keyword(self):
        self.assertEqual(
            classify_layer("app.py", "schema drift between client and server"),
            Layer.CROSS,
        )
        self.assertEqual(
            classify_layer("x.py", "the status code does not match the client"),
            Layer.CROSS,
        )

    def test_cross_by_frontend_and_service_signals(self):
        # A UI component that also talks to a route is a cross-layer concern.
        self.assertEqual(
            classify_layer("components/UserList.tsx", "calls the /users endpoint"),
            Layer.CROSS,
        )

    def test_client_plus_service_is_cross(self):
        self.assertEqual(
            classify_layer("app.py", "the fetch( retry hits the wrong endpoint"),
            Layer.CROSS,
        )

    def test_unknown_when_no_signal(self):
        self.assertEqual(classify_layer("utils/helpers.py", "clean up code"), Layer.UNKNOWN)
        self.assertEqual(classify_layer(None, ""), Layer.UNKNOWN)

    def test_microservice_stem_is_not_service(self):
        # Exact-segment matching must not fire on substrings.
        self.assertEqual(
            classify_layer("notes/microservice_ideas.py", "brainstorm"), Layer.UNKNOWN
        )


class TestMakeUiPrompt(unittest.TestCase):
    """AC2: UI prompts mention the affected view/component and the state
    transition that must be verified."""

    def test_mentions_component_and_state_transition(self):
        p = make_ui_prompt(
            component="CheckoutForm",
            state_transition="submitting -> success",
            symptom="spinner never stops",
        )
        self.assertIn("CheckoutForm", p.description)
        self.assertIn("submitting -> success", p.description)
        self.assertIn("CheckoutForm", p.title)
        # State transition must be verifiable via acceptance criteria
        joined = " ".join(p.acceptance_criteria)
        self.assertIn("submitting -> success", joined)
        self.assertIn("CheckoutForm", joined)

    def test_tagged_as_ui_layer(self):
        p = make_ui_prompt("Nav", "open -> closed", "menu stuck")
        self.assertIn(Layer.UI.value, p.tags)

    def test_default_perspective_is_user(self):
        p = make_ui_prompt("Nav", "open -> closed", "menu stuck")
        self.assertEqual(p.perspective, Perspective.USER)

    def test_expected_next_state_references_component(self):
        p = make_ui_prompt("Modal", "closed -> open", "does not open")
        self.assertIn("Modal", p.expected_next_state)

    def test_ui_states_constant_covers_key_states(self):
        for state in ("empty", "loading", "success"):
            self.assertIn(state, UI_STATES)

    def test_extra_criteria_appended(self):
        p = make_ui_prompt(
            "Grid", "empty -> populated", "no rows",
            extra_criteria=["Check keyboard navigation"],
        )
        self.assertIn("Check keyboard navigation", p.acceptance_criteria)


class TestMakeClientServicePrompt(unittest.TestCase):
    """AC3: client-service prompts mention the route, contract, or error path
    to inspect."""

    def test_route_named_in_prompt(self):
        p = make_client_service_prompt("500 on save", route="POST /api/orders")
        self.assertIn("POST /api/orders", p.description)
        self.assertIn("POST /api/orders", " ".join(p.acceptance_criteria))
        self.assertIn(Layer.SERVICE.value, p.tags)

    def test_contract_named_in_prompt(self):
        p = make_client_service_prompt("field missing", contract="OrderDTO")
        self.assertIn("OrderDTO", p.description)

    def test_error_path_named_in_prompt(self):
        p = make_client_service_prompt(
            "unhandled rejection", error_path="catch block in submit()"
        )
        self.assertIn("catch block in submit()", p.description)

    def test_requires_at_least_one_boundary_reference(self):
        with self.assertRaises(ValueError):
            make_client_service_prompt("something is wrong")

    def test_default_perspective_is_debug(self):
        p = make_client_service_prompt("x", route="/y")
        self.assertEqual(p.perspective, Perspective.DEBUG)

    def test_verifies_both_caller_and_callee(self):
        p = make_client_service_prompt("x", route="/y")
        self.assertIn("caller", p.directive_evidence)
        self.assertIn("callee", p.directive_evidence)


class TestMakeCrossLayerPrompt(unittest.TestCase):
    """AC4: cross-layer issues are not complete until both caller and callee
    behaviour are verified."""

    def test_both_sides_in_acceptance_criteria(self):
        p = make_cross_layer_prompt(
            symptom="user list empty",
            caller="UserList.tsx",
            callee="GET /api/users",
        )
        joined = " ".join(p.acceptance_criteria)
        self.assertIn("UserList.tsx", joined)
        self.assertIn("GET /api/users", joined)
        # Must require verifying BOTH caller and callee
        self.assertTrue(
            any("caller" in c.lower() for c in p.acceptance_criteria),
            "acceptance criteria must require verifying the caller",
        )
        self.assertTrue(
            any("callee" in c.lower() for c in p.acceptance_criteria),
            "acceptance criteria must require verifying the callee",
        )

    def test_tagged_cross_layer(self):
        p = make_cross_layer_prompt("x", "A", "B")
        self.assertIn("cross-layer", p.tags)
        self.assertIn(Layer.CROSS.value, p.tags)

    def test_default_priority_high(self):
        p = make_cross_layer_prompt("x", "A", "B")
        self.assertEqual(p.priority, Priority.HIGH)

    def test_expected_next_state_requires_agreement(self):
        p = make_cross_layer_prompt("x", "ClientA", "ServiceB")
        self.assertIn("ClientA", p.expected_next_state)
        self.assertIn("ServiceB", p.expected_next_state)
        self.assertIn("agree", p.expected_next_state.lower())

    def test_reason_flags_incompleteness_until_both_verified(self):
        p = make_cross_layer_prompt("x", "A", "B")
        self.assertIn("both", p.reason.lower())


if __name__ == "__main__":
    unittest.main()
