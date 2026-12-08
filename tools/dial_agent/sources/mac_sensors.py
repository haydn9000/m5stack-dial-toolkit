"""Apple silicon temperatures without root, through IOKit's HID event
system: the SoC exposes its thermal sensors as HID services (usage page
0xFF00, usage 5) and each answers a temperature event. This is the same
route tools such as macmon and smctemp use. psutil has no sensors on macOS
and `powermetrics` needs sudo, so this is the only agent-friendly source.

Sensor names differ per chip generation:
  M1 family : "pACC MTR Temp Sensor0" / "eACC MTR Temp Sensor0" (CPU
              performance / efficiency clusters), "GPU MTR Temp Sensor0"
  M2 and up : "PMU tdie1" .. "PMU tdieN" die sensors (CPU and GPU areas,
              unnamed), plus "PMU tdev*" / "PMU tcal" calibration values
              that are not temperatures
So: CPU = hottest CPU/die sensor, GPU = hottest GPU-named sensor if any
(there is none on M2 and later, so the dial shows no GPU temperature there).
"""
from __future__ import annotations

import ctypes
import ctypes.util
import logging
import re
import sys
from ctypes import c_bool, c_char_p, c_double, c_int, c_int64, c_long, c_uint32, c_void_p

log = logging.getLogger("dial-agent")

CPU_NAME = re.compile(r"^(PMU tdie\d+|pACC MTR Temp Sensor\d*|eACC MTR Temp Sensor\d*|SOC MTR Temp Sensor\d*)$")
GPU_NAME = re.compile(r"^GPU MTR Temp Sensor\d*$")

kCFStringEncodingUTF8 = 0x08000100
kCFNumberSInt64Type = 4
kIOHIDEventTypeTemperature = 15
kHIDPage_AppleVendor = 0xFF00
kHIDUsage_AppleVendor_TemperatureSensor = 5


def classify(name: str) -> str | None:
    if CPU_NAME.match(name):
        return "cpu"
    if GPU_NAME.match(name):
        return "gpu"
    return None


def aggregate(readings: list[tuple[str, float]]) -> tuple[int, int]:
    """(cpu, gpu) in whole degrees, -1 where there is no usable sensor.
    Readings outside 0..130 are calibration values or dead sensors."""
    best = {"cpu": -1.0, "gpu": -1.0}
    for name, value in readings:
        kind = classify(name)
        if kind and 0.0 < value < 130.0 and value > best[kind]:
            best[kind] = value
    return (round(best["cpu"]) if best["cpu"] >= 0 else -1,
            round(best["gpu"]) if best["gpu"] >= 0 else -1)


class MacTemps:
    """Holds one HID event-system client; read() copies a fresh event per
    sensor and releases everything it creates."""

    def __init__(self):
        if sys.platform != "darwin":
            raise OSError("macOS only")
        self.cf = CF = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
        self.io = IO = ctypes.CDLL(ctypes.util.find_library("IOKit"))

        CF.CFStringCreateWithCString.restype = c_void_p
        CF.CFStringCreateWithCString.argtypes = [c_void_p, c_char_p, c_uint32]
        CF.CFNumberCreate.restype = c_void_p
        CF.CFNumberCreate.argtypes = [c_void_p, c_int, c_void_p]
        CF.CFDictionaryCreate.restype = c_void_p
        CF.CFDictionaryCreate.argtypes = [c_void_p, c_void_p, c_void_p, c_long, c_void_p, c_void_p]
        CF.CFArrayGetCount.restype = c_long
        CF.CFArrayGetCount.argtypes = [c_void_p]
        CF.CFArrayGetValueAtIndex.restype = c_void_p
        CF.CFArrayGetValueAtIndex.argtypes = [c_void_p, c_long]
        CF.CFStringGetCString.restype = c_bool
        CF.CFStringGetCString.argtypes = [c_void_p, c_char_p, c_long, c_uint32]
        CF.CFRelease.argtypes = [c_void_p]

        IO.IOHIDEventSystemClientCreate.restype = c_void_p
        IO.IOHIDEventSystemClientCreate.argtypes = [c_void_p]
        IO.IOHIDEventSystemClientSetMatching.argtypes = [c_void_p, c_void_p]
        IO.IOHIDEventSystemClientCopyServices.restype = c_void_p
        IO.IOHIDEventSystemClientCopyServices.argtypes = [c_void_p]
        IO.IOHIDServiceClientCopyProperty.restype = c_void_p
        IO.IOHIDServiceClientCopyProperty.argtypes = [c_void_p, c_void_p]
        IO.IOHIDServiceClientCopyEvent.restype = c_void_p
        IO.IOHIDServiceClientCopyEvent.argtypes = [c_void_p, c_int64, c_int, c_int64]
        IO.IOHIDEventGetFloatValue.restype = c_double
        IO.IOHIDEventGetFloatValue.argtypes = [c_void_p, c_int]

        self._client = IO.IOHIDEventSystemClientCreate(None)
        if not self._client:
            raise OSError("IOHIDEventSystemClientCreate failed")
        keys = (c_void_p * 2)(self._cfstr("PrimaryUsagePage"), self._cfstr("PrimaryUsage"))
        vals = (c_void_p * 2)(self._cfnum(kHIDPage_AppleVendor), self._cfnum(kHIDUsage_AppleVendor_TemperatureSensor))
        kcb = c_void_p.in_dll(CF, "kCFTypeDictionaryKeyCallBacks")
        vcb = c_void_p.in_dll(CF, "kCFTypeDictionaryValueCallBacks")
        match = CF.CFDictionaryCreate(None, keys, vals, 2, ctypes.byref(kcb), ctypes.byref(vcb))
        IO.IOHIDEventSystemClientSetMatching(self._client, match)
        for ref in (*keys, *vals, match):
            CF.CFRelease(ref)
        self._product_key = self._cfstr("Product")
        self._buf = ctypes.create_string_buffer(128)
        self._services = IO.IOHIDEventSystemClientCopyServices(self._client)
        self._count = CF.CFArrayGetCount(self._services) if self._services else 0
        # Only the sensors we care about are polled afterwards.
        self._wanted: list[tuple[int, str]] = []
        for i in range(self._count):
            name = self._name(CF.CFArrayGetValueAtIndex(self._services, i))
            if classify(name):
                self._wanted.append((i, name))
        log.info("sysstats: %d Apple silicon temperature sensors", len(self._wanted))

    def _cfstr(self, s: str) -> int:
        return self.cf.CFStringCreateWithCString(None, s.encode(), kCFStringEncodingUTF8)

    def _cfnum(self, n: int) -> int:
        v = c_int64(n)
        return self.cf.CFNumberCreate(None, kCFNumberSInt64Type, ctypes.byref(v))

    def _name(self, service: int) -> str:
        ref = self.io.IOHIDServiceClientCopyProperty(service, self._product_key)
        if not ref:
            return ""
        ok = self.cf.CFStringGetCString(ref, self._buf, 128, kCFStringEncodingUTF8)
        self.cf.CFRelease(ref)
        return self._buf.value.decode(errors="replace") if ok else ""

    def readings(self) -> list[tuple[str, float]]:
        out = []
        for i, name in self._wanted:
            service = self.cf.CFArrayGetValueAtIndex(self._services, i)
            ev = self.io.IOHIDServiceClientCopyEvent(service, kIOHIDEventTypeTemperature, 0, 0)
            if not ev:
                continue
            value = self.io.IOHIDEventGetFloatValue(ev, kIOHIDEventTypeTemperature << 16)
            self.cf.CFRelease(ev)
            out.append((name, value))
        return out

    def read(self) -> tuple[int, int]:
        """(cpu_temp, gpu_temp) in °C, -1 when unavailable."""
        return aggregate(self.readings())
