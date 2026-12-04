"""Tests for setup, coordinator, entities and services."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.remote_snapshot_classifier.const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_IMAGE_PATH,
    CONF_API_KEY,
    CONF_CAMERA,
    CONF_CLASSES,
    CONF_EMPTY_CLASS,
    CONF_MODE,
    CONF_QUESTION,
    CONF_REASONING,
    CONF_TARGET_CLASS,
    CONF_THRESHOLD,
    CONF_UNCERTAIN_DIR,
    CONF_UPDATE_MODE,
    CONF_WATCH_ATTRIBUTE,
    DOMAIN,
    MODE_FIXED,
    MODE_FREE,
    SERVICE_ANALYZE,
    UPDATE_MODE_ATTRIBUTE,
)
from custom_components.remote_snapshot_classifier.diagnostics import (
    async_get_config_entry_diagnostics,
)
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .conftest import API_KEY, API_URL, CLASSES, chat_response, jpeg

CAMERA = "camera.parking"
STATUS = "sensor.parking_status"
CONFIDENCE = "sensor.parking_confidence"
OCCUPIED = "binary_sensor.parking_occupied"
PRESENT = "binary_sensor.parking_my_car_present"
BUTTON = "button.parking_analyze_now"
EVENT = "event.parking_uncertain_result"


async def _setup(hass: HomeAssistant, **options: Any) -> MockConfigEntry:
    hass.states.async_set(CAMERA, "idle", {"timestamp": 1})
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Parking",
        data={CONF_CAMERA: CAMERA, CONF_API_KEY: API_KEY},
        options={
            CONF_MODE: MODE_FIXED,
            CONF_CLASSES: CLASSES,
            CONF_THRESHOLD: 70.0,
            CONF_UPDATE_MODE: "manual",
            CONF_EMPTY_CLASS: "Empty",
            CONF_TARGET_CLASS: "My car",
            CONF_REASONING: False,
            **options,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _answer(aioclient_mock: AiohttpClientMocker, content: Any, **kwargs: Any) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.post(API_URL, json=chat_response(content), **kwargs)


async def _press(hass: HomeAssistant) -> None:
    await hass.services.async_call("button", "press", {"entity_id": BUTTON}, blocking=True)
    await hass.async_block_till_done()


async def test_fixed_classification(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, camera_image: list[bytes]
) -> None:
    """Classify with fixed classes."""
    await _setup(hass)
    assert hass.states.get(STATUS).state == STATE_UNKNOWN
    assert hass.states.get(STATUS).attributes["options"] == [
        "My car",
        "Other car",
        "Empty",
        "uncertain",
    ]

    _answer(
        aioclient_mock,
        {"probabilities": {"My car": 85, "Other car": 10, "Empty": 5}, "reason": "Grey Panda"},
    )
    await _press(hass)

    status = hass.states.get(STATUS)
    assert status.state == "My car"
    assert status.attributes["probabilities"] == {"My car": 85.0, "Other car": 10.0, "Empty": 5.0}
    assert status.attributes["reason"] == "Grey Panda"
    assert status.attributes["best_class"] == "My car"
    assert hass.states.get(CONFIDENCE).state == "85.0"
    assert hass.states.get(OCCUPIED).state == "on"
    assert hass.states.get(PRESENT).state == "on"
    assert hass.states.get(EVENT).state == STATE_UNKNOWN

    # What was sent
    _, url, payload, headers = aioclient_mock.mock_calls[0]
    assert str(url) == API_URL
    assert headers["Authorization"] == f"Bearer {API_KEY}"
    assert payload["chat_template_kwargs"] == {"enable_thinking": False}
    text = payload["messages"][1]["content"][1]["text"]
    assert '- "My car": grey Fiat Panda' in text
    assert payload["messages"][1]["content"][0]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,"
    )


async def test_fixed_uncertain(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    camera_image: list[bytes],
    tmp_path: Path,
) -> None:
    """Under the threshold the state is uncertain, the event fires and the image is saved."""
    hass.config.allowlist_external_dirs = {str(tmp_path)}
    await _setup(hass, **{CONF_UNCERTAIN_DIR: str(tmp_path / "uncertain")})
    _answer(aioclient_mock, {"probabilities": {"My car": 45, "Other car": 40, "Empty": 15}})
    await _press(hass)

    assert hass.states.get(STATUS).state == "uncertain"
    assert hass.states.get(OCCUPIED).state == "on"
    assert hass.states.get(PRESENT).state == "off"
    event = hass.states.get(EVENT)
    assert event.attributes["event_type"] == "uncertain"
    assert event.attributes["best_class"] == "My car"
    assert event.attributes["confidence"] == 45.0
    saved = list((tmp_path / "uncertain").iterdir())
    assert len(saved) == 1
    assert saved[0].name.endswith("_my_car_45.jpg")
    assert event.attributes["image_path"] == str(saved[0])


async def test_free_answer(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, camera_image: list[bytes]
) -> None:
    """Free mode: the state is the answer, even under the threshold."""
    entry = await _setup(hass, **{CONF_MODE: MODE_FREE, CONF_QUESTION: "Which car?"})
    registry = er.async_get(hass)
    assert (
        registry.async_get_entity_id("binary_sensor", DOMAIN, f"{entry.entry_id}_occupied") is None
    )
    assert "options" not in hass.states.get(STATUS).attributes

    _answer(aioclient_mock, {"answer": "Grey Fiat Panda", "confidence": 90, "reason": "shape"})
    await _press(hass)
    status = hass.states.get(STATUS)
    assert status.state == "Grey Fiat Panda"
    assert status.attributes["answer"] == "Grey Fiat Panda"
    assert "probabilities" not in status.attributes
    assert (
        "Question about the picture: Which car?"
        in (aioclient_mock.mock_calls[0][2]["messages"][1]["content"][1]["text"])
    )

    camera_image.append(jpeg((0, 0, 0)))
    _answer(aioclient_mock, {"answer": "Red Tesla", "confidence": 40})
    await _press(hass)
    assert hass.states.get(STATUS).state == "Red Tesla"
    assert hass.states.get(CONFIDENCE).state == "40.0"
    event = hass.states.get(EVENT)
    assert event.attributes["answer"] == "Red Tesla"


async def test_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, camera_image: list[bytes]
) -> None:
    """Unreadable answers and API errors make the entities unavailable."""
    await _setup(hass)
    _answer(aioclient_mock, "I cannot see anything")
    await _press(hass)
    assert hass.states.get(STATUS).state == STATE_UNAVAILABLE
    assert hass.states.get(BUTTON).state != STATE_UNAVAILABLE

    aioclient_mock.clear_requests()
    aioclient_mock.post(API_URL, status=429, text="Too many requests")
    await _press(hass)
    assert hass.states.get(STATUS).state == STATE_UNAVAILABLE

    _answer(aioclient_mock, {"probabilities": {"Empty": 100}})
    await _press(hass)
    assert hass.states.get(STATUS).state == "Empty"
    assert hass.states.get(OCCUPIED).state == "off"


@pytest.mark.parametrize(
    "first",
    [
        chat_response("", reasoning="Let me count... one, two, three..."),
        {
            "choices": [
                {
                    "message": {"content": "<think>One, two, three, four"},
                    "finish_reason": "length",
                }
            ]
        },
    ],
)
async def test_reasoning_out_of_tokens_falls_back(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    camera_image: list[bytes],
    first: dict[str, Any],
) -> None:
    """A model that reasons until it runs out of tokens is asked again without reasoning."""
    await _setup(
        hass, **{CONF_MODE: MODE_FREE, CONF_QUESTION: "How many people?", CONF_REASONING: True}
    )
    responses = [first, chat_response({"answer": "3", "confidence": 80})]

    async def _reply(method, url, data):
        return AiohttpClientMockResponse(method, url, json=responses.pop(0))

    aioclient_mock.post(API_URL, side_effect=_reply)
    await _press(hass)

    assert hass.states.get(STATUS).state == "3"
    assert aioclient_mock.call_count == 2
    first_payload = aioclient_mock.mock_calls[0][2]
    second_payload = aioclient_mock.mock_calls[1][2]
    assert first_payload["chat_template_kwargs"] == {"enable_thinking": True}
    assert first_payload["messages"][0]["content"].startswith("/think")
    assert second_payload["chat_template_kwargs"] == {"enable_thinking": False}
    assert second_payload["messages"][0]["content"].startswith("/no_think")
    assert second_payload["max_tokens"] < first_payload["max_tokens"]


async def test_no_answer_without_reasoning(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, camera_image: list[bytes]
) -> None:
    """Without reasoning there is no second try."""
    await _setup(hass)
    aioclient_mock.post(
        API_URL, json={"choices": [{"message": {"content": "{"}, "finish_reason": "length"}]}
    )
    await _press(hass)
    assert hass.states.get(STATUS).state == STATE_UNAVAILABLE
    assert aioclient_mock.call_count == 1


async def test_auth_error_starts_reauth(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, camera_image: list[bytes]
) -> None:
    """A refused key asks for a new one."""
    entry = await _setup(hass)
    aioclient_mock.post(API_URL, status=401, text="Unauthorized")
    await _press(hass)
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]
    assert flows[0]["context"]["entry_id"] == entry.entry_id


async def test_attribute_trigger_and_unchanged_image(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, camera_image: list[bytes]
) -> None:
    """A new timestamp triggers an analysis; identical images are not sent again."""
    _answer(aioclient_mock, {"probabilities": {"Empty": 100}})
    await _setup(
        hass, **{CONF_UPDATE_MODE: UPDATE_MODE_ATTRIBUTE, CONF_WATCH_ATTRIBUTE: "timestamp"}
    )
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 1  # initial analysis
    assert hass.states.get(STATUS).state == "Empty"

    hass.states.async_set(CAMERA, "idle", {"timestamp": 2})
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 1  # same image

    camera_image.append(jpeg((10, 200, 10)))
    hass.states.async_set(CAMERA, "idle", {"timestamp": 3})
    await hass.async_block_till_done()
    # Requests are debounced
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=11))
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 2

    hass.states.async_set(CAMERA, "recording", {"timestamp": 3})
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 2

    # The button always analyzes
    await _press(hass)
    assert aioclient_mock.call_count == 3


async def test_service_analyze(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    camera_image: list[bytes],
    tmp_path: Path,
) -> None:
    """Analyze the camera or a picture from disk."""
    entry = await _setup(hass)
    _answer(aioclient_mock, {"probabilities": {"Other car": 90, "Empty": 10}, "reason": "white"})
    result = await hass.services.async_call(
        DOMAIN,
        SERVICE_ANALYZE,
        {ATTR_CONFIG_ENTRY_ID: entry.entry_id},
        blocking=True,
        return_response=True,
    )
    assert result["state"] == "Other car"
    assert result["probabilities"]["Other car"] == 90.0
    assert hass.states.get(STATUS).state == "Other car"

    picture = tmp_path / "test.jpg"
    picture.write_bytes(jpeg((1, 2, 3)))
    hass.config.allowlist_external_dirs = {str(tmp_path)}
    _answer(aioclient_mock, {"probabilities": {"My car": 30, "Other car": 30, "Empty": 40}})
    result = await hass.services.async_call(
        DOMAIN,
        SERVICE_ANALYZE,
        {ATTR_CONFIG_ENTRY_ID: entry.entry_id, ATTR_IMAGE_PATH: str(picture)},
        blocking=True,
        return_response=True,
    )
    assert result["state"] == "uncertain"
    assert result["best_class"] == "Empty"
    assert "inference_seconds" in result
    # The entities keep the camera result
    assert hass.states.get(STATUS).state == "Other car"

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_ANALYZE,
            {ATTR_CONFIG_ENTRY_ID: entry.entry_id, ATTR_IMAGE_PATH: "/etc/passwd"},
            blocking=True,
            return_response=True,
        )
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_ANALYZE,
            {ATTR_CONFIG_ENTRY_ID: entry.entry_id, ATTR_IMAGE_PATH: str(tmp_path / "no.jpg")},
            blocking=True,
            return_response=True,
        )
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_ANALYZE,
            {ATTR_CONFIG_ENTRY_ID: "missing"},
            blocking=True,
            return_response=True,
        )
    _answer(aioclient_mock, "garbage")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_ANALYZE,
            {ATTR_CONFIG_ENTRY_ID: entry.entry_id, ATTR_IMAGE_PATH: str(picture)},
            blocking=True,
            return_response=True,
        )


async def test_options_reload_removes_binary_sensors(
    hass: HomeAssistant, camera_image: list[bytes]
) -> None:
    """Switching to free mode drops the class binary sensors; unload works."""
    entry = await _setup(hass)
    registry = er.async_get(hass)
    assert registry.async_get(OCCUPIED) is not None
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_MODE: MODE_FREE, CONF_QUESTION: "Which car?"}
    )
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert registry.async_get(OCCUPIED) is None
    assert registry.async_get(PRESENT) is None

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_diagnostics(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, camera_image: list[bytes]
) -> None:
    """The API key is redacted."""

    entry = await _setup(hass)
    _answer(aioclient_mock, {"probabilities": {"Empty": 100}})
    await _press(hass)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["data"][CONF_API_KEY] == "**REDACTED**"
    assert diagnostics["labels"] == ["My car", "Other car", "Empty"]
    assert diagnostics["last_result"]["state"] == "Empty"
