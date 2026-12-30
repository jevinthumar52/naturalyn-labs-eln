"""Native Windows clipboard reader tailored for ChemDraw (EMF, WMF, DIB, PNG, CDXML, CDX).

Why this exists:
When a chemist presses Ctrl+C in ChemDraw on Windows, ChemDraw places
CF_ENHMETAFILE (EMF vector), CF_METAFILEPICT (WMF), CF_DIB, and registered
ChemDraw formats (CDXML / ChemDraw Interchange Format CDX) on the clipboard.
Standard browser paste events strip EMF/WMF/CDX, so Ctrl+V in Chrome/Edge
appears to do nothing. Reading the host Windows clipboard directly captures
BOTH the crisp high-DPI reaction image AND the editable .cdxml/.cdx file!
"""

from __future__ import annotations

import ctypes
import io
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

CF_TEXT = 1
CF_BITMAP = 2
CF_METAFILEPICT = 3
CF_DIB = 8
CF_UNICODETEXT = 13
CF_ENHMETAFILE = 14
CF_DIBV5 = 17

BI_RGB = 0
DIB_RGB_COLORS = 0
MM_ANISOTROPIC = 8
WHITE_BRUSH = 0


@dataclass
class ClipboardChemResult:
    image_bytes: bytes | None = None
    image_ext: str = ".png"
    cd_bytes: bytes | None = None
    cd_ext: str | None = None  # ".cdxml" or ".cdx"
    source_format: str = ""
    error: str | None = None


def _is_windows() -> bool:
    return sys.platform.startswith("win")


def read_chemdraw_clipboard() -> ClipboardChemResult:
    """Read image preview and/or editable CDXML/CDX bytes from the Windows clipboard."""
    if not _is_windows():
        return ClipboardChemResult(error="Host clipboard reader is only supported on Windows.")

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    gdi32 = ctypes.windll.gdi32

    # Proper 64-bit argtypes/restypes (critical to avoid handle truncation on x64 Python!)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
    user32.EnumClipboardFormats.restype = wintypes.UINT
    user32.GetClipboardFormatNameW.argtypes = [wintypes.UINT, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClipboardFormatNameW.restype = ctypes.c_int
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE

    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalSize.restype = ctypes.c_size_t

    gdi32.GetEnhMetaFileHeader.argtypes = [wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p]
    gdi32.GetEnhMetaFileHeader.restype = wintypes.UINT
    gdi32.PlayEnhMetaFile.argtypes = [wintypes.HDC, wintypes.HANDLE, ctypes.c_void_p]
    gdi32.PlayEnhMetaFile.restype = wintypes.BOOL
    gdi32.PlayMetaFile.argtypes = [wintypes.HDC, wintypes.HANDLE]
    gdi32.PlayMetaFile.restype = wintypes.BOOL
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.restype = wintypes.BOOL
    gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
    ]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL
    gdi32.GetStockObject.argtypes = [ctypes.c_int]
    gdi32.GetStockObject.restype = wintypes.HGDIOBJ
    gdi32.SetMapMode.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.SetMapMode.restype = ctypes.c_int
    gdi32.SetWindowExtEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    gdi32.SetWindowExtEx.restype = wintypes.BOOL
    gdi32.SetViewportExtEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    gdi32.SetViewportExtEx.restype = wintypes.BOOL
    user32.FillRect.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.HBRUSH]
    user32.FillRect.restype = ctypes.c_int
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", wintypes.LONG), ("top", wintypes.LONG),
            ("right", wintypes.LONG), ("bottom", wintypes.LONG),
        ]

    class ENHMETAHEADER(ctypes.Structure):
        _fields_ = [
            ("iType", wintypes.DWORD),
            ("nSize", wintypes.DWORD),
            ("rclBounds", RECT),
            ("rclFrame", RECT),  # 0.01 mm units!
            ("dSignature", wintypes.DWORD),
            ("nVersion", wintypes.DWORD),
            ("nBytes", wintypes.DWORD),
            ("nRecords", wintypes.DWORD),
            ("nHandles", wintypes.WORD),
            ("sReserved", wintypes.WORD),
            ("nDescription", wintypes.DWORD),
            ("offDescription", wintypes.DWORD),
            ("nPalEntries", wintypes.DWORD),
            ("szlDeviceX", wintypes.LONG),
            ("szlDeviceY", wintypes.LONG),
            ("szlMillimetersX", wintypes.LONG),
            ("szlMillimetersY", wintypes.LONG),
        ]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class METAFILEPICT(ctypes.Structure):
        _fields_ = [
            ("mm", wintypes.LONG),
            ("xExt", wintypes.LONG),
            ("yExt", wintypes.LONG),
            ("hMF", wintypes.HANDLE),
        ]

    def _read_global_bytes(fmt: int) -> bytes | None:
        h = user32.GetClipboardData(fmt)
        if not h:
            return None
        size = kernel32.GlobalSize(h)
        if not size:
            return None
        ptr = kernel32.GlobalLock(h)
        if not ptr:
            return None
        try:
            return ctypes.string_at(ptr, size)
        finally:
            kernel32.GlobalUnlock(h)

    def _render_emf_to_png(hemf: int) -> bytes | None:
        from PIL import Image

        hdr = ENHMETAHEADER()
        hdr_size = ctypes.sizeof(hdr)
        if gdi32.GetEnhMetaFileHeader(hemf, hdr_size, ctypes.byref(hdr)) == 0:
            return None

        # Prefer rclFrame (0.01 mm units) for accurate vector aspect ratio
        fw = hdr.rclFrame.right - hdr.rclFrame.left
        fh = hdr.rclFrame.bottom - hdr.rclFrame.top
        if fw <= 0 or fh <= 0:
            fw = hdr.rclBounds.right - hdr.rclBounds.left
            fh = hdr.rclBounds.bottom - hdr.rclBounds.top
        if fw <= 0 or fh <= 0:
            fw, fh = 1000, 600

        aspect = fw / float(fh)
        # Render crisp high-DPI bitmap (up to 2000px longest side, ~300 DPI feel)
        if aspect >= 1.0:
            target_w = min(2000, max(1000, int(fw * 0.14)))
            target_h = max(120, int(round(target_w / aspect)))
        else:
            target_h = min(2000, max(1000, int(fh * 0.14)))
            target_w = max(120, int(round(target_h * aspect)))

        pad = 24
        cw = target_w + 2 * pad
        ch = target_h + 2 * pad

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = cw
        bmi.biHeight = -ch  # top-down DIB
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = BI_RGB

        screen_dc = user32.GetDC(None)
        mem_dc = gdi32.CreateCompatibleDC(screen_dc)
        bits_ptr = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(mem_dc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits_ptr), None, 0)
        old_obj = None
        try:
            if not hbmp or not bits_ptr.value:
                return None
            old_obj = gdi32.SelectObject(mem_dc, hbmp)
            full_rect = RECT(0, 0, cw, ch)
            white_brush = gdi32.GetStockObject(WHITE_BRUSH)
            user32.FillRect(mem_dc, ctypes.byref(full_rect), white_brush)

            play_rect = RECT(pad, pad, pad + target_w, pad + target_h)
            ok = gdi32.PlayEnhMetaFile(mem_dc, hemf, ctypes.byref(play_rect))
            if not ok:
                return None

            raw = ctypes.string_at(bits_ptr.value, cw * ch * 4)
            img = Image.frombuffer("RGBA", (cw, ch), raw, "raw", "BGRA", 0, 1).convert("RGB")
            img = _trim_white_border(img, padding=20)
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            return buf.getvalue()
        finally:
            if old_obj:
                gdi32.SelectObject(mem_dc, old_obj)
            if hbmp:
                gdi32.DeleteObject(hbmp)
            if mem_dc:
                gdi32.DeleteDC(mem_dc)
            if screen_dc:
                user32.ReleaseDC(None, screen_dc)

    def _render_wmf_to_png(h_mfp: int) -> bytes | None:
        from PIL import Image

        ptr = kernel32.GlobalLock(h_mfp)
        if not ptr:
            return None
        try:
            mfp = ctypes.cast(ptr, ctypes.POINTER(METAFILEPICT)).contents
            hmf = mfp.hMF
            fw = abs(mfp.xExt) or 1000
            fh = abs(mfp.yExt) or 600
        finally:
            kernel32.GlobalUnlock(h_mfp)
        if not hmf:
            return None

        aspect = fw / float(fh)
        if aspect >= 1.0:
            cw = 1600
            ch = max(160, int(round(cw / aspect)))
        else:
            ch = 1600
            cw = max(160, int(round(ch * aspect)))

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = cw
        bmi.biHeight = -ch
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = BI_RGB

        screen_dc = user32.GetDC(None)
        mem_dc = gdi32.CreateCompatibleDC(screen_dc)
        bits_ptr = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(mem_dc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits_ptr), None, 0)
        old_obj = None
        try:
            if not hbmp or not bits_ptr.value:
                return None
            old_obj = gdi32.SelectObject(mem_dc, hbmp)
            full_rect = RECT(0, 0, cw, ch)
            user32.FillRect(mem_dc, ctypes.byref(full_rect), gdi32.GetStockObject(WHITE_BRUSH))
            gdi32.SetMapMode(mem_dc, MM_ANISOTROPIC)
            gdi32.SetWindowExtEx(mem_dc, fw, fh, None)
            gdi32.SetViewportExtEx(mem_dc, cw, ch, None)
            if not gdi32.PlayMetaFile(mem_dc, hmf):
                return None
            raw = ctypes.string_at(bits_ptr.value, cw * ch * 4)
            img = Image.frombuffer("RGBA", (cw, ch), raw, "raw", "BGRA", 0, 1).convert("RGB")
            img = _trim_white_border(img, padding=20)
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            return buf.getvalue()
        finally:
            if old_obj:
                gdi32.SelectObject(mem_dc, old_obj)
            if hbmp:
                gdi32.DeleteObject(hbmp)
            if mem_dc:
                gdi32.DeleteDC(mem_dc)
            if screen_dc:
                user32.ReleaseDC(None, screen_dc)

    result = ClipboardChemResult()

    opened = False
    for _ in range(6):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.03)
    if not opened:
        return ClipboardChemResult(error="Clipboard is temporarily locked by another app. Try pasting again.")

    try:
        formats: list[tuple[int, str]] = []
        fmt = 0
        while True:
            fmt = user32.EnumClipboardFormats(fmt)
            if not fmt:
                break
            name = ""
            if fmt >= 0xC000:
                buf = ctypes.create_unicode_buffer(256)
                user32.GetClipboardFormatNameW(fmt, buf, 256)
                name = buf.value
            formats.append((fmt, name))

        fmt_map = {name.lower(): code for code, name in formats if name}
        fmt_codes = {code for code, _ in formats}

        # 1. Capture editable ChemDraw CDXML / CDX bytes if present!
        for name_lower, code in fmt_map.items():
            if "cdxml" in name_lower or "chemdraw xml" in name_lower:
                raw = _read_global_bytes(code)
                if raw:
                    cleaned = raw.rstrip(b"\x00")
                    if b"<CDXML" in cleaned or b"cdxml" in cleaned.lower():
                        result.cd_bytes = cleaned
                        result.cd_ext = ".cdxml"
                        break
        if result.cd_bytes is None:
            for name_lower, code in fmt_map.items():
                if "chemdraw interchange" in name_lower or name_lower in ("chemical/x-cdx", "cdx"):
                    raw = _read_global_bytes(code)
                    if raw and len(raw) > 8:
                        # ChemDraw binary CDX begins with VjCD0100
                        idx = raw.find(b"VjCD0100")
                        result.cd_bytes = raw[idx:] if idx >= 0 else raw
                        result.cd_ext = ".cdx"
                        break

        # 2. Capture highest-quality visual image preview:
        # 2a) Native PNG clipboard format (lossless!)
        for png_name in ("png", "image/png"):
            if png_name in fmt_map:
                raw = _read_global_bytes(fmt_map[png_name])
                if raw and raw.startswith(b"\x89PNG"):
                    result.image_bytes = raw
                    result.image_ext = ".png"
                    result.source_format = "PNG"
                    break

        # 2b) CF_ENHMETAFILE (ChemDraw's primary crisp vector format on Windows!)
        if result.image_bytes is None and CF_ENHMETAFILE in fmt_codes:
            hemf = user32.GetClipboardData(CF_ENHMETAFILE)
            if hemf:
                png = _render_emf_to_png(hemf)
                if png:
                    result.image_bytes = png
                    result.image_ext = ".png"
                    result.source_format = "ChemDraw EMF Vector"

        # 2c) CF_METAFILEPICT (older ChemDraw WMF format)
        if result.image_bytes is None and CF_METAFILEPICT in fmt_codes:
            hmfp = user32.GetClipboardData(CF_METAFILEPICT)
            if hmfp:
                png = _render_wmf_to_png(hmfp)
                if png:
                    result.image_bytes = png
                    result.image_ext = ".png"
                    result.source_format = "ChemDraw WMF Vector"

        # 2d) Check Unicode text for raw SVG or CDXML
        if CF_UNICODETEXT in fmt_codes and (result.image_bytes is None or result.cd_bytes is None):
            raw_txt = _read_global_bytes(CF_UNICODETEXT)
            if raw_txt:
                try:
                    txt = raw_txt.decode("utf-16-le", errors="ignore").rstrip("\x00").strip()
                    if result.image_bytes is None and "<svg" in txt and "</svg>" in txt:
                        start = txt.find("<svg")
                        end = txt.rfind("</svg>") + 6
                        result.image_bytes = txt[start:end].encode("utf-8")
                        result.image_ext = ".svg"
                        result.source_format = "SVG"
                    if result.cd_bytes is None and "<CDXML" in txt:
                        result.cd_bytes = txt.encode("utf-8")
                        result.cd_ext = ".cdxml"
                except Exception:
                    pass
    finally:
        user32.CloseClipboard()

    # 3. Fallback outside OpenClipboard: PIL ImageGrab handles CF_DIB, CF_BITMAP, & copied image files
    if result.image_bytes is None:
        try:
            from PIL import Image, ImageGrab

            grabbed = ImageGrab.grabclipboard()
            if isinstance(grabbed, Image.Image):
                rgb = grabbed.convert("RGB")
                rgb = _trim_white_border(rgb, padding=16)
                buf = io.BytesIO()
                rgb.save(buf, format="PNG", optimize=True)
                result.image_bytes = buf.getvalue()
                result.image_ext = ".png"
                result.source_format = "Bitmap/DIB"
            elif isinstance(grabbed, list):
                for fp in grabbed:
                    p = Path(str(fp))
                    if not p.exists() or not p.is_file():
                        continue
                    ext = p.suffix.lower()
                    if ext in (".png", ".jpg", ".jpeg", ".svg", ".webp", ".bmp") and result.image_bytes is None:
                        result.image_bytes = p.read_bytes()
                        result.image_ext = ext
                        result.source_format = f"File ({p.name})"
                    elif ext in (".cdxml", ".cdx") and result.cd_bytes is None:
                        result.cd_bytes = p.read_bytes()
                        result.cd_ext = ext
        except Exception:
            pass

    if result.image_bytes is None and result.cd_bytes is None:
        result.error = (
            "No ChemDraw reaction or image found on clipboard. "
            "In ChemDraw select the reaction and press Ctrl+C (or Edit → Copy As → CDXML Text / Ctrl+D), then try again."
        )
    return result


def _trim_white_border(img, padding: int = 16):
    """Trim uniform white margins around rendered vector drawings while keeping clean breathing room."""
    from PIL import Image, ImageChops

    try:
        bg = Image.new("RGB", img.size, (255, 255, 255))
        diff = ImageChops.difference(img, bg)
        # Tolerance ignores faint JPEG/antialiasing near-white noise
        diff = diff.point(lambda p: 255 if p > 12 else 0)
        bbox = diff.getbbox()
        if not bbox:
            return img
        left = max(0, bbox[0] - padding)
        top = max(0, bbox[1] - padding)
        right = min(img.width, bbox[2] + padding)
        bottom = min(img.height, bbox[3] + padding)
        return img.crop((left, top, right, bottom))
    except Exception:
        return img
