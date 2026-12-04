"""Expose MLX-Audio's speech routes with the workstation's pinned model provider."""

from fastapi import HTTPException
from mlx_audio import server

from .audio_generator import get_model, unload_model
from .config import MODELS
from .reference_models import BASE, DIALOGUE

KEYS = {spec["repo"]: key for key, spec in MODELS.items()}
KEYS.update({BASE: BASE, DIALOGUE: DIALOGUE})


class PinnedModels(server.ModelProvider):
    """Use pinned, verified snapshots with the upstream model provider interface."""

    def load_model(self, model_name):
        if model_name not in KEYS:
            raise HTTPException(400, "未知的本地语音模型")
        if model_name not in self.models:
            self.models.clear()
            try:
                self.models[model_name] = get_model(KEYS[model_name])
            except Exception:
                unload_model()
                raise
        return self.models[model_name]

    async def remove_model(self, model_name):
        removed = await super().remove_model(model_name)
        if removed:
            unload_model()
        return removed


def attach(app):
    server.model_provider = PinnedModels()
    # Keep the official HTTP generation path, request schema and inference worker.
    app.router.routes.extend(
        route
        for route in server.app.routes
        if route.path in ("/v1/audio/speech", "/v1/models")
    )
