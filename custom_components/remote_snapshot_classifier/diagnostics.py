"""Diagnostics support for Remote Snapshot Classifier."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_API_KEY
from .coordinator import RemoteClassifierConfigEntry

TO_REDACT = {CONF_API_KEY}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: RemoteClassifierConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "data": async_redact_data(dict(entry.data), TO_REDACT),
        "options": dict(entry.options),
        "labels": coordinator.labels,
        "last_update_success": coordinator.last_update_success,
        "last_exception": repr(coordinator.last_exception) if coordinator.last_exception else None,
        "last_result": None
        if data is None
        else {
            **data.as_dict(),
            "snapshot_time": data.snapshot_time.isoformat(),
            "analyzed_at": data.analyzed_at.isoformat(),
            "duration": data.duration,
        },
    }
