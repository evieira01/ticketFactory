"""Read the game ID timestamp from the top of a screenshot using PaddleOCR."""

from datetime import datetime
import logging
import os
from pathlib import Path
import re
import sys
import threading

from PIL import Image, ImageOps

logger = logging.getLogger(__name__)
logger.debug("ImageRecognition module loaded")

# Keep the same tolerant timestamp matching used by the previous OCR reader.
ID_TIME_RE = re.compile(
    r"(?<![A-Za-z0-9])[Il1|i][D0O]\s*[:\-]?\s*(\d{1,2})\s*[:.;]\s*(\d{2})\s*[:.;]\s*(\d{2})(?!\d)"
)
ANY_TIME_RE = re.compile(r"(?<!\d)(\d{1,2}):(\d{2}):(\d{2})(?!\d)")

_DETECTION_MODEL = "PP-OCRv5_mobile_det"
_RECOGNITION_MODEL = "en_PP-OCRv5_mobile_rec"
_ocr = None
# Paddle's predictor is shared between jobs; serialize initialization and use.
_ocr_lock = threading.Lock()


def _model_root():
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "PaddleOCR"
    return Path(__file__).resolve().parent / "vendor" / "PaddleOCR"


def _get_ocr():
    """Load the packaged models on first use, without downloading at runtime."""
    global _ocr
    if _ocr is None:
        root = _model_root()
        detection = root / _DETECTION_MODEL
        recognition = root / _RECOGNITION_MODEL
        if not detection.is_dir() or not recognition.is_dir():
            raise FileNotFoundError(f"PaddleOCR model files are missing from {root}")

        # This check is unnecessary with explicit local model paths.
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        from paddleocr import PaddleOCR

        _ocr = PaddleOCR(
            text_detection_model_name=_DETECTION_MODEL,
            text_detection_model_dir=str(detection),
            text_recognition_model_name=_RECOGNITION_MODEL,
            text_recognition_model_dir=str(recognition),
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            device="cpu",
        )
        logger.info("PaddleOCR initialized with local models")
    return _ocr


def read_top_text(image_path, fraction=0.20):
    """Read the same top-of-image area and preprocessing as before."""
    import numpy as np

    logger.debug("Reading top text from %s", image_path)
    with Image.open(image_path) as image:
        width, height = image.size
        top = image.crop((0, 0, width, max(1, int(height * fraction))))
        top = ImageOps.grayscale(top)
        top = top.resize((top.width * 3, top.height * 3), Image.Resampling.LANCZOS)
        pixels = np.asarray(top.convert("RGB"))

    with _ocr_lock:
        results = _get_ocr().predict(pixels)
        # Paddle may split "ID" and the timestamp into separate text boxes.
        lines = [str(text) for result in results for text in result.get("rec_texts", [])]
    return "\n".join(lines).strip()


def extract_id_times(text):
    return [f"{h}:{m}:{s}" for h, m, s in ID_TIME_RE.findall(text)]


def get_file_system_times(image_path):
    try:
        file_stats = os.stat(image_path)
        # On Windows st_ctime is creation time; preserve the existing date behavior.
        creation_time = getattr(file_stats, "st_birthtime", file_stats.st_ctime)
        return datetime.fromtimestamp(creation_time).strftime("%Y-%m-%d")
    except OSError:
        logger.exception("Could not read screenshot creation time: %s", image_path)
        return -1


def run(path):
    try:
        text = read_top_text(path)
    except Exception:
        logger.exception("PaddleOCR failed for %s", path)
        return None
    times = extract_id_times(text)
    if times:
        timestamp = f"{get_file_system_times(path)} {times[0]} UTC"
        logger.debug("Finished extracting timestamp: %s", timestamp)
        return timestamp

    logger.warning("Nothing matched with the ID marker")
    return None


def inspect(path: str) -> dict:
    """Debug helper: raw OCR text + parsed times (for Settings → Paddle Timecheck)."""
    info = {
        "path": str(path),
        "file_date": get_file_system_times(path),
        "raw_text": "",
        "id_times": [],
        "any_times": [],
        "result": None,
        "error": None,
    }
    try:
        text = read_top_text(path)
    except Exception as exc:  # noqa: BLE001
        logger.exception("PaddleOCR inspect failed for %s", path)
        info["error"] = str(exc)
        return info

    info["raw_text"] = text or ""
    info["id_times"] = extract_id_times(text)
    info["any_times"] = [f"{h}:{m}:{s}" for h, m, s in ANY_TIME_RE.findall(text or "")]
    if info["id_times"]:
        info["result"] = f"{info['file_date']} {info['id_times'][0]} UTC"
    return info
