"""Apple silicon temperatures without root, through IOKit's HID event
system: the SoC exposes its thermal sensors as HID services (usage page
0xFF00, usage 5) and each answers a temperature event. This is the same
route tools such as macmon and smctemp use. psutil has no sensors on macOS
and `powermetrics` needs sudo, so this is the only agent-friendly source.

Sensor names differ per chip generation:
  M1 family : "pACC MTR Temp Sensor0" / "eACC MTR Temp Sensor0" (CPU
              performance / efficiency clusters), "GPU MTR Temp Sensor0"
  M2 and up : "PMU tdie1" .. "PMU tdieN" die sensors, unnamed, plus
              "PMU tdev*" / "PMU tcal" calibration values that are not
              temperatures.
M1: CPU = mean of the CPU-named sensors, GPU = mean of the GPU-named ones.
M2 and later: the lower-numbered die sensors sit in the CPU clusters (they
run hotter and swing with load) and the higher-numbered ones in the GPU
area, so CPU = mean of the first 4/7 of them and GPU = mean of the rest.
On an M5 Pro (14 sensors: 8 + 6) this tracks what phonebox reports within
about half a degree. Readings are averaged over the last few samples, as
single die sensors jump several degrees between seconds.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import logging
import re
import sys
from collections import deque
from statistics import mean
from ctypes import c_bool, c_char_p, c_double, c_int, c_int64, c_long, c_uint32, c_void_p

log = logging.getLogger("dial-agent")

DIE_NAME = re.compile(r"^PMU tdie(\d+)$")
CPU_NAME = re.compile(r"^(pACC MTR Temp Sensor\d*|eACC MTR Temp Sensor\d*|SOC MTR Temp Sensor\d*)$")
GPU_NAME = re.compile(r"^GPU MTR Temp Sensor\d*$")
CPU_SHARE_OF_DIE = 4 / 7      # 8 of the M5 Pro's 14 die sensors
SMOOTH_SAMPLES = 3

kCFStringEncodingUTF8 = 0x08000100
kCFNumberSInt64Type = 4
kIOHIDEventTypeTemperature = 15
kHIDPage_AppleVendor = 0xFF00
kHIDUsage_AppleVendor_TemperatureSensor = 5


def classify(name: str) -> str | None:
    """"cpu" / "gpu" for the M1 family's named sensors, "die" for M2+."""
    if DIE_NAME.match(name):
        return "die"
    if CPU_NAME.match(name):
        return "cpu"
    if GPU_NAME.match(name):
        return "gpu"
    return None


def aggregate(readings: list[tuple[str, float]]) -> tuple[float, float]:
    """(cpu, gpu) in °C, -1.0 where there is no usable sensor. Readings
    outside 0..130 are calibration values or dead sensors. A sensor can
    appear several times (one service per reading channel); all count."""
    groups: dict[str, list[float]] = {"cpu": [], "gpu": []}
    die: dict[int, list[float]] = {}
    for name, value in readings:
        if not 0.0 < value < 130.0:
            continue
        kind = classify(name)
        if kind == "die":
            die.setdefault(int(DIE_NAME.match(name).group(1)), []).append(value)
        elif kind:
            groups[kind].append(value)
    if die and not groups["cpu"]:
        ordered = [mean(die[i]) for i in sorted(die)]
        n_cpu = max(1, round(len(ordered) * CPU_SHARE_OF_DIE))
        groups["cpu"] = ordered[:n_cpu]
        if not groups["gpu"] and len(ordered) > n_cpu:
            groups["gpu"] = ordered[n_cpu:]
    return (mean(groups["cpu"]) if groups["cpu"] else -1.0,
            mean(groups["gpu"]) if groups["gpu"] else -1.0)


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
        self._history: deque[tuple[float, float]] = deque(maxlen=SMOOTH_SAMPLES)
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
        """(cpu_temp, gpu_temp) in whole °C, -1 when unavailable, averaged
        over the last SMOOTH_SAMPLES reads."""
        self._history.append(aggregate(self.readings()))

        def smooth(idx: int) -> int:
            vals = [h[idx] for h in self._history if h[idx] >= 0]
            return round(mean(vals)) if vals else -1

        return smooth(0), smooth(1)
