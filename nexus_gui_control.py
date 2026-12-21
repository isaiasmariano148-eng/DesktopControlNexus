"""Desktop Control Nexus v1.4.0 â€” Zero-Dependency Native Windows GUI Remote Control.

Provides real screen capture (pure-Python PNG via Win32 BitBlt/GetDIBits + zlib),
mouse movement/click/scroll, Unicode keyboard typing & hotkeys (Win32 SendInput),
window listing/focusing (EnumWindows/SetForegroundWindow), and safe browser URL opening.

Imports cleanly on Linux/macOS (Docker / Glama introspection) with zero external packages.
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import struct
import time
import urllib.parse
import webbrowser
import zlib
from pathlib import Path
from typing import Any


class GuiDenied(ValueError):
    """Raised when a GUI operation is invalid or unsupported on the host."""


def _require_windows() -> None:
    if os.name != 'nt':
        raise GuiDenied('Native Windows desktop GUI is required for this tool')


# --- Pure-Python PNG Encoder (zero Pillow dependency) ---
def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack('>I', len(data)) + chunk_type + data + struct.pack('>I', crc)


def encode_rgba_to_png(width: int, height: int, bgra_top_down: bytes) -> bytes:
    """Encode top-down BGRA bytes into a standard lossless RGB PNG."""
    stride = width * 4
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # filter type 0 (None)
        row_start = y * stride
        row = bgra_top_down[row_start:row_start + stride]
        # Convert BGRA -> RGB efficiently via slices
        rgb = bytearray(width * 3)
        rgb[0::3] = row[2::4]  # R
        rgb[1::3] = row[1::4]  # G
        rgb[2::3] = row[0::4]  # B
        rows.extend(rgb)
    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)  # 8-bit RGB
    idat = zlib.compress(bytes(rows), level=1)
    return (
        b'\x89PNG\r\n\x1a\n'
        + _png_chunk(b'IHDR', ihdr)
        + _png_chunk(b'IDAT', idat)
        + _png_chunk(b'IEND', b'')
    )


# --- Win32 Structures for SendInput ---
if os.name == 'nt':
    from ctypes import wintypes

    ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ('dx', wintypes.LONG),
            ('dy', wintypes.LONG),
            ('mouseData', wintypes.DWORD),
            ('dwFlags', wintypes.DWORD),
            ('time', wintypes.DWORD),
            ('dwExtraInfo', ULONG_PTR),
        ]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ('wVk', wintypes.WORD),
            ('wScan', wintypes.WORD),
            ('dwFlags', wintypes.DWORD),
            ('time', wintypes.DWORD),
            ('dwExtraInfo', ULONG_PTR),
        ]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ('uMsg', wintypes.DWORD),
            ('wParamL', wintypes.WORD),
            ('wParamH', wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [('mi', _MOUSEINPUT), ('ki', _KEYBDINPUT), ('hi', _HARDWAREINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [('type', wintypes.DWORD), ('union', _INPUT_UNION)]

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ('biSize', wintypes.DWORD),
            ('biWidth', wintypes.LONG),
            ('biHeight', wintypes.LONG),
            ('biPlanes', wintypes.WORD),
            ('biBitCount', wintypes.WORD),
            ('biCompression', wintypes.DWORD),
            ('biSizeImage', wintypes.DWORD),
            ('biXPelsPerMeter', wintypes.LONG),
            ('biYPelsPerMeter', wintypes.LONG),
            ('biClrUsed', wintypes.DWORD),
            ('biClrImportant', wintypes.DWORD),
        ]

    class _BITMAPINFO(ctypes.Structure):
        _fields_ = [('bmiHeader', _BITMAPINFOHEADER), ('bmiColors', wintypes.DWORD * 3)]

    class _RECT(ctypes.Structure):
        _fields_ = [('left', wintypes.LONG), ('top', wintypes.LONG), ('right', wintypes.LONG), ('bottom', wintypes.LONG)]

    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    MOUSEEVENTF_MIDDLEDOWN = 0x0020
    MOUSEEVENTF_MIDDLEUP = 0x0040
    MOUSEEVENTF_WHEEL = 0x0800
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004
    SRCCOPY = 0x00CC0020
    BI_RGB = 0
    DIB_RGB_COLORS = 0

    VK_MAP: dict[str, int] = {
        'backspace': 0x08, 'tab': 0x09, 'enter': 0x0D, 'return': 0x0D,
        'shift': 0x10, 'ctrl': 0x11, 'control': 0x11, 'alt': 0x12,
        'pause': 0x13, 'capslock': 0x14, 'esc': 0x1B, 'escape': 0x1B,
        'space': 0x20, 'pageup': 0x21, 'pagedown': 0x22, 'end': 0x23,
        'home': 0x24, 'left': 0x25, 'up': 0x26, 'right': 0x27, 'down': 0x28,
        'printscreen': 0x2C, 'insert': 0x2D, 'delete': 0x2E, 'del': 0x2E,
        'win': 0x5B, 'lwin': 0x5B, 'rwin': 0x5C,
        **{f'f{i}': 0x6F + i for i in range(1, 13)},
        **{str(i): 0x30 + i for i in range(10)},
        **{chr(c): c for c in range(ord('A'), ord('Z') + 1)},
    }


def screen_size() -> tuple[int, int]:
    _require_windows()
    user32 = ctypes.windll.user32
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass
    w = int(user32.GetSystemMetrics(0))
    h = int(user32.GetSystemMetrics(1))
    return max(1, w), max(1, h)


def capture_screen(
    dest_path: Path | None = None,
    *,
    region: dict[str, int] | None = None,
    include_base64: bool = False,
    max_width: int | None = None,
    inline_limit: int = 2_000_000,
) -> dict[str, Any]:
    """Capture desktop screen (or region) to lossless PNG via Win32 GDI BitBlt.

    max_width: if smaller than the capture width, GDI downscales (HALFTONE) so live frames stay small.
    """
    _require_windows()
    full_w, full_h = screen_size()
    if region is not None:
        if not isinstance(region, dict):
            raise GuiDenied('region must be an object with x, y, width, height')
        x = int(region.get('x', 0))
        y = int(region.get('y', 0))
        w = int(region.get('width', full_w))
        h = int(region.get('height', full_h))
        if x < 0 or y < 0 or w < 1 or h < 1 or x + w > full_w or y + h > full_h:
            raise GuiDenied(f'region out of screen bounds ({full_w}x{full_h})')
    else:
        x, y, w, h = 0, 0, full_w, full_h

    user32 = ctypes.WinDLL('user32', use_last_error=True)
    gdi32 = ctypes.WinDLL('gdi32', use_last_error=True)
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    gdi32.BitBlt.restype = wintypes.BOOL
    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]

    out_w, out_h = w, h
    if max_width and w > int(max_width):
        out_w = max(1, int(max_width))
        out_h = max(1, round(h * out_w / w))
    scaled = (out_w, out_h) != (w, h)
    gdi32.StretchBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    gdi32.StretchBlt.restype = wintypes.BOOL
    gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.SetStretchBltMode.restype = ctypes.c_int

    hdc_screen = user32.GetDC(None)
    if not hdc_screen:
        raise GuiDenied('Unable to acquire screen DC')
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, out_w, out_h)
    old = gdi32.SelectObject(hdc_mem, hbmp)
    try:
        CAPTUREBLT = 0x40000000
        if scaled:
            gdi32.SetStretchBltMode(hdc_mem, 4)  # HALFTONE
            ok = gdi32.StretchBlt(hdc_mem, 0, 0, out_w, out_h, hdc_screen, x, y, w, h, SRCCOPY | CAPTUREBLT)
            if not ok:
                ok = gdi32.StretchBlt(hdc_mem, 0, 0, out_w, out_h, hdc_screen, x, y, w, h, SRCCOPY)
        else:
            ok = gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, x, y, SRCCOPY | CAPTUREBLT)
            if not ok:
                ok = gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, x, y, SRCCOPY)
        if not ok:
            err = ctypes.get_last_error()
            if err == 6:
                raise GuiDenied('Windows desktop is locked or non-interactive (WinError 6); unlock screen to capture')
            raise GuiDenied(f'Screen capture BitBlt failed (WinError {err})')
        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = out_w
        bmi.bmiHeader.biHeight = -out_h  # negative = top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        buf = ctypes.create_string_buffer(out_w * out_h * 4)
        lines = gdi32.GetDIBits(hdc_mem, hbmp, 0, out_h, buf, ctypes.byref(bmi), DIB_RGB_COLORS)
        if lines == 0:
            raise GuiDenied('Screen capture GetDIBits failed')
        png_bytes = encode_rgba_to_png(out_w, out_h, buf.raw)
    finally:
        gdi32.SelectObject(hdc_mem, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)

    sha = hashlib.sha256(png_bytes).hexdigest()
    saved_path: str | None = None
    if dest_path is not None:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(png_bytes)
        saved_path = str(dest_path)

    result: dict[str, Any] = {
        'ok': True,
        'width': out_w,
        'height': out_h,
        'screen_width': full_w,
        'screen_height': full_h,
        'region': {'x': x, 'y': y, 'width': w, 'height': h},
        'bytes': len(png_bytes),
        'sha256': sha,
        'path': saved_path,
    }
    if include_base64:
        if len(png_bytes) > inline_limit:
            result['base64_omitted'] = 'PNG exceeds 2MB inline limit; read from saved path'
        else:
            result['base64_png'] = base64.b64encode(png_bytes).decode('ascii')
    return result


def mouse_move(x: int, y: int) -> dict[str, Any]:
    _require_windows()
    full_w, full_h = screen_size()
    ix, iy = int(x), int(y)
    if not (0 <= ix <= full_w and 0 <= iy <= full_h):
        raise GuiDenied(f'Coordinates ({ix}, {iy}) out of screen bounds ({full_w}x{full_h})')
    if not ctypes.windll.user32.SetCursorPos(ix, iy):
        raise GuiDenied('SetCursorPos failed')
    return {'ok': True, 'x': ix, 'y': iy}


def mouse_click(x: int, y: int, *, button: str = 'left', clicks: int = 1) -> dict[str, Any]:
    _require_windows()
    mouse_move(x, y)
    btn = str(button or 'left').lower()
    if btn == 'left':
        down, up = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
    elif btn == 'right':
        down, up = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
    elif btn == 'middle':
        down, up = MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP
    else:
        raise GuiDenied('button must be left, right, or middle')
    cnt = int(clicks)
    if not 1 <= cnt <= 3:
        raise GuiDenied('clicks must be 1..3')
    user32 = ctypes.windll.user32
    for _ in range(cnt):
        arr = (_INPUT * 2)()
        arr[0].type = INPUT_MOUSE
        arr[0].union.mi.dwFlags = down
        arr[1].type = INPUT_MOUSE
        arr[1].union.mi.dwFlags = up
        user32.SendInput(2, ctypes.byref(arr), ctypes.sizeof(_INPUT))
        if cnt > 1:
            time.sleep(0.05)
    return {'ok': True, 'x': int(x), 'y': int(y), 'button': btn, 'clicks': cnt}


def mouse_scroll(delta: int, *, x: int | None = None, y: int | None = None) -> dict[str, Any]:
    _require_windows()
    if x is not None and y is not None:
        mouse_move(x, y)
    d = int(delta)
    if not -2400 <= d <= 2400:
        raise GuiDenied('delta must be between -2400 and 2400')
    inp = _INPUT()
    inp.type = INPUT_MOUSE
    inp.union.mi.dwFlags = MOUSEEVENTF_WHEEL
    inp.union.mi.mouseData = ctypes.c_uint32(d).value
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
    return {'ok': True, 'delta': d, 'x': x, 'y': y}


def keyboard_type(text: str) -> dict[str, Any]:
    """Type Unicode text via Win32 SendInput KEYEVENTF_UNICODE (supports accents & symbols)."""
    _require_windows()
    if not isinstance(text, str) or not 1 <= len(text) <= 2000:
        raise GuiDenied('text must be 1..2000 characters')
    user32 = ctypes.windll.user32
    sent = 0
    for ch in text:
        code = ord(ch)
        if ch == '\n':
            arr = (_INPUT * 2)()
            arr[0].type = INPUT_KEYBOARD
            arr[0].union.ki.wVk = 0x0D
            arr[1].type = INPUT_KEYBOARD
            arr[1].union.ki.wVk = 0x0D
            arr[1].union.ki.dwFlags = KEYEVENTF_KEYUP
            user32.SendInput(2, ctypes.byref(arr), ctypes.sizeof(_INPUT))
            sent += 1
            continue
        arr = (_INPUT * 2)()
        arr[0].type = INPUT_KEYBOARD
        arr[0].union.ki.wScan = code
        arr[0].union.ki.dwFlags = KEYEVENTF_UNICODE
        arr[1].type = INPUT_KEYBOARD
        arr[1].union.ki.wScan = code
        arr[1].union.ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
        user32.SendInput(2, ctypes.byref(arr), ctypes.sizeof(_INPUT))
        sent += 1
    return {'ok': True, 'chars_typed': sent}


def keyboard_hotkey(keys: list[str]) -> dict[str, Any]:
    """Press and release a key combination (e.g. ['ctrl', 'c'] or ['alt', 'tab'])."""
    _require_windows()
    if not isinstance(keys, list) or not 1 <= len(keys) <= 5:
        raise GuiDenied('keys must be a list of 1..5 key names')
    vks: list[int] = []
    norm_keys: list[str] = []
    for k in keys:
        name = str(k or '').strip().lower()
        vk = VK_MAP.get(name) or (VK_MAP.get(name.upper()) if len(name) == 1 else None)
        if vk is None:
            raise GuiDenied(f'Unsupported key: {k}')
        vks.append(vk)
        norm_keys.append(name)
    user32 = ctypes.windll.user32
    seq: list[_INPUT] = []
    for vk in vks:
        i = _INPUT()
        i.type = INPUT_KEYBOARD
        i.union.ki.wVk = vk
        seq.append(i)
    for vk in reversed(vks):
        i = _INPUT()
        i.type = INPUT_KEYBOARD
        i.union.ki.wVk = vk
        i.union.ki.dwFlags = KEYEVENTF_KEYUP
        seq.append(i)
    arr = (_INPUT * len(seq))(*seq)
    user32.SendInput(len(seq), ctypes.byref(arr), ctypes.sizeof(_INPUT))
    return {'ok': True, 'keys': norm_keys}


def list_windows(filter_title: str = '', limit: int = 40) -> dict[str, Any]:
    """List visible top-level desktop windows with handle, title, and coordinates."""
    _require_windows()
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    fg = int(user32.GetForegroundWindow() or 0)
    needle = str(filter_title or '').strip().lower()
    cap = max(1, min(100, int(limit)))
    windows: list[dict[str, Any]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum_cb(hwnd, _lparam):
        if len(windows) >= cap:
            return False
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True
        if needle and needle not in title.lower():
            return True
        rect = _RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        windows.append({
            'hwnd': int(hwnd),
            'title': title[:200],
            'is_foreground': int(hwnd) == fg,
            'rect': {
                'x': int(rect.left),
                'y': int(rect.top),
                'width': max(0, int(rect.right - rect.left)),
                'height': max(0, int(rect.bottom - rect.top)),
            },
        })
        return True

    user32.EnumWindows(enum_cb, 0)
    return {'ok': True, 'count': len(windows), 'windows': windows}


def focus_window(*, title_contains: str = '', hwnd: int | None = None) -> dict[str, Any]:
    """Bring a visible window to the foreground by hwnd or partial title."""
    _require_windows()
    user32 = ctypes.windll.user32
    target_hwnd = int(hwnd) if hwnd is not None else None
    matched_title = ''
    if target_hwnd is None:
        if not str(title_contains or '').strip():
            raise GuiDenied('Provide either hwnd or title_contains')
        found = list_windows(filter_title=title_contains, limit=1)['windows']
        if not found:
            raise GuiDenied(f'No visible window matching "{title_contains}"')
        target_hwnd = found[0]['hwnd']
        matched_title = found[0]['title']
    SW_RESTORE = 9
    if user32.IsIconic(target_hwnd):
        user32.ShowWindow(target_hwnd, SW_RESTORE)
    user32.SetForegroundWindow(target_hwnd)
    return {'ok': True, 'hwnd': target_hwnd, 'title': matched_title}


def open_url(url: str) -> dict[str, Any]:
    """Safely open an http:// or https:// URL in the default browser."""
    if not isinstance(url, str) or not 8 <= len(url) <= 2000:
        raise GuiDenied('Invalid URL length')
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme.lower() not in ('http', 'https') or not parsed.netloc:
        raise GuiDenied('Only http:// and https:// URLs are permitted')
    opened = bool(webbrowser.open(url.strip(), new=2))
    return {'ok': opened, 'url': url.strip()}


_WARM_UIA_PS = r"""
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

$root = [System.Windows.Automation.AutomationElement]::RootElement
$ctProp = [System.Windows.Automation.AutomationElement]::ControlTypeProperty
$interCond = New-Object System.Windows.Automation.OrCondition(@(
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Edit)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Button)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::CheckBox)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::RadioButton)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::ComboBox)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Hyperlink)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::TabItem)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::MenuItem)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::ListItem))
))

function Resolve-TargetWindow([string]$winFilter) {
  $target = $null
  if ($winFilter) {
    $wf = $winFilter.ToLower()
    $wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($w in $wins) {
      try {
        if ($w.Current.Name -and $w.Current.Name.ToLower().Contains($wf)) { $target = $w; break }
      } catch {}
    }
  }
  if (-not $target) {
    try {
      $fg = [System.Windows.Automation.AutomationElement]::FocusedElement
      if ($fg) {
        $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
        $cur = $fg
        while ($cur -and $cur -ne $root) {
          $p = $walker.GetParent($cur)
          if (-not $p -or $p -eq $root) { $target = $cur; break }
          $cur = $p
        }
      }
    } catch {}
  }
  if (-not $target) { $target = $root }
  return $target
}

[Console]::Out.WriteLine('{"ready":true}')
[Console]::Out.Flush()

while ($true) {
  $line = [Console]::In.ReadLine()
  if ($null -eq $line) { break }
  if (-not $line.Trim()) { continue }
  try {
    $req = $line | ConvertFrom-Json
    $cmd = [string]$req.cmd
    $winFilter = [string]$req.window_title
    $target = Resolve-TargetWindow $winFilter
    $all = $target.FindAll([System.Windows.Automation.TreeScope]::Descendants, $interCond)
    $winName = ''
    try { $winName = [string]$target.Current.Name } catch {}

    if ($cmd -eq 'inspect') {
      $nameFilter = ([string]$req.element_name).ToLower()
      $typeFilter = ([string]$req.control_type).ToLower()
      $maxN = [int]$req.max_elements
      if ($maxN -le 0) { $maxN = 40 }
      $out = New-Object System.Collections.ArrayList
      $idx = 0
      foreach ($el in $all) {
        if ($out.Count -ge $maxN) { break }
        try {
          $c = $el.Current
          if ($c.IsOffscreen) { continue }
          $nm = [string]$c.Name
          $ht = [string]$c.HelpText
          $ct = ([string]$c.ControlType.ProgrammaticName) -replace '^ControlType\.', ''
          if (-not $nm -and -not $ht -and $ct -notin @('Edit','ComboBox','Document')) { continue }
          if ($nameFilter -and -not ($nm.ToLower().Contains($nameFilter) -or $ht.ToLower().Contains($nameFilter))) { continue }
          if ($typeFilter -and $ct.ToLower() -ne $typeFilter) { continue }
          $r = $c.BoundingRectangle
          if ([double]::IsInfinity($r.X) -or $r.Width -le 1 -or $r.Height -le 1) { continue }
          $cx = [int]($r.X + ($r.Width / 2))
          $cy = [int]($r.Y + ($r.Height / 2))
          $val = ''
          try {
            $vp = $null
            if ($el.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {
              $val = [string]$vp.Current.Value
              if ($val.Length -gt 80) { $val = $val.Substring(0, 80) }
            }
          } catch {}
          $idx++
          [void]$out.Add(@{
            index = $idx
            name = $nm.Substring(0, [Math]::Min($nm.Length, 120))
            help_text = $ht.Substring(0, [Math]::Min($ht.Length, 160))
            control_type = $ct
            automation_id = [string]$c.AutomationId
            is_enabled = [bool]$c.IsEnabled
            value = $val
            center = @{ x = $cx; y = $cy }
            rect = @{ x = [int]$r.X; y = [int]$r.Y; width = [int]$r.Width; height = [int]$r.Height }
          })
        } catch {}
      }
      $resp = @{ ok = $true; window = $winName; count = $out.Count; elements = $out } | ConvertTo-Json -Depth 5 -Compress
      [Console]::Out.WriteLine($resp)
      [Console]::Out.Flush()
    } else {
      $ops = $req.ops
      $results = New-Object System.Collections.ArrayList
      foreach ($op in $ops) {
        $q = ([string]$op.element_name).ToLower()
        $kind = [string]$op.kind
        $txt = [string]$op.text
        $matched = $null
        foreach ($el in $all) {
          try {
            $c = $el.Current
            if ($c.IsOffscreen) { continue }
            $nm = ([string]$c.Name).ToLower()
            $ht = ([string]$c.HelpText).ToLower()
            if (($nm -and $nm.Contains($q)) -or ($ht -and $ht.Contains($q))) {
              $ct = ([string]$c.ControlType.ProgrammaticName) -replace '^ControlType\.', ''
              if ($kind -eq 'type' -and $ct -in @('Edit','Document','ComboBox')) { $matched = $el; break }
              if ($kind -eq 'click' -and $ct -in @('Button','CheckBox','RadioButton','Hyperlink','MenuItem','TabItem','ListItem')) { $matched = $el; break }
              if (-not $matched) { $matched = $el }
            }
          } catch {}
        }
        if (-not $matched) {
          [void]$results.Add(@{ element_name = [string]$op.element_name; ok = $false; method = 'not_found' })
          continue
        }
        $done = $false
        $method = 'none'
        $cx = 0; $cy = 0
        try {
          $r = $matched.Current.BoundingRectangle
          if (-not [double]::IsInfinity($r.X) -and $r.Width -gt 1 -and $r.Height -gt 1) {
            $cx = [int]($r.X + ($r.Width / 2))
            $cy = [int]($r.Y + ($r.Height / 2))
          }
        } catch {}
        try {
          if ($kind -eq 'type') {
            $vp = $null
            if ($matched.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {
              $vp.SetValue($txt)
              $done = $true; $method = 'ValuePattern'
            }
          } else {
            $tp = $null
            $ip = $null
            if ($matched.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$tp)) {
              $tp.Toggle()
              $done = $true; $method = 'TogglePattern'
            } elseif ($matched.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$ip)) {
              $ip.Invoke()
              $done = $true; $method = 'InvokePattern'
            }
          }
        } catch { $done = $false; $method = 'pattern_error' }
        $mName = [string]$op.element_name
        try { $mName = [string]$matched.Current.Name } catch {}
        [void]$results.Add(@{ element_name = $mName; ok = $done; method = $method; center = @{ x = $cx; y = $cy } })
      }
      $resp = @{ ok = $true; window = $winName; results = $results } | ConvertTo-Json -Depth 5 -Compress
      [Console]::Out.WriteLine($resp)
      [Console]::Out.Flush()
    }
  } catch {
    $errResp = @{ ok = $false; error = $_.Exception.Message } | ConvertTo-Json -Compress
    [Console]::Out.WriteLine($errResp)
    [Console]::Out.Flush()
  }
}
"""


class _WarmUiaWorker:
    """Persistent hidden .NET UIAutomationClient worker (5x-15x faster than cold PowerShell spawns)."""

    def __init__(self) -> None:
        import threading as _th
        self._lock = _th.Lock()
        self._proc: Any = None
        self._registered_exit = False

    def _close_unlocked(self) -> None:
        if self._proc is not None:
            try:
                if self._proc.stdin:
                    self._proc.stdin.close()
            except Exception:
                pass
            try:
                self._proc.terminate()
            except Exception:
                pass
            self._proc = None

    def _ensure_unlocked(self) -> Any:
        import atexit as _atexit
        import json as _json
        import subprocess as _sp

        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        self._close_unlocked()
        creationflags = getattr(_sp, 'CREATE_NO_WINDOW', 0x08000000)
        proc = _sp.Popen(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-Command', _WARM_UIA_PS],
            stdin=_sp.PIPE,
            stdout=_sp.PIPE,
            stderr=_sp.PIPE,
            text=True,
            encoding='utf-8',
            errors='replace',
            bufsize=1,
            creationflags=creationflags,
        )
        ready_line = proc.stdout.readline() if proc.stdout else ''
        if not ready_line or 'ready' not in ready_line:
            try:
                proc.terminate()
            except Exception:
                pass
            raise GuiDenied('Warm UIA worker failed to initialize')
        _json.loads(ready_line)
        self._proc = proc
        if not self._registered_exit:
            self._registered_exit = True
            _atexit.register(self.shutdown)
        return proc

    def shutdown(self) -> None:
        with self._lock:
            self._close_unlocked()

    def request(self, payload: dict[str, Any]) -> dict[str, Any]:
        import json as _json
        with self._lock:
            for attempt in range(2):
                try:
                    proc = self._ensure_unlocked()
                    line = _json.dumps(payload, ensure_ascii=False) + '\n'
                    proc.stdin.write(line)
                    proc.stdin.flush()
                    resp_line = proc.stdout.readline()
                    if not resp_line:
                        raise RuntimeError('Warm UIA worker closed pipe')
                    return _json.loads(resp_line)
                except Exception:
                    self._close_unlocked()
                    if attempt == 1:
                        raise
            raise GuiDenied('Warm UIA worker unavailable')


_WARM_UIA = _WarmUiaWorker()


def ui_turbo(
    *,
    action: str = 'inspect',
    window_title: str = '',
    element_name: str = '',
    control_type: str = '',
    text: str = '',
    steps: list[dict[str, Any]] | None = None,
    submit_button: str = '',
    max_elements: int = 40,
) -> dict[str, Any]:
    """Turbo UI Automation Booster v2 (Pro / Ultra / Business / Owner):
    Uses a persistent warm .NET UIAutomationClient worker (zero cold-start overhead, CREATE_NO_WINDOW)
    with fast OrCondition interactive filtering and native ValuePattern/TogglePattern/InvokePattern
    execution (with automatic Win32 mouse/keyboard fallback for custom controls).
    """
    _require_windows()

    act = str(action or 'inspect').strip().lower()
    if act not in ('inspect', 'click_element', 'type_element', 'batch_fill'):
        raise GuiDenied('action must be inspect, click_element, type_element, or batch_fill')
    if act in ('click_element', 'type_element') and not str(element_name or '').strip():
        raise GuiDenied(f'element_name is required for {act}')
    if act == 'type_element' and not isinstance(text, str):
        raise GuiDenied('text must be a string for type_element')
    if act == 'batch_fill' and (not isinstance(steps, list) or not steps):
        raise GuiDenied('steps (non-empty list of {element_name, text}) is required for batch_fill')

    lim = max(1, min(int(max_elements or 40), 100))

    if act == 'inspect':
        data = _WARM_UIA.request({
            'cmd': 'inspect',
            'window_title': str(window_title or '')[:120],
            'element_name': str(element_name or '')[:120],
            'control_type': str(control_type or '')[:40],
            'max_elements': lim,
        })
        if not data.get('ok'):
            raise GuiDenied(f'UI Automation inspection unavailable ({data.get("error", "")})')
        elements = data.get('elements') or []
        if isinstance(elements, dict):
            elements = [elements]
        return {'ok': True, 'action': act, 'window': data.get('window', ''), 'count': len(elements), 'elements': elements, 'worker': 'warm_uia_v2'}

    if act == 'batch_fill':
        ops: list[dict[str, Any]] = []
        for st in (steps or [])[:20]:
            en = str(st.get('element_name') or '').strip()
            txt = st.get('text')
            kind = str(st.get('kind') or ('click' if txt is None else 'type'))
            ops.append({'element_name': en, 'kind': kind, 'text': '' if txt is None else str(txt)})
        if submit_button:
            ops.append({'element_name': str(submit_button).strip(), 'kind': 'click', 'text': ''})
        native = _WARM_UIA.request({'cmd': 'act', 'window_title': str(window_title or '')[:120], 'ops': ops})
        if not native.get('ok'):
            raise GuiDenied(f'UI Automation batch_fill error ({native.get("error", "")})')
        native_res = native.get('results') or []
        if isinstance(native_res, dict):
            native_res = [native_res]
        filled = []
        submitted = None
        for idx_op, op in enumerate(ops):
            nr = native_res[idx_op] if idx_op < len(native_res) else {'ok': False}
            if nr.get('ok'):
                if submit_button and idx_op == len(ops) - 1:
                    submitted = nr.get('element_name') or submit_button
                else:
                    filled.append({'element': nr.get('element_name') or op['element_name'], 'chars': len(op['text']), 'method': nr.get('method')})
                continue
            ctr = nr.get('center') or {}
            if ctr.get('x', 0) <= 0 and ctr.get('y', 0) <= 0:
                raise GuiDenied(f'batch_fill element not found: "{op["element_name"]}"')
            mouse_click(int(ctr['x']), int(ctr['y']), button='left', clicks=1)
            if op['kind'] == 'type':
                time.sleep(0.05)
                keyboard_type(op['text'])
                filled.append({'element': nr.get('element_name') or op['element_name'], 'chars': len(op['text']), 'method': 'Win32Fallback'})
            else:
                if submit_button and idx_op == len(ops) - 1:
                    submitted = nr.get('element_name') or submit_button
                else:
                    filled.append({'element': nr.get('element_name') or op['element_name'], 'chars': 0, 'method': 'Win32Fallback'})
        return {'ok': True, 'action': act, 'window': native.get('window', ''), 'filled': filled, 'submitted': submitted, 'worker': 'warm_uia_v2'}

    kind = 'click' if act == 'click_element' else 'type'
    native = _WARM_UIA.request({
        'cmd': 'act',
        'window_title': str(window_title or '')[:120],
        'ops': [{'element_name': str(element_name).strip(), 'kind': kind, 'text': '' if kind == 'click' else text}],
    })
    if not native.get('ok'):
        raise GuiDenied(f'UI Automation {act} error ({native.get("error", "")})')
    res_list = native.get('results') or []
    if isinstance(res_list, dict):
        res_list = [res_list]
    nr = res_list[0] if res_list else {'ok': False, 'method': 'not_found'}
    if nr.get('method') == 'not_found':
        raise GuiDenied(f'No visible UI element matching "{element_name}"')
    if nr.get('ok'):
        out = {'ok': True, 'action': act, 'window': native.get('window', ''), 'element': {'name': nr.get('element_name'), 'center': nr.get('center')}, 'method': nr.get('method'), 'worker': 'warm_uia_v2'}
        if kind == 'type':
            out['typed'] = {'ok': True, 'chars': len(text)}
        return out
    ctr = nr.get('center') or {}
    click_res = mouse_click(int(ctr['x']), int(ctr['y']), button='left', clicks=1)
    if act == 'click_element':
        return {'ok': True, 'action': act, 'window': native.get('window', ''), 'element': {'name': nr.get('element_name'), 'center': ctr}, 'click': click_res, 'method': 'Win32Fallback'}
    time.sleep(0.08)
    type_res = keyboard_type(text)
    return {'ok': True, 'action': act, 'window': native.get('window', ''), 'element': {'name': nr.get('element_name'), 'center': ctr}, 'click': click_res, 'typed': type_res, 'method': 'Win32Fallback'}


# --- Native Win32 Unicode Clipboard & System Telemetry (v1.5.12 â€” TeamViewer / Desktop Commander Parity) ---
MAX_CLIPBOARD_CHARS = 65_536


def clipboard_op(action: str = 'get', text: str = '') -> dict[str, Any]:
    """Read, write, or clear the Windows Unicode clipboard via Win32 user32/kernel32 (zero external deps)."""
    _require_windows()
    act = str(action or 'get').strip().lower()
    if act not in ('get', 'set', 'clear'):
        raise GuiDenied('clipboard action must be get, set, or clear')

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_int
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.c_int
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = ctypes.c_int
    user32.GetClipboardData.argtypes = [ctypes.c_uint]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_int
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    opened = False
    for _ in range(5):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.03)
    if not opened:
        raise GuiDenied('Clipboard is temporarily locked by another process')

    try:
        if act == 'clear':
            user32.EmptyClipboard()
            return {'ok': True, 'action': 'clear', 'chars': 0}

        if act == 'get':
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return {'ok': True, 'action': 'get', 'text': '', 'chars': 0, 'truncated': False}
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return {'ok': True, 'action': 'get', 'text': '', 'chars': 0, 'truncated': False}
            try:
                val = ctypes.wstring_at(ptr)
            finally:
                kernel32.GlobalUnlock(handle)
            truncated = len(val) > MAX_CLIPBOARD_CHARS
            clean = val[:MAX_CLIPBOARD_CHARS]
            return {'ok': True, 'action': 'get', 'text': clean, 'chars': len(clean), 'truncated': truncated}

        # act == 'set'
        payload = str(text or '')
        if len(payload) > MAX_CLIPBOARD_CHARS:
            raise GuiDenied(f'Clipboard text exceeds {MAX_CLIPBOARD_CHARS} characters')
        raw = (payload + '\x00').encode('utf-16-le')
        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(raw))
        if not h_mem:
            raise GuiDenied('GlobalAlloc failed for clipboard buffer')
        ptr = kernel32.GlobalLock(h_mem)
        if not ptr:
            kernel32.GlobalFree(h_mem)
            raise GuiDenied('GlobalLock failed for clipboard buffer')
        ctypes.memmove(ptr, raw, len(raw))
        kernel32.GlobalUnlock(h_mem)
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_UNICODETEXT, h_mem):
            kernel32.GlobalFree(h_mem)
            raise GuiDenied('SetClipboardData failed')
        return {'ok': True, 'action': 'set', 'chars': len(payload), 'sha256': hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]}
    finally:
        user32.CloseClipboard()


def system_telemetry() -> dict[str, Any]:
    """Cross-platform host health snapshot (RAM, Disks, CPU cores, Uptime, Screen resolution) with zero external deps."""
    import platform
    import shutil

    info: dict[str, Any] = {
        'ok': True,
        'hostname': platform.node() or 'localhost',
        'os': f'{platform.system()} {platform.release()}',
        'arch': platform.machine(),
        'cpu_logical_cores': os.cpu_count() or 1,
    }
    if os.name == 'nt':
        class _MEMSTATUSEX(ctypes.Structure):
            _fields_ = [
                ('dwLength', ctypes.c_ulong),
                ('dwMemoryLoad', ctypes.c_ulong),
                ('ullTotalPhys', ctypes.c_ulonglong),
                ('ullAvailPhys', ctypes.c_ulonglong),
                ('ullTotalPageFile', ctypes.c_ulonglong),
                ('ullAvailPageFile', ctypes.c_ulonglong),
                ('ullTotalVirtual', ctypes.c_ulonglong),
                ('ullAvailVirtual', ctypes.c_ulonglong),
                ('ullAvailExtendedVirtual', ctypes.c_ulonglong),
            ]
        ms = _MEMSTATUSEX()
        ms.dwLength = ctypes.sizeof(_MEMSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
            info['ram_total_mb'] = round(ms.ullTotalPhys / (1024 * 1024), 1)
            info['ram_free_mb'] = round(ms.ullAvailPhys / (1024 * 1024), 1)
            info['ram_used_pct'] = int(ms.dwMemoryLoad)
        ctypes.windll.kernel32.GetTickCount64.restype = ctypes.c_ulonglong
        info['uptime_seconds'] = int(ctypes.windll.kernel32.GetTickCount64() // 1000)
        try:
            info['screen'] = {
                'width': int(ctypes.windll.user32.GetSystemMetrics(0)),
                'height': int(ctypes.windll.user32.GetSystemMetrics(1)),
            }
        except Exception:
            pass
    disks: list[dict[str, Any]] = []
    for root in (['C:\\', 'D:\\'] if os.name == 'nt' else ['/']):
        if os.path.exists(root):
            try:
                du = shutil.disk_usage(root)
                disks.append({
                    'mount': root,
                    'total_gb': round(du.total / (1024 ** 3), 2),
                    'free_gb': round(du.free / (1024 ** 3), 2),
                    'used_pct': round(((du.total - du.free) / du.total) * 100, 1) if du.total else 0.0,
                })
            except OSError:
                pass
    info['disks'] = disks
    return info



def read_screen_text(
    *,
    window_title: str = '',
    region: dict[str, int] | None = None,
    image_path: str = '',
    max_lines: int = 120,
) -> dict[str, Any]:
    """Native Windows Screen & Image Text Reader (WinRT Windows.Media.Ocr + UIA Live Text Tree + Locked-Session Fallback).
    - Live interactive desktop: captures screen/region via GDI + runs Windows.Media.Ocr + UIA clickable controls.
    - Explicit image_path: runs Windows.Media.Ocr on any local PNG/JPG/BMP even in headless/locked sessions.
    - Locked/non-interactive desktop: falls back gracefully to UIA + open window titles instead of crashing.
    """
    _require_windows()
    import subprocess, tempfile
    t0 = time.perf_counter()
    lim = max(5, min(400, int(max_lines or 120)))
    if window_title and str(window_title).strip() and not image_path:
        try:
            focus_window(title_contains=str(window_title).strip()[:120])
            time.sleep(0.06)
        except Exception:
            pass

    tmp_png: Path | None = None
    cleanup_tmp = False
    frame_sha = ''
    sw, sh = screen_size()
    ocr_engine_used = 'winrt_ocr'
    desktop_locked_fallback = False

    if image_path and str(image_path).strip():
        cand = Path(str(image_path).strip()).resolve()
        if not cand.is_file():
            raise GuiDenied(f'image_path not found: {cand}')
        tmp_png = cand
        frame_sha = hashlib.sha256(cand.read_bytes()).hexdigest()[:16]
    else:
        with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as tf:
            tmp_png = Path(tf.name)
            cleanup_tmp = True
        reg_dict = region if (isinstance(region, dict) and all(k in region for k in ('x', 'y', 'width', 'height'))) else None
        try:
            cap = capture_screen(dest_path=tmp_png, region=reg_dict, include_base64=False)
            frame_sha = str(cap.get('sha256') or '')[:16]
            sw = int(cap.get('screen_width') or sw)
            sh = int(cap.get('screen_height') or sh)
        except GuiDenied:
            desktop_locked_fallback = True
            ocr_engine_used = 'uia_and_windows_fallback'
            if cleanup_tmp and tmp_png:
                tmp_png.unlink(missing_ok=True)
                tmp_png = None

    lines_out: list[dict[str, Any]] = []
    full_text = ''

    if tmp_png is not None and tmp_png.is_file():
        ps_ocr = f"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
function Await($WinRtTask, $ResultType) {{
  $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
  $netTask = $asTask.Invoke($null, @($WinRtTask))
  $netTask.Wait(-1) | Out-Null
  return $netTask.Result
}}
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrLine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrWord,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime] | Out-Null
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{str(tmp_png).replace("'", "''")}')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) {{ $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language('en-US'))) }}
$res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$items = @()
foreach ($ln in $res.Lines) {{
  if ($items.Count -ge {lim}) {{ break }}
  $words = @($ln.Words)
  if ($words.Count -eq 0) {{ continue }}
  $w0 = $words[0].BoundingRect
  $wN = $words[-1].BoundingRect
  $x = [int]$w0.X; $y = [int]$w0.Y
  $w = [int]([Math]::Max(1, ($wN.X + $wN.Width) - $w0.X))
  $h = [int]([Math]::Max(1, $w0.Height))
  $items += @{{ text = $ln.Text; x = $x; y = $y; width = $w; height = $h }}
}}
$stream.Dispose()
@{{ text = $res.Text; lines = $items }} | ConvertTo-Json -Compress -Depth 4
"""
        try:
            proc = subprocess.run(
                ['powershell.exe', '-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-EncodedCommand', base64.b64encode(ps_ocr.encode('utf-16-le')).decode('ascii')],
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
                timeout=12,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000),
            )
            if proc.returncode == 0 and proc.stdout.strip().startswith('{'):
                parsed = json.loads(proc.stdout.strip())
                full_text = str(parsed.get('text') or '').strip()
                raw_lines = parsed.get('lines') or []
                if isinstance(raw_lines, dict):
                    raw_lines = [raw_lines]
                lines_out = raw_lines[:lim]
            else:
                ocr_engine_used = 'uia_fallback'
        except Exception:
            ocr_engine_used = 'uia_fallback'
        finally:
            if cleanup_tmp and tmp_png:
                tmp_png.unlink(missing_ok=True)

    ui_elems: list[dict[str, Any]] = []
    if not image_path:
        try:
            uia = ui_turbo(action='inspect', window_title=window_title, max_elements=min(40, lim))
            for el in (uia.get('elements') or []):
                nm = str(el.get('name') or '').strip()
                if nm:
                    ui_elems.append({
                        'name': nm[:120],
                        'type': el.get('control_type', ''),
                        'center_x': el.get('center_x'),
                        'center_y': el.get('center_y'),
                    })
        except Exception:
            pass
        if not full_text:
            parts = [e['name'] for e in ui_elems]
            if not parts:
                try:
                    wins = list_windows(filter_title=window_title, limit=25)
                    parts = [str(w.get('title') or '') for w in (wins.get('windows') or []) if w.get('title')]
                except Exception:
                    pass
            full_text = '\n'.join(parts) or ('[Desktop bloqueado ou em segundo plano; desbloqueie a tela ou informe image_path para OCR]' if desktop_locked_fallback else '')

    return {
        'ok': True,
        'engine': ocr_engine_used,
        'desktop_non_interactive_fallback': desktop_locked_fallback,
        'screen_width': sw,
        'screen_height': sh,
        'frame_sha256': frame_sha,
        'text': full_text[:12000],
        'lines_count': len(lines_out),
        'lines': lines_out,
        'ui_controls_count': len(ui_elems),
        'ui_controls': ui_elems[:30],
        'duration_ms': round((time.perf_counter() - t0) * 1000, 1),
    }



