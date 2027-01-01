"""Microsoft Store (MSIX) edition: the Store updates the app, and other programs start it by its alias."""
from __future__ import annotations

import ctypes
import os
from pathlib import Path

ALIAS = 'DesktopControlNexus.exe'
_NO_PACKAGE = 15700  # APPMODEL_ERROR_NO_PACKAGE


def is_store_package() -> bool:
    """True when Windows runs this process from an installed MSIX package."""
    if os.name != 'nt':
        return False
    try:
        size = ctypes.c_uint32(0)
        return ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(size), None) != _NO_PACKAGE
    except (AttributeError, OSError):
        return False


def alias_path() -> Path:
    """Path that stays the same across Store updates. The real folder changes with every version."""
    return Path(os.environ['LOCALAPPDATA']) / 'Microsoft' / 'WindowsApps' / ALIAS
