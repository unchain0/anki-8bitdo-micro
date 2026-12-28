# SPDX-License-Identifier: AGPL-3.0-or-later
"""Linux evdev input backend for the 8BitDo Micro controller."""

from __future__ import annotations

import errno
import os
from contextlib import suppress
from pathlib import Path

from anki_8bitdo_micro.device import (
    ButtonEvent,
    DeviceInfo,
    DirectionEvent,
    EventDecoder,
    find_micro_device,
)

from .base import DeviceConnectionError, DeviceDisconnectedError

_DISCONNECT_ERRNOS = (errno.ENODEV, errno.EIO, errno.EBADF)
_READ_SIZE = 4096
_CLOSED_ERROR = "evdev device closed"
_DISCONNECTED_ERROR = "evdev device is closed"


class LinuxHandle:
    """Open Linux evdev file descriptor and its event decoder."""

    def __init__(self, info: DeviceInfo) -> None:
        """Open info.path as a nonblocking evdev descriptor."""
        self.info = info
        self._fd: int | None = None
        self._decoder = EventDecoder()
        try:
            self._fd = os.open(info.path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            raise DeviceConnectionError(str(exc)) from exc

    def file_descriptor(self) -> int | None:
        """Return the evdev file descriptor for QSocketNotifier."""
        return self._fd

    def poll(self) -> list[ButtonEvent | DirectionEvent]:
        """Read and decode all currently available evdev events."""
        events: list[ButtonEvent | DirectionEvent] = []
        while True:
            data = self._read()
            if data is None:
                return events
            if not data:
                raise DeviceDisconnectedError(_CLOSED_ERROR)
            events.extend(self._decoder.feed_bytes(data))

    def _read(self) -> bytes | None:
        if self._fd is None:
            raise DeviceDisconnectedError(_DISCONNECTED_ERROR)
        try:
            return os.read(self._fd, _READ_SIZE)
        except BlockingIOError:
            return None
        except OSError as exc:
            return self._map_os_error(exc)

    @staticmethod
    def _map_os_error(error: OSError) -> bytes:
        if error.errno in _DISCONNECT_ERRNOS:
            raise DeviceDisconnectedError(str(error)) from error
        raise error

    def is_connected(self) -> bool:
        """Return whether the evdev node still exists."""
        if self._fd is None:
            return False
        return Path(self.info.path).exists()

    def close(self) -> None:
        """Close the evdev descriptor."""
        if self._fd is None:
            return
        with suppress(OSError):
            os.close(self._fd)
        self._fd = None


class LinuxBackend:
    """Discover and open Linux evdev controller nodes."""

    name = "linux"

    def find_device(self, *, device_name: str, vendor: str, product: str) -> DeviceInfo | None:
        """Find the 8BitDo Micro input node in sysfs."""
        return find_micro_device(device_name, vendor, product)

    def open_device(self, info: DeviceInfo) -> LinuxHandle:
        """Open the evdev node described by info."""
        return LinuxHandle(info)
