"""
Infrastructure and observability analyzer (increment 0016, R16).

Selfdev treats infrastructure, runtime behaviour and logging as first-class
parts of development quality. This module surfaces deploy-time risks,
configuration drift, missing health checks, missing structured logs / metrics /
tracing, and poor traceability between client actions and backend effects.

These are runtime concerns that cannot always be understood from source code
alone, so every prompt produced here names the log line, metric or health
signal that should appear after the fix (AC4). The gaps it finds are consumed
by the System, Debug and Analytics perspectives so infrastructure and
observability can influence prioritization (AC3).
"""

from pathlib import Path
from typing import Dict, List, Tuple

from models import (
    Perspective,
    Priority,
    Prompt,
    make_infrastructure_prompt,
    make_observability_prompt,
)


# Files / directories that mark an infrastructure surface.
INFRA_MARKERS: Dict[str, List[str]] = {
    "container": ["Dockerfile", "Containerfile", "docker-compose.yml",
                  "docker-compose.yaml"],
    "ci": [".github/workflows", ".gitlab-ci.yml", ".circleci",
           "Jenkinsfile", "azure-pipelines.yml", ".travis.yml"],
    "deploy": ["Procfile", "fly.toml", "render.yaml", "app.yaml",
               "vercel.json", "serverless.yml", "k8s", "kubernetes",
               "helm", "terraform"],
    "migration": ["migrations", "alembic", "db/migrate",
                  "prisma/migrations", "flyway"],
}

# Environment-template files that document required configuration keys.
ENV_TEMPLATES = (".env.example", ".env.sample", ".env.template", ".env.dist")

# Source keywords that imply a runtime service / network boundary whose
# behaviour must be observable in production.
SERVICE_KEYWORDS = (
    "flask", "fastapi", "django", "aiohttp", "starlette", "requests",
    "httpx", "urllib", "socket", "uvicorn", "gunicorn", "boto3",
    "psycopg", "sqlalchemy", "pymongo", "redis", "celery", "http.server",
)

# Tokens that indicate logging is already wired into a source file.
LOGGING_TOKENS = ("logging", "logger", "structlog", "loguru", "getlogger")


class InfrastructureAnalyzer:
    """Detect infrastructure and observability gaps for a project root.

    An optional *code_analyzer* (a ``CodeAnalyzer``) is used to enumerate the
    project's analyzable source files; when absent the root is scanned
    directly. All detection is deterministic and based on file presence and
    simple content scans so the same root always yields the same prompts.
    """

    def __init__(self, root_dir: Path, code_analyzer=None):
        self.root_dir = Path(root_dir)
        self.code_analyzer = code_analyzer

    # ------------------------------------------------------------------
    # Detection helpers
    # ------------------------------------------------------------------
    def _exists(self, rel: str) -> bool:
        return (self.root_dir / rel).exists()

    def find_infra(self) -> Dict[str, List[str]]:
        """Return, per category, the infrastructure markers present in root."""
        found: Dict[str, List[str]] = {}
        for category, markers in INFRA_MARKERS.items():
            present = [m for m in markers if self._exists(m)]
            if present:
                found[category] = present
        return found

    def _source_files(self) -> Dict[str, str]:
        """Return ``{relpath: content}`` for analyzable Python source files.

        Test files and hidden paths are skipped — markers inside them are not
        production runtime surfaces.
        """
        if self.code_analyzer is not None:
            analyses = self.code_analyzer.get_all_analyses()
            paths = [self.root_dir / p for p in analyses.keys()]
        else:
            paths = [p for p in self.root_dir.rglob("*.py")
                     if "__pycache__" not in str(p)]

        files: Dict[str, str] = {}
        for path in paths:
            try:
                if not path.exists():
                    continue
                rel = str(path.relative_to(self.root_dir))
            except (OSError, ValueError):
                continue
            name = Path(rel).name
            if name.startswith("test_") or name.endswith("_test.py"):
                continue
            if rel.startswith("tests/") or "/tests/" in rel or rel.startswith("."):
                continue
            try:
                files[rel] = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
        return files

    def _has_source(self) -> bool:
        return bool(self._source_files())

    # ------------------------------------------------------------------
    # Prompt generators
    # ------------------------------------------------------------------
    def config_prompts(self, perspective: Perspective = Perspective.SYSTEM) -> List[Prompt]:
        """Environment / configuration drift risks (AC1)."""
        prompts: List[Prompt] = []
        if self._exists(".env") and not any(self._exists(t) for t in ENV_TEMPLATES):
            prompts.append(make_infrastructure_prompt(
                perspective=perspective,
                title="Document required environment configuration",
                risk_surface="configuration",
                evaluative_evidence=(
                    "A .env file is present but no committed .env.example "
                    "template documents the required keys."
                ),
                directive_evidence=(
                    "Add a .env.example listing every required variable "
                    "(without secret values) and validate them at startup."
                ),
                runtime_evidence=(
                    "startup logs enumerate the resolved configuration keys "
                    "and no missing-variable error is raised"
                ),
                priority=Priority.MEDIUM,
            ))
        return prompts

    def deployment_prompts(self, perspective: Perspective = Perspective.SYSTEM) -> List[Prompt]:
        """Deployment / health-check risks (AC1)."""
        prompts: List[Prompt] = []
        infra = self.find_infra()

        if self._exists("Dockerfile"):
            content = (self.root_dir / "Dockerfile").read_text(errors="ignore")
            if "HEALTHCHECK" not in content:
                prompts.append(make_infrastructure_prompt(
                    perspective=perspective,
                    title="Add a container health check",
                    risk_surface="deployment",
                    evaluative_evidence="The Dockerfile defines no HEALTHCHECK instruction.",
                    directive_evidence=(
                        "Add a HEALTHCHECK that probes the application's "
                        "readiness endpoint."
                    ),
                    runtime_evidence=(
                        "the orchestrator reports the container as "
                        "health=healthy and the readiness probe returns 200"
                    ),
                    file_path="Dockerfile",
                    priority=Priority.MEDIUM,
                ))

        if "ci" not in infra and self._has_source():
            prompts.append(make_infrastructure_prompt(
                perspective=perspective,
                title="Add a continuous integration pipeline",
                risk_surface="deployment",
                evaluative_evidence=(
                    "No CI configuration (.github/workflows, .gitlab-ci.yml, "
                    "Jenkinsfile, ...) was found for a project that ships source code."
                ),
                directive_evidence=(
                    "Add a CI workflow that runs tests and linters on every push."
                ),
                runtime_evidence=(
                    "each push produces a CI run with an explicit pass/fail status"
                ),
                priority=Priority.MEDIUM,
            ))
        return prompts

    def migration_prompts(self, perspective: Perspective = Perspective.SYSTEM) -> List[Prompt]:
        """Database migration safety risks (AC1)."""
        prompts: List[Prompt] = []
        infra = self.find_infra()
        if "migration" in infra:
            marker = infra["migration"][0]
            prompts.append(make_infrastructure_prompt(
                perspective=perspective,
                title="Verify migration forward and rollback safety",
                risk_surface="migration",
                evaluative_evidence=(
                    f"Database migrations were found ({marker}) with no "
                    "verified rollback path."
                ),
                directive_evidence=(
                    "Confirm each migration applies forward and can be rolled "
                    "back, and log the applied version."
                ),
                runtime_evidence=(
                    "the migration run logs a success line with the applied "
                    "version id and a rollback is exercised in a non-production "
                    "environment"
                ),
                priority=Priority.MEDIUM,
            ))
        return prompts

    def observability_prompts(self, perspective: Perspective = Perspective.DEBUG) -> List[Prompt]:
        """Missing structured logging / metrics / tracing (AC2)."""
        prompts: List[Prompt] = []
        for rel, content in self._source_files().items():
            lowered = content.lower()
            if not any(keyword in lowered for keyword in SERVICE_KEYWORDS):
                continue
            if any(token in lowered for token in LOGGING_TOKENS):
                continue
            prompts.append(make_observability_prompt(
                perspective=perspective,
                title=f"Add structured logging and correlation IDs to {rel}",
                signal_kind="structured-logging",
                evaluative_evidence=(
                    f"{rel} performs service/network work but emits no logs, "
                    "metrics, or correlation identifiers."
                ),
                directive_evidence=(
                    f"Instrument {rel} with structured logs, "
                    "success/failure/latency metrics, and a propagated "
                    "correlation id."
                ),
                runtime_evidence=(
                    f"each operation in {rel} emits a structured log line "
                    "carrying a stable request/correlation id plus success and "
                    "latency metrics"
                ),
                file_path=rel,
                priority=Priority.MEDIUM,
            ))
        return prompts

    # ------------------------------------------------------------------
    # Aggregation
    # ------------------------------------------------------------------
    def system_prompts(self) -> List[Prompt]:
        """Infrastructure prompts relevant to the System perspective."""
        return (self.config_prompts()
                + self.deployment_prompts()
                + self.migration_prompts())

    def readiness_score(self) -> float:
        """Fitness in ``[0.1, 1.0]``; each infrastructure gap lowers it."""
        return max(0.1, 1.0 - 0.2 * len(self.system_prompts()))

    def config_score(self) -> float:
        return max(0.1, 1.0 - 0.4 * len(self.config_prompts()))

    def observability_score(self) -> float:
        """Fitness in ``[0.1, 1.0]``; each observability gap lowers it."""
        return max(0.1, 1.0 - 0.2 * len(self.observability_prompts()))

    def has_gaps(self) -> bool:
        return bool(self.system_prompts() or self.observability_prompts())

    def analyze(self) -> Tuple[Dict[str, float], List[Prompt]]:
        """Return ``(metrics, prompts)`` for all infrastructure/observability."""
        prompts = self.system_prompts() + self.observability_prompts()
        return {
            "infrastructure_readiness": self.readiness_score(),
            "observability_coverage": self.observability_score(),
            "configuration_consistency": self.config_score(),
        }, prompts
