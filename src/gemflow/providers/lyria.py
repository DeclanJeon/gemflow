"""Lyria (music) through the Gemini API — the paid surface of the same model family.

Gemini's app music tool runs Lyria 3 too, but only the API exposes the model ids and lengths we can
drive unattended (``lyria-3.5`` full track, ``lyria-3-clip-preview`` 30 s clip). This provider is
metered: the router asks for approval before every call, and it is meant to sit either first
(music = Lyria, fall back to the Gemini app) or last (Gemini app first) per ``order`` in config.toml.

Everything numeric (models, estimates, output naming) comes from :class:`AiStudioProvider`; only the
name and the music-only guard differ.
"""

from __future__ import annotations

from gemflow.domain import GenRequest
from gemflow.providers.aistudio import AiStudioProvider


class LyriaProvider(AiStudioProvider):
    name = "lyria"
    billing = "metered"

    def unsupported_reason(self, req: GenRequest) -> str | None:
        if req.kind != "music":
            return "Lyria는 음악만 생성 (이미지·영상은 flow 또는 aistudio)"
        return super().unsupported_reason(req)

    def model_for(self, req: GenRequest) -> str:
        if req.model:
            return req.model
        m = self.settings.models
        return m["music_clip"] if req.clip else m["music"]
