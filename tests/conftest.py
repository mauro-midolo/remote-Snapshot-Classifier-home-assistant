"""Fixtures for Remote Snapshot Classifier tests."""

from __future__ import annotations

from collections.abc import Generator
import io
import json
from typing import Any
from unittest.mock import patch

from PIL import Image
import pytest

from homeassistant.components.camera import Image as CameraImage

API_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
API_KEY = "nvapi-test"
CLASSES = ["My car: grey Fiat Panda", "Other car", "Empty: no vehicle"]
LABELS = ["My car", "Other car", "Empty"]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable custom integrations in all tests."""


def chat_response(content: str | dict[str, Any], reasoning: str | None = None) -> dict:
    """Return a chat completions response."""
    if isinstance(content, dict):
        content = json.dumps(content)
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if reasoning:
        message["reasoning_content"] = reasoning
    return {"choices": [{"index": 0, "message": message, "finish_reason": "stop"}]}


def jpeg(color: tuple[int, int, int] = (120, 60, 30), size=(656, 368)) -> bytes:
    """Return a JPEG image."""
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="JPEG")
    return buffer.getvalue()


@pytest.fixture
def camera_image() -> Generator[list[bytes]]:
    """Patch the camera so it returns the last item of the yielded list."""
    images = [jpeg()]

    async def _get_image(hass, entity_id, timeout=10, width=None, height=None):
        return CameraImage("image/jpeg", images[-1])

    with patch(
        "custom_components.remote_snapshot_classifier.coordinator.camera.async_get_image",
        side_effect=_get_image,
    ):
        yield images
