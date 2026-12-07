"""Finding the dial and keeping a line open to it.

USB first: every serial port with Espressif's USB vendor id is a candidate;
the one that answers {"hello":1} with an "id":"m5dial" line wins (a lone
candidate that stays silent is accepted too, for firmware without the
handshake). BLE is the fallback when nothing is on USB: the dial advertises
as M5DIAL-001 while a data app is open, and the agent writes the same lines
to its RX characteristic.

The link releases the port while a `pause` flag exists so dial_remote.py
and the flasher can use it.
"""
from __future__ import annotations

import logging
import sys
import threading
import time

import serial
from serial.tools import list_ports

from .config import Config
from .sources import Mailbox, build_sources, run_source
from .state import StateWriter, paused

log = logging.getLogger("dial-agent")

ESPRESSIF_VID = 0x303A
BAUD = 115200
HELLO = b'{"hello":1}\n'
BLE_NAME = "M5DIAL-001"
BLE_RX_CHAR = "4d354449-414c-0000-0000-000000000002"
RESCAN_S = 3.0
BLE_SCAN_S = 10.0


# ---- USB ------------------------------------------------------------------

def candidate_ports(ports=None, pinned: str = "auto") -> list[str]:
    """Serial device names worth probing, best first."""
    if pinned and pinned != "auto":
        return [pinned]
    ports = list_ports.comports() if ports is None else ports
    found = []
    for p in ports:
        if getattr(p, "vid", None) == ESPRESSIF_VID:
            found.append(p.device)
    # macOS lists both /dev/cu.* and /dev/tty.*; cu is the one to open.
    found.sort(key=lambda d: (not d.startswith("/dev/cu."), d))
    return found


def open_port(device: str) -> serial.Serial:
    ser = serial.Serial()
    ser.port = device
    ser.baudrate = BAUD
    ser.timeout = 0.2
    ser.write_timeout = 2.0
    ser.dtr, ser.rts = modem_lines_for_open()
    ser.open()
    return ser


def modem_lines_for_open() -> tuple[bool, bool]:
    """DTR/RTS to apply when opening the dial's port so it does NOT reboot.

    The ESP32-S3's USB-Serial-JTAG resets the chip on the RTS=1/DTR=0
    pattern. On macOS/Linux the kernel asserts both lines on open, so the
    only safe choice is to leave both asserted: clearing DTR first (which
    pyserial does when dtr=False) reproduces the reset pattern for a moment
    and reboots the dial on every connect. On Windows the driver applies the
    requested states directly, and both-deasserted is the setting that was
    verified not to reset there.
    """
    return (False, False) if sys.platform == "win32" else (True, True)


def handshake(ser, timeout: float = 1.0) -> dict | None:
    """Send hello; return {"id": ..., "fw": ...} if the dial answers."""
    ser.reset_input_buffer()
    ser.write(HELLO)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        line = ser.readline()
        if not line:
            continue
        text = line.decode("utf-8", "replace").strip()
        if '"id":' in text and "m5dial" in text:
            info = {}
            for key in ("id", "fw"):
                start = text.find(f'"{key}":"')
                if start >= 0:
                    start += len(key) + 4
                    info[key] = text[start:text.find('"', start)]
            return info
    return None


def find_dial(config: Config) -> tuple[serial.Serial, dict] | None:
    candidates = candidate_ports(pinned=config.port)
    silent = []
    for dev in candidates:
        try:
            ser = open_port(dev)
        except (serial.SerialException, OSError) as e:
            log.debug("%s: cannot open (%s)", dev, e)
            continue
        info = handshake(ser)
        if info:
            for other in silent:
                other.close()
            return ser, info
        silent.append(ser)
    if len(silent) == 1 and config.port == "auto" and len(candidates) == 1:
        log.info("%s did not answer hello; using it anyway (older firmware?)", silent[0].port)
        return silent[0], {}
    for ser in silent:
        ser.close()
    return None


class SerialLink:
    kind = "usb"

    def __init__(self, ser: serial.Serial, info: dict):
        self.ser = ser
        self.port = ser.port
        self.info = info

    def send(self, line: str) -> None:
        self.ser.write(line.encode())
        # The dial talks back only to hello and the dev remote; drain so the
        # OS buffer never fills.
        if self.ser.in_waiting:
            self.ser.read(self.ser.in_waiting)

    def close(self) -> None:
        try:
            self.ser.close()
        except Exception:  # noqa: BLE001
            pass


# ---- BLE ------------------------------------------------------------------

def ble_available() -> bool:
    try:
        import bleak  # noqa: F401
        return True
    except ImportError:
        return False


def ble_session(mailbox: Mailbox, state: StateWriter, stop: threading.Event,
                usb_appeared) -> None:
    """Scan for the dial, connect, write lines until it goes away. Returns
    when the connection drops, stop is set, pause is requested, or a USB
    dial shows up."""
    import asyncio
    from bleak import BleakClient, BleakScanner

    async def run() -> None:
        state.set(link="searching", port=None, detail=f"BLE scan for {BLE_NAME}")
        device = await BleakScanner.find_device_by_name(BLE_NAME, timeout=BLE_SCAN_S)
        if device is None:
            return
        log.info("BLE: found %s at %s", device.name, device.address)
        # Windows caches each address's GATT table, and this address also
        # serves the BLE Volume keyboard profile; always rediscover.
        async with BleakClient(device, winrt={"use_cached_services": False}) as client:
            log.info("BLE: connected")
            state.set(link="ble", port=device.address, detail=None)
            last_usb_check = time.monotonic()
            while client.is_connected and not stop.is_set() and not paused():
                for line in await asyncio.to_thread(mailbox.take, 1.0):
                    await client.write_gatt_char(BLE_RX_CHAR, line.encode(), response=True)
                    state.set(last_send=time.time())
                if time.monotonic() - last_usb_check > 10:
                    last_usb_check = time.monotonic()
                    if usb_appeared():
                        log.info("BLE: USB dial appeared, switching")
                        return
        log.info("BLE: disconnected")

    try:
        asyncio.run(run())
    except Exception as e:  # noqa: BLE001
        log.warning("BLE: %s", e)


# ---- Agent loop -----------------------------------------------------------

def run_agent(config: Config, state: StateWriter, stop: threading.Event) -> None:
    mailbox = Mailbox()
    threads = []
    for src in build_sources(config):
        state.source(src.name, interval=src.interval)

        def on_result(name: str, ok: bool, err: str | None) -> None:
            fields = {"last_ok": time.time()} if ok else {"last_error": err or "no data", "last_error_at": time.time()}
            state.source(name, **fields)

        t = threading.Thread(target=run_source, args=(src, mailbox, stop, on_result),
                             name=f"src-{src.name}", daemon=True)
        t.start()
        threads.append(t)

    link: SerialLink | None = None
    use_ble = config.ble and ble_available()
    if config.ble and not use_ble:
        log.info("BLE fallback off: bleak is not installed")

    while not stop.is_set():
        if paused():
            if link is not None:
                log.info("paused: releasing %s", link.port)
                link.close()
                link = None
            state.set(link="paused", port=None, detail="pause flag set")
            stop.wait(0.5)
            continue

        if link is None:
            found = find_dial(config)
            if found:
                ser, info = found
                link = SerialLink(ser, info)
                log.info("USB: connected to %s%s", link.port,
                         f" (firmware {info['fw']})" if info.get("fw") else "")
                state.set(link="usb", port=link.port, fw=info.get("fw"), detail=None)
                continue
            if use_ble:
                ble_session(mailbox, state, stop, lambda: find_dial(config) is not None)
                continue
            state.set(link="searching", port=None, detail="no dial on USB")
            stop.wait(RESCAN_S)
            continue

        for line in mailbox.take(1.0):
            try:
                link.send(line)
                state.set(last_send=time.time())
            except (serial.SerialException, OSError) as e:
                log.info("USB: %s went away (%s)", link.port, e)
                link.close()
                link = None
                state.set(link="searching", port=None, detail="reconnecting")
                break

    if link is not None:
        link.close()
    state.set(link="stopped", port=None)
    state.flush(force=True)
