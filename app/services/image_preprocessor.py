from pathlib import Path
import cv2
import numpy as np

def deskew(gray: np.ndarray) -> np.ndarray:
    points = np.column_stack(np.where(gray < 220))
    if len(points) < 50:
        return gray
    angle = cv2.minAreaRect(points[:, ::-1].astype(np.float32))[-1]
    angle = -(90 + angle) if angle < -45 else -angle
    if abs(angle) > 5:
        return gray
    h, w = gray.shape
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(gray, matrix, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)

def preprocess_for_ocr(image: np.ndarray, max_width: int = 1600) -> np.ndarray:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image.copy()
    # A 300-DPI three-column card can exceed 2100 px in width. Paddle's text
    # detector spends most of its time on those pixels even though 1400-1600 px
    # retains ample Devanagari stroke detail. Small cards are enlarged only to
    # a conservative floor; this keeps 150/200/300-DPI inputs comparable.
    width = gray.shape[1]
    target_width = min(max_width, max(1200, width))
    if target_width != width:
        scale = target_width / width
        interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
        gray = cv2.resize(gray, (target_width, max(1, round(gray.shape[0] * scale))), interpolation=interpolation)
    gray = deskew(gray)
    gray = cv2.fastNlMeansDenoising(gray, h=7)
    # Preserve antialiased Devanagari strokes. Adaptive binarization was found
    # to erase matras on clean electoral-roll scans, so use local contrast
    # enhancement here and leave thresholding to Paddle's detector.
    return cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8)).apply(gray)

def save_preprocessed(image: np.ndarray, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), preprocess_for_ocr(image))
