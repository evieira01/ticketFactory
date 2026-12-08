from PIL import Image, ImageOps
import pytesseract
import re
import sys
import os
import zipfile
from datetime import datetime
import logging
import shutil

logger = logging.getLogger(__name__)
logger.debug("ImageRecognition module loaded")

def resource_path(rel):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)

def factory_dir():
    root = os.environ.get("TICKET_FACTORY_DIR")
    if root:
        return root
    return os.path.join(os.path.expanduser("~"), "Documents", "factory")


def _extract_tesseract_zip(zip_path, dest):
    root = os.path.normpath(dest)
    os.makedirs(root, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        for info in archive.infolist():
            name = info.filename.replace("\\", "/").lstrip("/")
            if not name or ".." in name.split("/"):
                continue
            target = os.path.normpath(os.path.join(root, *name.split("/")))
            if target != root and not target.startswith(root + os.sep):
                continue
            if info.is_dir() or name.endswith("/"):
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with archive.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def _unpack_tesseract_zip():
    """Wiki ships OCR as its own file because attachments cannot exceed 50MB."""
    home = os.path.join(factory_dir(), "Tesseract-OCR")
    exe = os.path.join(home, "tesseract.exe")
    if os.path.isfile(exe):
        return exe
    folders = [factory_dir(), os.path.dirname(os.path.abspath(sys.executable))]
    if sys.argv and sys.argv[0]:
        folders.append(os.path.dirname(os.path.abspath(sys.argv[0])))
    seen = set()
    for folder in folders:
        if not folder or folder in seen:
            continue
        seen.add(folder)
        zip_path = os.path.join(folder, "Tesseract-OCR.zip")
        if not os.path.isfile(zip_path):
            continue
        try:
            _extract_tesseract_zip(zip_path, home)
        except Exception:
            logger.exception("Could not unpack %s", zip_path)
            continue
        if os.path.isfile(exe):
            logger.info("Unpacked Tesseract from %s", zip_path)
            return exe
    return None


def find_tesseract():
    unpacked = _unpack_tesseract_zip()
    candidates = [
        resource_path(os.path.join("Tesseract-OCR", "tesseract.exe")),         # bundled in the exe
        resource_path(os.path.join("vendor", "Tesseract-OCR", "tesseract.exe")),  # running from source
        unpacked,
        os.path.join(factory_dir(), "Tesseract-OCR", "tesseract.exe"),
        os.environ.get("TESSERACT_CMD"),
        shutil.which("tesseract"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Programs\Tesseract-OCR\tesseract.exe"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None

_tess = find_tesseract()
if _tess:
    pytesseract.pytesseract.tesseract_cmd = _tess
    # Tesseract 5 expects TESSDATA_PREFIX to point at the tessdata folder itself
    tessdata = os.path.join(os.path.dirname(_tess), "tessdata")
    if os.path.isdir(tessdata):
        os.environ["TESSDATA_PREFIX"] = tessdata
    logger.info("Using Tesseract at %s", _tess)
else:
    logger.error("Tesseract not found (not bundled and not installed)")


# Tolerant: first char I/1/l/|/i, second D/0/O, optional junk/space, then a time with : or . separators
ID_TIME_RE = re.compile(
    r"(?<![A-Za-z0-9])[Il1|i][D0O]\s*[:\-]?\s*(\d{1,2})\s*[:.;]\s*(\d{2})\s*[:.;]\s*(\d{2})(?!\d)"
)
# Fallback: any HH:MM:SS
ANY_TIME_RE = re.compile(r"(?<!\d)(\d{1,2}):(\d{2}):(\d{2})(?!\d)")


def read_top_text(image_path, fraction=0.20, lang="eng", psm=6):
    logger.debug(f"Reading top text from {image_path}")
    img = Image.open(image_path)
    width, height = img.size
    top = img.crop((0, 0, width, int(height * fraction)))
    top = ImageOps.grayscale(top)
    top = top.resize((top.width * 3, top.height * 3), Image.LANCZOS)
    return pytesseract.image_to_string(top, lang=lang, config=f"--psm {psm}").strip()


def extract_id_times(text):
    logger.debug(f"Extracting text")
    return [f"{h}:{m}:{s}" for h, m, s in ID_TIME_RE.findall(text)]

def get_file_system_times(image_path):
    try:
        # Get structural file statistics
        file_stats = os.stat(image_path)
        
        # Format the modification time (Last time the file was edited or saved)
        modification_time = datetime.fromtimestamp(file_stats.st_mtime)
        
        # Get creation time (Behavior varies by Operating System)
        # Windows: st_ctime is creation time. 
        # Mac/Linux: st_birthtime is creation time (if supported).
        if hasattr(file_stats, 'st_birthtime'):
            creation_time = datetime.fromtimestamp(file_stats.st_birthtime)
        else:
            creation_time = datetime.fromtimestamp(file_stats.st_ctime)
        return creation_time.strftime('%Y-%m-%d')
        
    except FileNotFoundError:
        logger.error("The specified file could not be found.")
        return -1
    except Exception as e:
        logging.error(f"Error reading file attributes: {e}")
        return -1

def run(path):
    for psm in (6, 11, 4, 3):
        try:
            text = read_top_text(path, psm=psm)
        except Exception:
            logger.exception("OCR failed for %s (psm=%s)", path, psm)
            return None
        times = extract_id_times(text)
        if times:
            timestamp = f"{get_file_system_times(path)} {times[0]} UTC"
            logger.debug("Finished extracting timestamp, final string is %s", timestamp)
            print("finished")
            return timestamp

    logger.warning("Nothing matched with the ID marker")
    return None