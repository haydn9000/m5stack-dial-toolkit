/**
 * @file app_ble_volume.h
 * @brief Volume knob for the computer.
 *
 *        With dial-agent on USB (PC_LINK::hostLinked()) the app shows the
 *        computer's real output volume and sets it directly: a turn sends
 *        {"setvol":N}, a press {"setmute":0|1}, and the agent reports the
 *        resulting level back, so the dial and the computer never drift.
 *
 *        Otherwise it is a BLE HID keyboard sending media volume-up /
 *        volume-down / mute keys, with a local estimate of the level (the
 *        host never reports it back over HID).
 */
#pragma once
#include "../app.h"
#include "../../hal/hal.h"
#include "gui/gui_ble_volume.h"


namespace MOONCAKE
{
    namespace USER_APP
    {
        namespace BLE_VOLUME
        {
            struct Data_t
            {
                HAL::HAL* hal = nullptr;

                /* Local volume tracker (0-100). Starts at 50 since we can't
                   read the actual OS volume — it just reflects cumulative presses. */
                int  volume   = 50;
                bool muted    = false;

                /* Scroll speed acceleration (mirrors brightness app pattern) */
                uint32_t scroll_speed_time_count = 0;
                uint32_t delta_time              = 0;
                int      volume_increment        = 1;

                /* UI refresh throttle */
                uint32_t page_update_time_count  = 0;
                uint32_t page_update_interval    = 80;  /* ms */
            };
        }

        class BLE_Volume : public APP_BASE
        {
            private:
                const char* _tag = "BLE_Volume";
                void _ble_init();

                /* Saved global encoder beep callback, suppressed while this app
                   is open so the knob only beeps at the extremes (0/100). */
                void (*_saved_move_cb)(ESP32Encoder*, void*) = nullptr;
                void* _saved_move_userdata = nullptr;

                /* Last consumed raw quadrature count. We read the raw encoder
                   count directly (not readCount()/2) so half-step contact bounce
                   at the extremes can't register a spurious reverse tick. */
                int64_t _last_raw = 0;

                /* USB mode: which host report we last adopted, and when we last
                   sent a command (reports in flight from before it are ignored
                   for a moment so the number doesn't jump back). */
                uint16_t _seen_host_version = 0xFFFF;
                uint32_t _last_cmd_ms       = 0;
                bool     _was_usb           = false;

                void _adopt_host_volume();
                void _send_volume(int pct);
                void _send_mute(bool muted);

            public:
                BLE_VOLUME::Data_t _data;
                GUI_BLE_Volume _gui;

                GUI_Base* getGui() override { return &_gui; }

                void onSetup();
                void onCreate();
                void onRunning();
                void onDestroy();
        };
    }
}
