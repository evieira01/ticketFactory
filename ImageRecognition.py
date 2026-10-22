from PIL import Image, ImageOps
import pytesseract
import re
import sys
import os
from datetime import datetime
import logging

logger = logging.getLogger(__name__)
logger.debug("ImageRecognition module loaded")

pytesseract.pytesseract.tesseract_cmd = os.path.join(
    os.environ["USERPROFILE"],
    r"AppData\Local\Programs\Tesseract-OCR\tesseract.exe"
)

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
        text = read_top_text(path, psm=psm)
        times = extract_id_times(text)

        if times:
            formatted_time = times[0]
            timestamp = f"{get_file_system_times(path)} {formatted_time} UTC"
            logger.debug(
                f"Finished extracting timestamp, final string is {timestamp}"
            )
            return timestamp

    logger.warning("Nothing matched with the ID marker")
    return None