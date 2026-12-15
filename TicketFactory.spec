# -*- mode: python ; coding: utf-8 -*-
# Onedir app payload. Wrapped by build_launcher.py into a single EXE that
# installs once into Documents\factory\bin and reuses that copy on later launches.

from pathlib import Path

TESSERACT_DIR = Path('vendor/Tesseract-OCR')
# Runtime dependencies of tesseract.exe (including transitive and delayed DLL imports).
# Training tools and their font/ICU libraries are not used for screenshot OCR.
TESSERACT_RUNTIME = [
    'tesseract.exe', 'libarchive-13.dll', 'libb2-1.dll', 'libbz2-1.dll',
    'libcrypto-3-x64.dll', 'libdeflate.dll', 'libexpat-1.dll', 'libgcc_s_seh-1.dll',
    'libgif-7.dll', 'libiconv-2.dll', 'libjbig-0.dll', 'libjpeg-8.dll',
    'libleptonica-6.dll', 'libLerc.dll', 'liblz4.dll', 'liblzma-5.dll',
    'libopenjp2-7.dll', 'libpng16-16.dll', 'libsharpyuv-0.dll', 'libstdc++-6.dll',
    'libtesseract-5.dll', 'libtiff-6.dll', 'libwebp-7.dll', 'libwebpmux-3.dll',
    'libwinpthread-1.dll', 'libzstd.dll', 'zlib1.dll',
]
missing_tesseract = [name for name in TESSERACT_RUNTIME if not (TESSERACT_DIR / name).is_file()]
if missing_tesseract or not (TESSERACT_DIR / 'tessdata' / 'eng.traineddata').is_file():
    raise FileNotFoundError(f'Missing Tesseract runtime files: {missing_tesseract}')
# Ship OCR under Tesseract-OCR/ only. Listing the same DLLs as top-level binaries
# doubles ~37MB in the package (libtesseract alone was packed twice).
tesseract_datas = [(str(TESSERACT_DIR / name), 'Tesseract-OCR') for name in TESSERACT_RUNTIME]
tesseract_datas += [(str(TESSERACT_DIR / 'tessdata'), 'Tesseract-OCR/tessdata')]
_TESS_NAMES = set(TESSERACT_RUNTIME)

a = Analysis(
    ['main.pyw'],
    pathex=['.'],
    binaries=[],
    datas=[
        ('myicon.ico', '.'),
        ('assets/pachinko-do-nothing.jpg', 'assets'),
        ('skins/new-look-test/main.pyw', 'skins/new-look-test'),
        ('app_info.py', '.'),
        # TFA only — never package extension/custom-field
        ('extension/tfa', 'extension/tfa'),
    ] + tesseract_datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # These are installed on the build machine and get pulled in by hooks.
    # The app does not use them, and they blow past the 50MB wiki limit.
    excludes=[
        'torch', 'torchaudio', 'torchvision',
        'sklearn', 'scipy', 'pandas', 'numpy',
        'onnx', 'onnxruntime',
        'llvmlite', 'numba',
        'transformers', 'tokenizers', 'huggingface_hub', 'hf_xet',
        'tensorflow', 'keras', 'matplotlib',
    ],
    noarchive=False,
    optimize=0,
)

# Qt's software OpenGL fallback, plus ML libraries that hooks pull in from the
# build machine. Neither is used by Ticket Factory, and both break the 50MB wiki limit.
_DROP = (
    'torch', 'sklearn', 'scipy', 'pandas', 'numpy', 'onnx', 'llvmlite', 'numba',
    'transformers', 'tokenizers', 'huggingface', 'hf_xet',
)

def _ship(entry):
    name = str(entry[0]).replace('\\', '/').lower()
    if name.endswith('opengl32sw.dll'):
        return False
    return not any(part in name for part in _DROP)

a.binaries = [entry for entry in a.binaries if _ship(entry)]
a.datas = [entry for entry in a.datas if _ship(entry)]

# Drop auto-collected root copies of the OCR DLLs (keep only Tesseract-OCR\...).
# PyInstaller moves the PE files listed in datas into binaries, so match on the
# destination folder, not only the file name.
def _root_tess_copy(entry):
    dest = str(entry[0]).replace('\\', '/')
    return '/' not in dest and dest in _TESS_NAMES

a.binaries = [b for b in a.binaries if not _root_tess_copy(b)]
a.datas = [d for d in a.datas if not _root_tess_copy(d)]

pyz = PYZ(a.pure)
splash = Splash(
    'splash.png',
    binaries=a.binaries,
    datas=a.datas,
    text_pos=(20, 70),
    text_size=14,
    text_color='white',
    text_default='Starting Ticket Factory...',
    always_on_top=True,
)

exe = EXE(
    pyz,
    a.scripts,
    splash,
    [],
    exclude_binaries=True,
    name='TicketFactory',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['myicon.ico'],
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    splash.binaries,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='TicketFactory',
)
