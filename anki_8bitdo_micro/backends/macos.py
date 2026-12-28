# SPDX-License-Identifier: AGPL-3.0-or-later
"""macOS IOKit HID backend for the 8BitDo Micro controller."""

from __future__ import annotations

import ctypes
import ctypes.util
from queue import Empty, SimpleQueue
from typing import Protocol, cast

from anki_8bitdo_micro.device import ButtonEvent, DeviceInfo, DirectionEvent

from .base import (
    DeviceConnectionError,
    DeviceDisconnectedError,
    UnsupportedPlatformError,
    format_hex_id,
    parse_hex_id,
)
from .gamepad_state import HidStateTracker, StateDecoder

HidUpdate = tuple[int, int, int, int, int]

_DEFAULT_VENDOR = "2dc8"
_DEFAULT_PRODUCT = "9020"
_FALLBACK_PRODUCT_NAME = "8BitDo Micro gamepad"
_CF_UTF8_ENCODING = 0x0800_0100
_CF_NUMBER_SINT32 = 3
_PROPERTY_BUFFER_SIZE = 256
_IORETURN_SUCCESS = 0
_FRAMEWORK_ERROR = "macOS IOKit HID frameworks are unavailable"
_CF_STRING_ERROR = "cannot create CoreFoundation string"
_CF_NUMBER_ERROR = "cannot create CoreFoundation number"
_CF_DICTIONARY_ERROR = "cannot create CoreFoundation matching dictionary"
_NO_DEVICE_ERROR = "8BitDo Micro HID device not found"
_DEVICE_OPEN_ERROR = "cannot open 8BitDo Micro HID manager"
_DISCONNECTED_ERROR = "HID device disconnected"
_PRODUCT_KEY = "Product"
_VENDOR_KEY = "VendorID"
_PRODUCT_ID_KEY = "ProductID"
_COREFOUNDATION_FALLBACK = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
_IOKIT_FALLBACK = "/System/Library/Frameworks/IOKit.framework/IOKit"

_VALUE_CALLBACK = ctypes.CFUNCTYPE(
    None, ctypes.c_void_p, ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p
)
_DEVICE_CALLBACK = ctypes.CFUNCTYPE(
    None, ctypes.c_void_p, ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p
)


class _CFDictionaryKeyCallbacks(ctypes.Structure):
    """CFDictionaryKeyCallBacks layout for kCFTypeDictionaryKeyCallBacks."""

    _fields_ = [
        ("version", ctypes.c_long),
        ("retain", ctypes.c_void_p),
        ("release", ctypes.c_void_p),
        ("copy_description", ctypes.c_void_p),
        ("equal", ctypes.c_void_p),
        ("hash", ctypes.c_void_p),
    ]


class _CFDictionaryValueCallbacks(ctypes.Structure):
    """CFDictionaryValueCallBacks layout for kCFTypeDictionaryValueCallBacks."""

    _fields_ = [
        ("version", ctypes.c_long),
        ("retain", ctypes.c_void_p),
        ("release", ctypes.c_void_p),
        ("copy_description", ctypes.c_void_p),
        ("equal", ctypes.c_void_p),
    ]


class MacSessionApi(Protocol):
    """Open macOS HID session used by the controller runtime."""

    def poll(self) -> list[HidUpdate]:
        """Return HID element updates queued since the previous poll."""
        ...

    def is_connected(self) -> bool:
        """Return whether the matched HID device is still connected."""
        ...

    def close(self) -> None:
        """Close the HID manager and release callbacks."""
        ...


class MacApi(Protocol):
    """macOS HID enumeration and session opening API."""

    def find_device(self, vendor: int, product: int) -> tuple[str, str] | None:
        """Return (path, product name) for the matching HID device."""
        ...

    def open_session(self, vendor: int, product: int) -> MacSessionApi:
        """Open a HID session for the matching vendor and product."""
        ...


class MacHandle:
    """Open macOS HID session decoded through shared state tracking."""

    def __init__(self, info: DeviceInfo, session: MacSessionApi) -> None:
        """Store device info and the open native session."""
        self.info = info
        self._session = session
        self._tracker = HidStateTracker()
        self._decoder = StateDecoder()

    def file_descriptor(self) -> int | None:
        """Return None because macOS HID input is polled."""
        return None

    def poll(self) -> list[ButtonEvent | DirectionEvent]:
        """Drain HID updates and emit changed input edges."""
        if not self._session.is_connected():
            raise DeviceDisconnectedError(_DISCONNECTED_ERROR)
        events: list[ButtonEvent | DirectionEvent] = []
        for usage_page, usage, value, logical_min, logical_max in self._session.poll():
            state = self._tracker.update(usage_page, usage, value, logical_min, logical_max)
            events.extend(self._decoder.feed(state))
        return events

    def is_connected(self) -> bool:
        """Return whether the HID session still has its device."""
        return self._session.is_connected()

    def close(self) -> None:
        """Close the native HID session."""
        self._session.close()


class MacBackend:
    """Discover and open macOS IOKit HID controller sessions."""

    name = "macos"

    def __init__(self, api: MacApi | None = None) -> None:
        """Initialize the backend with an optional injected API."""
        self._api = api

    def _get_api(self) -> MacApi:
        if self._api is None:
            self._api = MacIOKitApi()
        return self._api

    def find_device(self, *, device_name: str, vendor: str, product: str) -> DeviceInfo | None:
        """Find the matching IOKit HID device."""
        vendor_id = parse_hex_id(vendor, _DEFAULT_VENDOR)
        product_id = parse_hex_id(product, _DEFAULT_PRODUCT)
        found = self._get_api().find_device(vendor_id, product_id)
        if found is None:
            return None
        path, found_name = found
        return DeviceInfo(
            path=path,
            name=found_name or device_name,
            vendor=format_hex_id(vendor_id),
            product=format_hex_id(product_id),
        )

    def open_device(self, info: DeviceInfo) -> MacHandle:
        """Open the matching HID device and return a decoded handle."""
        vendor_id = parse_hex_id(info.vendor, _DEFAULT_VENDOR)
        product_id = parse_hex_id(info.product, _DEFAULT_PRODUCT)
        try:
            session = self._get_api().open_session(vendor_id, product_id)
        except DeviceConnectionError:
            raise
        except OSError as exc:
            raise DeviceConnectionError(str(exc)) from exc
        return MacHandle(info, session)


class MacIOKitApi:
    """ctypes wrapper around IOKit HID Manager and CoreFoundation."""

    def __init__(self) -> None:
        """Load macOS frameworks and configure C call signatures."""
        self._cf = _load_framework("CoreFoundation", _COREFOUNDATION_FALLBACK)
        self._iokit = _load_framework("IOKit", _IOKIT_FALLBACK)
        self._default_mode = cast(
            "ctypes.c_void_p",
            _load_symbol(ctypes.c_void_p, self._cf, "kCFRunLoopDefaultMode"),
        )
        self._key_callbacks = cast(
            "_CFDictionaryKeyCallbacks",
            _load_symbol(
                _CFDictionaryKeyCallbacks,
                self._cf,
                "kCFTypeDictionaryKeyCallBacks",
            ),
        )
        self._value_callbacks = cast(
            "_CFDictionaryValueCallbacks",
            _load_symbol(
                _CFDictionaryValueCallbacks,
                self._cf,
                "kCFTypeDictionaryValueCallBacks",
            ),
        )
        self._configure_core_foundation()
        self._configure_iokit()

    def _configure_core_foundation(self) -> None:
        functions = self._cf
        functions.CFStringCreateWithCString.restype = ctypes.c_void_p
        functions.CFStringCreateWithCString.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_uint32,
        ]
        functions.CFStringGetCString.restype = ctypes.c_bool
        functions.CFStringGetCString.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_long,
            ctypes.c_uint32,
        ]
        functions.CFNumberCreate.restype = ctypes.c_void_p
        functions.CFNumberCreate.argtypes = [
            ctypes.c_void_p,
            ctypes.c_long,
            ctypes.POINTER(ctypes.c_int32),
        ]
        functions.CFNumberGetValue.restype = ctypes.c_bool
        functions.CFNumberGetValue.argtypes = [
            ctypes.c_void_p,
            ctypes.c_long,
            ctypes.c_void_p,
        ]
        functions.CFDictionaryCreate.restype = ctypes.c_void_p
        functions.CFDictionaryCreate.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_long,
            ctypes.POINTER(_CFDictionaryKeyCallbacks),
            ctypes.POINTER(_CFDictionaryValueCallbacks),
        ]
        functions.CFGetTypeID.restype = ctypes.c_ulong
        functions.CFGetTypeID.argtypes = [ctypes.c_void_p]
        functions.CFStringGetTypeID.restype = ctypes.c_ulong
        functions.CFStringGetTypeID.argtypes = []
        functions.CFRelease.restype = None
        functions.CFRelease.argtypes = [ctypes.c_void_p]
        functions.CFSetGetCount.restype = ctypes.c_long
        functions.CFSetGetCount.argtypes = [ctypes.c_void_p]
        functions.CFSetGetValues.restype = None
        functions.CFSetGetValues.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        functions.CFRunLoopGetCurrent.restype = ctypes.c_void_p
        functions.CFRunLoopGetCurrent.argtypes = []

    def _configure_iokit(self) -> None:
        functions = self._iokit
        functions.IOHIDManagerCreate.restype = ctypes.c_void_p
        functions.IOHIDManagerCreate.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        functions.IOHIDManagerSetDeviceMatching.restype = None
        functions.IOHIDManagerSetDeviceMatching.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        functions.IOHIDManagerRegisterInputValueCallback.restype = None
        functions.IOHIDManagerRegisterInputValueCallback.argtypes = [
            ctypes.c_void_p,
            _VALUE_CALLBACK,
            ctypes.c_void_p,
        ]
        functions.IOHIDManagerRegisterDeviceRemovalCallback.restype = None
        functions.IOHIDManagerRegisterDeviceRemovalCallback.argtypes = [
            ctypes.c_void_p,
            _DEVICE_CALLBACK,
            ctypes.c_void_p,
        ]
        functions.IOHIDManagerScheduleWithRunLoop.restype = None
        functions.IOHIDManagerScheduleWithRunLoop.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        functions.IOHIDManagerUnscheduleFromRunLoop.restype = None
        functions.IOHIDManagerUnscheduleFromRunLoop.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        functions.IOHIDManagerOpen.restype = ctypes.c_int32
        functions.IOHIDManagerOpen.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        functions.IOHIDManagerClose.restype = ctypes.c_int32
        functions.IOHIDManagerClose.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        functions.IOHIDManagerCopyDevices.restype = ctypes.c_void_p
        functions.IOHIDManagerCopyDevices.argtypes = [ctypes.c_void_p]
        functions.IOHIDDeviceGetProperty.restype = ctypes.c_void_p
        functions.IOHIDDeviceGetProperty.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self._configure_iokit_values()

    def _configure_iokit_values(self) -> None:
        functions = self._iokit
        functions.IOHIDValueGetElement.restype = ctypes.c_void_p
        functions.IOHIDValueGetElement.argtypes = [ctypes.c_void_p]
        functions.IOHIDValueGetIntegerValue.restype = ctypes.c_long
        functions.IOHIDValueGetIntegerValue.argtypes = [ctypes.c_void_p]
        functions.IOHIDElementGetUsagePage.restype = ctypes.c_uint32
        functions.IOHIDElementGetUsagePage.argtypes = [ctypes.c_void_p]
        functions.IOHIDElementGetUsage.restype = ctypes.c_uint32
        functions.IOHIDElementGetUsage.argtypes = [ctypes.c_void_p]
        functions.IOHIDElementGetLogicalMin.restype = ctypes.c_long
        functions.IOHIDElementGetLogicalMin.argtypes = [ctypes.c_void_p]
        functions.IOHIDElementGetLogicalMax.restype = ctypes.c_long
        functions.IOHIDElementGetLogicalMax.argtypes = [ctypes.c_void_p]

    def find_device(self, vendor: int, product: int) -> tuple[str, str] | None:
        """Return (path, product name) for the matching HID device."""
        manager = self.create_manager(vendor, product)
        if not manager:
            return None
        opened = False
        try:
            if not self.open_manager(manager):
                return None
            opened = True
            name = self._manager_device_name(manager, vendor, product)
            if name is None:
                return None
            path = f"iokit:{format_hex_id(vendor)}:{format_hex_id(product)}"
            return path, name
        finally:
            self.close_manager(manager, scheduled=False, opened=opened)

    def _manager_device_name(self, manager: int, vendor: int, product: int) -> str | None:
        device = self.find_in_manager(manager, vendor, product)
        if device is None:
            return None
        return self._property_string(device, _PRODUCT_KEY) or _FALLBACK_PRODUCT_NAME

    def create_manager(self, vendor: int, product: int) -> int:
        """Create an IOHIDManager matching the vendor and product IDs."""
        manager = self._iokit.IOHIDManagerCreate(None, 0)
        if not manager:
            return 0
        try:
            matching = self._matching_dictionary(vendor, product)
        except Exception:
            self._cf.CFRelease(manager)
            raise
        self._iokit.IOHIDManagerSetDeviceMatching(manager, matching)
        self._cf.CFRelease(matching)
        return int(manager)

    def _matching_dictionary(self, vendor: int, product: int) -> int:
        refs: list[int] = []
        try:
            key_vendor = self._cf_string(_VENDOR_KEY)
            refs.append(key_vendor)
            key_product = self._cf_string(_PRODUCT_ID_KEY)
            refs.append(key_product)
            value_vendor = self._cf_number(vendor)
            refs.append(value_vendor)
            value_product = self._cf_number(product)
            refs.append(value_product)
            keys = (ctypes.c_void_p * 2)(key_vendor, key_product)
            values = (ctypes.c_void_p * 2)(value_vendor, value_product)
            dictionary = self._cf.CFDictionaryCreate(
                None,
                keys,
                values,
                2,
                ctypes.byref(self._key_callbacks),
                ctypes.byref(self._value_callbacks),
            )
        finally:
            for ref in refs:
                self._cf.CFRelease(ref)
        if not dictionary:
            raise DeviceConnectionError(_CF_DICTIONARY_ERROR)
        return int(dictionary)

    def _cf_number(self, value: int) -> int:
        raw = ctypes.c_int32(value)
        ref = self._cf.CFNumberCreate(None, _CF_NUMBER_SINT32, ctypes.byref(raw))
        if not ref:
            raise DeviceConnectionError(_CF_NUMBER_ERROR)
        return int(ref)

    def register_callbacks(
        self,
        manager: int,
        value_callback: object,
        removal_callback: object,
    ) -> None:
        """Register input-value and device-removal callbacks."""
        self._iokit.IOHIDManagerRegisterInputValueCallback(manager, value_callback, None)
        self._iokit.IOHIDManagerRegisterDeviceRemovalCallback(manager, removal_callback, None)

    def schedule_manager(self, manager: int) -> None:
        """Schedule the HID manager on the current CoreFoundation run loop."""
        run_loop = self._cf.CFRunLoopGetCurrent()
        self._iokit.IOHIDManagerScheduleWithRunLoop(manager, run_loop, self._default_mode)

    def open_manager(self, manager: int) -> bool:
        """Open the HID manager and return whether it succeeded."""
        result = int(self._iokit.IOHIDManagerOpen(manager, 0))
        return result == _IORETURN_SUCCESS

    def close_manager(self, manager: int, *, scheduled: bool, opened: bool) -> None:
        """Unschedule, close, and release the HID manager."""
        if scheduled:
            run_loop = self._cf.CFRunLoopGetCurrent()
            self._iokit.IOHIDManagerUnscheduleFromRunLoop(manager, run_loop, self._default_mode)
        if opened:
            self._iokit.IOHIDManagerClose(manager, 0)
        self._cf.CFRelease(manager)

    def find_in_manager(self, manager: int, vendor: int, product: int) -> int | None:
        """Find the matching IOHIDDevice in an open manager."""
        devices = self._iokit.IOHIDManagerCopyDevices(manager)
        if not devices:
            return None
        try:
            return self._first_matching_device(int(devices), vendor, product)
        finally:
            self._cf.CFRelease(devices)

    def _first_matching_device(self, devices: int, vendor: int, product: int) -> int | None:
        count = int(self._cf.CFSetGetCount(devices))
        if count <= 0:
            return None
        values = (ctypes.c_void_p * count)()
        self._cf.CFSetGetValues(devices, values)
        addresses = [int(raw or 0) for raw in values]
        return self._first_matching_address(addresses, vendor, product)

    def _first_matching_address(
        self, addresses: list[int], vendor: int, product: int
    ) -> int | None:
        for device in addresses:
            if not device:
                continue
            if self.device_matches(device, vendor, product):
                return device
        return None

    def device_matches(self, device: int, vendor: int, product: int) -> bool:
        """Return whether a HID device matches vendor and product IDs."""
        if self._property_int(device, _VENDOR_KEY) != vendor:
            return False
        return self._property_int(device, _PRODUCT_ID_KEY) == product

    def _get_property(self, device: int, key: str) -> int | None:
        key_ref = self._cf_string(key)
        try:
            prop = self._iokit.IOHIDDeviceGetProperty(device, key_ref)
        finally:
            self._cf.CFRelease(key_ref)
        if not prop:
            return None
        return int(prop)

    def _cf_string(self, text: str) -> int:
        ref = self._cf.CFStringCreateWithCString(None, text.encode("utf-8"), _CF_UTF8_ENCODING)
        if not ref:
            raise DeviceConnectionError(_CF_STRING_ERROR)
        return int(ref)

    def _property_int(self, device: int, key: str) -> int | None:
        prop = self._get_property(device, key)
        if prop is None:
            return None
        value = ctypes.c_int32()
        ok = self._cf.CFNumberGetValue(
            prop,
            _CF_NUMBER_SINT32,
            ctypes.cast(ctypes.byref(value), ctypes.c_void_p),
        )
        if not ok:
            return None
        return int(value.value)

    def _property_string(self, device: int, key: str) -> str | None:
        prop = self._get_property(device, key)
        if prop is None:
            return None
        if self._cf.CFGetTypeID(prop) != self._cf.CFStringGetTypeID():
            return None
        buffer = ctypes.create_string_buffer(_PROPERTY_BUFFER_SIZE)
        ok = self._cf.CFStringGetCString(
            prop,
            ctypes.cast(buffer, ctypes.c_void_p),
            _PROPERTY_BUFFER_SIZE,
            _CF_UTF8_ENCODING,
        )
        if not ok:
            return None
        return buffer.value.decode("utf-8", errors="replace")

    def read_update(self, value_ref: int) -> HidUpdate | None:
        """Extract a HID usage update from an IOHIDValue reference."""
        element = self._iokit.IOHIDValueGetElement(value_ref)
        if not element:
            return None
        usage_page = int(self._iokit.IOHIDElementGetUsagePage(element))
        usage = int(self._iokit.IOHIDElementGetUsage(element))
        value = int(self._iokit.IOHIDValueGetIntegerValue(value_ref))
        logical_min = int(self._iokit.IOHIDElementGetLogicalMin(element))
        logical_max = int(self._iokit.IOHIDElementGetLogicalMax(element))
        return usage_page, usage, value, logical_min, logical_max

    def open_session(self, vendor: int, product: int) -> MacSessionApi:
        """Open a HID manager session for the matching device."""
        return _MacSession(self, vendor, product)


class _MacSession:
    """Live macOS HID manager session with callback-fed update queue."""

    def __init__(self, api: MacIOKitApi, vendor: int, product: int) -> None:
        """Create the manager, callbacks, and open the target device."""
        self._api = api
        self._queue: SimpleQueue[HidUpdate] = SimpleQueue()
        self._manager = api.create_manager(vendor, product)
        if not self._manager:
            raise DeviceConnectionError(_NO_DEVICE_ERROR)
        self._device_addr = 0
        self._connected = False
        self._scheduled = False
        self._opened = False
        self._closed = False
        self._value_cb = _VALUE_CALLBACK(self._on_value)
        self._removal_cb = _DEVICE_CALLBACK(self._on_removed)
        try:
            self._setup(vendor, product)
        except Exception:
            self.close()
            raise

    def _setup(self, vendor: int, product: int) -> None:
        api = self._api
        api.register_callbacks(self._manager, self._value_cb, self._removal_cb)
        api.schedule_manager(self._manager)
        self._scheduled = True
        if not api.open_manager(self._manager):
            raise DeviceConnectionError(_DEVICE_OPEN_ERROR)
        self._opened = True
        device = api.find_in_manager(self._manager, vendor, product)
        if device is None:
            raise DeviceConnectionError(_NO_DEVICE_ERROR)
        self._device_addr = device
        self._connected = True

    def poll(self) -> list[HidUpdate]:
        """Drain all queued HID updates without blocking."""
        updates: list[HidUpdate] = []
        while True:
            try:
                updates.append(self._queue.get_nowait())
            except Empty:
                return updates

    def is_connected(self) -> bool:
        """Return whether the matched HID device remains connected."""
        return self._connected and not self._closed

    def close(self) -> None:
        """Unschedule, close, and release the HID manager once."""
        if self._closed:
            return
        self._closed = True
        self._connected = False
        if self._manager:
            self._api.close_manager(
                self._manager,
                scheduled=self._scheduled,
                opened=self._opened,
            )
            self._manager = 0

    def _is_target(self, device: int | None) -> bool:
        if device is None or self._device_addr == 0:
            return False
        return int(device) == self._device_addr

    def _on_value(
        self,
        _context: int | None,
        _result: int,
        sender: int | None,
        value_ref: int | None,
    ) -> None:
        if not self._connected or not self._is_target(sender):
            return
        if value_ref is None:
            return
        update = self._api.read_update(value_ref)
        if update is not None:
            self._queue.put(update)

    def _on_removed(
        self,
        _context: int | None,
        _result: int,
        _sender: int | None,
        device: int | None,
    ) -> None:
        if self._is_target(device):
            self._connected = False


def _load_symbol(symbol_type: object, library: object, name: str) -> object:
    """Read a CoreFoundation or IOKit symbol from a loaded framework."""
    in_dll = getattr(symbol_type, "in_dll")  # noqa: B009 - ctypes dynamic class API
    return cast("object", in_dll(library, name))


def _load_framework(name: str, fallback: str) -> ctypes.CDLL:
    path = ctypes.util.find_library(name) or fallback
    try:
        return ctypes.cdll.LoadLibrary(path)
    except OSError as exc:
        raise UnsupportedPlatformError(_FRAMEWORK_ERROR) from exc
