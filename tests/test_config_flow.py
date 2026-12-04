"""Tests for the config and options flows."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.remote_snapshot_classifier.const import (
    CONF_ADVANCED,
    CONF_API_KEY,
    CONF_BASE_URL,
    CONF_CAMERA,
    CONF_CLASSES,
    CONF_CROP,
    CONF_EMPTY_CLASS,
    CONF_INSTRUCTIONS,
    CONF_MAX_IMAGE_SIZE,
    CONF_MODE,
    CONF_MODEL,
    CONF_QUESTION,
    CONF_REASONING,
    CONF_SCAN_INTERVAL,
    CONF_TARGET_CLASS,
    CONF_THRESHOLD,
    CONF_UNCERTAIN_DIR,
    CONF_UPDATE_MODE,
    CONF_WATCH_ATTRIBUTE,
    DEFAULT_MODEL,
    DOMAIN,
    MODE_FIXED,
    MODE_FREE,
    UPDATE_MODE_ATTRIBUTE,
    UPDATE_MODE_INTERVAL,
)
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import API_KEY, API_URL, CLASSES, chat_response

CAMERA = "camera.parking"


@pytest.fixture(autouse=True)
def _camera(hass: HomeAssistant) -> None:
    hass.states.async_set(CAMERA, "idle", {"timestamp": 1700000000})


@pytest.fixture
def api_ok(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """The API accepts every request."""
    aioclient_mock.post(API_URL, json=chat_response("OK"))
    return aioclient_mock


async def _start(hass: HomeAssistant, mode: str) -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_NAME: " Parking ",
            CONF_CAMERA: CAMERA,
            CONF_API_KEY: f" {API_KEY} ",
            CONF_MODE: mode,
        },
    )


async def test_fixed_flow(hass: HomeAssistant, api_ok: AiohttpClientMocker) -> None:
    """Fixed classes: user → fixed → roles → entry."""
    result = await _start(hass, MODE_FIXED)
    assert result["step_id"] == "fixed"
    # The key was checked with a tiny request
    assert api_ok.call_count == 1
    _, _, payload, headers = api_ok.mock_calls[0]
    assert headers["Authorization"] == f"Bearer {API_KEY}"
    assert payload["model"] == DEFAULT_MODEL

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CLASSES: ["Only one"]}
    )
    assert result["errors"] == {CONF_CLASSES: "classes_too_few"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CLASSES: [*CLASSES, "  "], CONF_INSTRUCTIONS: " Left spot "},
    )
    assert result["step_id"] == "roles"
    assert result["description_placeholders"] == {"classes": "My car, Other car, Empty"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMPTY_CLASS: "Empty", CONF_TARGET_CLASS: "My car"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Parking"
    assert result["data"] == {CONF_CAMERA: CAMERA, CONF_API_KEY: API_KEY}
    options = result["options"]
    assert options[CONF_MODE] == MODE_FIXED
    assert options[CONF_CLASSES] == CLASSES
    assert options[CONF_INSTRUCTIONS] == "Left spot"
    assert options[CONF_EMPTY_CLASS] == "Empty"
    assert options[CONF_TARGET_CLASS] == "My car"
    assert options[CONF_UPDATE_MODE] == UPDATE_MODE_ATTRIBUTE
    assert options[CONF_REASONING] is True
    assert options[CONF_MODEL] == DEFAULT_MODEL


async def test_free_flow(hass: HomeAssistant, api_ok: AiohttpClientMocker) -> None:
    """Free answer: user → free → entry."""
    hass.states.async_set(CAMERA, "idle", {})
    result = await _start(hass, MODE_FREE)
    assert result["step_id"] == "free"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_QUESTION: "  "}
    )
    assert result["errors"] == {CONF_QUESTION: "question_required"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_QUESTION: "Which car is parked?"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][CONF_MODE] == MODE_FREE
    assert result["options"][CONF_QUESTION] == "Which car is parked?"
    assert CONF_CLASSES not in result["options"]
    assert result["options"][CONF_UPDATE_MODE] == UPDATE_MODE_INTERVAL


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, "invalid_auth"),
        (403, "invalid_auth"),
        (404, "model_not_found"),
        (500, "cannot_connect"),
    ],
)
async def test_api_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int, error: str
) -> None:
    """The API key or the model are refused."""
    aioclient_mock.post(API_URL, status=status, text="nope")
    result = await _start(hass, MODE_FIXED)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": error}
    assert "nope" in result["description_placeholders"]["error"]


async def test_rate_limited_key_is_accepted(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A 429 means the key works."""
    aioclient_mock.post(API_URL, status=429)
    result = await _start(hass, MODE_FREE)
    assert result["step_id"] == "free"


def _entry(hass: HomeAssistant, **options: Any) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Parking",
        data={CONF_CAMERA: CAMERA, CONF_API_KEY: API_KEY},
        options={
            CONF_MODE: MODE_FIXED,
            CONF_CLASSES: CLASSES,
            CONF_THRESHOLD: 70.0,
            CONF_UPDATE_MODE: "manual",
            CONF_SCAN_INTERVAL: 300,
            CONF_EMPTY_CLASS: "Empty",
            **options,
        },
    )
    entry.add_to_hass(hass)
    return entry


def _init_input(**overrides: Any) -> dict[str, Any]:
    data = {
        CONF_MODE: MODE_FIXED,
        CONF_CAMERA: CAMERA,
        CONF_THRESHOLD: 60,
        CONF_UPDATE_MODE: UPDATE_MODE_INTERVAL,
        CONF_WATCH_ATTRIBUTE: "timestamp",
        CONF_SCAN_INTERVAL: 120,
        CONF_CROP: {"x": 0, "y": 0.5, "width": 0.5, "height": 0.5},
        CONF_UNCERTAIN_DIR: "",
        CONF_ADVANCED: {
            CONF_MODEL: DEFAULT_MODEL,
            CONF_BASE_URL: "https://integrate.api.nvidia.com/v1",
            CONF_REASONING: False,
            CONF_MAX_IMAGE_SIZE: 768,
        },
    }
    data.update(overrides)
    return data


async def test_options_fixed(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Change the general options and the classes."""
    entry = _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _init_input(**{CONF_CROP: {"x": 0.8, "y": 0, "width": 0.5, "height": 1}})
    )
    assert result["errors"] == {CONF_CROP: "invalid_crop"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _init_input(**{CONF_UNCERTAIN_DIR: "/not/allowed"})
    )
    assert result["errors"] == {CONF_UNCERTAIN_DIR: "path_not_allowed"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _init_input(**{CONF_UPDATE_MODE: UPDATE_MODE_ATTRIBUTE, CONF_WATCH_ATTRIBUTE: "missing"}),
    )
    assert result["errors"] == {CONF_WATCH_ATTRIBUTE: "attribute_missing"}

    result = await hass.config_entries.options.async_configure(result["flow_id"], _init_input())
    assert result["step_id"] == "fixed"
    # No API call: key, model and address did not change
    assert aioclient_mock.call_count == 0

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_CLASSES: ["Car", "Free"]}
    )
    assert result["step_id"] == "roles"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_TARGET_CLASS: "Car"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    options = entry.options
    assert options[CONF_CLASSES] == ["Car", "Free"]
    assert CONF_EMPTY_CLASS not in options
    assert options[CONF_TARGET_CLASS] == "Car"
    assert options[CONF_THRESHOLD] == 60.0
    assert options[CONF_SCAN_INTERVAL] == 120
    assert options[CONF_REASONING] is False
    assert options[CONF_MAX_IMAGE_SIZE] == 768
    assert options[CONF_CROP] == {"x": 0, "y": 0.5, "width": 0.5, "height": 0.5}


async def test_options_switch_to_free_with_new_key(
    hass: HomeAssistant, api_ok: AiohttpClientMocker
) -> None:
    """Switch to free answers and change the API key."""
    entry = _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    advanced = {**_init_input()[CONF_ADVANCED], CONF_API_KEY: "nvapi-new"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _init_input(**{CONF_MODE: MODE_FREE, CONF_ADVANCED: advanced})
    )
    assert result["step_id"] == "free"
    assert api_ok.call_count == 1
    assert api_ok.mock_calls[0][3]["Authorization"] == "Bearer nvapi-new"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_QUESTION: "Which car?", CONF_INSTRUCTIONS: "Left spot"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.data[CONF_API_KEY] == "nvapi-new"
    assert entry.options[CONF_MODE] == MODE_FREE
    assert entry.options[CONF_QUESTION] == "Which car?"


async def test_options_invalid_model(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A changed model is checked."""
    aioclient_mock.post(API_URL, status=404, text="model not found")
    entry = _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    advanced = {**_init_input()[CONF_ADVANCED], CONF_MODEL: "nvidia/unknown"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _init_input(**{CONF_ADVANCED: advanced})
    )
    assert result["errors"] == {"base": "model_not_found"}
    assert json.loads(json.dumps(aioclient_mock.mock_calls[0][2]))["model"] == "nvidia/unknown"


async def test_reauth(hass: HomeAssistant, api_ok: AiohttpClientMocker) -> None:
    """A new API key from the reauthentication flow."""
    entry = _entry(hass)
    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "nvapi-other"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_API_KEY] == "nvapi-other"


async def test_placeholders(hass: HomeAssistant) -> None:
    """The URLs are passed as placeholders (hassfest forbids URLs in translations)."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["description_placeholders"]["model_url"].startswith("https://build.nvidia.com/")
    entry = _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["description_placeholders"]["default_base_url"] == (
        "https://integrate.api.nvidia.com/v1"
    )
