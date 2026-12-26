"""Strict allowlist and bounded fallback order for Z.AI free Flash models."""

ZAI_TEXT_MODELS = frozenset({"glm-4.7-flash", "glm-4.5-flash"})
ZAI_VISION_MODEL = "glm-4.6v-flash"
ZAI_ALLOWED_MODELS = ZAI_TEXT_MODELS | {ZAI_VISION_MODEL}
ZAI_DEFAULT_TEXT_MODEL = "glm-4.7-flash"
ZAI_TEXT_FALLBACK_MODEL = "glm-4.5-flash"
