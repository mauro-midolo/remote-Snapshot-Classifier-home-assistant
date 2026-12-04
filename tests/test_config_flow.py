"""Tests for the config and options flows."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.remote_snapshot_classifier.const import (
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
    CONF_TITLE,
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
            CONF_TITLE: " Parking ",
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


def _settings_input(**overrides: Any) -> dict[str, Any]:
    data = {
        CONF_MODE: MODE_FIXED,
        CONF_CAMERA: CAMERA,
        CONF_THRESHOLD: 60,
        CONF_UPDATE_MODE: UPDATE_MODE_INTERVAL,
        CONF_WATCH_ATTRIBUTE: "timestamp",
        CONF_SCAN_INTERVAL: 120,
        CONF_CROP: {"x": 0, "y": 0.5, "width": 0.5, "height": 0.5},
        CONF_UNCERTAIN_DIR: "",
    }
    data.update(overrides)
    return data


def _api_input(**overrides: Any) -> dict[str, Any]:
    data = {
        CONF_MODEL: DEFAULT_MODEL,
        CONF_BASE_URL: "https://integrate.api.nvidia.com/v1",
        CONF_REASONING: False,
        CONF_MAX_IMAGE_SIZE: 768,
    }
    data.update(overrides)
    return data


async def _menu(hass: HomeAssistant, entry: MockConfigEntry, choice: str) -> dict[str, Any]:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "init"
    assert choice in result["menu_options"]
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": choice}
    )


async def test_options_menu(hass: HomeAssistant) -> None:
    """The first menu entry edits the question or the classes."""
    entry = _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["menu_options"] == ["fixed", "settings", "api"]
    assert result["description_placeholders"] == {"title": "Parking"}

    entry = _entry(hass, **{CONF_MODE: MODE_FREE, CONF_QUESTION: "Which car?"})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["menu_options"] == ["free", "settings", "api"]


async def test_options_question_and_context(hass: HomeAssistant) -> None:
    """Change only the question and the context."""
    entry = _entry(
        hass, **{CONF_MODE: MODE_FREE, CONF_QUESTION: "Which car?", CONF_INSTRUCTIONS: "Left"}
    )
    result = await _menu(hass, entry, "free")
    assert result["step_id"] == "free"
    schema = result["data_schema"].schema
    suggested = {str(key): key.description["suggested_value"] for key in schema}
    assert suggested == {CONF_QUESTION: "Which car?", CONF_INSTRUCTIONS: "Left"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_QUESTION: "Which colour is the car?", CONF_INSTRUCTIONS: ""}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_QUESTION] == "Which colour is the car?"
    assert CONF_INSTRUCTIONS not in entry.options
    assert entry.options[CONF_CLASSES] == CLASSES  # untouched


async def test_options_classes(hass: HomeAssistant) -> None:
    """Change the classes, the context and the roles."""
    entry = _entry(hass)
    result = await _menu(hass, entry, "fixed")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_CLASSES: ["Car", "car"]}
    )
    assert result["errors"] == {CONF_CLASSES: "classes_duplicate"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_CLASSES: ["Car", "Free"], CONF_INSTRUCTIONS: "Garage"}
    )
    assert result["step_id"] == "roles"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_TARGET_CLASS: "Car"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    options = entry.options
    assert options[CONF_CLASSES] == ["Car", "Free"]
    assert options[CONF_INSTRUCTIONS] == "Garage"
    assert CONF_EMPTY_CLASS not in options
    assert options[CONF_TARGET_CLASS] == "Car"


async def test_options_settings(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """General settings, without touching the API key."""
    entry = _entry(hass)
    result = await _menu(hass, entry, "settings")
    assert result["step_id"] == "settings"
    assert CONF_API_KEY not in {str(key) for key in result["data_schema"].schema}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _settings_input(**{CONF_CROP: {"x": 0.8, "y": 0, "width": 0.5, "height": 1}}),
    )
    assert result["errors"] == {CONF_CROP: "invalid_crop"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _settings_input(**{CONF_UNCERTAIN_DIR: "/not/allowed"})
    )
    assert result["errors"] == {CONF_UNCERTAIN_DIR: "path_not_allowed"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _settings_input(**{CONF_UPDATE_MODE: UPDATE_MODE_ATTRIBUTE, CONF_WATCH_ATTRIBUTE: "nope"}),
    )
    assert result["errors"] == {CONF_WATCH_ATTRIBUTE: "attribute_missing"}

    result = await hass.config_entries.options.async_configure(result["flow_id"], _settings_input())
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert aioclient_mock.call_count == 0
    options = entry.options
    assert options[CONF_THRESHOLD] == 60.0
    assert options[CONF_SCAN_INTERVAL] == 120
    assert options[CONF_CROP] == {"x": 0, "y": 0.5, "width": 0.5, "height": 0.5}
    assert options[CONF_CLASSES] == CLASSES
    assert entry.data[CONF_API_KEY] == API_KEY


async def test_options_switch_mode(hass: HomeAssistant) -> None:
    """Switching the kind of classification asks for the question, then the classes."""
    entry = _entry(hass)
    result = await _menu(hass, entry, "settings")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _settings_input(**{CONF_MODE: MODE_FREE})
    )
    assert result["step_id"] == "free"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_QUESTION: "Which car?"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_MODE] == MODE_FREE

    result = await _menu(hass, entry, "settings")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _settings_input(**{CONF_MODE: MODE_FIXED})
    )
    assert result["step_id"] == "fixed"
    schema = result["data_schema"].schema
    suggested = {str(key): key.description["suggested_value"] for key in schema}
    assert suggested[CONF_CLASSES] == CLASSES  # the previous classes are kept
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_CLASSES: CLASSES}
    )
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_MODE] == MODE_FIXED


async def test_options_api(hass: HomeAssistant, api_ok: AiohttpClientMocker) -> None:
    """Model options; a new API key is checked and stored."""
    entry = _entry(hass)
    # Same key typed again (e.g. filled in by the browser): no check
    result = await _menu(hass, entry, "api")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _api_input(**{CONF_API_KEY: API_KEY})
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert api_ok.call_count == 0
    assert entry.options[CONF_REASONING] is False
    assert entry.options[CONF_MAX_IMAGE_SIZE] == 768

    result = await _menu(hass, entry, "api")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _api_input(**{CONF_API_KEY: " nvapi-new "})
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert api_ok.call_count == 1
    assert api_ok.mock_calls[0][3]["Authorization"] == "Bearer nvapi-new"
    assert entry.data[CONF_API_KEY] == "nvapi-new"


async def test_options_api_errors(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A refused key or an unknown model is reported and nothing is saved."""
    aioclient_mock.post(API_URL, status=401, text="Unauthorized")
    entry = _entry(hass)
    result = await _menu(hass, entry, "api")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _api_input(**{CONF_API_KEY: "my-ha-password"})
    )
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data[CONF_API_KEY] == API_KEY

    aioclient_mock.clear_requests()
    aioclient_mock.post(API_URL, status=404, text="model not found")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _api_input(**{CONF_MODEL: "nvidia/unknown"})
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
    result = await _menu(hass, entry, "api")
    assert result["description_placeholders"]["default_base_url"] == (
        "https://integrate.api.nvidia.com/v1"
    )


async def test_name_required(hass: HomeAssistant, api_ok: AiohttpClientMocker) -> None:
    """The name must be typed; the field is not called "name" (browser autofill)."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert "name" not in {str(key) for key in result["data_schema"].schema}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_TITLE: "  ", CONF_CAMERA: CAMERA, CONF_API_KEY: API_KEY, CONF_MODE: MODE_FREE},
    )
    assert result["errors"] == {CONF_TITLE: "name_required"}
    assert api_ok.call_count == 0
