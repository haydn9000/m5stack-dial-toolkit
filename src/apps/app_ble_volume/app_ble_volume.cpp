/**
 * @file app_ble_volume.cpp
 * @brief Volume knob. See app_ble_volume.h for the two modes.
 *
 *        USB (dial-agent):  turn → {"setvol":N}, press → {"setmute":0|1}
 *        BLE HID fallback:  CW → KEY_MEDIA_VOLUME_UP, CCW → KEY_MEDIA_VOLUME_DOWN,
 *                           press → KEY_MEDIA_MUTE
 */
#include "app_ble_volume.h"
#include "../common_define.h"
#include <algorithm>
#include <BleKeyboard.h>
#include <NimBLEDevice.h>  /* for NimBLEDevice::isInitialized() */
#include "../utilities/pc_link/pc_link.h"


static const char* BLE_NAME = "M5Dial Volume";

/* File-scope BleKeyboard instance — one at a time, apps don't run concurrently */
static BleKeyboard bleKeyboard(BLE_NAME, "M5Stack", 100);

/* PC_LINK brings NimBLE up at boot as "M5DIAL-001", so BleKeyboard::begin()'s
 * own init(BLE_NAME) is a no-op and it inherits PC_LINK's server, name and
 * advert. Left like that, the dial advertised as "M5DIAL-001" with only the
 * PC_LINK service: never "M5Dial Volume" in the host's pairing list, and the
 * BLE sender scripts (which look for "M5DIAL-001") grabbed every advertising
 * window. Re-dress the shared advert as a keyboard whenever the app opens;
 * PC_LINK::setActive(true) dresses it back. */
static void _advertise_as_keyboard()
{
    NimBLEDevice::setDeviceName(BLE_NAME);
    NimBLEAdvertising* adv = NimBLEDevice::getAdvertising();
    adv->reset();   // re-reads the device name; keeps the UUID list
    adv->removeServiceUUID(NimBLEUUID(PC_LINK::BLE_SERVICE_UUID));
    adv->removeServiceUUID(NimBLEUUID((uint16_t)0x1812));
    adv->addServiceUUID(NimBLEUUID((uint16_t)0x1812));   // HID service
    adv->setAppearance(0x03C1);                          // HID keyboard
    adv->setScanResponse(true);
    adv->start();
}

/* A computer we can send keys to: BleKeyboard's own isConnected() turns true
 * for ANY central — including the Claude/PC Stats sender scripts — so check
 * for an encrypted link instead; a paired HID host always encrypts. */
static bool _host_connected()
{
    NimBLEServer* srv = NimBLEDevice::getServer();
    if (srv == nullptr) return false;
    for (uint16_t h : srv->getPeerDevices())
        if (srv->getPeerIDInfo(h).isEncrypted())
            return true;
    return false;
}
/* begin() must only be called once; the BLE stack stays alive between app open/close */
static bool _ble_started = false;

/* Persisted across app open/close so the dial remembers the last volume/mute */
static int  _saved_volume = 50;
static bool _saved_muted  = false;
static bool _has_saved    = false;

/* Most OSes (incl. Windows) move system volume by 2% per media-key press;
 * over USB the agent sets the exact level, so the same step applies. */
static const int VOLUME_STEP = 2;

/* After we send a command, ignore host reports that disagree with us for
 * this long: they were in flight before the command landed. */
static const uint32_t CMD_SETTLE_MS = 300;


using namespace MOONCAKE::USER_APP;


void BLE_Volume::_ble_init()
{
    /* If ble_demo_stop() previously called deinit(), the stack is down.
     * Reset the guard so begin() is called again to bring it back up. */
    if (_ble_started && !NimBLEDevice::getInitialized()) {
        _ble_started = false;
    }
    if (!_ble_started)
    {
        _log("Starting BLE Volume HID");
        bleKeyboard.begin();
        _ble_started = true;
    }
    if (!_host_connected())
        _advertise_as_keyboard();
}


/* USB mode: take the level the agent reported. */
void BLE_Volume::_adopt_host_volume()
{
    _seen_host_version = PC_LINK::hostVolumeVersion;
    int  pct  = PC_LINK::hostVolume.pct;
    bool mute = PC_LINK::hostVolume.mute;
    if (millis() - _last_cmd_ms < CMD_SETTLE_MS && (pct != _data.volume || mute != _data.muted))
        return;   // stale report from before our last command
    _data.volume = pct;
    _data.muted  = mute;
    _saved_volume = _data.volume;
    _saved_muted  = _data.muted;
    _has_saved    = true;
}

void BLE_Volume::_send_volume(int pct)
{
    char buf[24];
    snprintf(buf, sizeof(buf), "{\"setvol\":%d}", pct);
    PC_LINK::sendLine(buf);
    _last_cmd_ms = millis();
}

void BLE_Volume::_send_mute(bool muted)
{
    PC_LINK::sendLine(muted ? "{\"setmute\":1}" : "{\"setmute\":0}");
    _last_cmd_ms = millis();
}


void BLE_Volume::onSetup()
{
    setAppName("BLE_Volume");
    setAllowBgRunning(false);

    BLE_VOLUME::Data_t default_data;
    _data = default_data;

    /* Restore last volume/mute if the app was opened before this session */
    if (_has_saved)
    {
        _data.volume = _saved_volume;
        _data.muted  = _saved_muted;
    }
    else
    {
        /* First launch after power-on: start silent (volume 0, muted) */
        _data.volume = 0;
        _data.muted  = true;
    }

    /* Volume 0 always means muted */
    if (_data.volume <= 0)
    {
        _data.volume = 0;
        _data.muted  = true;
    }

    _data.hal = (HAL::HAL*)getUserData();
}


void BLE_Volume::onCreate()
{
    _log("onCreate");
    _ble_init();

    /* Suppress the global per-notch encoder beep — this app only beeps at the
       extremes (0/mute or 100), handled manually in onRunning(). */
    _saved_move_cb       = _data.hal->encoder._move_callback;
    _saved_move_userdata = _data.hal->encoder._user_data;
    _data.hal->encoder._move_callback = nullptr;
    _data.hal->encoder._user_data     = nullptr;

    /* Sync our raw-count baseline so the first turn measures from here */
    _last_raw = _data.hal->encoder.getCount();

    /* dial-agent on USB? Its latest report is already in PC_LINK. */
    _was_usb = PC_LINK::hostLinked();
    if (_was_usb)
        _adopt_host_volume();

    /* Draw initial page */
    _gui.renderPage(_was_usb ? 2 : (_host_connected() ? 1 : 0), _data.volume, _data.muted);
}


void BLE_Volume::onRunning()
{
    /* --- USB mode: follow the computer's real level --- */
    bool usb = PC_LINK::hostLinked();
    if (usb && PC_LINK::hostVolumeVersion != _seen_host_version)
        _adopt_host_volume();
    if (usb != _was_usb)
    {
        _was_usb = usb;
        _data.page_update_time_count = 0;   // redraw the status chip now
    }

    /* --- Encoder: volume up / down ---
     * Read the raw quadrature count directly and only act on whole detents
     * (2 counts each on this half-quad encoder). This avoids the half-step
     * truncation in readCount()/getDirection() that could register a spurious
     * reverse tick from contact bounce when held against the extremes. */
    int64_t raw   = _data.hal->encoder.getCount();
    int64_t delta = raw - _last_raw;
    if (delta >= 2 || delta <= -2)
    {
        int  detents = (int)(delta / 2);             /* signed whole detents */
        _last_raw   += (int64_t)detents * 2;         /* consume them */
        bool up      = detents > 0;                  /* raw increase = volume up */
        int  clicks  = up ? detents : -detents;      /* magnitude */

        if (usb)
        {
            /* Exact level through the agent. Turning up while muted unmutes
             * first (like the HID path), turning down while muted just lowers
             * the stored level. */
            int target = _data.volume + detents * VOLUME_STEP;
            if (target < 0)   target = 0;
            if (target > 100) target = 100;
            if (_data.muted && up)
            {
                _data.muted = false;
                _send_mute(false);
            }
            if (target != _data.volume)
            {
                _data.volume = target;
                _send_volume(target);
            }
        }
        else if (_data.muted)
        {
            /* While muted: turning UP un-mutes; turning DOWN lowers the level
             * but stays muted. */
            if (up)
            {
                if (_data.volume == 0)
                {
                    /* Zero-mute: the host is already at actual 0 (not OS-muted),
                     * so just raise the level back off zero with volume-up keys. */
                    int presses = std::min(clicks, 100 / VOLUME_STEP);
                    if (_host_connected())
                    {
                        for (int i = 0; i < presses; i++)
                        {
                            bleKeyboard.press(KEY_MEDIA_VOLUME_UP);
                            bleKeyboard.release(KEY_MEDIA_VOLUME_UP);
                            delay(4);
                        }
                    }
                    _data.volume += presses * VOLUME_STEP;
                }
                else
                {
                    /* Button-mute at a real level: toggle OS mute off, keep level. */
                    if (_host_connected())
                    {
                        bleKeyboard.press(KEY_MEDIA_MUTE);
                        bleKeyboard.release(KEY_MEDIA_MUTE);
                    }
                }
                _data.muted = false;
            }
            else
            {
                /* Turning DOWN while muted: lower the underlying level but stay
                 * muted. Volume-down keys still adjust the host's level even
                 * while it's OS-muted. Always send a key per detent so that
                 * once we bottom out at 0 we keep driving the host slider to
                 * absolute zero (the host clamps below 0). */
                if (_host_connected())
                {
                    for (int i = 0; i < clicks; i++)
                    {
                        bleKeyboard.press(KEY_MEDIA_VOLUME_DOWN);
                        bleKeyboard.release(KEY_MEDIA_VOLUME_DOWN);
                        delay(4);
                    }
                }
                _data.volume -= clicks * VOLUME_STEP;
                if (_data.volume < 0)
                    _data.volume = 0;
            }
        }
        else if (up)
        {
            /* Volume up. Each keypress moves the host by VOLUME_STEP%, so move
             * the on-screen value by the same amount to stay in sync. */
            int presses = std::min(clicks, (100 - _data.volume) / VOLUME_STEP);
            if (_host_connected())
            {
                for (int i = 0; i < presses; i++)
                {
                    bleKeyboard.press(KEY_MEDIA_VOLUME_UP);
                    bleKeyboard.release(KEY_MEDIA_VOLUME_UP);
                    delay(4);
                }
            }
            _data.volume += presses * VOLUME_STEP;
        }
        else
        {
            /* Volume down */
            int presses = std::min(clicks, _data.volume / VOLUME_STEP);
            if (_host_connected())
            {
                for (int i = 0; i < presses; i++)
                {
                    bleKeyboard.press(KEY_MEDIA_VOLUME_DOWN);
                    bleKeyboard.release(KEY_MEDIA_VOLUME_DOWN);
                    delay(4);
                }
            }
            _data.volume -= presses * VOLUME_STEP;

            /* Reaching zero mutes. The normal volume-down press above already
             * stepped the host to its lowest level, so no extra burst here. */
            if (_data.volume <= 0)
            {
                _data.volume = 0;
                _data.muted = true;
            }
        }

        /* Blip only at the extreme ends (0/mute or 100), identical for both. */
        if (_data.volume == 0 || _data.volume == 100)
            _data.hal->buzz.fxTick(true);

        /* Persist for next time the app is opened */
        _saved_volume = _data.volume;
        _saved_muted  = _data.muted;
        _has_saved    = true;
    }


    /* --- Button: long press (>800ms) = exit, short press = mute toggle --- */
    if (!_data.hal->encoder.btn.read())
    {
        uint32_t press_start = millis();
        while (!_data.hal->encoder.btn.read())
            delay(5);
        uint32_t held_ms = millis() - press_start;

        if (held_ms > 800)
        {
            /* Long press: return to launcher */
            destroyApp();
            return;
        }

        /* Short press: mute toggle */
        _data.muted = !_data.muted;
        if (usb)
            _send_mute(_data.muted);
        else if (_host_connected())
        {
            bleKeyboard.press(KEY_MEDIA_MUTE);
            bleKeyboard.release(KEY_MEDIA_MUTE);
        }

        /* Persist mute state */
        _saved_muted = _data.muted;
        _has_saved   = true;

        /* Immediate GUI update on button press */
        _gui.renderPage(usb ? 2 : (_host_connected() ? 1 : 0), _data.volume, _data.muted);
        _data.page_update_time_count = millis();
    }

    /* Small yield keeps the BLE FreeRTOS tasks healthy */
    delay(10);

    /* --- No host? Keep advertising so it can find us — a connection from
     * anything else (e.g. a sender script) stops advertising, and
     * BleKeyboard's NimBLE build never restarts it. --- */
    if (!_host_connected() && !NimBLEDevice::getAdvertising()->isAdvertising())
    {
        static uint32_t advertise_time_count = 0;
        if ((millis() - advertise_time_count) > 1000)
        {
            NimBLEDevice::getAdvertising()->start();
            advertise_time_count = millis();
        }
    }


    /* --- Throttled GUI refresh --- */
    if ((millis() - _data.page_update_time_count) > _data.page_update_interval)
    {
        _gui.renderPage(usb ? 2 : (_host_connected() ? 1 : 0), _data.volume, _data.muted);
        _data.page_update_time_count = millis();
    }
}


void BLE_Volume::onDestroy()
{
    _log("onDestroy");

    /* Restore the global encoder beep callback */
    _data.hal->encoder._move_callback = _saved_move_cb;
    _data.hal->encoder._user_data     = _saved_move_userdata;

    /* Remember the last volume/mute so re-opening restores it */
    _saved_volume = _data.volume;
    _saved_muted  = _data.muted;
    _has_saved    = true;
    /* Leave the BLE stack running — the static bleKeyboard stays connected
     * so the host doesn't see a disconnect just because we went back to the
     * launcher. Only stop advertising as a keyboard outside the app. */
    NimBLEDevice::stopAdvertising();
}
