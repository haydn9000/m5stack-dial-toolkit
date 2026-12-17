/**
 * @file app_sounds.cpp
 * @brief Sound settings — see app_sounds.h.
 */
#include "app_sounds.h"
#include "../common_define.h"
#include "../utilities/cyber_ui/cyber_ui.hpp"
#include <Preferences.h>


using namespace MOONCAKE::USER_APP;


static const int MODES = 3;
static const char* MODE_NAME[MODES] = {"All sounds", "Alerts only", "Off"};
static const char* MODE_WHAT[MODES] = {"Clicks and alarms", "Alarms, no clicks", "Silent"};
static const char* FIELD_LABEL[SOUNDS::F_COUNT] = {"Which sounds", "Style"};
static const uint32_t ACCENT = 0xFF9E00;   // warm amber, like the other settings


/* Blocking button read: 0 = none, 1 = short press, 2 = long press (>700ms). */
static int _read_button(HAL::HAL* hal)
{
    if (hal->encoder.btn.read())
        return 0;
    uint32_t t0 = millis();
    while (!hal->encoder.btn.read())
        delay(5);
    return (millis() - t0 > 700) ? 2 : 1;
}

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

static int _wrap(int x, int n) { return ((x % n) + n) % n; }


void SoundsApp::_render()
{
    LGFX_Sprite* c = _data.hal->canvas;
    bool style = _data.field == SOUNDS::F_STYLE;
    int  n     = style ? BUZZER::STYLE_COUNT : MODES;
    int  v     = style ? _data.style : _data.mode;

    CYBER::background(c, ACCENT);
    CYBER::progressRing(c, (float)_data.field / (float)(SOUNDS::F_COUNT - 1), ACCENT);
    CYBER::title(c, "Sounds", ACCENT);
    CYBER::subtitle(c, FIELD_LABEL[_data.field], CYBER::WHITE);

    const char* value = style ? BUZZER::styleName(v) : MODE_NAME[v];
    bool off = !style && v == BUZZER::SOUND_OFF;
    CYBER::text(c, value, CYBER::CX, 110, CYBER::FONT_VALUE(), off ? CYBER::SLATE : CYBER::WHITE);

    /* Where we are among the options. */
    for (int i = 0; i < n; i++)
    {
        int x = CYBER::CX + (int)((i - (n - 1) / 2.0f) * 16);
        if (i == v)
            c->fillCircle(x, 135, 4, ACCENT);
        else
            c->drawCircle(x, 135, 4, CYBER::blend(ACCENT, CYBER::BG, 0.45f));
    }

    CYBER::text(c, style ? BUZZER::styleBlurb(v) : MODE_WHAT[v], CYBER::CX, 158,
                CYBER::FONT_BODY(), CYBER::SLATE);
    CYBER::hint(c, "Press for next   Hold to save");
    _canvas_update();
}

/* Let the change be heard: the mode's own sound (silence for Off), or the
 * style's demo. */
void SoundsApp::_sample()
{
    if (_data.field == SOUNDS::F_STYLE)
        _data.hal->buzz.demo();
    else if (_data.mode == BUZZER::SOUND_ALL)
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
    _data.mode  = (int)_data.hal->buzz.getMode();
    _data.style = (int)_data.hal->buzz.getStyle();
    _render();
}

void SoundsApp::onRunning()
{
    int det = _read_detents(_data.hal, _data.last_raw);
    if (det != 0)
    {
        /* Applied live, so the samples (and the dial's own clicks) are honest. */
        if (_data.field == SOUNDS::F_STYLE)
        {
            _data.style = _wrap(_data.style + det, BUZZER::STYLE_COUNT);
            _data.hal->buzz.setStyle((BUZZER::Style)_data.style);
        }
        else
        {
            _data.mode = _wrap(_data.mode + det, MODES);
            _data.hal->buzz.setMode((BUZZER::Mode)_data.mode);
        }
        _render();
        _sample();
    }

    int btn = _read_button(_data.hal);
    if (btn == 2)          // hold = save and exit
    {
        Preferences prefs;
        prefs.begin("settings", false);
        prefs.putUChar("sound", (uint8_t)_data.mode);
        prefs.putUChar("sound_style", (uint8_t)_data.style);
        prefs.end();
        _data.hal->buzz.fxConfirm();
        destroyApp();
        return;
    }
    if (btn == 1)          // short = next setting
    {
        _data.field = (_data.field + 1) % SOUNDS::F_COUNT;
        _render();
    }

    delay(4);
}

void SoundsApp::onDestroy() { _log("onDestroy"); }
