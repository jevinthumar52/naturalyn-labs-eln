"""Desktop system-tray launcher for Naturalyn Labs ELN (LabELN.exe).

Starts the FastAPI + Uvicorn server bound to 0.0.0.0:8765 on a background
thread, opens the browser automatically, shows the office Wi-Fi URL, and
provides a lightweight Windows system tray menu.
"""

from __future__ import annotations

import gc
import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from app import config
from app.db import init_db
from app.main import app as fastapi_app
from app.services.network import get_all_lan_urls, get_lan_ipv4


def _copy_to_clipboard(text: str) -> None:
    try:
        if sys.platform.startswith("win"):
            subprocess.run(["clip"], input=text.encode("utf-16le"), check=False)
        else:
            print(f"Wi-Fi URL: {text}")
    except OSError:
        pass


def _open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform.startswith("win"):
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def _build_tray_icon_image():
    """Load the NaturaLyn Labs molecule mark on a crisp rounded tile for the tray icon."""
    from PIL import Image, ImageDraw

    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([2, 2, size - 2, size - 2], radius=16, fill=(246, 250, 245, 255), outline=(75, 153, 28, 255), width=2)
    mark_path = config.STATIC_DIR / "img" / "naturalyn-mark.png"
    if mark_path.exists():
        mark = Image.open(mark_path).convert("RGBA")
        mark.thumbnail((size - 12, size - 12), Image.LANCZOS)
        img.paste(mark, ((size - mark.width) // 2, (size - mark.height) // 2), mark)
    else:
        draw.polygon([(25, 16), (39, 16), (39, 27), (50, 48), (14, 48), (25, 27)], fill=(75, 153, 28, 255))
    return img


def _wait_for_server(port: int, timeout: float = 8.0) -> None:
    import socket

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return
        except OSError:
            time.sleep(0.15)


def main() -> None:
    config.ensure_dirs()

    # PyInstaller --windowed sets sys.stdout/sys.stderr to None; redirect safely
    # so print() and Uvicorn logging never crash with AttributeError('isatty').
    if sys.stdout is None or sys.stderr is None:
        log_path = config.DATA_DIR / "server.log"
        try:
            log_file = open(log_path, "a", encoding="utf-8", buffering=1)
        except OSError:
            import io
            log_file = io.StringIO()
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file

    init_db()

    lan_ip = get_lan_ipv4()
    urls = get_all_lan_urls(config.PORT)
    primary_wifi_url = urls[0]
    local_url = f"http://127.0.0.1:{config.PORT}"

    print("=" * 64)
    print(f"  {config.APP_NAME} v{config.APP_VERSION}")
    print("-" * 64)
    print(f"  Host PC URL   : {local_url}")
    print(f"  Office Wi-Fi  : {primary_wifi_url}")
    for extra in urls[1:]:
        print(f"  Alt LAN URL   : {extra}")
    print(f"  Database      : {config.DB_PATH}")
    print(f"  Attachments   : {config.ATTACHMENTS_DIR}")
    print(f"  Exports       : {config.EXPORTS_DIR}")
    print("=" * 64)
    print("  Share the Office Wi-Fi URL with 2-3 chemists on the same network.")
    print("  Close from the system tray icon (or press Ctrl+C).")

    uv_config = uvicorn.Config(
        fastapi_app,
        host=config.HOST,
        port=config.PORT,
        workers=1,
        log_level="warning",
        access_log=False,
        log_config=None if getattr(sys, "frozen", False) else uvicorn.config.LOGGING_CONFIG,
    )
    server = uvicorn.Server(uv_config)

    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    _wait_for_server(config.PORT)

    # Free any startup garbage before opening browser
    gc.collect()

    if os.environ.get("LAB_ELN_NO_BROWSER") != "1":
        threading.Timer(0.25, lambda: webbrowser.open(local_url)).start()

    # Try launching Windows system tray icon
    if os.environ.get("LAB_ELN_NO_TRAY") == "1":
        try:
            while server_thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            server.should_exit = True
        return

    try:
        import pystray

        def on_open(icon, item):
            webbrowser.open(local_url)

        def on_copy_url(icon, item):
            _copy_to_clipboard(primary_wifi_url)
            try:
                icon.notify(f"Copied: {primary_wifi_url}", config.APP_NAME)
            except Exception:
                pass

        def on_open_data(icon, item):
            _open_folder(config.DATA_DIR)

        def on_open_exports(icon, item):
            _open_folder(config.EXPORTS_DIR)

        def on_quit(icon, item):
            server.should_exit = True
            icon.stop()

        icon_img = _build_tray_icon_image()
        menu = pystray.Menu(
            pystray.MenuItem(f"Open {config.APP_NAME}", on_open, default=True),
            pystray.MenuItem(f"Copy Wi-Fi URL ({primary_wifi_url})", on_copy_url),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Open Data Folder", on_open_data),
            pystray.MenuItem("Open Exports Folder", on_open_exports),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit LabELN", on_quit),
        )
        tray = pystray.Icon(
            "NaturalynLabELN",
            icon_img,
            f"{config.APP_NAME} ({lan_ip}:{config.PORT})",
            menu,
        )
        tray.run()
    except Exception:
        # Graceful console fallback when no tray environment is available
        try:
            while server_thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            server.should_exit = True


if __name__ == "__main__":
    main()
