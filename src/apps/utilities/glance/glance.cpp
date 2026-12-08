#include "glance.h"
#include <Arduino.h>
#include <stdio.h>
#include "../pc_link/pc_link.h"
#include "../cyber_ui/cyber_ui.hpp"
#include "../../../hal/hal.h"

namespace GLANCE
{
    static const uint32_t LIVE_MS = 12000;
    static ClaudeState s_last = CC_NONE;

    bool claudeLive()
    {
        return PC_LINK::claudeCode.valid && PC_LINK::fresh(PC_LINK::claudeCodeAtMs, LIVE_MS);
    }

    ClaudeState claudeState()
    {
        return claudeLive() ? (ClaudeState)PC_LINK::claudeCode.state : CC_NONE;
    }

    const char* claudeProject()
    {
        return PC_LINK::claudeCode.project;
    }

    void poll(HAL::HAL* hal)
    {
        ClaudeState now = claudeState();
        if (now == s_last) return;
        ClaudeState was = s_last;
        s_last = now;
        if (hal == nullptr) return;
        /* Only transitions a person wants to hear: Claude got blocked on
         * them, or finished the work they asked for. */
        if (now == CC_NEEDS_YOU)
            hal->buzz.fxAlarm();
        else if (now == CC_DONE && was == CC_WORKING)
            hal->buzz.fxComplete();
    }

    static const char* _label(ClaudeState s)
    {
        switch (s)
        {
            case CC_NEEDS_YOU: return "Claude needs you";
            case CC_WORKING:   return "Claude is working";
            case CC_DONE:      return "Claude is done";
            default:           return "";
        }
    }

    static uint32_t _color(ClaudeState s)
    {
        switch (s)
        {
            case CC_NEEDS_YOU: return CYBER::AMBER;
            case CC_WORKING:   return CYBER::blend(CYBER::CYAN, CYBER::BG, 0.8f);
            case CC_DONE:      return CYBER::blend(CYBER::GREEN, CYBER::BG, 0.8f);
            default:           return CYBER::SLATE;
        }
    }

    bool eyebrow(char* buf, size_t n, uint32_t& color)
    {
        ClaudeState s = claudeState();
        if (s == CC_NONE) return false;
        snprintf(buf, n, "%s", _label(s));
        color = _color(s);
        return true;
    }

    bool headline(char* buf, size_t n, uint32_t& color)
    {
        ClaudeState s = claudeState();
        if (s == CC_NONE) return false;
        const char* p = claudeProject();
        if (s == CC_WORKING && p[0]) snprintf(buf, n, "WORKING: %s", p);
        else if (s == CC_NEEDS_YOU)  snprintf(buf, n, "NEEDS YOUR INPUT");
        else                         snprintf(buf, n, "DONE: YOUR TURN");
        color = (s == CC_NEEDS_YOU) ? CYBER::AMBER : (s == CC_DONE ? CYBER::GREEN : CYBER::CYAN);
        return true;
    }
}
