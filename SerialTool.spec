# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller 打包配置 - Serial Tool 单文件版

打包命令：
    pyinstaller SerialTool.spec --clean --noconfirm

输出：
    dist/SerialTool.exe   (单文件)
"""
from PyInstaller.utils.hooks import collect_submodules, collect_all

block_cipher = None

# 收集 pyserial 的全部子模块、数据与二进制（最可靠的方式）
serial_datas, serial_binaries, serial_hidden = collect_all('serial')

datas = [
    ('styles/apple.qss', 'styles'),
    ('assets/serial.ico', 'assets'),
    # 固件烧录工具：打包进 _MEIPASS/tools，运行时若 exe 同目录
    # 存在 tools/ 则优先使用外置版本（详见 app/flash_panel.py::_tools_dir）
    ('tools/dldtool.exe', 'tools'),
    ('tools/programmer1700_dual.bin', 'tools'),
] + serial_datas

hiddenimports = list(set([
    'serial',
    'serial.tools',
    'serial.tools.list_ports',
    'serial.tools.list_ports_windows',
    'serial.serialwin32',
    'serial.win32',
] + serial_hidden + collect_submodules('serial')))

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=serial_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',
        'PyQt5',
        'PySide2',
        'PySide6',
        'matplotlib',
        'numpy',
        'pandas',
        'scipy',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='SerialTool',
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
    icon='assets/serial.ico',
)
