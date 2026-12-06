"""Images a model sees: read, scaled down to 720p, sent as data: URLs.

Tools return what the model should see as {"images": [data URL, ...]} in their
result; tool_chat moves them out of the text and model.with_images places them.
"""
import base64
import io
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

# 720p in either orientation: the long side at most 1280 pixels, the short at most 720.
LONG_SIDE, SHORT_SIDE = 1280, 720
JPEG_QUALITY = 85
MAX_FILE_BYTES = 50 * 1024 * 1024    # most bytes of an image file read
MAX_IMAGES = 4                      # most images one tool result may carry
MAX_URL_CHARS = 4 * 1024 * 1024     # most characters of one data URL a tool may send
EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


def is_image(path: Path) -> bool:
    return path.suffix.lower() in EXTENSIONS


def fit(width: int, height: int) -> tuple[int, int]:
    """(width, height) scaled to fit 720p, keeping the shape; never scaled up."""
    long_side, short_side = max(width, height), min(width, height)
    scale = min(1.0, LONG_SIDE / long_side, SHORT_SIDE / short_side) if long_side and short_side else 1.0
    return max(1, round(width * scale)), max(1, round(height * scale))


def encode(data: bytes) -> dict:
    """An image as a 720p-or-smaller JPEG data URL, with its sizes.

    Raises ValueError for data that is not an image Pillow can read.
    """
    try:
        with Image.open(io.BytesIO(data)) as source:
            source.seek(0)  # the first frame of an animation
            image = ImageOps.exif_transpose(source)
            original = image.size
            if image.mode in ("RGBA", "LA", "P"):
                image = image.convert("RGBA")
                background = Image.new("RGB", image.size, "white")
                background.paste(image, mask=image.getchannel("A"))
                image = background
            elif image.mode != "RGB":
                image = image.convert("RGB")
            size = fit(*image.size)
            if size != image.size:
                image = image.resize(size, Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            image.save(buffer, "JPEG", quality=JPEG_QUALITY, optimize=True)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError(f"This file is not an image Simpld can read: {exc}") from None
    return {"url": "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii"),
            "width": size[0], "height": size[1], "original_width": original[0], "original_height": original[1]}


def read(path: Path) -> dict:
    """read_file's result for an image file: its sizes, and the picture for the model."""
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise ValueError(f"The image is {size / 1024 / 1024:.0f} MB; Simpld reads images up to "
                         f"{MAX_FILE_BYTES // 1024 // 1024} MB.")
    encoded = encode(path.read_bytes())
    result = {"path": str(path), "type": "image", "width": encoded["original_width"],
              "height": encoded["original_height"], "images": [encoded["url"]]}
    if (encoded["width"], encoded["height"]) != (encoded["original_width"], encoded["original_height"]):
        result["note"] = f"Shown scaled down to {encoded['width']}x{encoded['height']}."
    return result


def from_data_url(url: str) -> str:
    """A tool's data: URL re-encoded at 720p or less. Raises ValueError if it isn't one."""
    if not isinstance(url, str) or not url.startswith("data:image/") or len(url) > MAX_URL_CHARS:
        raise ValueError("Not an image data URL.")
    header, _, payload = url.partition(",")
    if not header.endswith(";base64"):
        raise ValueError("Not a base64 image data URL.")
    try:
        data = base64.b64decode(payload, validate=True)
    except ValueError:
        raise ValueError("The image data is not valid base64.") from None
    try:
        with Image.open(io.BytesIO(data)) as image:
            # Already small enough, in a format both servers read: send as it is.
            if image.format in ("JPEG", "PNG") and fit(*image.size) == image.size:
                image.verify()
                return f"data:image/{image.format.lower()};base64,{payload}"
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError(f"Not an image Simpld can read: {exc}") from None
    return encode(data)["url"]


def take(result):
    """(result without its images, the images as 720p data URLs) for a tool result.

    Images that cannot be read are dropped, with a note in the result.
    """
    if not isinstance(result, dict) or "images" not in result:
        return result, []
    result = dict(result)
    raw = result.pop("images")
    images, dropped = [], 0
    for url in (raw if isinstance(raw, list) else [raw])[:MAX_IMAGES]:
        try:
            images.append(from_data_url(url))
        except ValueError:
            dropped += 1
    if isinstance(raw, list) and len(raw) > MAX_IMAGES:
        dropped += len(raw) - MAX_IMAGES
    if images:
        result["image_count"] = len(images)
    if dropped:
        result["images_dropped"] = dropped
    return result, images
