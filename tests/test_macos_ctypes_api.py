# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: N802, PLR0913, PLR0917

from __future__ import annotations

import ctypes
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anki_8bitdo_micro.backends import macos  # noqa: E402
from anki_8bitdo_micro.backends.base import (  # noqa: E402
    DeviceConnectionError,
)
from anki_8bitdo_micro.backends.macos import MacIOKitApi  # noqa: E402


class FakeCF:
    def __init__(self) -> None:
        self.next_ref = 100
        self.released: list[int] = []
        self.dict_ref = 0
        self.dict_keys: list[int] = []
        self.dict_values: list[int] = []
        self.number_values: list[int] = []
        self.property_value = 0
        self.property_values: list[int] = []
        self.property_string = b"8BitDo Micro gamepad\0"
        self.set_values: list[int] = []
        self.fail_string = False
        self.fail_number = False
        self.fail_dictionary = False
        self.number_ok = True
        self.string_ok = True
        self.type_match = True

    def _next_ref(self) -> int:
        self.next_ref += 1
        return self.next_ref

    def CFStringCreateWithCString(self, allocator: Any, value: bytes, encoding: int) -> int:
        del allocator, value, encoding
        if self.fail_string:
            return 0
        return self._next_ref()

    def CFNumberCreate(self, allocator: Any, kind: int, pointer: Any) -> int:
        del allocator, kind
        if self.fail_number:
            return 0
        parsed = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_int32)).contents.value
        self.number_values.append(int(parsed))
        return self._next_ref()

    def CFDictionaryCreate(
        self,
        allocator: Any,
        keys: Any,
        values: Any,
        count: int,
        key_callbacks: Any,
        value_callbacks: Any,
    ) -> int:
        del allocator, key_callbacks, value_callbacks
        if self.fail_dictionary:
            return 0
        self.dict_keys = [int(keys[i]) for i in range(count)]
        self.dict_values = [int(values[i]) for i in range(count)]
        self.dict_ref = self._next_ref()
        return self.dict_ref

    def CFRelease(self, ref: int) -> None:
        self.released.append(int(ref))

    def CFGetTypeID(self, ref: int) -> int:
        del ref
        return 7 if self.type_match else 8

    def CFStringGetTypeID(self) -> int:
        return 7

    def CFNumberGetValue(self, ref: int, kind: int, pointer: Any) -> bool:
        del ref, kind
        if not self.number_ok:
            return False
        value = self.property_values.pop(0) if self.property_values else self.property_value
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_int32)).contents.value = value
        return True

    def CFStringGetCString(self, ref: int, buffer: Any, size: int, encoding: int) -> bool:
        del ref, size, encoding
        if not self.string_ok:
            return False
        raw = self.property_string
        ctypes.memmove(buffer, raw, len(raw))
        return True

    def CFRunLoopGetCurrent(self) -> int:
        return 900

    def CFSetGetCount(self, devices: int) -> int:
        del devices
        return len(self.set_values)

    def CFSetGetValues(self, devices: int, values: Any) -> None:
        del devices
        for index, value in enumerate(self.set_values):
            values[index] = value


class FakeIOKit:
    def __init__(self) -> None:
        self.matching: list[tuple[int, int]] = []
        self.property_ref = 0
        self.device_property_calls: list[tuple[int, int]] = []
        self.value_element = 0
        self.copy_devices_ref = 700
        self.manager_ref = 500
        self.open_result = 0
        self.registrations: list[tuple[str, int, object, object]] = []
        self.scheduled: list[tuple[int, int, object]] = []
        self.unscheduled: list[tuple[int, int, object]] = []
        self.closes: list[tuple[int, int]] = []

    def IOHIDManagerCreate(self, allocator: Any, options: int) -> int:
        del allocator, options
        return self.manager_ref

    def IOHIDManagerSetDeviceMatching(self, manager: int, matching: int) -> None:
        self.matching.append((manager, matching))

    def IOHIDManagerOpen(self, manager: int, options: int) -> int:
        del manager, options
        return self.open_result

    def IOHIDManagerClose(self, manager: int, options: int) -> int:
        self.closes.append((manager, options))
        return 0

    def IOHIDManagerRegisterInputValueCallback(
        self, manager: int, callback: object, context: object
    ) -> None:
        self.registrations.append(("value", manager, callback, context))

    def IOHIDManagerRegisterDeviceRemovalCallback(
        self, manager: int, callback: object, context: object
    ) -> None:
        self.registrations.append(("removal", manager, callback, context))

    def IOHIDManagerScheduleWithRunLoop(self, manager: int, run_loop: int, mode: object) -> None:
        self.scheduled.append((manager, run_loop, mode))

    def IOHIDManagerUnscheduleFromRunLoop(self, manager: int, run_loop: int, mode: object) -> None:
        self.unscheduled.append((manager, run_loop, mode))

    def IOHIDManagerCopyDevices(self, manager: int) -> int:
        del manager
        return self.copy_devices_ref

    def IOHIDDeviceGetProperty(self, device: int, key: int) -> int:
        self.device_property_calls.append((device, int(key)))
        return self.property_ref

    def IOHIDValueGetElement(self, value: int) -> int:
        del value
        return self.value_element

    def IOHIDValueGetIntegerValue(self, value: int) -> int:
        del value
        return 12

    def IOHIDElementGetUsagePage(self, element: int) -> int:
        del element
        return 0x09

    def IOHIDElementGetUsage(self, element: int) -> int:
        del element
        return 1

    def IOHIDElementGetLogicalMin(self, element: int) -> int:
        del element
        return 0

    def IOHIDElementGetLogicalMax(self, element: int) -> int:
        del element
        return 1


class FakeFunction:
    def __init__(self) -> None:
        self.restype: object = None
        self.argtypes: object = None


class FakeLibrary:
    def __init__(self) -> None:
        self.functions: dict[str, FakeFunction] = {}

    def __getattr__(self, name: str) -> FakeFunction:
        """Create and cache a fake C function by attribute name."""
        function = self.functions.get(name)
        if function is None:
            function = FakeFunction()
            self.functions[name] = function
        return function


class FakeSymbol:
    @staticmethod
    def in_dll(library: object, name: str) -> tuple[object, str]:
        return library, name


class MacApiHelperTests(unittest.TestCase):
    def _api(self) -> tuple[MacIOKitApi, FakeCF, FakeIOKit]:
        api = MacIOKitApi.__new__(MacIOKitApi)
        cf = FakeCF()
        iokit = FakeIOKit()
        object.__setattr__(api, "_cf", cf)
        object.__setattr__(api, "_iokit", iokit)
        api._key_callbacks = macos._CFDictionaryKeyCallbacks()
        api._value_callbacks = macos._CFDictionaryValueCallbacks()
        return api, cf, iokit

    def test_matching_dictionary_and_manager_release(self) -> None:
        api, cf, iokit = self._api()
        manager = api.create_manager(0x2DC8, 0x9020)
        self.assertEqual(manager, 500)
        self.assertEqual(cf.number_values, [0x2DC8, 0x9020])
        self.assertEqual(len(cf.dict_keys), 2)
        self.assertEqual(len(cf.dict_values), 2)
        self.assertEqual(iokit.matching, [(500, cf.dict_ref)])
        self.assertIn(cf.dict_ref, cf.released)
        self.assertEqual(len(cf.released), 5)

    def test_property_helpers(self) -> None:
        api, cf, iokit = self._api()
        iokit.property_ref = 901
        cf.property_value = 0x2DC8
        self.assertEqual(api._property_int(123, "VendorID"), 0x2DC8)
        iokit.property_ref = 902
        self.assertEqual(api._property_string(123, "Product"), "8BitDo Micro gamepad")
        iokit.property_ref = 0
        self.assertIsNone(api._property_int(123, "VendorID"))
        self.assertIsNone(api._property_string(123, "Product"))

    def test_read_update_and_find_device(self) -> None:
        api, cf, iokit = self._api()
        self.assertIsNone(api.read_update(1))
        iokit.value_element = 800
        self.assertEqual(api.read_update(1), (0x09, 1, 12, 0, 1))
        iokit.property_ref = 910
        cf.property_values = [0x2DC8, 0x9020]
        cf.set_values = [0, 905]
        found = api.find_device(0x2DC8, 0x9020)
        self.assertEqual(found, ("iokit:2dc8:9020", "8BitDo Micro gamepad"))
        self.assertIn(iokit.copy_devices_ref, cf.released)

    def test_constructor_configures_fake_frameworks(self) -> None:
        cf_lib = FakeLibrary()
        iokit_lib = FakeLibrary()
        symbols = [object(), object(), object()]
        with (
            mock.patch.object(macos, "_load_framework", side_effect=[cf_lib, iokit_lib]),
            mock.patch.object(macos, "_load_symbol", side_effect=symbols),
        ):
            api = MacIOKitApi()
        self.assertIs(api._cf, cf_lib)
        self.assertIs(api._iokit, iokit_lib)
        self.assertIs(cf_lib.CFStringCreateWithCString.restype, ctypes.c_void_p)
        self.assertIs(iokit_lib.IOHIDValueGetIntegerValue.restype, ctypes.c_long)
        self.assertEqual(macos._load_symbol(FakeSymbol, "lib", "name"), ("lib", "name"))

    def test_error_returns_and_matching_cleanup(self) -> None:
        api, cf, iokit = self._api()
        cf.fail_string = True
        with self.assertRaises(DeviceConnectionError):
            api.create_manager(0x2DC8, 0x9020)
        self.assertIn(500, cf.released)
        with self.assertRaises(DeviceConnectionError):
            api._cf_string("VendorID")
        cf.fail_string = False
        cf.fail_number = True
        with self.assertRaises(DeviceConnectionError):
            api._cf_number(1)
        cf.fail_number = False
        cf.fail_dictionary = True
        with self.assertRaises(DeviceConnectionError):
            api._matching_dictionary(0x2DC8, 0x9020)
        cf.fail_dictionary = False
        iokit.property_ref = 910
        cf.number_ok = False
        self.assertIsNone(api._property_int(1, "VendorID"))
        cf.number_ok = True
        cf.type_match = False
        self.assertIsNone(api._property_string(1, "Product"))
        cf.type_match = True
        cf.string_ok = False
        self.assertIsNone(api._property_string(1, "Product"))

    def test_manager_and_device_absence_paths(self) -> None:
        api, cf, iokit = self._api()
        iokit.manager_ref = 0
        self.assertIsNone(api.find_device(0x2DC8, 0x9020))
        self.assertEqual(api.create_manager(0x2DC8, 0x9020), 0)
        iokit.manager_ref = 500
        iokit.open_result = 1
        self.assertIsNone(api.find_device(0x2DC8, 0x9020))
        iokit.open_result = 0
        iokit.copy_devices_ref = 0
        self.assertIsNone(api.find_device(0x2DC8, 0x9020))
        iokit.copy_devices_ref = 700
        cf.set_values = []
        self.assertIsNone(api.find_in_manager(500, 0x2DC8, 0x9020))
        cf.set_values = [0, 905]
        cf.property_value = 0
        cf.property_values = []
        self.assertIsNone(api.find_in_manager(500, 0x2DC8, 0x9020))
        self.assertFalse(api.device_matches(905, 0x2DC8, 0x9020))

    def test_callbacks_schedule_close_and_open_session(self) -> None:
        api, cf, iokit = self._api()
        object.__setattr__(api, "_default_mode", "mode")
        api.register_callbacks(500, "value-cb", "removal-cb")
        self.assertEqual(
            iokit.registrations,
            [
                ("value", 500, "value-cb", None),
                ("removal", 500, "removal-cb", None),
            ],
        )
        api.schedule_manager(500)
        self.assertEqual(iokit.scheduled, [(500, 900, "mode")])
        api.close_manager(500, scheduled=True, opened=True)
        self.assertEqual(iokit.unscheduled, [(500, 900, "mode")])
        self.assertEqual(iokit.closes, [(500, 0)])
        self.assertIn(500, cf.released)
        sentinel = object()
        with mock.patch.object(macos, "_MacSession", return_value=sentinel) as session_class:
            result = api.open_session(0x2DC8, 0x9020)
        self.assertIs(result, sentinel)
        session_class.assert_called_once_with(api, 0x2DC8, 0x9020)


if __name__ == "__main__":
    unittest.main()
