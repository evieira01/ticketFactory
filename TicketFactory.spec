# -*- mode: python ; coding: utf-8 -*-
# Onedir app payload. Wrapped by build_launcher.py into a single EXE that
# installs once into Documents\factory\bin and reuses that copy on later launches.

from pathlib import Path
from importlib import metadata

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata
import paddlex.utils.deps

# Ship the small English OCR models with the app so ticket creation does not
# need a network connection or a first-run download.
MODEL_DIR = Path('vendor/PaddleOCR')
MODEL_NAMES = ('PP-OCRv5_mobile_det', 'en_PP-OCRv5_mobile_rec')
for name in MODEL_NAMES:
    model = MODEL_DIR / name
    required = ('inference.json', 'inference.pdiparams', 'inference.yml')
    missing = [filename for filename in required if not (model / filename).is_file()]
    if missing:
        raise FileNotFoundError(f'Missing PaddleOCR model files in {model}: {missing}')
paddle_data = [(str(MODEL_DIR / name), f'PaddleOCR/{name}') for name in MODEL_NAMES]

# PaddleX discovers model configuration files and checks installed dependency
# versions at runtime. Include both its data and dependency metadata, as in
# PaddleOCR's PyInstaller packaging guide.
paddle_data += collect_data_files('paddlex')
dependency_names = set(paddlex.utils.deps.BASE_DEP_SPECS) | {'paddlex', 'paddleocr', 'paddlepaddle'}
dependency_keys = {name.lower().replace('_', '-') for name in dependency_names}
for dist in metadata.distributions():
    name = dist.metadata.get('Name')
    if name and name.lower().replace('_', '-') in dependency_keys:
        paddle_data += copy_metadata(name)

a = Analysis(
    ['main.pyw'],
    pathex=['.'],
    binaries=collect_dynamic_libs('paddle'),
    datas=[
        ('myicon.ico', '.'),
        ('assets/pachinko-do-nothing.jpg', 'assets'),
        ('skins/new-look-test/main.pyw', 'skins/new-look-test'),
        ('app_info.py', '.'),
    ] + paddle_data,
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
