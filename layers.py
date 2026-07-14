"""
Layered UI and client-service flow analysis for the Self-Development Organism.

Increment 0015: analyze features as end-to-end flows, not isolated files. A
user-facing issue may originate in the UI, in client state/network behavior,
in service logic, or in a mismatch across the boundary between them. This
module classifies files into layers and turns a flow (a set of related files)
into a prompt that explicitly identifies whether the issue is UI-only,
service-only, or cross-layer.
"""

import re
from typing import Iterable, List, Optional

from models import (
    Layer,
    Prompt,
    Priority,
    make_ui_layer_prompt,
    make_client_service_prompt,
    make_cross_layer_prompt,
)


# File extensions that are unambiguously UI/markup/style.
UI_EXTENSIONS = {
    ".jsx", ".tsx", ".vue", ".svelte",
    ".html", ".htm", ".css", ".scss", ".sass", ".less",
}

# Path tokens (dir or file name fragments) that indicate each layer. The sets
# are kept disjoint so classification is deterministic.
UI_KEYWORDS = {
    "ui", "component", "components", "page", "pages", "view", "views",
    "screen", "screens", "styles", "layout", "layouts", "widget", "widgets",
}
CLIENT_KEYWORDS = {
    "client", "hook", "hooks", "store", "redux", "fetch", "frontend",
}
SERVICE_KEYWORDS = {
    "server", "backend", "service", "services", "controller", "controllers",
    "route", "routes", "handler", "handlers", "model", "models", "schema",
    "migration", "migrations", "database", "repository", "resolver",
    "endpoint", "api", "dao", "serializer", "serializers",
}

_TOKEN_SPLIT = re.compile(r"[\\/._\-]+")


def _tokens(path: str) -> List[str]:
    """Split a path into lowercase tokens by separators and punctuation."""
    return [t for t in _TOKEN_SPLIT.split(path.lower()) if t]


def _extension(path: str) -> str:
    """Return the lowercase file extension (including the dot), or ''."""
    name = re.split(r"[\\/]", path)[-1]
    dot = name.rfind(".")
    return name[dot:].lower() if dot > 0 else ""


def classify_layer(path: str) -> Layer:
    """Classify a single file path into the layer it most likely belongs to.

    Resolution order (first match wins):
      1. A UI/markup/style file extension  -> UI
      2. A service keyword in the path     -> SERVICE
      3. A client keyword in the path      -> CLIENT
      4. A UI keyword in the path          -> UI
      5. Otherwise                         -> UNKNOWN
    """
    if not path:
        return Layer.UNKNOWN
    if _extension(path) in UI_EXTENSIONS:
        return Layer.UI
    tokens = set(_tokens(path))
    if tokens & SERVICE_KEYWORDS:
        return Layer.SERVICE
    if tokens & CLIENT_KEYWORDS:
        return Layer.CLIENT
    if tokens & UI_KEYWORDS:
        return Layer.UI
    return Layer.UNKNOWN


def classify_flow(paths: Iterable[str]) -> Layer:
    """Classify a flow (a set of related files) into a single layer.

    Collapses the per-file layers into the coarse question the acceptance
    criteria ask (increment 0015, AC1): is this UI-only, service-only, or
    cross-layer?

      - front-end (UI or CLIENT) *and* service present -> CROSS_LAYER
      - service only                                   -> SERVICE
      - front-end only                                 -> UI
      - nothing recognized                             -> UNKNOWN
    """
    layers = [classify_layer(p) for p in paths]
    has_frontend = any(layer in (Layer.UI, Layer.CLIENT) for layer in layers)
    has_service = Layer.SERVICE in layers
    if has_frontend and has_service:
        return Layer.CROSS_LAYER
    if has_service:
        return Layer.SERVICE
    if has_frontend:
        return Layer.UI
    return Layer.UNKNOWN


class LayeredFlowAnalyzer:
    """Turns a set of files touched by a feature/bug into a layered prompt.

    This does not replace the per-file perspectives; it adds the ability to
    reason about a flow end-to-end so cross-layer issues are surfaced (and
    kept open until both sides are verified) instead of being mistaken for a
    single-file problem.
    """

    def classify_layer(self, path: str) -> Layer:
        return classify_layer(path)

    def classify_flow(self, paths: Iterable[str]) -> Layer:
        return classify_flow(paths)

    def _first(self, paths: List[str], *layers: Layer) -> Optional[str]:
        for path in paths:
            if classify_layer(path) in layers:
                return path
        return None

    def build_prompt(
        self,
        paths: Iterable[str],
        title: Optional[str] = None,
        state_transition: str = "empty -> loading -> error -> success",
        boundary_symptom: Optional[str] = None,
    ) -> Optional[Prompt]:
        """Build the single prompt that best fits *paths*, or ``None``.

        The returned prompt is guaranteed to identify the layer (AC1) and to
        carry the layer-specific evidence the acceptance criteria require:
          - UI  -> names the view/component and a state transition (AC2)
          - SERVICE -> names the route/contract/error path (AC3)
          - CROSS_LAYER -> names both caller and callee, and its acceptance
            criteria demand both be verified (AC4)
        """
        paths = list(paths)
        if not paths:
            return None

        layer = classify_flow(paths)

        if layer == Layer.CROSS_LAYER:
            caller = self._first(paths, Layer.UI, Layer.CLIENT)
            callee = self._first(paths, Layer.SERVICE)
            return make_cross_layer_prompt(
                caller=caller,
                callee=callee,
                title=title,
                boundary_symptom=boundary_symptom,
                file_path=callee,
            )

        if layer == Layer.SERVICE:
            route = self._first(paths, Layer.SERVICE)
            return make_client_service_prompt(
                route=route,
                title=title,
                error_path=boundary_symptom,
                file_path=route,
            )

        if layer == Layer.UI:
            view = self._first(paths, Layer.UI, Layer.CLIENT)
            return make_ui_layer_prompt(
                view=view,
                state_transition=state_transition,
                title=title,
                file_path=view,
            )

        return None
