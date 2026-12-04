"""Config and options flow for Remote Snapshot Classifier."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import ApiAuthError, ApiClient, ApiError, ApiModelNotFoundError, ApiRateLimitError
from .classifier import ClassesError, CropBox, parse_classes
from .const import (
    CONF_ADVANCED,
    CONF_API_KEY,
    CONF_BASE_URL,
    CONF_CAMERA,
    CONF_CLASSES,
    CONF_CROP,
    CONF_CROP_HEIGHT,
    CONF_CROP_WIDTH,
    CONF_CROP_X,
    CONF_CROP_Y,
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
    DEFAULT_BASE_URL,
    DEFAULT_MAX_IMAGE_SIZE,
    DEFAULT_MODEL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_THRESHOLD,
    DEFAULT_WATCH_ATTRIBUTE,
    DOMAIN,
    MAX_IMAGE_SIZE,
    MIN_IMAGE_SIZE,
    MIN_SCAN_INTERVAL,
    MODE_FIXED,
    MODE_FREE,
    MODES,
    UPDATE_MODE_ATTRIBUTE,
    UPDATE_MODE_INTERVAL,
    UPDATE_MODES,
)

_LOGGER = logging.getLogger(__name__)

FRACTION_SELECTOR = NumberSelector(
    NumberSelectorConfig(min=0, max=1, step=0.001, mode=NumberSelectorMode.BOX)
)
PASSWORD_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
MULTILINE_SELECTOR = TextSelector(TextSelectorConfig(multiline=True))
MODE_SELECTOR = SelectSelector(
    SelectSelectorConfig(options=MODES, translation_key=CONF_MODE, mode=SelectSelectorMode.LIST)
)
CLASSES_SELECTOR = TextSelector(TextSelectorConfig(multiple=True))

FIXED_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CLASSES): CLASSES_SELECTOR,
        vol.Optional(CONF_INSTRUCTIONS): MULTILINE_SELECTOR,
    }
)
FREE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_QUESTION): MULTILINE_SELECTOR,
        vol.Optional(CONF_INSTRUCTIONS): MULTILINE_SELECTOR,
    }
)

MODEL_URL = "https://build.nvidia.com/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
_PLACEHOLDER_DEFAULTS = {
    "error": "",
    "camera": "",
    "attribute": "",
    "classes": "",
    "model_url": MODEL_URL,
    "default_base_url": DEFAULT_BASE_URL,
}


async def _async_validate_api(
    hass: HomeAssistant, api_key: str, base_url: str, model: str
) -> tuple[str | None, str]:
    """Check the key and the model. Returns (error key or None, error text)."""
    client = ApiClient(async_get_clientsession(hass), api_key, base_url, model, reasoning=False)
    try:
        await client.async_validate()
    except ApiAuthError as err:
        return "invalid_auth", str(err)
    except ApiModelNotFoundError as err:
        return "model_not_found", str(err)
    except ApiRateLimitError:
        return None, ""  # the key works, the free tier is just busy
    except ApiError as err:
        _LOGGER.warning("Cannot reach the model at %s: %s", base_url, err)
        return "cannot_connect", str(err)
    return None, ""


def _class_lines(value: Any) -> list[str]:
    """Return the classes typed by the user as a list of lines."""
    if isinstance(value, str):
        value = value.splitlines()
    return [" ".join(str(line).split()) for line in value or [] if str(line).strip()]


def _check_classes(user_input: dict[str, Any]) -> tuple[list[str], dict[str, str]]:
    """Validate the class list. Returns (labels, errors)."""
    try:
        classes = parse_classes(_class_lines(user_input.get(CONF_CLASSES)))
    except ClassesError as err:
        return [], {CONF_CLASSES: err.reason}
    return [item.name for item in classes], {}


def _roles_schema(labels: list[str]) -> vol.Schema:
    selector = SelectSelector(
        SelectSelectorConfig(options=labels, mode=SelectSelectorMode.DROPDOWN)
    )
    return vol.Schema(
        {
            vol.Optional(CONF_EMPTY_CLASS): selector,
            vol.Optional(CONF_TARGET_CLASS): selector,
        }
    )


def _guess_empty_class(labels: list[str]) -> str | None:
    """Suggest the class meaning 'empty' from common names."""
    names = {"vuoto", "vuota", "empty", "none", "nothing", "libero", "free", "leer", "vide"}
    return next((label for label in labels if label.strip().lower() in names), None)


def _roles_from_input(user_input: dict[str, Any], labels: list[str]) -> dict[str, Any]:
    return {
        key: user_input.get(key) if user_input.get(key) in labels else None
        for key in (CONF_EMPTY_CLASS, CONF_TARGET_CLASS)
    }


def _text_options(user_input: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {key: (user_input.get(key) or "").strip() for key in keys}


class RemoteClassifierConfigFlow(ConfigFlow, domain=DOMAIN):
    """Create a classifier for one camera."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._data: dict[str, Any] = {}
        self._options: dict[str, Any] = {}
        self._name = ""
        self._labels: list[str] = []

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> RemoteClassifierOptionsFlow:
        """Return the options flow."""
        return RemoteClassifierOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose camera, API key and kind of classification."""
        errors: dict[str, str] = {}
        placeholders = dict(_PLACEHOLDER_DEFAULTS)
        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            error, text = await _async_validate_api(
                self.hass, api_key, DEFAULT_BASE_URL, DEFAULT_MODEL
            )
            if error:
                errors["base"] = error
                placeholders["error"] = text
            else:
                self._name = user_input[CONF_NAME].strip()
                self._data = {CONF_CAMERA: user_input[CONF_CAMERA], CONF_API_KEY: api_key}
                self._options[CONF_MODE] = user_input[CONF_MODE]
                if user_input[CONF_MODE] == MODE_FREE:
                    return await self.async_step_free()
                return await self.async_step_fixed()

        schema = vol.Schema(
            {
                vol.Required(CONF_NAME): TextSelector(),
                vol.Required(CONF_CAMERA): EntitySelector(EntitySelectorConfig(domain="camera")),
                vol.Required(CONF_API_KEY): PASSWORD_SELECTOR,
                vol.Required(CONF_MODE, default=MODE_FIXED): MODE_SELECTOR,
            }
        )
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(
                schema, {k: v for k, v in user_input.items() if k != CONF_API_KEY}
            )
        return self.async_show_form(
            step_id="user", data_schema=schema, errors=errors, description_placeholders=placeholders
        )

    async def async_step_fixed(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Define the classes."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._labels, errors = _check_classes(user_input)
            if not errors:
                self._options[CONF_CLASSES] = _class_lines(user_input[CONF_CLASSES])
                self._options.update(_text_options(user_input, CONF_INSTRUCTIONS))
                return await self.async_step_roles()
        schema = FIXED_SCHEMA
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(step_id="fixed", data_schema=schema, errors=errors)

    async def async_step_roles(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose which class means 'empty' and which one to track."""
        if user_input is not None:
            self._options.update(_roles_from_input(user_input, self._labels))
            return self._async_create()
        schema = self.add_suggested_values_to_schema(
            _roles_schema(self._labels), {CONF_EMPTY_CLASS: _guess_empty_class(self._labels)}
        )
        return self.async_show_form(
            step_id="roles",
            data_schema=schema,
            description_placeholders={"classes": ", ".join(self._labels)},
        )

    async def async_step_free(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Write the question the model answers freely."""
        errors: dict[str, str] = {}
        if user_input is not None:
            options = _text_options(user_input, CONF_QUESTION, CONF_INSTRUCTIONS)
            if not options[CONF_QUESTION]:
                errors[CONF_QUESTION] = "question_required"
            else:
                self._options.update(options)
                return self._async_create()
        schema = FREE_SCHEMA
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(step_id="free", data_schema=schema, errors=errors)

    def _async_create(self) -> ConfigFlowResult:
        camera_state = self.hass.states.get(self._data[CONF_CAMERA])
        has_timestamp = (
            camera_state is not None and DEFAULT_WATCH_ATTRIBUTE in camera_state.attributes
        )
        options = {
            CONF_THRESHOLD: DEFAULT_THRESHOLD,
            CONF_UPDATE_MODE: UPDATE_MODE_ATTRIBUTE if has_timestamp else UPDATE_MODE_INTERVAL,
            CONF_WATCH_ATTRIBUTE: DEFAULT_WATCH_ATTRIBUTE,
            CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL,
            CONF_CROP: CropBox().as_dict(),
            CONF_MODEL: DEFAULT_MODEL,
            CONF_BASE_URL: DEFAULT_BASE_URL,
            CONF_REASONING: True,
            CONF_MAX_IMAGE_SIZE: DEFAULT_MAX_IMAGE_SIZE,
            **{k: v for k, v in self._options.items() if v not in (None, "")},
        }
        return self.async_create_entry(title=self._name, data=self._data, options=options)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The API key was refused."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new API key."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        placeholders = {"name": entry.title, "error": ""}
        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            error, text = await _async_validate_api(
                self.hass,
                api_key,
                entry.options.get(CONF_BASE_URL) or DEFAULT_BASE_URL,
                entry.options.get(CONF_MODEL) or DEFAULT_MODEL,
            )
            if error:
                errors["base"] = error
                placeholders["error"] = text
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_API_KEY: api_key}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_API_KEY): PASSWORD_SELECTOR}),
            errors=errors,
            description_placeholders=placeholders,
        )


class RemoteClassifierOptionsFlow(OptionsFlow):
    """Change everything: kind of classification, classes, triggers, crop, model."""

    def __init__(self) -> None:
        """Initialize the flow."""
        self._options: dict[str, Any] = {}
        self._api_key: str | None = None
        self._labels: list[str] = []

    @property
    def _camera(self) -> str:
        return self.config_entry.options.get(CONF_CAMERA) or self.config_entry.data[CONF_CAMERA]

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """General options."""
        errors: dict[str, str] = {}
        placeholders = dict(_PLACEHOLDER_DEFAULTS)
        options = self.config_entry.options

        if user_input is not None:
            crop = CropBox.from_mapping(user_input.get(CONF_CROP))
            advanced = dict(user_input.get(CONF_ADVANCED) or {})
            uncertain_dir = (user_input.get(CONF_UNCERTAIN_DIR) or "").strip()
            if not crop.is_valid:
                errors[CONF_CROP] = "invalid_crop"
            if uncertain_dir and not (
                Path(uncertain_dir).is_absolute()
                and self.hass.config.is_allowed_path(uncertain_dir)
            ):
                errors[CONF_UNCERTAIN_DIR] = "path_not_allowed"
            camera = user_input.get(CONF_CAMERA) or self._camera
            attribute = (user_input.get(CONF_WATCH_ATTRIBUTE) or DEFAULT_WATCH_ATTRIBUTE).strip()
            if user_input[CONF_UPDATE_MODE] == UPDATE_MODE_ATTRIBUTE and (
                (state := self.hass.states.get(camera)) is not None
                and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
                and attribute not in state.attributes
            ):
                # Watching an attribute the camera does not have means the
                # classifier would never run on its own.
                errors[CONF_WATCH_ATTRIBUTE] = "attribute_missing"
                placeholders.update({"camera": camera, "attribute": attribute})

            model = (advanced.get(CONF_MODEL) or "").strip() or DEFAULT_MODEL
            base_url = (advanced.get(CONF_BASE_URL) or "").strip() or DEFAULT_BASE_URL
            new_key = (advanced.get(CONF_API_KEY) or "").strip() or None
            api_changed = new_key is not None or (
                model != (options.get(CONF_MODEL) or DEFAULT_MODEL)
                or base_url != (options.get(CONF_BASE_URL) or DEFAULT_BASE_URL)
            )
            if not errors and api_changed:
                error, text = await _async_validate_api(
                    self.hass,
                    new_key or self.config_entry.data[CONF_API_KEY],
                    base_url,
                    model,
                )
                if error:
                    errors["base"] = error
                    placeholders["error"] = text

            if not errors:
                self._api_key = new_key
                self._options = {
                    **options,
                    CONF_MODE: user_input[CONF_MODE],
                    CONF_CAMERA: camera,
                    CONF_THRESHOLD: float(user_input[CONF_THRESHOLD]),
                    CONF_UPDATE_MODE: user_input[CONF_UPDATE_MODE],
                    CONF_WATCH_ATTRIBUTE: attribute,
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    CONF_CROP: crop.as_dict(),
                    CONF_UNCERTAIN_DIR: uncertain_dir,
                    CONF_MODEL: model,
                    CONF_BASE_URL: base_url,
                    CONF_REASONING: bool(advanced.get(CONF_REASONING, True)),
                    CONF_MAX_IMAGE_SIZE: int(
                        advanced.get(CONF_MAX_IMAGE_SIZE, DEFAULT_MAX_IMAGE_SIZE)
                    ),
                }
                if user_input[CONF_MODE] == MODE_FREE:
                    return await self.async_step_free()
                return await self.async_step_fixed()

        crop_defaults = CropBox.from_mapping(options.get(CONF_CROP)).as_dict()
        schema = vol.Schema(
            {
                vol.Required(CONF_MODE): MODE_SELECTOR,
                vol.Required(CONF_CAMERA): EntitySelector(EntitySelectorConfig(domain="camera")),
                vol.Required(CONF_THRESHOLD): NumberSelector(
                    NumberSelectorConfig(
                        min=1,
                        max=100,
                        step=1,
                        unit_of_measurement="%",
                        mode=NumberSelectorMode.SLIDER,
                    )
                ),
                vol.Required(CONF_UPDATE_MODE): SelectSelector(
                    SelectSelectorConfig(
                        options=UPDATE_MODES,
                        translation_key=CONF_UPDATE_MODE,
                        mode=SelectSelectorMode.LIST,
                    )
                ),
                vol.Optional(CONF_WATCH_ATTRIBUTE): TextSelector(),
                vol.Required(CONF_SCAN_INTERVAL): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=86400,
                        step=1,
                        unit_of_measurement="s",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(CONF_CROP): section(
                    vol.Schema(
                        {
                            vol.Required(CONF_CROP_X): FRACTION_SELECTOR,
                            vol.Required(CONF_CROP_Y): FRACTION_SELECTOR,
                            vol.Required(CONF_CROP_WIDTH): FRACTION_SELECTOR,
                            vol.Required(CONF_CROP_HEIGHT): FRACTION_SELECTOR,
                        }
                    ),
                    {"collapsed": crop_defaults == CropBox().as_dict()},
                ),
                vol.Optional(CONF_UNCERTAIN_DIR): TextSelector(),
                vol.Required(CONF_ADVANCED): section(
                    vol.Schema(
                        {
                            vol.Optional(CONF_API_KEY): PASSWORD_SELECTOR,
                            vol.Required(CONF_MODEL): TextSelector(),
                            vol.Required(CONF_BASE_URL): TextSelector(
                                TextSelectorConfig(type=TextSelectorType.URL)
                            ),
                            vol.Required(CONF_REASONING): BooleanSelector(),
                            vol.Required(CONF_MAX_IMAGE_SIZE): NumberSelector(
                                NumberSelectorConfig(
                                    min=MIN_IMAGE_SIZE,
                                    max=MAX_IMAGE_SIZE,
                                    step=64,
                                    unit_of_measurement="px",
                                    mode=NumberSelectorMode.BOX,
                                )
                            ),
                        }
                    ),
                    {"collapsed": True},
                ),
            }
        )
        suggested = {
            CONF_MODE: options.get(CONF_MODE, MODE_FIXED),
            CONF_CAMERA: self._camera,
            CONF_THRESHOLD: options.get(CONF_THRESHOLD, DEFAULT_THRESHOLD),
            CONF_UPDATE_MODE: options.get(CONF_UPDATE_MODE, UPDATE_MODE_ATTRIBUTE),
            CONF_WATCH_ATTRIBUTE: options.get(CONF_WATCH_ATTRIBUTE, DEFAULT_WATCH_ATTRIBUTE),
            CONF_SCAN_INTERVAL: options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            CONF_CROP: crop_defaults,
            CONF_UNCERTAIN_DIR: options.get(CONF_UNCERTAIN_DIR, ""),
            CONF_ADVANCED: {
                CONF_MODEL: options.get(CONF_MODEL) or DEFAULT_MODEL,
                CONF_BASE_URL: options.get(CONF_BASE_URL) or DEFAULT_BASE_URL,
                CONF_REASONING: options.get(CONF_REASONING, True),
                CONF_MAX_IMAGE_SIZE: options.get(CONF_MAX_IMAGE_SIZE, DEFAULT_MAX_IMAGE_SIZE),
            },
        }
        if user_input is not None:
            suggested.update(user_input)
            suggested[CONF_ADVANCED] = {
                k: v for k, v in (user_input.get(CONF_ADVANCED) or {}).items() if k != CONF_API_KEY
            }
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_fixed(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the classes."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._labels, errors = _check_classes(user_input)
            if not errors:
                self._options[CONF_CLASSES] = _class_lines(user_input[CONF_CLASSES])
                self._options.update(_text_options(user_input, CONF_INSTRUCTIONS))
                return await self.async_step_roles()
        suggested = user_input or {
            CONF_CLASSES: self._options.get(CONF_CLASSES) or [],
            CONF_INSTRUCTIONS: self._options.get(CONF_INSTRUCTIONS, ""),
        }
        return self.async_show_form(
            step_id="fixed",
            data_schema=self.add_suggested_values_to_schema(FIXED_SCHEMA, suggested),
            errors=errors,
        )

    async def async_step_roles(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose which class means 'empty' and which one to track."""
        labels = self._labels
        if user_input is not None:
            self._options.update(_roles_from_input(user_input, labels))
            return self._async_finish()
        suggested = {
            key: value
            for key in (CONF_EMPTY_CLASS, CONF_TARGET_CLASS)
            if (value := self._options.get(key)) in labels
        }
        if CONF_EMPTY_CLASS not in suggested and (guess := _guess_empty_class(labels)):
            suggested[CONF_EMPTY_CLASS] = guess
        return self.async_show_form(
            step_id="roles",
            data_schema=self.add_suggested_values_to_schema(_roles_schema(labels), suggested),
            description_placeholders={"classes": ", ".join(labels)},
        )

    async def async_step_free(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the question."""
        errors: dict[str, str] = {}
        if user_input is not None:
            options = _text_options(user_input, CONF_QUESTION, CONF_INSTRUCTIONS)
            if not options[CONF_QUESTION]:
                errors[CONF_QUESTION] = "question_required"
            else:
                self._options.update(options)
                return self._async_finish()
        suggested = user_input or {
            CONF_QUESTION: self._options.get(CONF_QUESTION, ""),
            CONF_INSTRUCTIONS: self._options.get(CONF_INSTRUCTIONS, ""),
        }
        return self.async_show_form(
            step_id="free",
            data_schema=self.add_suggested_values_to_schema(FREE_SCHEMA, suggested),
            errors=errors,
        )

    def _async_finish(self) -> ConfigFlowResult:
        options = {k: v for k, v in self._options.items() if v not in (None, "", [])}
        if self._api_key:
            # One update for both, so the entry is reloaded only once.
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={**self.config_entry.data, CONF_API_KEY: self._api_key},
                options=options,
            )
        return self.async_create_entry(data=options)
