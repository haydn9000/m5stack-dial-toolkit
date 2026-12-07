/**
 * @file main.cpp
 * @brief M5Stack Dial User Demo - ported from ESP-IDF to Arduino/PlatformIO
 *        Original: https://github.com/m5stack/M5Dial-UserDemo
 */
#include <Arduino.h>
#include "hal/hal.h"
#include "hal/utils/frame_hook/frame_hook.h"
#include "apps/app.h"
#include "apps/launcher/launcher.h"
#include "apps/utilities/pc_link/pc_link.h"
#include "apps/utilities/time_sync/time_sync.h"

static HAL::HAL hal;

void setup()
{
    /* Hardware init */
    hal.init();

    /* Host data channel (dial-agent over USB serial, or BLE). Drained on
     * every frame of every app so the data apps open with a current reading. */
    PC_LINK::init();
    FRAME_HOOK::set(PC_LINK::poll);

    /* Keep the RTC on internet time (background task; no-op until set up) */
    TIME_SYNC::begin(&hal);
}

void loop()
{
    /* Start launcher - runs indefinitely */
    MOONCAKE::USER_APP::Launcher app_launcher;
    app_launcher.setUserData((void*)&hal);
    app_launcher.onSetup();
    app_launcher.onCreate();

    while (true)
    {
        app_launcher.onRunning();
    }
}