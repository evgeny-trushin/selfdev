"""Tests for layers.py — increment 0015 (R15): layered UI and client-service
analysis.

Covers the four acceptance criteria:
  AC1 — classify an issue as UI-only, service-only, or cross-layer
  AC2 — UI prompts name the affected view/component and the state transition
  AC3 — client-service prompts name the route, contract, or error path
  AC4 — cross-layer issues stay open until both caller and callee are verified
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import layers  # noqa: E402
from layers import (  # noqa: E402
    Layer,
    classify_layer,
    make_ui_prompt,
    make_client_service_prompt,
    make_cross_layer_prompt,
    layered_analysis_guidance,
)
from models import Perspective, Priority  # noqa: E402


# ---------------------------------------------------------------------------
# AC1 — classification
# ---------------------------------------------------------------------------
class ClassifyLayerTests(unittest.TestCase):
    def test_ui_only_from_keywords(self):
        self.assertEqual(
            classify_layer("The loading spinner on the profile view flickers"),
            Layer.UI,
        )

    def test_ui_only_from_file_extension(self):
        self.assertEqual(
            classify_layer("fix flicker", file_path="src/ProfileCard.tsx"),
            Layer.UI,
        )

    def test_ui_only_from_directory_hint(self):
        self.assertEqual(
            classify_layer("adjust spacing", file_path="app/components/Card.py"),
            Layer.UI,
        )

    def test_service_only_from_keywords(self):
        self.assertEqual(
            classify_layer("The /users endpoint returns the wrong status code"),
            Layer.SERVICE,
        )

    def test_service_only_from_directory_hint(self):
        self.assertEqual(
            classify_layer("tighten checks", file_path="app/services/billing.py"),
            Layer.SERVICE,
        )

    def test_cross_layer_when_both_signals_present(self):
        self.assertEqual(
            classify_layer(
                "The upload button shows success even when the API endpoint "
                "returns a 500 error"
            ),
            Layer.CROSS_LAYER,
        )

    def test_cross_layer_from_ui_text_and_service_path(self):
        self.assertEqual(
            classify_layer(
                "The form does not show the validation error",
                file_path="app/routes/submit.py",
            ),
            Layer.CROSS_LAYER,
        )

    def test_unknown_when_no_signal(self):
        self.assertEqual(
            classify_layer("Rename an internal helper for clarity"),
            Layer.UNKNOWN,
        )

    def test_keyword_matching_is_word_boundary_not_substring(self):
        # "guidb" contains "db" but should not trigger a service signal.
        self.assertEqual(classify_layer("update the guidbook wording"), Layer.UNKNOWN)


# ---------------------------------------------------------------------------
# AC2 — UI prompts
# ---------------------------------------------------------------------------
class UiPromptTests(unittest.TestCase):
    def _prompt(self):
        return make_ui_prompt(
            title="Fix empty-state on dashboard",
            component="DashboardView",
            state_transition="empty -> loading -> success",
            file_path="src/DashboardView.tsx",
        )

    def test_mentions_component_and_state_transition(self):
        p = self._prompt()
        self.assertIn("DashboardView", p.description)
        self.assertIn("empty -> loading -> success", p.description)

    def test_state_transition_is_in_acceptance_criteria(self):
        p = self._prompt()
        joined = " ".join(p.acceptance_criteria)
        self.assertIn("DashboardView", joined)
        self.assertIn("empty -> loading -> success", joined)

    def test_tagged_as_ui_layer(self):
        p = self._prompt()
        self.assertIn("layer:ui", p.tags)
        self.assertIn("ui", p.tags)

    def test_has_next_state_feedback(self):
        p = self._prompt()
        self.assertTrue(p.expected_next_state)
        self.assertIn("DashboardView", p.expected_next_state)


# ---------------------------------------------------------------------------
# AC3 — client-service prompts
# ---------------------------------------------------------------------------
class ClientServicePromptTests(unittest.TestCase):
    def test_mentions_route(self):
        p = make_client_service_prompt(
            title="Verify upload contract", route="POST /api/upload"
        )
        self.assertIn("POST /api/upload", p.description)
        self.assertIn("layer:service", p.tags)

    def test_mentions_contract(self):
        p = make_client_service_prompt(
            title="Check schema", contract="UploadResponse DTO"
        )
        self.assertIn("UploadResponse DTO", p.description)
        self.assertIn(
            "UploadResponse DTO", " ".join(p.acceptance_criteria)
        )

    def test_mentions_error_path(self):
        p = make_client_service_prompt(
            title="Handle 500", error_path="500 on timeout"
        )
        self.assertIn("500 on timeout", p.description)

    def test_all_three_targets_included(self):
        p = make_client_service_prompt(
            title="Full contract check",
            route="GET /orders",
            contract="OrderDTO",
            error_path="404 when missing",
        )
        desc = p.description
        self.assertIn("GET /orders", desc)
        self.assertIn("OrderDTO", desc)
        self.assertIn("404 when missing", desc)

    def test_requires_at_least_one_target(self):
        with self.assertRaises(ValueError):
            make_client_service_prompt(title="No target given")


# ---------------------------------------------------------------------------
# AC4 — cross-layer prompts
# ---------------------------------------------------------------------------
class CrossLayerPromptTests(unittest.TestCase):
    def _prompt(self):
        return make_cross_layer_prompt(
            title="Upload succeeds visually but fails server-side",
            component="UploadButton",
            state_transition="idle -> uploading -> success/error",
            route="POST /api/upload",
        )

    def test_mentions_both_caller_and_callee(self):
        p = self._prompt()
        self.assertIn("UploadButton", p.description)
        self.assertIn("POST /api/upload", p.description)

    def test_acceptance_criteria_require_both_sides_verified(self):
        p = self._prompt()
        joined = " ".join(p.acceptance_criteria).lower()
        self.assertIn("caller", joined)
        self.assertIn("callee", joined)
        self.assertTrue(
            any("both" in c.lower() for c in p.acceptance_criteria),
            "cross-layer prompt must state it is not done until BOTH sides verified",
        )

    def test_tagged_as_cross_layer(self):
        p = self._prompt()
        self.assertIn("layer:cross-layer", p.tags)

    def test_requires_a_service_target(self):
        with self.assertRaises(ValueError):
            make_cross_layer_prompt(
                title="incomplete",
                component="Foo",
                state_transition="a -> b",
            )


# ---------------------------------------------------------------------------
# Planning-prompt guidance block (integration surface used by plan.py)
# ---------------------------------------------------------------------------
class GuidanceBlockTests(unittest.TestCase):
    def test_ui_guidance_reports_ui_layer_and_ui_section(self):
        block = layered_analysis_guidance("Fix the loading spinner on the profile view")
        self.assertIn("Detected layer: **ui**", block)
        self.assertIn("### UI layer", block)
        self.assertIn("### Boundary mismatches", block)

    def test_service_guidance_reports_service_layer(self):
        block = layered_analysis_guidance("The /users endpoint returns 500")
        self.assertIn("Detected layer: **service**", block)
        self.assertIn("### Client & service layers", block)

    def test_cross_layer_guidance_flags_both_sides_gate(self):
        block = layered_analysis_guidance(
            "The upload button shows success even when the endpoint returns an error"
        )
        self.assertIn("Detected layer: **cross-layer**", block)
        self.assertIn("### UI layer", block)
        self.assertIn("### Client & service layers", block)
        self.assertIn("both caller", block.lower())

    def test_unknown_guidance_still_covers_all_layers(self):
        block = layered_analysis_guidance("Rename an internal helper")
        self.assertIn("Detected layer: **unknown**", block)
        # Unknown falls back to covering every layer so nothing is missed.
        self.assertIn("### UI layer", block)
        self.assertIn("### Client & service layers", block)


if __name__ == "__main__":
    unittest.main()
