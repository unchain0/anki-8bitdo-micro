# SPDX-License-Identifier: AGPL-3.0-or-later
"""Platform input backend selection for the 8BitDo Micro controller."""

from __future__ import annotations

import sys

from .base import (
    DeviceConnectionError,
    DeviceDisconnectedError,
    InputBackend,
    InputHandle,
    UnsupportedPlatformError,
)
from .linux import LinuxBackend
from .macos import MacBackend
from .windows import WindowsBackend

_UNSUPPORTED_PLATFORM_ERROR = "unsupported platform for 8BitDo Micro input"


def create_backend(platform: str | None = None) -> InputBackend:
    """Return the input backend for the running operating system."""
    target = sys.platform if platform is None else platform
    if target.startswith("linux"):
        return LinuxBackend()
    if target == "win32":
        return WindowsBackend()
    if target == "darwin":
        return MacBackend()
    raise UnsupportedPlatformError(_UNSUPPORTED_PLATFORM_ERROR)


__all__ = [
    "DeviceConnectionError",
    "DeviceDisconnectedError",
    "InputBackend",
    "InputHandle",
    "UnsupportedPlatformError",
    "create_backend",
]
