from PIL import Image, ImageOps
import pytesseract
import re
import sys
import os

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


def read_top_text(image_path, fraction=0.30, lang="eng", psm=6):
    img = Image.open(image_path)
    width, height = img.size
    top = img.crop((0, 0, width, int(height * fraction)))
    top = ImageOps.grayscale(top)
    top = top.resize((top.width * 3, top.height * 3), Image.LANCZOS)
    return pytesseract.image_to_string(top, lang=lang, config=f"--psm {psm}").strip()


def extract_id_times(text):
    return [f"{h}:{m}:{s}" for h, m, s in ID_TIME_RE.findall(text)]


if __name__ == "__main__":
    path = sys.argv[1]

    for psm in (6, 11, 4, 3):
        text = read_top_text(path, psm=psm)

        times = extract_id_times(text)
        if times:
            print("ID times:", times)
            break
    else:
        # Nothing matched with the ID marker: show any times at all
        print("No ID match. Any times found:",
              [f"{h}:{m}:{s}" for h, m, s in ANY_TIME_RE.findall(text)])