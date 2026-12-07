from pathlib import Path

from PIL import Image, ImageOps, ImageSequence
from pillow_heif import register_heif_opener


register_heif_opener(thumbnails=False)

MAX_EDGE = 2048
JPEG_QUALITY = 82
WEBP_QUALITY = 80
MAX_IMAGE_PIXELS = 64_000_000
MAX_ANIMATION_SOURCE_PIXELS = 120_000_000
MAX_ANIMATION_OUTPUT_PIXELS = 40_000_000
MAX_ANIMATION_FRAMES = 300
PIL_FORMATS = {"jpeg": "JPEG", "png": "PNG", "gif": "GIF", "webp": "WEBP", "heic": "HEIF"}


class ImageResizeError(Exception):
    pass


def resize_photo(source: Path, destination: Path, source_format: str) -> str:
    try:
        with Image.open(source, formats=[PIL_FORMATS[source_format]]) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ImageResizeError("image pixel limit exceeded")

            if source_format != "heic" and getattr(image, "is_animated", False):
                _resize_animation(image, destination)
                return ".webp"

            ImageOps.exif_transpose(image, in_place=True)
            if "A" in image.getbands() or "transparency" in image.info:
                resized = image.convert("RGBA")
                resized.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
                resized.save(destination, format="WEBP", quality=WEBP_QUALITY)
                return ".webp"

            resized = image.convert("RGB")
            resized.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
            resized.save(destination, format="JPEG", quality=JPEG_QUALITY, optimize=True)
            return ".jpg"
    except (OSError, ValueError, SyntaxError, EOFError, RuntimeError, Image.DecompressionBombError) as error:
        raise ImageResizeError(type(error).__name__) from error


def _resize_animation(image: Image.Image, destination: Path) -> None:
    # APNG can carry a separate still preview before its first animation frame.
    first_index = 1 if image.info.get("default_image") else 0
    loop = image.info.get("loop", 1)
    frames = []
    durations = []
    source_pixels = output_pixels = 0
    for frame in ImageSequence.Iterator(image):
        if frame.tell() < first_index:
            continue
        source_pixels += frame.width * frame.height
        if len(frames) >= MAX_ANIMATION_FRAMES or source_pixels > MAX_ANIMATION_SOURCE_PIXELS:
            raise ImageResizeError("animation decode limit exceeded")

        resized = ImageOps.exif_transpose(frame).convert("RGBA")
        resized.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
        output_pixels += resized.width * resized.height
        if output_pixels > MAX_ANIMATION_OUTPUT_PIXELS:
            raise ImageResizeError("animation output pixel limit exceeded")
        frames.append(resized)
        durations.append(round(frame.info.get("duration", 100)))

    frames[0].save(
        destination, format="WEBP", save_all=True, append_images=frames[1:],
        duration=durations, loop=loop, quality=WEBP_QUALITY,
    )
