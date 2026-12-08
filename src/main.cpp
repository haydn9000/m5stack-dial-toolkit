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
#include "apps/utilities/glance/glance.h"
#include "apps/utilities/time_sync/time_sync.h"

static HAL::HAL hal;

/* Runs on every frame of every app (see FRAME_HOOK): drain host data, then
 * react to what changed (beeps for Claude Code state changes). */
static void _frame_hook()
{
    PC_LINK::poll();
    GLANCE::poll(&hal);
}

void setup()
{
    /* Hardware init */
    hal.init();

    /* Host data channel (dial-agent over USB serial, or BLE). Drained on
     * every frame of every app so the data apps open with a current reading. */
    PC_LINK::init();
    FRAME_HOOK::set(_frame_hook);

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