"""Services of the Remote Snapshot Classifier integration."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .api import ApiError
from .classifier import AnswerError
from .const import ATTR_CONFIG_ENTRY_ID, ATTR_IMAGE_PATH, DOMAIN, SERVICE_ANALYZE

if TYPE_CHECKING:
    from .coordinator import RemoteClassifierCoordinator

ANALYZE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(ATTR_IMAGE_PATH): cv.string,
    }
)


def _coordinator(hass: HomeAssistant, entry_id: str) -> RemoteClassifierCoordinator:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="invalid_config_entry",
            translation_placeholders={"entry_id": entry_id},
        )
    if entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_loaded",
            translation_placeholders={"entry_id": entry_id},
        )
    return entry.runtime_data


async def _async_analyze(call: ServiceCall) -> ServiceResponse:
    hass = call.hass
    coordinator = _coordinator(hass, call.data[ATTR_CONFIG_ENTRY_ID])

    if (image_path := call.data.get(ATTR_IMAGE_PATH)) is None:
        # Analyze the camera now; the entities are updated too.
        await coordinator.async_analyze_now()
        if not coordinator.last_update_success or coordinator.data is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="analysis_failed",
                translation_placeholders={"error": str(coordinator.last_exception)},
            )
        return coordinator.data.as_dict()

    # Analyze a picture from disk, e.g. to try the classes or the question.
    path = Path(image_path)
    if not path.is_absolute() or not hass.config.is_allowed_path(str(path)):
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="path_not_allowed",
            translation_placeholders={"path": image_path},
        )
    try:
        content = await hass.async_add_executor_job(path.read_bytes)
    except OSError as err:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="file_not_found",
            translation_placeholders={"path": image_path},
        ) from err
    try:
        prediction, duration = await coordinator.async_predict(content)
    except (ApiError, AnswerError, ValueError) as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="analysis_failed",
            translation_placeholders={"error": str(err)},
        ) from err
    result = coordinator.make_result(prediction, duration)
    return {**result.as_dict(), "inference_seconds": round(duration, 2)}


def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration services."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_ANALYZE,
        _async_analyze,
        schema=ANALYZE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
