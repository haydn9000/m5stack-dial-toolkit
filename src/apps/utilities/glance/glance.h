/**
 * @file glance.h
 * @brief What the dial should tell you from any screen: the Claude Code
 *        session state relayed by dial-agent (working / done / needs you)
 *        and its threshold alerts ("CPU hot: 92C"). poll() runs every frame
 *        from the HAL frame hook and beeps once on the transitions that
 *        matter; eyebrow() gives the watch face its one-line status when
 *        there is something to say.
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

    /* An alert from dial-agent arrived within the last ALERT_SHOW_MS. */
    constexpr uint32_t ALERT_SHOW_MS = 60000;
    bool alertActive();

    /* A Claude Code permission prompt is open on the host and not yet
     * answered from here: dial-agent repeats it every 2 s, so one whose
     * heartbeat is older than ASK_LIVE_MS is gone. */
    constexpr uint32_t ASK_LIVE_MS = 6000;
    bool        askActive();
    uint16_t    askId();
    const char* askText();
    const char* askProject();
    /* Send the decision to the agent ({"answer":"allow","aid":N}) and take
     * the ask off screen; dismissAsk() only does the latter (the terminal
     * keeps its prompt). */
    void answerAsk(bool allow);
    void dismissAsk();

    /* Something that should beat every other line on screen: a fresh
     * alert, an open ask, or Claude waiting on you. */
    bool urgent();

    /* Beeps on state changes and new alerts. Call every frame. */
    void poll(HAL::HAL* hal);

    /* One short line + colour for the watch face: the alert while it is
     * active, otherwise the session state. False when there is nothing
     * worth saying. */
    bool eyebrow(char* buf, size_t n, uint32_t& color);

    /* Short line for the Claude Usage header ("WORKING" / "NEEDS YOU" /
     * "DONE"); false when no live session. */
    bool headline(char* buf, size_t n, uint32_t& color);
}
