/**
 * @file glance.h
 * @brief What the dial should tell you from any screen: the Claude Code
 *        session state relayed by dial-agent (working / done / needs you).
 *        poll() runs every frame from the HAL frame hook and beeps once on
 *        the transitions that matter; eyebrow() gives the watch face its
 *        one-line status when there is something to say.
 */
#pragma once
#include <stddef.h>
#include <stdint.h>

namespace HAL { class HAL; }

namespace GLANCE
{
    /* Claude Code session states, as sent by dial-agent ("cc"). */
    enum ClaudeState : uint8_t { CC_NONE = 0, CC_DONE = 1, CC_WORKING = 2, CC_NEEDS_YOU = 3 };

    /* Feed arrived recently enough to trust (dial-agent heartbeats every 5s). */
    bool claudeLive();
    ClaudeState claudeState();
    const char* claudeProject();

    /* Beeps on state changes. Call every frame. */
    void poll(HAL::HAL* hal);

    /* One short line + colour for the watch face. False when there is
     * nothing worth saying (no live session). */
    bool eyebrow(char* buf, size_t n, uint32_t& color);

    /* Line for the Claude Usage header ("Claude is working"...); false
     * when no live session. */
    bool headline(char* buf, size_t n, uint32_t& color);
}
