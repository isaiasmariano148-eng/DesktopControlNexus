"""Desktop Control Nexus v1.4.0 — Zero-Dependency Native Windows GUI Remote Control.

Provides real screen capture (pure-Python PNG via Win32 BitBlt/GetDIBits + zlib),
mouse movement/click/scroll, Unicode keyboard typing & hotkeys (Win32 SendInput),
window listing/focusing (EnumWindows/SetForegroundWindow), and safe browser URL opening.

Imports cleanly on Linux/macOS (Docker / Glama introspection) with zero external packages.
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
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
) -> dict[str, Any]:
    """Capture desktop screen (or region) to lossless PNG via Win32 GDI BitBlt."""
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

    hdc_screen = user32.GetDC(None)
    if not hdc_screen:
        raise GuiDenied('Unable to acquire screen DC')
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
    old = gdi32.SelectObject(hdc_mem, hbmp)
    try:
        CAPTUREBLT = 0x40000000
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
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # negative = top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        buf = ctypes.create_string_buffer(w * h * 4)
        lines = gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bmi), DIB_RGB_COLORS)
        if lines == 0:
            raise GuiDenied('Screen capture GetDIBits failed')
        png_bytes = encode_rgba_to_png(w, h, buf.raw)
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
        'width': w,
        'height': h,
        'screen_width': full_w,
        'screen_height': full_h,
        'region': {'x': x, 'y': y, 'width': w, 'height': h},
        'bytes': len(png_bytes),
        'sha256': sha,
        'path': saved_path,
    }
    if include_base64:
        if len(png_bytes) > 2_000_000:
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


def _uia_native_act(
    window_title: str,
    ops: list[dict[str, Any]],
) -> dict[str, Any]:
    """Execute UIA InvokePattern / TogglePattern / ValuePattern directly via .NET UIAutomationClient.

    Works even when Win32 SetCursorPos is blocked (background session / UAC) and is 5-10x faster
    than pixel-based mouse travel for multi-field form filling.
    """
    import json as _json
    import subprocess as _sp

    ps_exec = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$winFilter = $env:NEXUS_UIA_WIN
$ops = ($env:NEXUS_UIA_OPS | ConvertFrom-Json)
$root = [System.Windows.Automation.AutomationElement]::RootElement
$target = $null
if ($winFilter) {
  $wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
  foreach ($w in $wins) {
    try {
      if ($w.Current.Name -and $w.Current.Name.ToLower().Contains($winFilter.ToLower())) { $target = $w; break }
    } catch {}
  }
}
if (-not $target) { $target = [System.Windows.Automation.AutomationElement]::FocusedElement }
if (-not $target) { $target = $root }
$ctProp = [System.Windows.Automation.AutomationElement]::ControlTypeProperty
$conds = @(
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Edit)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Button)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::CheckBox)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::RadioButton)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::ComboBox)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Hyperlink))
)
$orCond = New-Object System.Windows.Automation.OrCondition($conds)
$all = $target.FindAll([System.Windows.Automation.TreeScope]::Descendants, $orCond)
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
        if ($kind -eq 'click' -and $ct -in @('Button','CheckBox','RadioButton','Hyperlink')) { $matched = $el; break }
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
  [void]$results.Add(@{ element_name = [string]$matched.Current.Name; ok = $done; method = $method })
}
@{ ok = $true; window = [string]$target.Current.Name; results = $results } | ConvertTo-Json -Depth 5 -Compress
"""
    env = dict(os.environ)
    env['NEXUS_UIA_WIN'] = str(window_title or '')[:120]
    env['NEXUS_UIA_OPS'] = _json.dumps(ops, ensure_ascii=False)
    creationflags = getattr(_sp, 'CREATE_NO_WINDOW', 0x08000000)
    proc = _sp.run(
        ['powershell.exe', '-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-Command', ps_exec],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=12,
        env=env,
        creationflags=creationflags,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return {'ok': False, 'results': []}
    data = _json.loads(proc.stdout.strip())
    res = data.get('results') or []
    if isinstance(res, dict):
        res = [res]
    return {'ok': True, 'window': data.get('window', ''), 'results': res}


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
    """Turbo UI Automation Booster (Pro / Ultra / Business / Owner):
    Reads the live Windows Accessibility / UI Automation tree with semantic metadata
    (name, control_type, help_text/tooltip, current value, enabled state, Set-of-Mark index)
    and supports ultra-fast single click/type OR multi-field atomic `batch_fill` without pixel guesswork.
    Zero external packages — uses built-in Windows .NET UIAutomationClient with CREATE_NO_WINDOW.
    """
    _require_windows()
    import json as _json
    import subprocess as _sp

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
    if window_title:
        try:
            focus_window(title_contains=window_title)
            time.sleep(0.15)
        except Exception:
            pass

    ps_code = r"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$winFilter = $env:NEXUS_UIA_WIN
$nameFilter = $env:NEXUS_UIA_NAME
$typeFilter = $env:NEXUS_UIA_TYPE
$maxN = [int]$env:NEXUS_UIA_MAX
$root = [System.Windows.Automation.AutomationElement]::RootElement
$target = $null
if ($winFilter) {
  $wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
  foreach ($w in $wins) {
    if ($w.Current.Name -and $w.Current.Name.ToLower().Contains($winFilter.ToLower())) { $target = $w; break }
  }
}
if (-not $target) {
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
}
if (-not $target) { $target = $root }
$cond = [System.Windows.Automation.Condition]::TrueCondition
$all = $target.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
$out = New-Object System.Collections.ArrayList
$idx = 0
foreach ($el in $all) {
  if ($out.Count -ge $maxN) { break }
  try {
    $c = $el.Current
    if ($c.IsOffscreen) { continue }
    $nm = [string]$c.Name
    $ht = [string]$c.HelpText
    $ct = [string]$c.ControlType.ProgrammaticName
    $ct = $ct -replace '^ControlType\.', ''
    if (-not $nm -and -not $ht -and $ct -notin @('Edit','ComboBox','Document')) { continue }
    if ($nameFilter -and -not ($nm.ToLower().Contains($nameFilter.ToLower()) -or $ht.ToLower().Contains($nameFilter.ToLower()))) { continue }
    if ($typeFilter -and $ct.ToLower() -ne $typeFilter.ToLower()) { continue }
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
@{ window = [string]$target.Current.Name; count = $out.Count; elements = $out } | ConvertTo-Json -Depth 5 -Compress
"""
    env = dict(os.environ)
    env['NEXUS_UIA_WIN'] = str(window_title or '')[:120]
    env['NEXUS_UIA_NAME'] = '' if act == 'batch_fill' else str(element_name or '')[:120]
    env['NEXUS_UIA_TYPE'] = '' if act == 'batch_fill' else str(control_type or '')[:40]
    env['NEXUS_UIA_MAX'] = str(100 if act == 'batch_fill' else lim)
    creationflags = getattr(_sp, 'CREATE_NO_WINDOW', 0x08000000)
    proc = _sp.run(
        ['powershell.exe', '-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-Command', ps_code],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=12,
        env=env,
        creationflags=creationflags,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise GuiDenied(f'UI Automation inspection unavailable ({(proc.stderr or "").strip()[:160]})')
    data = _json.loads(proc.stdout.strip())
    elements = data.get('elements') or []
    if isinstance(elements, dict):
        elements = [elements]

    if act == 'inspect':
        return {'ok': True, 'action': act, 'window': data.get('window', ''), 'count': len(elements), 'elements': elements}

    if act == 'batch_fill':
        ops: list[dict[str, Any]] = []
        for st in (steps or [])[:20]:
            en = str(st.get('element_name') or '').strip()
            txt = st.get('text')
            kind = str(st.get('kind') or ('click' if txt is None else 'type'))
            ops.append({'element_name': en, 'kind': kind, 'text': '' if txt is None else str(txt)})
        if submit_button:
            ops.append({'element_name': str(submit_button).strip(), 'kind': 'click', 'text': ''})
        native = _uia_native_act(window_title, ops)
        native_res = native.get('results') or []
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
            # Fallback to Win32 mouse/keyboard if control did not support native UIA pattern
            en_l = op['element_name'].lower()
            match = next((e for e in elements if en_l in str(e.get('name', '')).lower() or en_l in str(e.get('help_text', '')).lower()), None)
            if not match:
                raise GuiDenied(f'batch_fill element not found: "{op["element_name"]}"')
            mouse_click(int(match['center']['x']), int(match['center']['y']), button='left', clicks=1)
            if op['kind'] == 'type':
                time.sleep(0.05)
                keyboard_type(op['text'])
                filled.append({'element': match['name'], 'chars': len(op['text']), 'method': 'Win32Fallback'})
            else:
                if submit_button and idx_op == len(ops) - 1:
                    submitted = match['name']
                else:
                    filled.append({'element': match['name'], 'chars': 0, 'method': 'Win32Fallback'})
        return {'ok': True, 'action': act, 'window': data.get('window', ''), 'filled': filled, 'submitted': submitted}

    if not elements:
        raise GuiDenied(f'No visible UI element matching "{element_name}"')
    chosen = elements[0]
    if act == 'click_element':
        native = _uia_native_act(window_title, [{'element_name': element_name, 'kind': 'click', 'text': ''}])
        nr = (native.get('results') or [{}])[0]
        if nr.get('ok'):
            return {'ok': True, 'action': act, 'window': data.get('window', ''), 'element': chosen, 'method': nr.get('method')}
        cx, cy = int(chosen['center']['x']), int(chosen['center']['y'])
        click_res = mouse_click(cx, cy, button='left', clicks=1)
        return {'ok': True, 'action': act, 'window': data.get('window', ''), 'element': chosen, 'click': click_res, 'method': 'Win32Fallback'}

    native = _uia_native_act(window_title, [{'element_name': element_name, 'kind': 'type', 'text': text}])
    nr = (native.get('results') or [{}])[0]
    if nr.get('ok'):
        return {'ok': True, 'action': act, 'window': data.get('window', ''), 'element': chosen, 'method': nr.get('method'), 'typed': {'ok': True, 'chars': len(text)}}
    cx, cy = int(chosen['center']['x']), int(chosen['center']['y'])
    click_res = mouse_click(cx, cy, button='left', clicks=1)
    time.sleep(0.08)
    type_res = keyboard_type(text)
    return {'ok': True, 'action': act, 'window': data.get('window', ''), 'element': chosen, 'click': click_res, 'typed': type_res, 'method': 'Win32Fallback'}
