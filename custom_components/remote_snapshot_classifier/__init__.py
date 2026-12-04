"""Classify Home Assistant camera snapshots with a remote vision language model."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, UPDATE_MODE_ATTRIBUTE, UPDATE_MODE_MANUAL
from .coordinator import RemoteClassifierConfigEntry, RemoteClassifierCoordinator
from .services import async_setup_services

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.EVENT, Platform.SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the integration (services)."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: RemoteClassifierConfigEntry) -> bool:
    """Set up a classifier from a config entry."""
    coordinator = RemoteClassifierCoordinator(hass, entry)
    entry.runtime_data = coordinator
    settings = coordinator.settings

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    if settings.update_mode == UPDATE_MODE_ATTRIBUTE:
        camera_state = hass.states.get(settings.camera_entity_id)
        if camera_state is not None and settings.watch_attribute not in camera_state.attributes:
            _LOGGER.warning(
                "%s: %s has no attribute '%s'; the snapshot will only be analyzed "
                "when the camera reports it. Check the camera and the "
                "'When to analyze' option",
                entry.title,
                settings.camera_entity_id,
                settings.watch_attribute,
            )

        @callback
        def _camera_changed(event: Event[EventStateChangedData]) -> None:
            old_state = event.data["old_state"]
            new_state = event.data["new_state"]
            if new_state is None:
                return
            new_value = new_state.attributes.get(settings.watch_attribute)
            old_value = old_state.attributes.get(settings.watch_attribute) if old_state else None
            if new_value is None or new_value == old_value:
                return
            entry.async_create_task(
                hass,
                coordinator.async_request_refresh(),
                f"{DOMAIN} {entry.title} snapshot changed",
            )

        entry.async_on_unload(
            async_track_state_change_event(hass, settings.camera_entity_id, _camera_changed)
        )

    if settings.update_mode != UPDATE_MODE_MANUAL:

        @callback
        def _initial_analysis(_hass: HomeAssistant) -> None:
            entry.async_create_task(
                hass, coordinator.async_refresh(), f"{DOMAIN} {entry.title} initial analysis"
            )

        entry.async_on_unload(async_at_started(hass, _initial_analysis))

    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload when the options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: RemoteClassifierConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
