"""Coordinator fetching camera snapshots and classifying them remotely."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import hashlib
import logging
from pathlib import Path
import time
from typing import Any

from homeassistant.components import camera
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util, slugify

from .api import ApiAuthError, ApiClient, ApiError, ApiTokensExhaustedError
from .classifier import (
    AnswerError,
    ClassDefinition,
    ClassesError,
    CropBox,
    Prediction,
    build_messages,
    fixed_prompt,
    free_prompt,
    parse_classes,
    parse_fixed,
    parse_free,
    prepare_image,
)
from .const import (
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
    DEFAULT_BASE_URL,
    DEFAULT_MAX_IMAGE_SIZE,
    DEFAULT_MODEL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_THRESHOLD,
    DEFAULT_WATCH_ATTRIBUTE,
    DOMAIN,
    MODE_FIXED,
    MODE_FREE,
    STATE_UNCERTAIN,
    UPDATE_MODE_ATTRIBUTE,
    UPDATE_MODE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

IMAGE_TIMEOUT = 30


@dataclass(frozen=True, slots=True)
class Settings:
    """Options of a config entry, with defaults applied."""

    mode: str
    camera_entity_id: str
    classes: list[ClassDefinition]
    question: str
    instructions: str
    threshold: float
    update_mode: str
    watch_attribute: str
    scan_interval: int
    crop: CropBox
    empty_class: str | None
    target_class: str | None
    uncertain_dir: str | None
    model: str
    base_url: str
    reasoning: bool
    max_image_size: int

    @classmethod
    def from_entry(cls, entry: ConfigEntry) -> Settings:
        """Read the settings of a config entry."""
        options = entry.options
        mode = options.get(CONF_MODE, MODE_FIXED)
        classes: list[ClassDefinition] = []
        if mode == MODE_FIXED:
            try:
                classes = parse_classes(options.get(CONF_CLASSES))
            except ClassesError:
                _LOGGER.warning("%s: the classes are not valid, check the options", entry.title)
        return cls(
            mode=mode,
            camera_entity_id=options.get(CONF_CAMERA) or entry.data[CONF_CAMERA],
            classes=classes,
            question=options.get(CONF_QUESTION) or "",
            instructions=options.get(CONF_INSTRUCTIONS) or "",
            threshold=float(options.get(CONF_THRESHOLD, DEFAULT_THRESHOLD)),
            update_mode=options.get(CONF_UPDATE_MODE, UPDATE_MODE_ATTRIBUTE),
            watch_attribute=options.get(CONF_WATCH_ATTRIBUTE) or DEFAULT_WATCH_ATTRIBUTE,
            scan_interval=int(options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
            crop=CropBox.from_mapping(options.get(CONF_CROP)),
            empty_class=options.get(CONF_EMPTY_CLASS) or None,
            target_class=options.get(CONF_TARGET_CLASS) or None,
            uncertain_dir=options.get(CONF_UNCERTAIN_DIR) or None,
            model=options.get(CONF_MODEL) or DEFAULT_MODEL,
            base_url=options.get(CONF_BASE_URL) or DEFAULT_BASE_URL,
            reasoning=bool(options.get(CONF_REASONING, True)),
            max_image_size=int(options.get(CONF_MAX_IMAGE_SIZE, DEFAULT_MAX_IMAGE_SIZE)),
        )

    @property
    def labels(self) -> list[str]:
        """Return the class names (empty in free mode)."""
        return [item.name for item in self.classes] if self.mode == MODE_FIXED else []


@dataclass(frozen=True, slots=True)
class ClassificationResult:
    """Outcome of one analysis."""

    mode: str
    best: str
    confidence: float
    uncertain: bool
    snapshot_time: datetime
    analyzed_at: datetime
    duration: float
    probabilities: dict[str, float] = field(default_factory=dict)
    reason: str | None = None
    saved_image: str | None = None

    @property
    def state(self) -> str:
        """Return the state of the Status sensor.

        Fixed classes: the best class, or 'uncertain' under the threshold.
        Free answer: always the answer (the threshold only fires the event).
        """
        if self.mode == MODE_FIXED and self.uncertain:
            return STATE_UNCERTAIN
        return self.best

    def probability(self, label: str | None) -> float | None:
        """Return the probability of a label."""
        if label is None:
            return None
        return self.probabilities.get(label)

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly representation (percentages)."""
        data: dict[str, Any] = {
            "state": self.state,
            "mode": self.mode,
            "answer" if self.mode == MODE_FREE else "best_class": self.best,
            "confidence": round(self.confidence * 100, 2),
            "uncertain": self.uncertain,
            "reason": self.reason,
        }
        if self.mode == MODE_FIXED:
            data["probabilities"] = {
                label: round(p * 100, 2) for label, p in self.probabilities.items()
            }
        return data


def parse_snapshot_time(value: Any) -> datetime | None:
    """Interpret a camera attribute (epoch seconds/ms or ISO string) as a time."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return dt_util.as_utc(value) if value.tzinfo else value.replace(tzinfo=dt_util.UTC)
    try:
        number = float(value)
    except (TypeError, ValueError):
        parsed = dt_util.parse_datetime(str(value))
        if parsed is None:
            return None
        return dt_util.as_utc(parsed) if parsed.tzinfo else parsed.replace(tzinfo=dt_util.UTC)
    if number > 1e12:  # milliseconds
        number /= 1000
    try:
        return dt_util.utc_from_timestamp(number)
    except (OverflowError, OSError, ValueError):
        return None


type RemoteClassifierConfigEntry = ConfigEntry[RemoteClassifierCoordinator]


class RemoteClassifierCoordinator(DataUpdateCoordinator[ClassificationResult | None]):
    """Fetch the camera image and classify it with the remote model."""

    config_entry: RemoteClassifierConfigEntry

    def __init__(self, hass: HomeAssistant, entry: RemoteClassifierConfigEntry) -> None:
        """Initialize the coordinator."""
        self.settings = Settings.from_entry(entry)
        self.client = ApiClient(
            async_get_clientsession(hass),
            entry.data[CONF_API_KEY],
            self.settings.base_url,
            self.settings.model,
            self.settings.reasoning,
        )
        interval = None
        if self.settings.update_mode == UPDATE_MODE_INTERVAL:
            interval = timedelta(seconds=self.settings.scan_interval)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=interval,
            always_update=False,
        )
        self.data = None
        self._lock = asyncio.Lock()
        self._last_digest: str | None = None
        self._force = False

    @property
    def labels(self) -> list[str]:
        """Return the classes (empty in free mode)."""
        return self.settings.labels

    async def async_analyze_now(self) -> None:
        """Analyze the current snapshot even if it did not change."""
        self._force = True
        await self.async_refresh()

    async def async_predict(self, content: bytes) -> tuple[Prediction, float]:
        """Classify encoded image bytes. Returns the prediction and its duration.

        Raises ValueError (bad image), AnswerError, ApiError.
        """
        settings = self.settings
        if settings.mode == MODE_FIXED and not settings.classes:
            raise ValueError("No valid classes configured")
        jpeg = await self.hass.async_add_executor_job(
            prepare_image, content, settings.crop, settings.max_image_size
        )
        language = self.hass.config.language or "en"
        if settings.mode == MODE_FIXED:
            prompt = fixed_prompt(settings.classes, settings.instructions, language)
        else:
            prompt = free_prompt(settings.question, settings.instructions, language)
        started = time.perf_counter()
        try:
            answer = await self.client.async_chat(
                build_messages(jpeg, prompt, settings.reasoning), reasoning=settings.reasoning
            )
        except ApiTokensExhaustedError:
            if not settings.reasoning:
                raise
            # Busy pictures (e.g. counting people) can make the model reason
            # until it runs out of tokens: ask again without reasoning.
            _LOGGER.debug("%s: no answer after reasoning, asking again without it", self.name)
            answer = await self.client.async_chat(
                build_messages(jpeg, prompt, reasoning=False), reasoning=False
            )
        duration = time.perf_counter() - started
        if settings.mode == MODE_FIXED:
            return parse_fixed(answer, settings.labels), duration
        return parse_free(answer), duration

    def make_result(
        self, prediction: Prediction, duration: float, saved_image: str | None = None
    ) -> ClassificationResult:
        """Build the result of a prediction."""
        now = dt_util.utcnow()
        return ClassificationResult(
            mode=self.settings.mode,
            best=prediction.best,
            confidence=prediction.confidence,
            uncertain=self.is_uncertain(prediction),
            snapshot_time=self._snapshot_time() or now,
            analyzed_at=now,
            duration=duration,
            probabilities=prediction.probabilities,
            reason=prediction.reason,
            saved_image=saved_image,
        )

    def is_uncertain(self, prediction: Prediction) -> bool:
        """Return True if the prediction is under the confidence threshold."""
        return prediction.confidence * 100 < self.settings.threshold

    def _snapshot_time(self) -> datetime | None:
        if self.settings.update_mode != UPDATE_MODE_ATTRIBUTE:
            return None
        state = self.hass.states.get(self.settings.camera_entity_id)
        if state is None:
            return None
        return parse_snapshot_time(state.attributes.get(self.settings.watch_attribute))

    async def _async_update_data(self) -> ClassificationResult | None:
        async with self._lock:
            force, self._force = self._force, False
            try:
                image = await camera.async_get_image(
                    self.hass, self.settings.camera_entity_id, timeout=IMAGE_TIMEOUT
                )
            except HomeAssistantError as err:
                raise UpdateFailed(
                    f"Cannot get an image from {self.settings.camera_entity_id}: {err}"
                ) from err

            digest = hashlib.sha256(image.content).hexdigest()
            if digest == self._last_digest and not force and self.data is not None:
                _LOGGER.debug("%s: snapshot unchanged, skipping", self.name)
                return self.data

            try:
                prediction, duration = await self.async_predict(image.content)
            except ApiAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except (ApiError, AnswerError, ValueError) as err:
                raise UpdateFailed(str(err)) from err
            self._last_digest = digest

            saved_image = None
            if self.is_uncertain(prediction) and self.settings.uncertain_dir:
                saved_image = await self._async_save_uncertain(
                    image.content, image.content_type, prediction
                )

            _LOGGER.debug(
                "%s: %s (%.1f%%) in %.1fs: %s",
                self.name,
                prediction.best,
                prediction.confidence * 100,
                duration,
                prediction.reason,
            )
            return self.make_result(prediction, duration, saved_image)

    async def _async_save_uncertain(
        self, content: bytes, content_type: str, prediction: Prediction
    ) -> str | None:
        """Store an uncertain snapshot so you can check what went wrong.

        The file name holds the answer and its percentage, e.g.
        ``parking_20250101_120000_mine_40.jpg``.
        """
        directory = Path(self.settings.uncertain_dir or "")
        if not self.hass.config.is_allowed_path(str(directory)):
            _LOGGER.warning(
                "%s is not an allowed directory (allowlist_external_dirs), "
                "uncertain snapshot not saved",
                directory,
            )
            return None
        extension = {"image/png": "png", "image/webp": "webp"}.get(content_type, "jpg")
        local = dt_util.as_local(dt_util.utcnow())
        name = "_".join(
            (
                slugify(self.config_entry.title),
                f"{local:%Y%m%d_%H%M%S}",
                (slugify(prediction.best) or "answer")[:40],
                str(round(prediction.confidence * 100)),
            )
        )
        path = directory / f"{name}.{extension}"

        def _write() -> None:
            directory.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

        try:
            await self.hass.async_add_executor_job(_write)
        except OSError as err:
            _LOGGER.warning("Cannot save uncertain snapshot to %s: %s", path, err)
            return None
        return str(path)
