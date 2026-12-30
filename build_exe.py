"""Build script to package Naturalyn Labs ELN into dist/LabELN/LabELN.exe.

Uses PyInstaller (onedir mode for fast startup & low RAM overhead) and
automatically compiles the Inno Setup installer (installer.iss) if Inno Setup 6
is installed on the build machine.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSETS_DIR = ROOT / "assets"
ICON_PATH = ASSETS_DIR / "labeln.ico"


def generate_icon() -> None:
    """Create a crisp navy/teal multi-size Windows .ico file."""
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    if ICON_PATH.exists():
        return
    try:
        from PIL import Image, ImageDraw

        size = 256
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle([8, 8, size - 8, size - 8], radius=48, fill=(15, 41, 66, 255))
        draw.polygon(
            [(100, 62), (156, 62), (156, 108), (202, 194), (54, 194), (100, 108)],
            fill=(13, 110, 110, 255),
        )
        draw.rectangle([90, 50, 166, 70], fill=(230, 244, 243, 255))
        draw.polygon([(74, 174), (182, 174), (196, 194), (60, 194)], fill=(230, 244, 243, 255))
        img.save(ICON_PATH, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        print(f"[build] Generated icon: {ICON_PATH}")
    except Exception as exc:
        print(f"[build] Skipping icon generation: {exc}")


def run_pyinstaller() -> Path:
    sep = ";" if sys.platform.startswith("win") else ":"
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name", "LabELN",
        "--add-data", f"{ROOT / 'static'}{sep}static",
        "--hidden-import", "uvicorn.logging",
        "--hidden-import", "uvicorn.loops",
        "--hidden-import", "uvicorn.loops.auto",
        "--hidden-import", "uvicorn.protocols",
        "--hidden-import", "uvicorn.protocols.http",
        "--hidden-import", "uvicorn.protocols.http.auto",
        "--hidden-import", "uvicorn.lifespan",
        "--hidden-import", "uvicorn.lifespan.on",
        "--hidden-import", "pystray._win32",
        "--hidden-import", "app.services.pdf_export",
        "--hidden-import", "app.services.win_clipboard",
        "--hidden-import", "PIL.Image",
        "--hidden-import", "PIL.ImageDraw",
        "--hidden-import", "PIL.ImageGrab",
        "--hidden-import", "PIL.ImageChops",
        "--hidden-import", "reportlab",
        "--hidden-import", "reportlab.platypus",
        "--hidden-import", "reportlab.graphics.shapes",
        "--hidden-import", "reportlab.lib.pagesizes",
        "--hidden-import", "reportlab.lib.styles",
        "--hidden-import", "reportlab.lib.units",
        "--hidden-import", "pypdf",
        "--exclude-module", "tkinter",
        "--exclude-module", "matplotlib",
        "--exclude-module", "pandas",
        "--exclude-module", "numpy",
        "--exclude-module", "scipy",
        "--exclude-module", "cv2",
        "--exclude-module", "rdkit",
        "--exclude-module", "streamlit",
        "--exclude-module", "pyarrow",
    ]
    if ICON_PATH.exists():
        cmd.extend(["--icon", str(ICON_PATH)])
    cmd.append(str(ROOT / "launcher.py"))

    print("[build] Running PyInstaller...")
    subprocess.run(cmd, cwd=str(ROOT), check=True)
    exe_path = ROOT / "dist" / "LabELN" / "LabELN.exe"
    print(f"[build] Built executable: {exe_path}")
    return exe_path


def run_inno_setup() -> None:
    candidates = [
        shutil.which("ISCC"),
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
        str(Path.home() / "AppData" / "Local" / "Programs" / "Inno Setup 6" / "ISCC.exe"),
    ]
    iscc = next((c for c in candidates if c and Path(c).exists()), None)
    if not iscc:
        print("[build] Inno Setup 6 not found. To build the installer .exe, install Inno Setup 6 and run:")
        print(f"        ISCC.exe \"{ROOT / 'installer.iss'}\"")
        return
    print(f"[build] Compiling installer with {iscc}...")
    subprocess.run([iscc, str(ROOT / "installer.iss")], cwd=str(ROOT), check=True)
    print(f"[build] Installer written to {ROOT / 'dist_installer'}")


def main() -> None:
    generate_icon()
    exe_path = run_pyinstaller()
    # Ensure runtime folder layout exists beside built exe
    dist_root = exe_path.parent
    (dist_root / "data" / "attachments").mkdir(parents=True, exist_ok=True)
    (dist_root / "exports").mkdir(parents=True, exist_ok=True)
    run_inno_setup()


if __name__ == "__main__":
    main()
