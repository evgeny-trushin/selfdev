"""Tests for the infrastructure & observability analyzer (increment 0016, R16)."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from models import OrganismState, Perspective, Priority, RUNTIME_EVIDENCE_TAG
from analyzers import GitAnalyzer
from infrastructure import InfrastructureAnalyzer
from perspectives import SystemPerspective
from diagnostics import AnalyticsPerspective, DebugPerspective


def _mock_git_analyzer():
    mock = MagicMock(spec=GitAnalyzer)
    mock.get_current_hash.return_value = "abc12345"
    mock.get_recent_commits.return_value = [
        {"hash": "abc12345", "message": "Initial commit", "date": "2026-01-01"}
    ]
    mock.get_uncommitted_changes.return_value = []
    mock.get_branch.return_value = "main"
    return mock


class TestInfrastructureAnalyzer(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    # -- AC1: environment / configuration / deployment / migration risks ----

    def test_clean_project_has_no_gaps(self):
        analyzer = InfrastructureAnalyzer(self.tmp)
        self.assertFalse(analyzer.has_gaps())
        self.assertEqual(analyzer.system_prompts(), [])
        self.assertEqual(analyzer.observability_score(), 1.0)

    def test_env_without_template_flags_config_drift(self):
        (self.tmp / ".env").write_text("SECRET=1\n")
        analyzer = InfrastructureAnalyzer(self.tmp)
        prompts = analyzer.config_prompts()
        self.assertEqual(len(prompts), 1)
        self.assertIn("configuration", prompts[0].tags)
        self.assertLess(analyzer.config_score(), 1.0)

    def test_env_with_template_is_clean(self):
        (self.tmp / ".env").write_text("SECRET=1\n")
        (self.tmp / ".env.example").write_text("SECRET=\n")
        analyzer = InfrastructureAnalyzer(self.tmp)
        self.assertEqual(analyzer.config_prompts(), [])

    def test_dockerfile_without_healthcheck(self):
        (self.tmp / "Dockerfile").write_text("FROM python:3.11\nCMD python app.py\n")
        analyzer = InfrastructureAnalyzer(self.tmp)
        deploy = analyzer.deployment_prompts()
        titles = [p.title for p in deploy]
        self.assertIn("Add a container health check", titles)

    def test_dockerfile_with_healthcheck_is_clean(self):
        (self.tmp / "Dockerfile").write_text(
            "FROM python:3.11\nHEALTHCHECK CMD curl -f http://localhost/health\n"
        )
        analyzer = InfrastructureAnalyzer(self.tmp)
        titles = [p.title for p in analyzer.deployment_prompts()]
        self.assertNotIn("Add a container health check", titles)

    def test_missing_ci_when_source_present(self):
        (self.tmp / "app.py").write_text("x = 1\n")
        analyzer = InfrastructureAnalyzer(self.tmp)
        titles = [p.title for p in analyzer.deployment_prompts()]
        self.assertIn("Add a continuous integration pipeline", titles)

    def test_ci_present_suppresses_pipeline_prompt(self):
        (self.tmp / "app.py").write_text("x = 1\n")
        (self.tmp / ".github" / "workflows").mkdir(parents=True)
        (self.tmp / ".github" / "workflows" / "ci.yml").write_text("name: ci\n")
        analyzer = InfrastructureAnalyzer(self.tmp)
        titles = [p.title for p in analyzer.deployment_prompts()]
        self.assertNotIn("Add a continuous integration pipeline", titles)

    def test_migration_dir_flags_rollback_risk(self):
        (self.tmp / "migrations").mkdir()
        (self.tmp / "migrations" / "0001_init.sql").write_text("CREATE TABLE t (id int);")
        analyzer = InfrastructureAnalyzer(self.tmp)
        prompts = analyzer.migration_prompts()
        self.assertEqual(len(prompts), 1)
        self.assertIn("migration", prompts[0].tags)

    # -- AC2: structured logging / metrics / tracing / correlation IDs ------

    def test_service_file_without_logging_flags_observability_gap(self):
        (self.tmp / "service.py").write_text(
            "import requests\n\ndef call():\n    return requests.get('http://x')\n"
        )
        analyzer = InfrastructureAnalyzer(self.tmp)
        prompts = analyzer.observability_prompts()
        self.assertEqual(len(prompts), 1)
        self.assertIn("observability", prompts[0].tags)
        criteria = " ".join(prompts[0].acceptance_criteria).lower()
        self.assertIn("structured logs", criteria)
        self.assertIn("metric", criteria)
        self.assertIn("correlation", criteria)

    def test_service_file_with_logging_is_clean(self):
        (self.tmp / "service.py").write_text(
            "import logging\nimport requests\n"
            "log = logging.getLogger(__name__)\n"
            "def call():\n    log.info('call'); return requests.get('http://x')\n"
        )
        analyzer = InfrastructureAnalyzer(self.tmp)
        self.assertEqual(analyzer.observability_prompts(), [])

    def test_non_service_file_is_not_flagged(self):
        (self.tmp / "pure.py").write_text("def add(a, b):\n    return a + b\n")
        analyzer = InfrastructureAnalyzer(self.tmp)
        self.assertEqual(analyzer.observability_prompts(), [])

    def test_test_files_are_ignored_for_observability(self):
        tests_dir = self.tmp / "tests"
        tests_dir.mkdir()
        (tests_dir / "test_service.py").write_text("import requests\n")
        analyzer = InfrastructureAnalyzer(self.tmp)
        self.assertEqual(analyzer.observability_prompts(), [])

    # -- AC4: runtime-critical prompts name observable evidence -------------

    def test_every_prompt_names_runtime_evidence(self):
        (self.tmp / ".env").write_text("SECRET=1\n")
        (self.tmp / "service.py").write_text("import requests\n")
        (self.tmp / "migrations").mkdir()
        analyzer = InfrastructureAnalyzer(self.tmp)
        _, prompts = analyzer.analyze()
        self.assertGreater(len(prompts), 0)
        for prompt in prompts:
            self.assertTrue(prompt.expected_next_state,
                            f"{prompt.title} has no expected_next_state")
            self.assertIn(RUNTIME_EVIDENCE_TAG, prompt.tags)
            evidence = prompt.expected_next_state.lower()
            self.assertTrue(
                any(word in evidence for word in ("log", "metric", "health",
                                                  "probe", "status", "version")),
                f"{prompt.title} evidence does not name a runtime signal",
            )

    def test_readiness_score_drops_with_gaps(self):
        (self.tmp / "app.py").write_text("x = 1\n")  # missing CI
        (self.tmp / ".env").write_text("A=1\n")       # config drift
        analyzer = InfrastructureAnalyzer(self.tmp)
        self.assertLess(analyzer.readiness_score(), 1.0)


class TestPerspectiveIntegration(unittest.TestCase):
    """AC3: infra/observability gaps influence system, debug and analytics."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.state = OrganismState()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_system_perspective_surfaces_infra_prompt(self):
        src = self.tmp / "src"
        src.mkdir()
        (src / "module.py").write_text("def f():\n    return 1\n")
        (self.tmp / ".env").write_text("SECRET=1\n")
        analyzer = SystemPerspective(self.tmp, self.state)
        metrics, prompts = analyzer.analyze()
        infra = [p for p in prompts if "infrastructure" in p.tags]
        self.assertGreater(len(infra), 0)
        self.assertLess(metrics["configuration_consistency"], 1.0)

    def test_system_empty_dir_still_single_info_prompt(self):
        # Empty project must not gain infra prompts (early return path).
        analyzer = SystemPerspective(self.tmp, self.state)
        metrics, prompts = analyzer.analyze()
        self.assertEqual(len(prompts), 1)
        self.assertEqual(prompts[0].priority, Priority.INFO)

    def test_debug_perspective_surfaces_observability_prompt(self):
        (self.tmp / "service.py").write_text("import httpx\n")
        analyzer = DebugPerspective(self.tmp, self.state)
        analyzer.git_analyzer = _mock_git_analyzer()
        metrics, prompts = analyzer.analyze()
        obs = [p for p in prompts if "observability" in p.tags]
        self.assertGreater(len(obs), 0)
        self.assertLess(metrics["infrastructure_drift"], 1.0)

    def test_analytics_escalates_infra_when_trend_declining(self):
        state = OrganismState()
        state.fitness_history = [
            {"overall": 0.8, "generation": i} for i in range(6)
        ] + [
            {"overall": 0.4, "generation": i} for i in range(6, 11)
        ]
        (self.tmp / "service.py").write_text("import requests\n")
        analyzer = AnalyticsPerspective(self.tmp, state)
        analyzer.git_analyzer = _mock_git_analyzer()
        metrics, prompts = analyzer.analyze()
        infra = [p for p in prompts if "prioritization" in p.tags]
        self.assertEqual(len(infra), 1)
        self.assertEqual(infra[0].priority, Priority.HIGH)

    def test_analytics_no_gap_no_infra_prompt(self):
        state = OrganismState()
        state.fitness_history = [
            {"overall": 0.5, "generation": i} for i in range(3)
        ]
        analyzer = AnalyticsPerspective(self.tmp, state)
        analyzer.git_analyzer = _mock_git_analyzer()
        metrics, prompts = analyzer.analyze()
        infra = [p for p in prompts if "prioritization" in p.tags]
        self.assertEqual(len(infra), 0)


if __name__ == "__main__":
    unittest.main()
