# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [('icon.ico', '.')]
binaries = []
hiddenimports = ['pycaw.pycaw', 'comtypes.client', 'PyQt6.sip', 'PyQt6.QtMultimedia']

for pkg in ('cv2', 'mediapipe'):
    tmp_ret = collect_all(pkg)
    datas += tmp_ret[0]
    binaries += tmp_ret[1]
    hiddenimports += tmp_ret[2]

EXCLUDES = [
    'PySide6', 'PySide2', 'PyQt5', 'shiboken6',
    'tkinter', '_tkinter', 'customtkinter',
    'matplotlib', 'scipy', 'pandas', 'sklearn', 'catboost',
    'jax', 'jaxlib', 'keras', 'tensorflow', 'opt_einsum',
    'IPython', 'ipykernel', 'jupyter', 'jupyter_client', 'jupyter_core',
    'jedi', 'parso', 'zmq', 'tornado', 'prompt_toolkit',
    'plotly', 'pyarrow', 'openpyxl', 'docx', 'pygame',
    'vosk', 'sounddevice', 'PIL', 'pyautogui', 'pyscreeze',
    'pytest', 'unittest',
]

block_cipher = None


a = Analysis(
    ['qt_hud_app.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='GestureHUD',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='GestureHUD',
)
