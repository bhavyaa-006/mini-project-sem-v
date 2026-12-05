from io import BytesIO
from pathlib import Path

import numpy as np

try:
    import cv2
    if hasattr(cv2, "setNumThreads"):
        cv2.setNumThreads(1)
except ImportError as exc:
    raise ImportError(
        "OpenCV is required for OCR preprocessing. Install with pip install -e '.[ocr]'"
    ) from exc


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