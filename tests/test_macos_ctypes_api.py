# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: N802, PLR0913, PLR0917

from __future__ import annotations

import ctypes
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anki_8bitdo_micro.backends import macos  # noqa: E402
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

    def _next_ref(self) -> int:
        self.next_ref += 1
        return self.next_ref

    def CFStringCreateWithCString(self, allocator: Any, value: bytes, encoding: int) -> int:
        del allocator, value, encoding
        return self._next_ref()

    def CFNumberCreate(self, allocator: Any, kind: int, pointer: Any) -> int:
        del allocator, kind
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
        self.dict_keys = [int(keys[i]) for i in range(count)]
        self.dict_values = [int(values[i]) for i in range(count)]
        self.dict_ref = self._next_ref()
        return self.dict_ref

    def CFRelease(self, ref: int) -> None:
        self.released.append(int(ref))

    def CFGetTypeID(self, ref: int) -> int:
        del ref
        return 7

    def CFStringGetTypeID(self) -> int:
        return 7

    def CFNumberGetValue(self, ref: int, kind: int, pointer: Any) -> bool:
        del ref, kind
        value = self.property_values.pop(0) if self.property_values else self.property_value
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_int32)).contents.value = value
        return True

    def CFStringGetCString(self, ref: int, buffer: Any, size: int, encoding: int) -> bool:
        del ref, size, encoding
        raw = self.property_string
        ctypes.memmove(buffer, raw, len(raw))
        return True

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

    def IOHIDManagerCreate(self, allocator: Any, options: int) -> int:
        del allocator, options
        return 500

    def IOHIDManagerSetDeviceMatching(self, manager: int, matching: int) -> None:
        self.matching.append((manager, matching))

    def IOHIDManagerOpen(self, manager: int, options: int) -> int:
        del manager, options
        return 0

    def IOHIDManagerClose(self, manager: int, options: int) -> int:
        del manager, options
        return 0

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


if __name__ == "__main__":
    unittest.main()
