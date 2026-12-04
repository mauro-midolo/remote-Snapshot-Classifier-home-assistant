"""Image preparation, prompt and answer parsing for the remote classifier.

Pure Python/Pillow code with no Home Assistant dependency. The image
functions are blocking and must be run in the executor.
"""

from __future__ import annotations

import base64
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
import io
import json
import math
import re
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError

from .const import (
    CONF_CROP_HEIGHT,
    CONF_CROP_WIDTH,
    CONF_CROP_X,
    CONF_CROP_Y,
    MAX_CLASSES,
    STATE_UNCERTAIN,
)

JPEG_QUALITY = 90
MAX_TEXT_LENGTH = 255

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_NUMBER_RE = re.compile(r"-?\d+(?:[.,]\d+)?")
_SPACES_RE = re.compile(r"[\s_\-]+")


class ClassesError(ValueError):
    """The class list is not valid. ``reason`` is a translation key."""

    def __init__(self, reason: str) -> None:
        """Initialize the error."""
        super().__init__(reason)
        self.reason = reason


class AnswerError(ValueError):
    """The model answer cannot be interpreted."""


# --------------------------------------------------------------------------- #
# Classes
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class ClassDefinition:
    """A class name plus an optional description that helps the model."""

    name: str
    description: str = ""

    @classmethod
    def parse(cls, text: str) -> ClassDefinition:
        """Parse ``"Name: description"`` (the description is optional)."""
        name, _, description = text.partition(":")
        return cls(" ".join(name.split()), " ".join(description.split()))

    def __str__(self) -> str:
        """Return the ``"Name: description"`` form stored in the options."""
        return f"{self.name}: {self.description}" if self.description else self.name


def _normalize(text: str) -> str:
    return _SPACES_RE.sub(" ", text).strip().strip("\"'").casefold()


def parse_classes(lines: Iterable[str] | str | None) -> list[ClassDefinition]:
    """Parse and validate the class list. Raises ClassesError."""
    if lines is None:
        lines = []
    elif isinstance(lines, str):
        lines = lines.splitlines()
    classes = [ClassDefinition.parse(line) for line in lines if line and line.strip()]
    classes = [item for item in classes if item.name]
    if len(classes) < 2:
        raise ClassesError("classes_too_few")
    if len(classes) > MAX_CLASSES:
        raise ClassesError("classes_too_many")
    names = [_normalize(item.name) for item in classes]
    if len(set(names)) != len(names):
        raise ClassesError("classes_duplicate")
    if _normalize(STATE_UNCERTAIN) in names:
        raise ClassesError("classes_reserved")
    if any(len(item.name) > 100 for item in classes):
        raise ClassesError("classes_too_long")
    return classes


# --------------------------------------------------------------------------- #
# Image
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class CropBox:
    """A crop rectangle in normalized (0-1) image coordinates."""

    x: float = 0.0
    y: float = 0.0
    width: float = 1.0
    height: float = 1.0

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None) -> CropBox:
        """Build a crop box from options."""
        data = data or {}
        return cls(
            x=float(data.get(CONF_CROP_X, 0.0)),
            y=float(data.get(CONF_CROP_Y, 0.0)),
            width=float(data.get(CONF_CROP_WIDTH, 1.0)),
            height=float(data.get(CONF_CROP_HEIGHT, 1.0)),
        )

    def as_dict(self) -> dict[str, float]:
        """Return the options representation."""
        return {
            CONF_CROP_X: self.x,
            CONF_CROP_Y: self.y,
            CONF_CROP_WIDTH: self.width,
            CONF_CROP_HEIGHT: self.height,
        }

    @property
    def is_valid(self) -> bool:
        """Return True if the box lies inside the image and is not empty."""
        eps = 1e-6
        return (
            0 <= self.x < 1
            and 0 <= self.y < 1
            and self.width > 0
            and self.height > 0
            and self.x + self.width <= 1 + eps
            and self.y + self.height <= 1 + eps
        )

    @property
    def is_full_image(self) -> bool:
        """Return True if the box keeps the whole image."""
        return (self.x, self.y, self.width, self.height) == (0.0, 0.0, 1.0, 1.0)

    def pixels(self, width: int, height: int) -> tuple[int, int, int, int]:
        """Return the (left, top, right, bottom) pixel box for an image size."""
        left = min(max(round(self.x * width), 0), width - 1)
        top = min(max(round(self.y * height), 0), height - 1)
        right = min(max(round((self.x + self.width) * width), left + 1), width)
        bottom = min(max(round((self.y + self.height) * height), top + 1), height)
        return left, top, right, bottom


def prepare_image(data: bytes, crop: CropBox, max_size: int) -> bytes:
    """Decode, crop, shrink (longest side <= max_size) and encode as JPEG.

    Raises ValueError if the image cannot be decoded.
    """
    try:
        with Image.open(io.BytesIO(data)) as original:
            image = ImageOps.exif_transpose(original) or original
            image = image.convert("RGB")
    except (UnidentifiedImageError, OSError) as err:
        raise ValueError(f"Cannot decode camera image: {err}") from err
    if not crop.is_full_image:
        image = image.crop(crop.pixels(*image.size))
    if max(image.size) > max_size:
        image.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=JPEG_QUALITY)
    return buffer.getvalue()


# --------------------------------------------------------------------------- #
# Prompt
# --------------------------------------------------------------------------- #

SYSTEM_PROMPT = (
    "You analyze pictures taken by a home camera for a home automation system. "
    "Look carefully at the picture and answer with one JSON object and nothing else."
)


def _language_rule(what: str, language: str) -> str:
    return f'Write {what} in the language whose code is "{language}".'


def fixed_prompt(classes: list[ClassDefinition], instructions: str, language: str) -> str:
    """Return the request for a classification among fixed classes."""
    class_lines = "\n".join(
        f'- "{item.name}": {item.description}' if item.description else f'- "{item.name}"'
        for item in classes
    )
    example = ", ".join(f'"{item.name}": <0-100>' for item in classes)
    parts = ["Decide which of these classes describes the picture:", class_lines]
    if instructions.strip():
        parts += ["", f"Context: {instructions.strip()}"]
    parts += [
        "",
        "Reply only with this JSON object:",
        f'{{"probabilities": {{{example}}}, "reason": "<why, at most 20 words>"}}',
        "Use the class names exactly as written. The probabilities are your confidence "
        "in percent for every class and must add up to 100. "
        + _language_rule("the reason", language),
    ]
    return "\n".join(parts)


def free_prompt(question: str, instructions: str, language: str) -> str:
    """Return the request for a free answer to ``question``."""
    parts = [f"Question about the picture: {question.strip()}"]
    if instructions.strip():
        parts += ["", f"Context: {instructions.strip()}"]
    parts += [
        "",
        "Reply only with this JSON object:",
        '{"answer": "<short answer, at most 10 words>", "confidence": <0-100>, '
        '"reason": "<why, at most 20 words>"}',
        "The confidence is how sure you are of the answer, in percent. Keep the answer "
        "short and consistent between pictures, so it can be used as a state "
        "(for example always the same words for the same thing). "
        + _language_rule("the answer and the reason", language),
    ]
    return "\n".join(parts)


def build_messages(jpeg: bytes, prompt: str, reasoning: bool) -> list[dict[str, Any]]:
    """Return the chat messages sending ``jpeg`` with ``prompt``."""
    image_url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
    # "/think" and "/no_think" are the reasoning switches of the Nemotron
    # models; other models ignore them.
    system = f"{'/think' if reasoning else '/no_think'}\n{SYSTEM_PROMPT}"
    return [
        {"role": "system", "content": system},
        {
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": image_url}},
                {"type": "text", "text": prompt},
            ],
        },
    ]


# --------------------------------------------------------------------------- #
# Answer
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class Prediction:
    """What the model answered.

    ``best`` is the most likely class (fixed mode) or the answer (free mode);
    ``confidence`` is between 0 and 1.
    """

    best: str
    confidence: float
    probabilities: dict[str, float] = field(default_factory=dict)
    reason: str | None = None


def _strip_reasoning(text: str) -> str:
    text = _THINK_BLOCK_RE.sub("", text)
    # An unterminated or opening-less reasoning block: keep what follows it.
    if "</think>" in text.lower():
        text = re.split(r"</think>", text, flags=re.IGNORECASE)[-1]
    return text.strip()


def _json_objects(text: str) -> list[dict[str, Any]]:
    """Return every JSON object found in ``text``, in order."""
    decoder = json.JSONDecoder()
    objects: list[dict[str, Any]] = []
    index = text.find("{")
    while index != -1:
        try:
            value, end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            index = text.find("{", index + 1)
            continue
        if isinstance(value, dict):
            objects.append(value)
        index = text.find("{", end)
    return objects


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        number = float(value)
    elif isinstance(value, str) and (match := _NUMBER_RE.search(value)):
        number = float(match.group().replace(",", "."))
    else:
        return None
    if not math.isfinite(number):
        return None
    return max(number, 0.0)


def _fraction(value: Any) -> float | None:
    """Read a confidence given in percent (or already as a 0-1 fraction)."""
    number = _number(value)
    if number is None:
        return None
    if number > 1:
        number /= 100
    return min(number, 1.0)


def _text(value: Any) -> str | None:
    if isinstance(value, int | float) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str) or not value.strip():
        return None
    text = " ".join(value.split()).strip("\"'")
    if len(text) > MAX_TEXT_LENGTH:
        text = text[: MAX_TEXT_LENGTH - 1] + "…"
    return text or None


def _match_scores(scores: Mapping[str, Any], labels: list[str]) -> dict[str, float]:
    by_name = {_normalize(label): label for label in labels}
    matched: dict[str, float] = {}
    for key, value in scores.items():
        label = by_name.get(_normalize(str(key)))
        number = _number(value)
        if label is not None and number is not None:
            matched[label] = number
    return matched


def _scores(obj: Mapping[str, Any], labels: list[str]) -> dict[str, float] | None:
    for key in ("probabilities", "probability", "scores", "confidences", "classes"):
        if isinstance(scores := obj.get(key), Mapping) and (
            matched := _match_scores(scores, labels)
        ):
            return matched
    if matched := _match_scores(obj, labels):
        return matched
    # {"class": "My car", "confidence": 90}
    by_name = {_normalize(label): label for label in labels}
    for key in ("class", "label", "answer", "best_class", "prediction"):
        if isinstance(name := obj.get(key), str) and (label := by_name.get(_normalize(name))):
            confidence = _fraction(obj.get("confidence", obj.get("probability")))
            if confidence is None:
                confidence = 1.0
            others = (1.0 - confidence) / (len(labels) - 1) if len(labels) > 1 else 0.0
            return {item: confidence if item == label else others for item in labels}
    return None


def _reason(obj: Mapping[str, Any]) -> str | None:
    return _text(obj.get("reason") or obj.get("explanation"))


def _snippet(text: str) -> str:
    return " ".join(text.split())[:200]


def parse_fixed(text: str, labels: list[str]) -> Prediction:
    """Interpret a fixed-classes answer. Raises AnswerError."""
    cleaned = _strip_reasoning(text or "")
    for obj in reversed(_json_objects(cleaned)):
        scores = _scores(obj, labels)
        if scores is None or (total := sum(scores.values())) <= 0:
            continue
        probabilities = {label: scores.get(label, 0.0) / total for label in labels}
        best = max(labels, key=probabilities.__getitem__)
        return Prediction(best, probabilities[best], probabilities, _reason(obj))
    # No JSON: accept an answer that is exactly one class name.
    for label in labels:
        if _normalize(label) == _normalize(cleaned.rstrip(".")):
            return Prediction(label, 1.0, {item: float(item == label) for item in labels})
    raise AnswerError(f"Cannot find the classification in the answer: {_snippet(cleaned)!r}")


def parse_free(text: str) -> Prediction:
    """Interpret a free answer. Raises AnswerError."""
    cleaned = _strip_reasoning(text or "")
    for obj in reversed(_json_objects(cleaned)):
        for key in ("answer", "result", "value", "description", "class"):
            if (answer := _text(obj.get(key))) is not None:
                confidence = _fraction(obj.get("confidence", obj.get("probability")))
                return Prediction(
                    answer, 1.0 if confidence is None else confidence, reason=_reason(obj)
                )
    if (
        "{" not in cleaned
        and len(cleaned) <= MAX_TEXT_LENGTH
        and (answer := _text(cleaned)) is not None
    ):
        return Prediction(answer, 1.0)
    raise AnswerError(f"Cannot find the answer in the model reply: {_snippet(cleaned)!r}")
