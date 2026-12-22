# PyInstaller recipe for both systems.  Build with:
#   macOS    bash packaging/build_mac.sh
#   Windows  powershell packaging\build_windows.ps1
import os
import re
import sys

ROOT = os.path.dirname(SPECPATH)
MAC = sys.platform == 'darwin'
VERSION = re.search(r"APP_VERSION\s*=\s*'([^']+)'", open(os.path.join(ROOT, 'app.py'), encoding='utf-8').read())[1]
COPYRIGHT = 'Copyright 2026 Sephonia Studios'

version_file = None
if not MAC:
    from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                     VarFileInfo, VarStruct, VSVersionInfo)
    four = tuple(int(n) for n in VERSION.split('.')) + (0,)
    version_file = VSVersionInfo(
        ffi=FixedFileInfo(filevers=four, prodvers=four),
        kids=[StringFileInfo([StringTable('040904B0', [StringStruct(k, v) for k, v in {
                  'CompanyName': 'Sephonia Studios', 'FileDescription': 'Logger', 'FileVersion': VERSION,
                  'InternalName': 'Logger', 'LegalCopyright': COPYRIGHT, 'OriginalFilename': 'Logger.exe',
                  'ProductName': 'Logger', 'ProductVersion': VERSION}.items()])]),
              VarFileInfo([VarStruct('Translation', [0x409, 1200])])])

a = Analysis(
    [os.path.join(ROOT, 'desktop.py')],
    pathex=[ROOT],
    # Only these folders: a database can never be swept into the build.
    datas=[(os.path.join(ROOT, 'templates'), 'templates'), (os.path.join(ROOT, 'static'), 'static')],
    hiddenimports=['app', 'demo', 'integrations.apple_calendar', 'integrations.credit_card'],
    excludes=['tkinter', 'PIL', 'numpy', 'openpyxl', 'pytest', 'setuptools', 'pip', 'IPython', 'PyQt5', 'PyQt6',
              'PySide6', 'gi', 'cefpython3', 'pydoc', 'lib2to3', 'test'],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name='Logger', console=False, upx=False,
    icon=os.path.join(SPECPATH, 'icon.icns' if MAC else 'icon.ico'),
    version=version_file, target_arch=os.environ.get('LOGGER_ARCH') if MAC else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name='Logger', upx=False)
if MAC:
    BUNDLE(
        coll, name='Logger.app', icon=os.path.join(SPECPATH, 'icon.icns'),
        bundle_identifier='com.sephoniastudios.logger', version=VERSION,
        info_plist={
            'CFBundleDisplayName': 'Logger', 'CFBundleVersion': VERSION,
            'LSMinimumSystemVersion': '13.0', 'LSApplicationCategoryType': 'public.app-category.lifestyle',
            'NSHumanReadableCopyright': COPYRIGHT, 'NSHighResolutionCapable': True,
            # The page is served by the app itself, on this computer only.
            'NSAppTransportSecurity': {'NSAllowsLocalNetworking': True},
        },
    )
