# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared protocols and exceptions for platform input backends."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from anki_8bitdo_micro.device import ButtonEvent, DeviceInfo, DirectionEvent


class DeviceConnectionError(Exception):
    """Raised when the controller cannot be opened."""


class DeviceDisconnectedError(DeviceConnectionError):
    """Raised when an open controller disappears or stops responding."""


class UnsupportedPlatformError(Exception):
    """Raised when the operating system has no controller input backend."""


class InputHandle(Protocol):
    """Open controller handle consumed by the Anki runtime loop."""

    info: DeviceInfo

    def file_descriptor(self) -> int | None:
        """Return a readable descriptor, or None when polling is required."""
        ...

    def poll(self) -> list[ButtonEvent | DirectionEvent]:
        """Return input edges observed since the previous poll."""
        ...

    def is_connected(self) -> bool:
        """Return whether the controller is still present."""
        ...

    def close(self) -> None:
        """Release native resources held by the handle."""
        ...


class InputBackend(Protocol):
    """Platform-specific controller discovery and opening."""

    name: str

    def find_device(self, *, device_name: str, vendor: str, product: str) -> DeviceInfo | None:
        """Return the matching controller, or None when it is absent."""
        ...

    def open_device(self, info: DeviceInfo) -> InputHandle:
        """Open the controller described by info."""
        ...


def parse_hex_id(value: str, default: str) -> int:
    """Parse a hexadecimal vendor or product identifier."""
    text = (value or default).strip().lower().removeprefix("0x")
    try:
        return int(text, 16)
    except ValueError:
        return int(default, 16)


def format_hex_id(value: int) -> str:
    """Format a numeric identifier as four lowercase hexadecimal digits."""
    return f"{value:04x}"
