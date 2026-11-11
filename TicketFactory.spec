# -*- mode: python ; coding: utf-8 -*-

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
tesseract_data = [(str(TESSERACT_DIR / name), 'Tesseract-OCR') for name in TESSERACT_RUNTIME]
tesseract_data += [(str(TESSERACT_DIR / 'tessdata'), 'Tesseract-OCR/tessdata'),
                   (str(TESSERACT_DIR / 'doc'), 'Tesseract-OCR/doc')]

a = Analysis(
    ['main.pyw'],
    pathex=['.'],
    binaries=[],
    datas=[('myicon.ico', '.'), ('assets/pachinko-do-nothing.jpg', 'assets')] + tesseract_data,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
splash = Splash(
    'splash.png',
    binaries=a.binaries,
    datas=a.datas,
    text_pos=(20, 70),        # room for the loading status and table-update line
    text_size=14,
    text_color='white',
    text_default='Unpacking files...',
    always_on_top=True,
)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    splash,
    splash.binaries,
    [],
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
