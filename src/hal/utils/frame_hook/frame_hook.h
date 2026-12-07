/**
 * @file frame_hook.h
 * @brief One function the HAL calls on every frame of every app, from the
 *        same Button::read() poll the dev remote uses. main.cpp points it at
 *        PC_LINK::poll() so host data is drained (and kept current) whether
 *        or not the app on screen displays it: opening Claude Usage or PC
 *        Stats then shows the last reading at once.
 */
#pragma once

namespace FRAME_HOOK
{
    void set(void (*fn)());
    void run();
}
