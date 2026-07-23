# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller 打包配置 - Serial Tool 单目录版 (onedir)

打包命令：
    pyinstaller SerialTool_onedir.spec --clean --noconfirm

输出：
    dist/SerialTool/SerialTool.exe   (单目录，所有依赖平铺)
    dist/SerialTool/*.dll            (Qt / Python 运行时)
    dist/SerialTool/_internal/...    (资源)

为何有这个版本：
    单文件 (onefile) 模式启动时需要把内嵌依赖解压到 %TEMP%\_MEIxxxxx\，
    再从临时目录加载大量未知 DLL —— 这种行为会被企业级 AV
    （亚信 OfficeScan / 火绒 / 卡巴斯基 / Symantec 等）识别为可疑，
    触发拦截后通常表现为 "Windows 无法访问指定设备、路径或文件"。
    单目录模式所有 DLL 在 dist/SerialTool/ 平铺展开，启动不经 %TEMP%，
    误报率大幅降低。

另外：
    - upx=False：UPX 壳本身是 AV 重点关注目标，关闭能再降一档误报
    - console=False：窗口应用，无控制台
"""
from PyInstaller.utils.hooks import collect_submodules, collect_all

block_cipher = None

# 收集 pyserial 的全部子模块、数据与二进制（最可靠的方式）
serial_datas, serial_binaries, serial_hidden = collect_all('serial')

datas = [
    ('styles/apple.qss', 'styles'),
    ('assets/serial.ico', 'assets'),
    # 固件烧录工具，onedir 模式下释放到 dist/SerialTool/tools/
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

# —— 关键差异：onedir 模式 EXE 只打主程序，依赖由后续 COLLECT 平铺 ——
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='SerialTool',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='assets/serial.ico',
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='SerialTool',
)
