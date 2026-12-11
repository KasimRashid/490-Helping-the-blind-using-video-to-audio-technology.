# Reading Mode: turns one clear page image (menu photo or camera frame) into OCR lines.
#
#   load_image(path)            -> BGR image from a photo file
#   scan_image(image, engine)   -> Scan with a list of OcrLine(text, box, confidence)
#
# Page finding/straightening comes from the first reading-mode version.
# Nothing is written to disk; the scan only lives in memory.

import time
from dataclasses import dataclass, field

import cv2
import numpy as np

DETECT_WIDTH = 500          # frame is shrunk to this width before looking for a page
MIN_AREA_RATIO = 0.15       # page must cover at least 15% of the frame
ENGINES = ("easyocr", "paddleocr")

_readers = {}               # OCR engines are slow to load, so each is created once


@dataclass
class OcrLine:
    text: str
    box: tuple              # (x0, y0, x1, y1) in page-image pixels
    confidence: float


@dataclass
class Scan:
    lines: list
    engine: str
    source: str = ""
    width: int = 0
    height: int = 0
    created_at: float = field(default_factory=time.time)


# ---------------- Loading ----------------
def load_image(path):
    """Reads a photo file. np.fromfile handles non-ASCII Windows paths that cv2.imread can't."""
    data = np.fromfile(str(path), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    if image is None:
        raise ValueError(f"Could not open image: {path}")
    return image


# ---------------- Page detection ----------------
def find_document(frame):
    """Returns the 4 corner points of a large page-like shape, or None."""
    if frame is None:
        return None
    scale = DETECT_WIDTH / frame.shape[1]
    small = cv2.resize(frame, (DETECT_WIDTH, int(frame.shape[0] * scale)))

    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(gray, 50, 150)
    edges = cv2.dilate(edges, None, iterations=1)

    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    min_area = MIN_AREA_RATIO * small.shape[0] * small.shape[1]
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
        if cv2.contourArea(contour) < min_area:
            break
        perimeter = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.02 * perimeter, True)
        if len(approx) == 4 and cv2.isContourConvex(approx):
            return (approx.reshape(4, 2) / scale).astype(np.float32)
    return None


def crop_document(frame, corners):
    """Cuts out the page and straightens it into a flat, top-down image."""
    s = corners.sum(axis=1)
    d = np.diff(corners, axis=1).ravel()
    tl, br = corners[np.argmin(s)], corners[np.argmax(s)]
    tr, bl = corners[np.argmin(d)], corners[np.argmax(d)]

    width = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
    height = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))
    if width < 10 or height < 10:
        return frame
    src = np.array([tl, tr, br, bl], dtype=np.float32)
    dst = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype=np.float32)
    return cv2.warpPerspective(frame, cv2.getPerspectiveTransform(src, dst), (width, height))


def prepare_page(image):
    """Crops to the page when one is clearly visible; otherwise uses the whole image."""
    corners = find_document(image)
    return crop_document(image, corners) if corners is not None else image


# ---------------- OCR ----------------
def _box_from_points(points):
    pts = np.asarray(points, dtype=float).reshape(-1, 2)
    return (float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max()))


def _get_reader(engine):
    if engine not in _readers:
        if engine == "easyocr":
            import easyocr  # imported lazily so the app starts without it
            _readers[engine] = easyocr.Reader(["en"], gpu=False, verbose=False)
        elif engine == "paddleocr":
            from paddleocr import PaddleOCR
            # Pinned explicitly: newer PaddleOCR 3.x releases default to a newer model, and the
            # default oneDNN (MKL-DNN) CPU path raises NotImplementedError on some setups.
            _readers[engine] = PaddleOCR(lang="en", ocr_version="PP-OCRv5", device="cpu",
                                         enable_mkldnn=False, use_doc_orientation_classify=False,
                                         use_doc_unwarping=False, use_textline_orientation=False)
        else:
            raise ValueError(f"Unknown OCR engine: {engine}")
    return _readers[engine]


def read_lines(image, engine="easyocr"):
    """Runs OCR and returns OcrLine objects (text, box, confidence)."""
    reader = _get_reader(engine)
    lines = []
    if engine == "easyocr":
        for points, text, conf in reader.readtext(image, detail=1, paragraph=False):
            if text.strip():
                lines.append(OcrLine(text.strip(), _box_from_points(points), float(conf)))
    else:
        for res in reader.predict(image):
            for text, conf, poly in zip(res["rec_texts"], res["rec_scores"], res["rec_polys"]):
                if text.strip():
                    lines.append(OcrLine(text.strip(), _box_from_points(poly), float(conf)))
    return lines


def scan_image(image, engine="easyocr", source="", find_page=True):
    """Prepares the page, runs OCR and returns a Scan. Raises on OCR/setup errors."""
    if image is None:
        raise ValueError("No image to scan")
    page = prepare_page(image) if find_page else image
    lines = read_lines(page, engine)
    h, w = page.shape[:2]
    return Scan(lines=lines, engine=engine, source=source, width=w, height=h)
