"""Constants for the Remote Snapshot Classifier integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "remote_snapshot_classifier"

# Config entry data
CONF_CAMERA: Final = "camera_entity_id"
# Not "name": browsers autofill a field called "name" with the user's own name.
CONF_TITLE: Final = "classifier_name"
CONF_API_KEY: Final = "api_key"

# Options
CONF_CLASSES: Final = "classes"
CONF_INSTRUCTIONS: Final = "instructions"
CONF_MODE: Final = "mode"
CONF_QUESTION: Final = "question"
CONF_EMPTY_CLASS: Final = "empty_class"
CONF_TARGET_CLASS: Final = "target_class"
CONF_THRESHOLD: Final = "threshold"
CONF_UPDATE_MODE: Final = "update_mode"
CONF_WATCH_ATTRIBUTE: Final = "watch_attribute"
CONF_SCAN_INTERVAL: Final = "scan_interval"
CONF_CROP: Final = "crop"
CONF_CROP_X: Final = "x"
CONF_CROP_Y: Final = "y"
CONF_CROP_WIDTH: Final = "width"
CONF_CROP_HEIGHT: Final = "height"
CONF_UNCERTAIN_DIR: Final = "uncertain_snapshot_dir"
CONF_MODEL: Final = "model"
CONF_BASE_URL: Final = "base_url"
CONF_REASONING: Final = "reasoning"
CONF_MAX_IMAGE_SIZE: Final = "max_image_size"

UPDATE_MODE_ATTRIBUTE: Final = "attribute"
UPDATE_MODE_INTERVAL: Final = "interval"
UPDATE_MODE_MANUAL: Final = "manual"
UPDATE_MODES: Final = [UPDATE_MODE_ATTRIBUTE, UPDATE_MODE_INTERVAL, UPDATE_MODE_MANUAL]

DEFAULT_MODEL: Final = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
DEFAULT_BASE_URL: Final = "https://integrate.api.nvidia.com/v1"
DEFAULT_THRESHOLD: Final = 70.0
DEFAULT_WATCH_ATTRIBUTE: Final = "timestamp"
# Every analysis is a request to a remote API (with rate limits): poll less
# often than a local model would.
DEFAULT_SCAN_INTERVAL: Final = 300
MIN_SCAN_INTERVAL: Final = 10
DEFAULT_MAX_IMAGE_SIZE: Final = 1024
MIN_IMAGE_SIZE: Final = 256
MAX_IMAGE_SIZE: Final = 2048
MAX_CLASSES: Final = 30

# The probability of the "empty" class under which the spot is occupied, and
# the probability of the target class over which it is reported as present.
OCCUPANCY_PROBABILITY: Final = 0.5

STATE_UNCERTAIN: Final = "uncertain"
EVENT_UNCERTAIN: Final = "uncertain"

# Service
SERVICE_ANALYZE: Final = "analyze"
ATTR_CONFIG_ENTRY_ID: Final = "config_entry_id"
ATTR_IMAGE_PATH: Final = "image_path"

MODE_FIXED: Final = "fixed"
MODE_FREE: Final = "free"
MODES: Final = [MODE_FIXED, MODE_FREE]
