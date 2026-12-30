"""Reversible geometry: uniform scale, pad, validate output canvas, crop, resize."""

import io
import math
from pathlib import Path
from typing import get_args

from PIL import Image, ImageOps

from .models import ImageModel
from .storage import atomic_write, canonical

MIN_PIXELS = 655_360
MAX_PIXELS = 8_294_400
MAX_EDGE = 4096
Image.MAX_IMAGE_PIXELS = None  # Optional application pixel cap is checked before decoding.
CANVAS_ASPECT_PERCENT = 1
CANVAS_ASPECT_TOLERANCE = CANVAS_ASPECT_PERCENT / 100


class CanvasMismatch(ValueError):
    def __init__(self, actual: list[int], expected: list[int], deviation: float):
        self.diagnostic = {
            "phase": "postprocess",
            "error_code": "provider_canvas_aspect_mismatch",
            "actual_size": actual,
            "requested_size": expected,
            "aspect_deviation": deviation,
            "recovery_action": "inspect_raw_before_postprocess_recovery",
        }
        super().__init__("Provider output canvas aspect differs excessively; raw image retained")


def ratios(family: str, length: int) -> tuple[tuple[int, int], ...]:
    common = ((1, 1), (2, 3), (3, 2), (3, 4), (4, 3), (4, 5), (5, 4), (9, 16), (16, 9), (21, 9))
    if family.startswith("zhenzhen-image-nb-"):
        return common + ((1, 4), (4, 1), (1, 8), (8, 1))
    if family == "zhenzhen-image-g-v2.6-lowprice":
        return common + (((9, 21), (1, 2), (2, 1)) if length <= 1024 else ())
    return ()


def image_parameters(family: str, canvas: list[int]) -> dict:
    if family not in get_args(ImageModel):
        raise ValueError("Unknown image model family")
    if len(canvas) != 2 or any(type(edge) is not int or edge <= 0 for edge in canvas):
        raise ValueError("Invalid canvas dimensions")
    w, h = canvas
    length = max(canvas)
    tier = "1k" if length <= 1024 else "2k" if length <= 2048 else "4k"
    choices = ratios(family, length)
    if choices:
        ratio = next((f"{a}:{b}" for a, b in choices if a * h == b * w), None)
        if not ratio or length > MAX_EDGE:
            raise ValueError("Unsupported aspect ratio or resolution")
        if family.startswith("zhenzhen-image-nb-"):
            return dict(model=family, aspect_ratio=ratio, resolution=tier.upper())
        return dict(
            model=family, size=ratio, metadata={"resolution": tier}, n=1, output_format="png"
        )
    if length > 3840:
        raise ValueError("Canvas exceeds 3840px long-edge limit")
    if w % 16 or h % 16 or length > 3 * min(canvas) or not MIN_PIXELS <= w * h <= MAX_PIXELS:
        raise ValueError("Invalid submission canvas alignment, ratio or pixel count")
    return dict(model=family, size=f"{w}x{h}", resolution=tier, n=1, output_format="png")


def route_image_model(family: str, canvas: list[int]) -> str:
    return image_parameters(family, canvas)["model"]


def load_image(path: Path, max_pixels: int | None = None) -> Image.Image:
    with Image.open(path) as image:
        if image.format not in {"PNG", "JPEG"} or getattr(image, "n_frames", 1) != 1:
            raise ValueError("Only single-frame JPEG and PNG images are supported")
        if max_pixels is not None and image.width * image.height > max_pixels:
            raise ValueError("Image exceeds configured input pixel limit")
        image.load()
        return ImageOps.exif_transpose(image).copy()


def geometry(width: int, height: int, family: str = "") -> dict:
    if min(width, height) <= 0:
        raise ValueError("Invalid image dimensions")
    length = max(width, height)
    choices = ratios(family, length)
    if choices:
        a, b = min(choices, key=lambda pair: abs(math.log(width * pair[1] / (height * pair[0]))))
        # Keep the source tier when padding near a boundary.
        limit = 1024 if length <= 1024 else 2048 if length <= 2048 else MAX_EDGE
        unit = min(limit // max(a, b), math.ceil(max(width / a, height / b)))
        w, h = a * unit, b * unit
        scale = min(w / width, h / height)
    else:
        edge = 3840 if family.startswith("zhenzhen-") else MAX_EDGE
        # Enumerate legal canvases; prefer full reference resolution and minimal padding.
        candidates = []
        for w in range(16, edge + 1, 16):
            low = max(16, math.ceil(w / 3 / 16) * 16, math.ceil(MIN_PIXELS / w / 16) * 16)
            high = min(edge, 3 * w, (MAX_PIXELS // w // 16) * 16)
            for h in range(low, high + 1, 16):
                scale = min(w / width, h / height)
                # Penalize scaling in either direction before minimizing padding.
                score = abs(math.log(scale)) * 10 + (w * h / (width * height * scale**2) - 1)
                candidates.append((score, w * h, w, h, scale))
        _, _, w, h, scale = min(candidates)
    sw, sh = min(w, max(1, round(width * scale))), min(h, max(1, round(height * scale)))
    left, top = (w - sw) // 2, (h - sh) // 2
    return {
        "original": [width, height],
        "canvas": [w, h],
        "resized": [sw, sh],
        "crop": [left, top, left + sw, top + sh],
    }


def prepared_png(source: Path, family: str = "") -> tuple[dict, bytes]:
    image = load_image(source).convert("RGB")
    transform = geometry(*image.size, family)
    resized = image.resize(tuple(transform["resized"]), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", tuple(transform["canvas"]), (255, 255, 255))
    canvas.paste(resized, tuple(transform["crop"][:2]))
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG")
    return transform, buffer.getvalue()


def preprocess(source: Path, destination: Path, family: str = "") -> dict:
    transform, data = prepared_png(source, family)
    atomic_write(destination, data)
    return transform


def postprocess(raw: Path, target_stem: Path, transform: dict) -> Path:
    # Read actual encoding instead of trusting URL suffix or content-type.
    with Image.open(raw) as image:
        fmt = image.format
        if fmt not in {"PNG", "JPEG"}:
            raise ValueError("Unexpected provider output format")
        if getattr(image, "n_frames", 1) != 1:
            raise ValueError("Only single-frame provider images are supported")
        actual = list(image.size)
        expected = transform["canvas"]
        ratios = [actual[0] * expected[1], actual[1] * expected[0]]
        deviation = max(ratios) / min(ratios) - 1
        # Compare integers so an exact 1% boundary is not rejected by float rounding.
        if (max(ratios) - min(ratios)) * 100 > min(ratios) * CANVAS_ASPECT_PERCENT:
            raise CanvasMismatch(actual, expected, deviation)
        image.load()
        normalized = (
            image.resize(tuple(expected), Image.Resampling.LANCZOS) if actual != expected else image
        )
        cropped = normalized.crop(tuple(transform["crop"]))
        result = cropped.resize(tuple(transform["original"]), Image.Resampling.LANCZOS)
        suffix = ".png" if fmt == "PNG" else ".jpg"
        destination = target_stem.with_suffix(suffix)
        buffer = io.BytesIO()
        if fmt == "JPEG":
            result = result.convert("RGB")
            result.save(buffer, format=fmt, quality=95)
        else:
            result.save(buffer, format=fmt)
        content = buffer.getvalue()
        if destination.exists() and destination.read_bytes() != content:
            raise ValueError("Existing artifact differs; refusing to overwrite")
        atomic_write(destination, content)
        report = {
            "policy": "canvas-normalize-v1",
            "actual_size": actual,
            "requested_size": expected,
            "final_size": transform["original"],
            "crop": transform["crop"],
            "compensated": actual != expected,
            "aspect_deviation": deviation,
            "aspect_tolerance": CANVAS_ASPECT_TOLERANCE,
            "method": "LANCZOS",
        }
        atomic_write(destination.with_suffix(".geometry.json"), canonical(report).encode())
        return destination
