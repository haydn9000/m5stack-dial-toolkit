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
    static uint16_t    s_alertSeen = 0;
    static uint16_t    s_askSeen = 0;
    static uint16_t    s_askBeeped = 0;     // id of the ask that beeped last
    static uint32_t    s_askBeepAt = 0;
    static uint16_t    s_askAnswered = 0;   // id answered or dismissed here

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

    bool alertActive()
    {
        return PC_LINK::alert.valid && PC_LINK::fresh(PC_LINK::alertAtMs, ALERT_SHOW_MS);
    }

    bool askActive()
    {
        return PC_LINK::ask.valid && PC_LINK::ask.id != s_askAnswered &&
               PC_LINK::fresh(PC_LINK::askAtMs, ASK_LIVE_MS);
    }

    uint16_t    askId()      { return PC_LINK::ask.id; }
    const char* askText()    { return PC_LINK::ask.text; }
    const char* askProject() { return PC_LINK::ask.project; }

    void answerAsk(bool allow)
    {
        char line[48];
        snprintf(line, sizeof(line), "{\"answer\":\"%s\",\"aid\":%u}",
                 allow ? "allow" : "deny", (unsigned)PC_LINK::ask.id);
        PC_LINK::sendLine(line);
        s_askAnswered = PC_LINK::ask.id;
    }

    void dismissAsk()
    {
        s_askAnswered = PC_LINK::ask.id;
    }

    bool urgent()
    {
        return alertActive() || askActive() || claudeState() == CC_NEEDS_YOU;
    }

    void poll(HAL::HAL* hal)
    {
        if (PC_LINK::alertVersion != s_alertSeen)
        {
            s_alertSeen = PC_LINK::alertVersion;
            if (hal && PC_LINK::alert.valid)
                hal->buzz.fxAlarm();
        }

        if (PC_LINK::askVersion != s_askSeen)
        {
            s_askSeen = PC_LINK::askVersion;
            if (hal && askActive() && PC_LINK::ask.id != s_askBeeped)
            {
                s_askBeeped = PC_LINK::ask.id;
                s_askBeepAt = millis();
                hal->buzz.fxAlarm();
            }
        }

        ClaudeState now = claudeState();
        if (now == s_last) return;
        ClaudeState was = s_last;
        s_last = now;
        if (hal == nullptr) return;
        /* Only transitions a person wants to hear: Claude got blocked on
         * them, or finished the work they asked for. The "needs you" that
         * follows a prompt already shown as an ask does not beep twice. */
        if (now == CC_NEEDS_YOU)
        {
            if (!askActive() && millis() - s_askBeepAt > 15000)
                hal->buzz.fxAlarm();
        }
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
        if (alertActive())
        {
            snprintf(buf, n, "%s", PC_LINK::alert.text);
            color = CYBER::RED;
            return true;
        }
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
        /* The Claude screen's header sits just under the ring where only
         * ~125 px are clear, so these must stay short (no project name). */
        if (s == CC_WORKING)        snprintf(buf, n, "WORKING");
        else if (s == CC_NEEDS_YOU) snprintf(buf, n, "NEEDS YOU");
        else                        snprintf(buf, n, "DONE");
        color = (s == CC_NEEDS_YOU) ? CYBER::AMBER : (s == CC_DONE ? CYBER::GREEN : CYBER::CYAN);
        return true;
    }
}
