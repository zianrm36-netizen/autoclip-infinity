"""Strict allowlist for Z.AI free Flash models only."""

ZAI_TEXT_MODELS = frozenset({"glm-4.7-flash", "glm-4.5-flash"})
ZAI_VISION_MODEL = "glm-4.6v-flash"
ZAI_ALLOWED_MODELS = ZAI_TEXT_MODELS | {ZAI_VISION_MODEL}
ZAI_DEFAULT_TEXT_MODEL = "glm-4.7-flash"
