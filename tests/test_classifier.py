"""Tests for the pure classifier helpers."""

from __future__ import annotations

import base64
import io

from PIL import Image
import pytest

from custom_components.remote_snapshot_classifier.classifier import (
    AnswerError,
    ClassDefinition,
    ClassesError,
    CropBox,
    build_messages,
    fixed_prompt,
    free_prompt,
    parse_classes,
    parse_fixed,
    parse_free,
    prepare_image,
)

from .conftest import LABELS, jpeg


def test_parse_classes() -> None:
    """Names, descriptions and validation."""
    classes = parse_classes(["My car:  grey  Fiat Panda ", "", "Other car", "Empty: a: b"])
    assert classes == [
        ClassDefinition("My car", "grey Fiat Panda"),
        ClassDefinition("Other car"),
        ClassDefinition("Empty", "a: b"),
    ]
    assert str(classes[0]) == "My car: grey Fiat Panda"
    assert [c.name for c in parse_classes("A\nB")] == ["A", "B"]


@pytest.mark.parametrize(
    ("lines", "reason"),
    [
        (["Only one"], "classes_too_few"),
        ([":no name", "A"], "classes_too_few"),
        (["Car", "car "], "classes_duplicate"),
        (["Car", "Uncertain"], "classes_reserved"),
        ([str(i) for i in range(31)], "classes_too_many"),
        (["x" * 101, "B"], "classes_too_long"),
    ],
)
def test_parse_classes_errors(lines: list[str], reason: str) -> None:
    """Invalid class lists."""
    with pytest.raises(ClassesError) as err:
        parse_classes(lines)
    assert err.value.reason == reason


def test_parse_fixed_json() -> None:
    """Standard answer, percentages normalized."""
    prediction = parse_fixed(
        '{"probabilities": {"My car": 80, "Other car": 15, "Empty": 5}, "reason": "Grey Panda"}',
        LABELS,
    )
    assert prediction.best == "My car"
    assert prediction.confidence == pytest.approx(0.8)
    assert prediction.probabilities["Empty"] == pytest.approx(0.05)
    assert prediction.reason == "Grey Panda"


def test_parse_fixed_reasoning_fences_and_case() -> None:
    """Reasoning blocks, code fences, different case and missing classes."""
    text = (
        "<think>The car is {maybe} grey...</think>\n```json\n"
        '{"probabilities": {"my_car": "60%", "OTHER CAR": 20}}\n```'
    )
    prediction = parse_fixed(text, LABELS)
    assert prediction.best == "My car"
    assert prediction.probabilities == pytest.approx(
        {"My car": 0.75, "Other car": 0.25, "Empty": 0.0}
    )
    # Unterminated reasoning (no opening tag)
    prediction = parse_fixed('I think... </think> {"Empty": 0.9, "My car": 0.1}', LABELS)
    assert prediction.best == "Empty"
    assert prediction.confidence == pytest.approx(0.9)


def test_parse_fixed_class_and_confidence() -> None:
    """{"class": ..., "confidence": ...} answers and plain class names."""
    prediction = parse_fixed('{"class": "other car", "confidence": 70}', LABELS)
    assert prediction.best == "Other car"
    assert prediction.probabilities == pytest.approx(
        {"My car": 0.15, "Other car": 0.7, "Empty": 0.15}
    )
    assert parse_fixed("Empty.", LABELS).probabilities == {
        "My car": 0.0,
        "Other car": 0.0,
        "Empty": 1.0,
    }


@pytest.mark.parametrize(
    "text",
    ["", "no idea", '{"probabilities": {"Truck": 100}}', '{"My car": 0, "Empty": 0}', "{bad"],
)
def test_parse_fixed_errors(text: str) -> None:
    """Answers without a usable classification."""
    with pytest.raises(AnswerError):
        parse_fixed(text, LABELS)


def test_parse_free() -> None:
    """Free answers."""
    prediction = parse_free(
        '<think>hmm</think>{"answer": "Grey Fiat Panda", "confidence": 85, "reason": "shape"}'
    )
    assert (prediction.best, prediction.confidence, prediction.reason) == (
        "Grey Fiat Panda",
        pytest.approx(0.85),
        "shape",
    )
    assert parse_free('{"answer": "None", "confidence": 0.4}').confidence == pytest.approx(0.4)
    assert parse_free('{"answer": "Red car"}').confidence == 1.0
    assert parse_free("  Red Tesla Model 3 ").best == "Red Tesla Model 3"
    assert len(parse_free('{"answer": "' + "x" * 400 + '"}').best) == 255
    with pytest.raises(AnswerError):
        parse_free('{"something": 1}')
    with pytest.raises(AnswerError):
        parse_free("<think>only thoughts</think>")


def test_prepare_image_crop_and_resize() -> None:
    """The crop is applied and the longest side is reduced."""
    image = Image.new("RGB", (2000, 1000), (255, 0, 0))
    image.paste((0, 0, 255), (1000, 0, 2000, 1000))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    result = Image.open(io.BytesIO(prepare_image(buffer.getvalue(), CropBox(), 1024)))
    assert result.format == "JPEG"
    assert result.size == (1024, 512)

    right = CropBox(x=0.5, y=0, width=0.5, height=1)
    result = Image.open(io.BytesIO(prepare_image(buffer.getvalue(), right, 2048)))
    assert result.size == (1000, 1000)
    red, _green, blue = result.getpixel((500, 500))
    assert blue > 200 and red < 50

    with pytest.raises(ValueError):
        prepare_image(b"not an image", CropBox(), 1024)


def test_crop_box() -> None:
    """Validation and pixels."""
    assert CropBox().is_full_image
    assert not CropBox(x=0.6, width=0.5).is_valid
    assert CropBox(x=0.5, y=0.5, width=0.5, height=0.5).pixels(100, 50) == (50, 25, 100, 50)


def test_prompts_and_messages() -> None:
    """The prompt lists the classes and the image is sent as a data URL."""
    classes = parse_classes(["My car: grey Fiat Panda", "Empty"])
    prompt = fixed_prompt(classes, "Left spot only", "it")
    assert '- "My car": grey Fiat Panda' in prompt
    assert '- "Empty"' in prompt
    assert "Context: Left spot only" in prompt
    assert '"probabilities": {"My car": <0-100>, "Empty": <0-100>}' in prompt
    assert '"it"' in prompt

    prompt = free_prompt("Which car?", "", "en")
    assert "Question about the picture: Which car?" in prompt
    assert "Context" not in prompt
    assert '"answer"' in prompt

    data = jpeg()
    messages = build_messages(data, "prompt", reasoning=False)
    assert messages[0]["content"].startswith("/no_think")
    image_part, text_part = messages[1]["content"]
    assert (
        image_part["image_url"]["url"]
        == "data:image/jpeg;base64," + base64.b64encode(data).decode()
    )
    assert text_part == {"type": "text", "text": "prompt"}
    assert build_messages(data, "p", reasoning=True)[0]["content"].startswith("/think")
