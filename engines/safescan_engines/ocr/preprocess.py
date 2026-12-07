import base64
from io import BytesIO
from pathlib import Path
from typing import Optional

import numpy as np

try:
    import cv2
    if hasattr(cv2, "setNumThreads"):
        cv2.setNumThreads(1)
except ImportError as exc:
    raise ImportError(
        "OpenCV is required for OCR preprocessing. Install with pip install -e '.[ocr]'"
    ) from exc


_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _register_optional_image_plugins() -> None:
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except ImportError:
        pass


def has_supported_image_magic(raw_bytes: bytes) -> bool:
    """Verify JPEG, PNG, WebP, or ISO-BMFF (HEIC/AVIF) magic bytes."""
    if not raw_bytes or len(raw_bytes) < 12:
        return False
    if raw_bytes.startswith(_JPEG_MAGIC) or raw_bytes.startswith(_PNG_MAGIC):
        return True
    if raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return True
    if raw_bytes[4:8] == b"ftyp":
        return True
    return False


def normalize_image_upload_to_jpeg(
    raw_bytes: bytes,
    *,
    max_bytes: int = 10 * 1024 * 1024,
<<<<<<< HEAD
=======
    max_width: int = 1400,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    jpeg_quality: int = 85,
) -> tuple[bool, Optional[str], Optional[tuple[int, int]], bytes]:
    """Verify via Pillow regardless of MIME type, resize to max_width, and normalize to RGB JPEG."""
    from PIL import Image, ImageOps

    if not raw_bytes:
        return False, "Uploaded image is empty", None, b""
    if len(raw_bytes) > max_bytes:
        max_mb = max(1, round(max_bytes / (1024 * 1024)))
        return False, f"Uploaded image exceeds {max_mb} MB limit", None, b""

    _register_optional_image_plugins()
    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            img_format = img.format
            img.verify()
        with Image.open(BytesIO(raw_bytes)) as img:
            exif_orientation = 1
            try:
                exif_orientation = int(img.getexif().get(274, 1))
            except Exception:
                exif_orientation = 1
            oriented = ImageOps.exif_transpose(img)
            width, height = oriented.size
            oriented.load()
            if width < 16 or height < 16:
                return False, "Uploaded image dimensions are too small", None, b""
<<<<<<< HEAD
            if (
                img_format == "JPEG"
                and exif_orientation == 1
                and oriented.mode in {"RGB", "L"}
                and width <= 1400
=======
            needs_resize = max_width > 0 and width > max_width
            # Preserve already-upright RGB/grayscale JPEG bytes within max_width without re-compression.
            if (
                not needs_resize
                and img_format == "JPEG"
                and exif_orientation == 1
                and oriented.mode in {"RGB", "L"}
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
            ):
                return True, None, (width, height), raw_bytes
            if width > 1400:
                height = max(1, round(height * 1400 / width))
                oriented = oriented.resize((1400, height), Image.Resampling.LANCZOS)
            rgb = oriented.convert("RGB")
            if needs_resize:
                scale = max_width / float(width)
                rgb = rgb.resize(
                    (max_width, max(1, round(height * scale))),
                    Image.Resampling.LANCZOS,
                )
            out_dims = rgb.size
        buf = BytesIO()
        rgb.save(buf, format="JPEG", quality=jpeg_quality, optimize=True)
        return True, None, out_dims, buf.getvalue()
    except Exception:
        return False, "Corrupted or unsupported image file", None, b""


def validate_image_upload(
    raw_bytes: bytes,
    *,
    max_bytes: int = 10 * 1024 * 1024,
) -> tuple[bool, Optional[str], Optional[tuple[int, int]]]:
    """Validate upload emptiness, byte size, and PIL image integrity."""
    ok, err, dims, _ = normalize_image_upload_to_jpeg(raw_bytes, max_bytes=max_bytes)
    return ok, err, dims


def _pil_to_jpeg_data_url(pil_rgb, *, quality: int = 85) -> str:
    buffer = BytesIO()
    pil_rgb.save(buffer, format="JPEG", quality=quality, optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def prepare_gemini_vision_image(
    image_bytes: bytes,
    *,
    max_width: int = 1400,
    jpeg_quality: int = 85,
) -> str:
    """EXIF-orient, resize to max_width=1400px if larger, compress at JPEG quality 85, and base64 encode."""
    from PIL import Image, ImageOps

    with Image.open(BytesIO(image_bytes)) as image:
        img_format = image.format
        exif_orientation = 1
        try:
            exif_orientation = int(image.getexif().get(274, 1))
        except Exception:
            exif_orientation = 1
        oriented = ImageOps.exif_transpose(image)
        width, height = oriented.size
        oriented.load()
        if (
            (max_width <= 0 or width <= max_width)
            and img_format == "JPEG"
            and exif_orientation == 1
            and oriented.mode in {"RGB", "L"}
        ):
            encoded = base64.b64encode(image_bytes).decode("ascii")
            return f"data:image/jpeg;base64,{encoded}"
        rgb = oriented.convert("RGB")
        if max_width > 0 and width > max_width:
            scale = max_width / float(width)
            rgb = rgb.resize(
                (max_width, max(1, round(height * scale))),
                Image.Resampling.LANCZOS,
            )
    return _pil_to_jpeg_data_url(rgb, quality=jpeg_quality)


def prepare_vision_images(
    image_bytes: bytes,
    *,
    full_max_side: int = 1400,
    tile_min_side: int = 1024,
    tile_threshold: int = 900,
    jpeg_quality: int = 85,
) -> list[str]:
    """EXIF-orient, resize full panel cleanly, and emit upscaled overlapping tiles for dense labels."""
    from PIL import Image, ImageOps

    with Image.open(BytesIO(image_bytes)) as image:
        oriented = ImageOps.exif_transpose(image).convert("RGB")

    width, height = oriented.size
    longest = max(width, height)

    full_img = oriented
    if longest > full_max_side:
        scale = full_max_side / float(longest)
        full_img = oriented.resize(
            (max(1, round(width * scale)), max(1, round(height * scale))),
            Image.Resampling.LANCZOS,
        )
    elif longest < 640:
        scale = min(1.5, 640 / float(max(1, longest)))
        if scale > 1.05:
            full_img = oriented.resize(
                (max(1, round(width * scale)), max(1, round(height * scale))),
                Image.Resampling.LANCZOS,
            )

    urls = [_pil_to_jpeg_data_url(full_img, quality=jpeg_quality)]

    if longest >= tile_threshold:
        # Split along the longer axis into 2 overlapping halves (60% each) to preserve dense text lines.
        if height >= width:
            split_hi = int(round(height * 0.60))
            split_lo = int(round(height * 0.40))
            boxes = [(0, 0, width, split_hi), (0, split_lo, width, height)]
        else:
            split_hi = int(round(width * 0.60))
            split_lo = int(round(width * 0.40))
            boxes = [(0, 0, split_hi, height), (split_lo, 0, width, height)]

        for box in boxes:
            crop = oriented.crop(box)
            cw, ch = crop.size
            c_long = max(cw, ch)
            if c_long < tile_min_side:
                up_scale = min(1.5, tile_min_side / float(max(1, c_long)))
                crop = crop.resize(
                    (max(1, round(cw * up_scale)), max(1, round(ch * up_scale))),
                    Image.Resampling.LANCZOS,
                )
            elif c_long > full_max_side:
                down_scale = full_max_side / float(c_long)
                crop = crop.resize(
                    (max(1, round(cw * down_scale)), max(1, round(ch * down_scale))),
                    Image.Resampling.LANCZOS,
                )
            urls.append(_pil_to_jpeg_data_url(crop, quality=jpeg_quality))

    return urls


def load_pil_image(
    image_source: Path | str | bytes | np.ndarray,
    *,
    max_side: int = 1024,
    resize_threshold: int = 1024,
):
    from PIL import Image, ImageOps

    if isinstance(image_source, Image.Image):
        oriented = ImageOps.exif_transpose(image_source).convert("RGB")
    elif isinstance(image_source, np.ndarray):
        if image_source.size == 0:
            raise FileNotFoundError("The image array is empty.")
        if image_source.ndim == 2:
            oriented = Image.fromarray(image_source, mode="L").convert("RGB")
        elif image_source.shape[2] == 4:
            rgb = cv2.cvtColor(image_source, cv2.COLOR_BGRA2RGB)
            oriented = Image.fromarray(rgb)
        else:
            rgb = cv2.cvtColor(image_source, cv2.COLOR_BGR2RGB)
            oriented = Image.fromarray(rgb)
    else:
        try:
            source = BytesIO(image_source) if isinstance(image_source, bytes) else image_source
            with Image.open(source) as image:
                oriented = ImageOps.exif_transpose(image).convert("RGB")
        except (OSError, ValueError) as exc:
            raise FileNotFoundError(f"Could not load image: {image_source}") from exc

    width, height = oriented.size
    longest = max(width, height)
    if longest > resize_threshold:
        scale = max_side / float(longest)
        target_size = (max(1, round(width * scale)), max(1, round(height * scale)))
        oriented = oriented.resize(target_size, Image.Resampling.LANCZOS)
    return oriented


def load_image(image_source: Path | str | bytes | np.ndarray) -> np.ndarray:
    if isinstance(image_source, np.ndarray):
        if image_source.size == 0:
            raise FileNotFoundError("The image array is empty.")
        return image_source
    oriented = load_pil_image(image_source)
    return cv2.cvtColor(np.asarray(oriented), cv2.COLOR_RGB2BGR)


def normalize_image_size(
    image: np.ndarray,
    max_side: int = 1024,
) -> np.ndarray:
    height, width = image.shape[:2]
    longest_side = max(height, width)
    if longest_side <= max_side:
        return image
    scale = max_side / float(longest_side)
    return cv2.resize(
        image,
        (max(1, round(width * scale)), max(1, round(height * scale))),
        interpolation=cv2.INTER_AREA,
    )


def to_grayscale(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        gray = img
    elif img.shape[2] == 4:
        gray = cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY)
    else:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return np.ascontiguousarray(gray, dtype=np.uint8)


def upscale_if_small(
    gray: np.ndarray,
    min_height: int = 800,
    max_side: int = 1024,
) -> np.ndarray:
    height = gray.shape[0]
    if height >= min_height:
        return gray
    scale = min(
        min_height / float(height),
        max_side / float(max(gray.shape[:2])),
    )
    if scale <= 1:
        return gray
    width = max(1, int(round(gray.shape[1] * scale)))
    scaled_height = max(1, int(round(height * scale)))
    return cv2.resize(
        gray, (width, scaled_height), interpolation=cv2.INTER_CUBIC
    )


def denoise_image(gray: np.ndarray) -> np.ndarray:
    return cv2.fastNlMeansDenoising(
        gray,
        h=10,
        templateWindowSize=7,
        searchWindowSize=21,
    )


def deskew_image(gray: np.ndarray, max_angle_deg: float = 15.0) -> np.ndarray:
    threshold = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    coordinates = cv2.findNonZero(threshold)
    angle = 0.0
    if coordinates is not None:
        rect = cv2.minAreaRect(coordinates)
        candidate = rect[-1]
        if rect[1][0] < rect[1][1]:
            candidate = candidate + 90.0
        if candidate > 90:
            candidate -= 180
        angle = max(-max_angle_deg, min(max_angle_deg, float(candidate)))
    if abs(angle) < 0.1:
        return gray
    center = (gray.shape[1] / 2.0, gray.shape[0] / 2.0)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    return cv2.warpAffine(
        gray,
        matrix,
        (gray.shape[1], gray.shape[0]),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )


def apply_adaptive_threshold(gray: np.ndarray) -> np.ndarray:
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    return cv2.adaptiveThreshold(
        enhanced,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        blockSize=31,
        C=11,
    ).astype(np.uint8)


def preprocess_high_contrast(image: np.ndarray) -> np.ndarray:
    gray = to_grayscale(normalize_image_size(image))
    gray = upscale_if_small(gray)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    blurred = cv2.GaussianBlur(enhanced, (0, 0), sigmaX=1.0)
    sharpened = cv2.addWeighted(enhanced, 1.4, blurred, -0.4, 0)
    return cv2.threshold(
        sharpened, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )[1]


def preprocess_inkjet(image: np.ndarray) -> np.ndarray:
    gray = to_grayscale(normalize_image_size(image))
    gray = upscale_if_small(gray)
    enhanced = cv2.createCLAHE(
        clipLimit=2.0, tileGridSize=(8, 8)
    ).apply(gray)
    thresholded = cv2.adaptiveThreshold(
        enhanced,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        blockSize=31,
        C=11,
    )
    inverted = cv2.bitwise_not(thresholded)
    closed = cv2.morphologyEx(
        inverted,
        cv2.MORPH_CLOSE,
        np.ones((2, 2), dtype=np.uint8),
    )
    return cv2.bitwise_not(closed)


def preprocess_label_variants(
    image_source: Path | str | bytes | np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    image = load_image(image_source)
    image = normalize_image_size(image)
    return (
        preprocess_high_contrast(image),
        preprocess_inkjet(image),
        to_grayscale(image),
    )


def preprocess_label_image(
    image_source: Path | str | bytes | np.ndarray,
    binarize: bool = True,
) -> np.ndarray:
    if binarize:
        return preprocess_high_contrast(load_image(image_source))
    gray = to_grayscale(normalize_image_size(load_image(image_source)))
    gray = upscale_if_small(gray)
    return cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)