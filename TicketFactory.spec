# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

# Onedir app payload. Wrapped by build_launcher.py into a single EXE that
# installs once into Documents\factory\bin and reuses that copy on later launches.
#
# Tesseract is not inside this payload. Confluence attachments are limited to
# 50MB, and libtesseract alone does not fit beside the app. build_launcher.py
# writes dist/Tesseract-OCR.zip as the second wiki file. The app unpacks that
# zip into Documents\factory\Tesseract-OCR when screenshot OCR is needed.

a = Analysis(
    ['main.pyw'],
    pathex=['.'],
    binaries=[],
    datas=[
        ('myicon.ico', '.'),
        ('assets/pachinko-do-nothing.jpg', 'assets'),
        ('skins/new-look-test/main.pyw', 'skins/new-look-test'),
        ('app_info.py', '.'),
    ],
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
