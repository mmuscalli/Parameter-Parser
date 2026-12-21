# PyInstaller recipe for the desktop app. Build with packaging/build_macos.sh
# (or: pyinstaller packaging/parameter_extractor.spec from the repo root).
#
# Produces dist/RUMMAGED.app on macOS, or dist/RUMMAGED/ with RUMMAGED.exe (the window) and rummaged-cli.exe (the
# command line, and --self-check) on Windows (packaging/build_windows.ps1). PyInstaller doesn't cross-compile: build
# each platform's app on that platform.
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT / "src"))
from parameter_extractor import __version__  # noqa: E402

# Developer build (build_macos.sh --dev): a separate app that also has the developer-only handoff mode
# (answering model steps in Claude Code; dev_features.py). The PUBLIC build leaves handoff.py out and
# has no DEV_BUILD marker, so that mode can't be switched on in it.
DEV = os.environ.get("PE_DEV_BUILD") == "1"
WINDOWS = sys.platform == "win32"
APP_NAME = "RUMMAGED Dev" if DEV else "RUMMAGED"   # was "Parameter Extractor" (bundle id and data folder unchanged)
BUNDLE_ID = "io.github.parameter-extractor" + (".dev" if DEV else "")   # placeholder -- set before a signed release
datas = collect_data_files("parameter_extractor")
if DEV:
    marker = ROOT / "build" / "dev_marker" / "DEV_BUILD"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("developer build: handoff mode available\n")
    datas.append((str(marker), "parameter_extractor"))

ANALYSIS = dict(
    pathex=[str(ROOT / "src")],
    # prompts/*.md, schemas/*.json, gui/resources/*.png
    datas=datas,
    # imported lazily inside functions, so make sure they're bundled
    hiddenimports=["parameter_extractor.diagnostics", "pdfplumber", "pypdfium2", "anthropic",
                   "requests", "certifi", "keyring", "parameter_extractor.ingestion.table_ocr"]
                  # macOS text recognition on table images (ingestion/table_ocr.py)
                  + (["objc", "Foundation", "Quartz", "Vision"] if sys.platform == "darwin" else [])
                  # the Windows Credential Manager backend of keyring; Windows text recognition (windows_ocr.py)
                  + (["keyring.backends.Windows", "parameter_extractor.ingestion.windows_ocr", "winrt.runtime",
                      "winrt.system", "winrt.windows.foundation", "winrt.windows.foundation.collections",
                      "winrt.windows.globalization", "winrt.windows.graphics.imaging", "winrt.windows.media.ocr",
                      "winrt.windows.storage.streams"] if WINDOWS else [])
                  + (["parameter_extractor.handoff"] if DEV else []),
    # numpy is needed (digitizer automation); pandas/matplotlib are not
    excludes=["tkinter", "matplotlib", "pandas", "IPython", "pytest",
              "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtSql",
              "PySide6.QtOpenGL", "PySide6.QtDBus", "PySide6.QtTest"]
             + ([] if DEV else ["parameter_extractor.handoff"]),     # public build: no developer handoff
    noarchive=False,
)
a = Analysis([str(ROOT / "packaging" / "launch_gui.py")], **ANALYSIS)
pyz = PYZ(a.pure)

# an Intel build (packaging/build_macos.sh --arch x86_64): every binary must be x86_64, so a wrong wheel stops the
# build instead of the app; the default build is the machine's own (arm64)
TARGET_ARCH = os.environ.get("PE_TARGET_ARCH") or None
# a Developer ID certificate (build_macos.sh finds it; its SHA-1): every binary and the bundle signed with the
# hardened runtime and a timestamp, as notarization requires; none -> ad-hoc, re-signed locally by the script
SIGN = os.environ.get("PE_SIGN_IDENTITY") or None
ENTITLEMENTS = os.environ.get("PE_ENTITLEMENTS") or None
# Windows: Python's UTF-8 mode, so text files are read and written as UTF-8 whatever the system's code page
# (open() without an encoding would use cp1252 and garble 'µM', '°C', ...)
OPTIONS = [("X utf8", None, "OPTION")] if WINDOWS else []


def version_info():
    """The Windows version resource (the exe's Properties > Details)."""
    from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                     VarFileInfo, VarStruct, VSVersionInfo)
    numbers = tuple((list(map(int, __version__.split("."))) + [0, 0, 0, 0])[:4])
    strings = [StringStruct("CompanyName", "RUMMAGED"), StringStruct("FileDescription", APP_NAME),
               StringStruct("FileVersion", __version__), StringStruct("ProductName", APP_NAME),
               StringStruct("ProductVersion", __version__), StringStruct("OriginalFilename", f"{APP_NAME}.exe")]
    return VSVersionInfo(ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
                         kids=[StringFileInfo([StringTable("040904B0", strings)]),
                               VarFileInfo([VarStruct("Translation", [0x0409, 1200])])])


exe = EXE(
    pyz, a.scripts, OPTIONS,
    exclude_binaries=True,
    target_arch=TARGET_ARCH,
    codesign_identity=SIGN,
    entitlements_file=ENTITLEMENTS,
    name=APP_NAME,
    console=False,            # GUI app: no terminal window on Windows
    icon=str(ROOT / "packaging" / "icons" / ("app.ico" if WINDOWS else "app.icns")),
    version=version_info() if WINDOWS else None,
)
parts = [exe, a.binaries, a.datas]
if WINDOWS:
    # the command line beside the window (a window app has no console to print to): rummaged-cli.exe --self-check
    c = Analysis([str(ROOT / "packaging" / "launch_cli.py")], **ANALYSIS)
    cli = EXE(PYZ(c.pure), c.scripts, OPTIONS, exclude_binaries=True, name="rummaged-cli", console=True,
              icon=str(ROOT / "packaging" / "icons" / "app.ico"), version=version_info())
    parts += [cli, c.binaries, c.datas]
coll = COLLECT(*parts, name=APP_NAME)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon=str(ROOT / "packaging" / "icons" / "app.icns"),
        bundle_identifier=BUNDLE_ID,
        version=__version__,
        info_plist={
            "CFBundleDisplayName": APP_NAME,
            "CFBundleShortVersionString": __version__,
            "NSHighResolutionCapable": True,
            # the oldest macOS the bundle runs on: PySide6 6.11's own binaries are built for 15.0 (their wheels say
            # 13, the files' LC_BUILD_VERSION says 15), on both processors
            "LSMinimumSystemVersion": "15.0",
            "NSRequiresAquaSystemAppearance": False,   # follow light/dark mode
            "CFBundleDocumentTypes": [{               # lets users drop PDFs on the Dock icon later
                "CFBundleTypeName": "PDF document",
                "CFBundleTypeRole": "Viewer",
                "LSItemContentTypes": ["com.adobe.pdf"],
            }, {                                      # a shared data pack: double-click imports it (pack_sharing.py)
                "CFBundleTypeName": "RUMMAGED data pack",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Owner",
                "LSItemContentTypes": ["org.rummaged.datapack"],
                "CFBundleTypeIconFile": "app.icns",
            }, {                                      # a shared flag profile: double-click imports it (flag_sharing.py)
                "CFBundleTypeName": "RUMMAGED flag profile",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Owner",
                "LSItemContentTypes": ["org.rummaged.flagprofile"],
                "CFBundleTypeIconFile": "app.icns",
            }],
            "UTExportedTypeDeclarations": [{
                "UTTypeIdentifier": "org.rummaged.datapack",
                "UTTypeDescription": "RUMMAGED data pack",
                "UTTypeConformsTo": ["public.data", "public.zip-archive"],
                "UTTypeTagSpecification": {"public.filename-extension": ["rummagedpack"]},
            }, {
                "UTTypeIdentifier": "org.rummaged.flagprofile",
                "UTTypeDescription": "RUMMAGED flag profile",
                "UTTypeConformsTo": ["public.data", "public.json"],
                "UTTypeTagSpecification": {"public.filename-extension": ["rummagedflags"]},
            }],
        },
    )
