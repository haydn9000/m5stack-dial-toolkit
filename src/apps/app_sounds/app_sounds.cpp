/**
 * @file app_sounds.cpp
 * @brief Sound setting — see app_sounds.h.
 */
#include "app_sounds.h"
#include "../common_define.h"
#include "../utilities/cyber_ui/cyber_ui.hpp"
#include <Preferences.h>


using namespace MOONCAKE::USER_APP;


static const int MODES = 3;
static const char* NAME[MODES] = {"All sounds", "Alerts only", "Off"};
static const char* WHAT[MODES] = {"Clicks and alarms", "Alarms, no clicks", "Silent"};
static const uint32_t ACCENT = 0xFF9E00;   // warm amber, like the other settings


/* Whole detents turned since last call (half-quad: 2 raw counts = 1 detent). */
static int _read_detents(HAL::HAL* hal, int64_t& last_raw)
{
    int64_t raw   = hal->encoder.getCount();
    int64_t delta = raw - last_raw;
    if (delta <= -2 || delta >= 2)
    {
        int detents = (int)(delta / 2);
        last_raw += (int64_t)detents * 2;
        return detents;
    }
    return 0;
}


void SoundsApp::_render()
{
    LGFX_Sprite* c = _data.hal->canvas;
    CYBER::background(c, ACCENT);
    CYBER::progressRing(c, (float)_data.mode / (float)(MODES - 1), ACCENT);
    CYBER::title(c, "Sounds", ACCENT);

    CYBER::text(c, NAME[_data.mode], CYBER::CX, 108, CYBER::FONT_VALUE(),
                _data.mode == BUZZER::SOUND_OFF ? CYBER::SLATE : CYBER::WHITE);

    /* Where we are among the three. */
    for (int i = 0; i < MODES; i++)
    {
        int x = CYBER::CX + (i - 1) * 16;
        if (i == _data.mode)
            c->fillCircle(x, 134, 4, ACCENT);
        else
            c->drawCircle(x, 134, 4, CYBER::blend(ACCENT, CYBER::BG, 0.45f));
    }

    CYBER::text(c, WHAT[_data.mode], CYBER::CX, 158, CYBER::FONT_BODY(), CYBER::SLATE);
    CYBER::hint(c, "Turn to change   Press to save");
    _canvas_update();
}

/* What the chosen mode sounds like: a click it would play, then an alert. */
void SoundsApp::_sample()
{
    if (_data.mode == BUZZER::SOUND_ALL)
        _data.hal->buzz.fxConfirm();
    else if (_data.mode == BUZZER::SOUND_ALERTS)
        _data.hal->buzz.fxComplete();
}


void SoundsApp::onSetup()
{
    setAppName("Sounds");
    setAllowBgRunning(false);

    SOUNDS::Data_t default_data;
    _data = default_data;
    _data.hal = (HAL::HAL*)getUserData();
}

void SoundsApp::onCreate()
{
    _log("onCreate");
    _data.last_raw = _data.hal->encoder.getCount();
    _data.mode = (int)_data.hal->buzz.getMode();
    _render();
}

void SoundsApp::onRunning()
{
    int det = _read_detents(_data.hal, _data.last_raw);
    if (det != 0)
    {
        _data.mode = ((_data.mode + det) % MODES + MODES) % MODES;
        _data.hal->buzz.setMode((BUZZER::Mode)_data.mode);   // live, so the sample is honest
        _render();
        _sample();
    }

    if (!_data.hal->encoder.btn.read())   // press = save and exit
    {
        while (!_data.hal->encoder.btn.read())
            delay(5);
        Preferences prefs;
        prefs.begin("settings", false);
        prefs.putUChar("sound", (uint8_t)_data.mode);
        prefs.end();
        destroyApp();
        return;
    }

    delay(4);
}

void SoundsApp::onDestroy() { _log("onDestroy"); }
