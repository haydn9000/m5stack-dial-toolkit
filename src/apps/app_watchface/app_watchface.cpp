/**
 * @file app_watchface.cpp
 * @brief SCOPE watch face — see app_watchface.h for the concept and controls.
 *
 * Ported from the design prototype in design/watchface-scope.html. Rendering
 * mirrors that canvas 1:1 on the 240x240 sprite; the palette / blend() and the
 * Font7 chromatic time readout are reused from cyber_ui.
 */
#include "app_watchface.h"
#include "../common_define.h"
#include "../utilities/glance/glance.h"
#include "../utilities/cyber_ui/cyber_ui.hpp"
#include "../utilities/time_sync/time_sync.h"
#include "../utilities/pc_link/pc_link.h"
#include <math.h>


using namespace MOONCAKE::USER_APP;


static const float DEG = 0.01745329f;
static const int   CX  = 120;
static const int   CY  = 120;

static const char* DOW[7]  = {"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"};
static const char* MON[12] = {"Jan", "Feb", "Mar", "Apr", "May", "Jun",
                              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"};
static const char* DOW_LONG[7]  = {"Sunday", "Monday", "Tuesday", "Wednesday",
                                   "Thursday", "Friday", "Saturday"};
static const char* MON_LONG[12] = {"January", "February", "March", "April", "May", "June", "July",
                                   "August", "September", "October", "November", "December"};

/* Bounds-safe lookups: an unset RTC yields tm_mon == -1 (month register 0),
 * and C's `% n` keeps the sign of a negative operand, so plain `x % n` does
 * NOT guarantee a valid index. Clamp explicitly. */
static const char* dow_name(int w) { return (w >= 0 && w < 7)  ? DOW[w] : "---"; }
static const char* mon_name(int m) { return (m >= 0 && m < 12) ? MON[m] : "---"; }
static const char* dow_long(int w)  { return (w >= 0 && w < 7)  ? DOW_LONG[w] : "---"; }
static const char* mon_long(int m)  { return (m >= 0 && m < 12) ? MON_LONG[m] : "---"; }


/* ---- input helpers (same idiom as app_stopwatch) ---- */

/* Blocking button read: 0 = none, 1 = short press, 2 = long press (>700ms). */
static int _read_button(HAL::HAL* hal)
{
    if (hal->encoder.btn.read())   // HIGH = not pressed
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


/* ---- date maths ---- */

static int _days_in_month(int mon /*0-11*/, int year)
{
    static const int d[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    if (mon < 0 || mon > 11)   // unset/garbage RTC
        return 30;
    if (mon == 1)   // February
    {
        bool leap = (year % 4 == 0 && year % 100 != 0) || (year % 400 == 0);
        return leap ? 29 : 28;
    }
    return d[mon];
}

static int _day_of_year(const tm& t)
{
    int doy = t.tm_mday;
    for (int m = 0; m < t.tm_mon; m++)
        doy += _days_in_month(m, t.tm_year);
    return doy;
}


/* ---- drawing (mirrors design/watchface-scope.html) ---- */

static void wf_background(LGFX_Sprite* c, uint32_t accent)
{
    /* Plain ground: the sweep and rim carry the look, and scanlines behind
     * the digits only cost contrast. */
    (void)accent;
    c->fillScreen(CYBER::BG);
}

/* 60-tick rim, hour brackets, neon edge. litSec (0..60) marks the hot tick. */
static void wf_rim(LGFX_Sprite* c, float litSec, uint32_t accent)
{
    c->drawCircle(CX, CY, 117, CYBER::blend(accent, CYBER::BG, 0.55f));
    c->drawCircle(CX, CY, 114, CYBER::blend(accent, CYBER::BG, 0.20f));

    for (int i = 0; i < 60; i++)
    {
        bool  major = (i % 5 == 0);
        float ang   = (-90.0f + i * 6.0f) * DEG;
        float d1    = fmodf((i - litSec) + 60.0f, 60.0f);
        float d2    = fmodf((litSec - i) + 60.0f, 60.0f);
        float dist  = fminf(d1, d2);

        int r1 = major ? 106 : 110, r2 = 116;
        bool hot = (litSec >= 0.0f && dist < 0.9f);
        uint32_t col;
        if (hot)
            col = CYBER::blend(CYBER::WHITE, accent, 0.5f * (1.0f - dist / 0.9f));
        else
            col = major ? CYBER::blend(accent, CYBER::BG, 0.42f) : CYBER::BORDER;

        float ca = cosf(ang), sa = sinf(ang);
        int x1 = CX + (int)(r1 * ca), y1 = CY + (int)(r1 * sa);
        int x2 = CX + (int)(r2 * ca), y2 = CY + (int)(r2 * sa);
        c->drawLine(x1, y1, x2, y2, col);
        if (major || hot)   // thicken: parallel tangential line
        {
            int ox = (int)(-sa), oy = (int)(ca);
            c->drawLine(x1 + ox, y1 + oy, x2 + ox, y2 + oy, col);
        }
    }

    /* Hour brackets at the four diagonals (the hudFrame motif). */
    uint32_t br = CYBER::blend(accent, CYBER::BG, 0.5f);
    const float diag[4] = {45.0f, 135.0f, 225.0f, 315.0f};
    for (int k = 0; k < 4; k++)
    {
        float a = diag[k] * DEG, r = 100.0f, len = 9.0f;
        int bx = CX + (int)(r * cosf(a)), by = CY + (int)(r * sinf(a));
        float tx = -sinf(a), ty = cosf(a);
        c->drawLine(bx - (int)(tx * len), by - (int)(ty * len),
                    bx + (int)(tx * len), by + (int)(ty * len), br);
    }
}

/* Phosphor trail behind the sweep head. Drawn UNDER the rim so it never
 * occludes the ticks/brackets. We can't do true alpha, so a fill is a solid
 * cyan-over-BG blend that reads as glow only while it stays clearly brighter
 * than the background — the faint tail sectors are skipped rather than painted
 * as a dark wedge over the scene. sec in [0,60). */
static void wf_sweep_trail(LGFX_Sprite* c, float sec, uint32_t accent)
{
    float ang_deg = -90.0f + sec * 6.0f;   // degrees, top = -90, clockwise
    const int   slices = 22;
    const float trail  = 58.0f;            // phosphor persistence, degrees

    for (int k = 0; k < slices; k++)
    {
        float fade = 1.0f - (float)k / slices;
        float a    = 0.30f * fade * fade;   // bright glow behind the head
        if (a < 0.11f) continue;            // stop before it darkens — no black tail
        float a1 = ang_deg - trail * k / slices;
        float a0 = ang_deg - trail * (k + 1) / slices;
        c->fillArc(CX, CY, 2, 112, a0, a1, CYBER::blend(accent, CYBER::BG, a));
    }
}

/* Leading sweep line + bright head. Drawn OVER the rim so the head stays crisp. */
static void wf_sweep_head(LGFX_Sprite* c, float sec, uint32_t accent)
{
    float ang = (-90.0f + sec * 6.0f) * DEG, ca = cosf(ang), sa = sinf(ang);
    for (int s = 0; s < 10; s++)
    {
        float t0 = s / 10.0f, t1 = (s + 1) / 10.0f;
        float r0 = 14.0f + (113.0f - 14.0f) * t0;
        float r1 = 14.0f + (113.0f - 14.0f) * t1;
        uint32_t col = CYBER::blend(CYBER::WHITE, accent, t0);
        col = CYBER::blend(col, CYBER::BG, 0.30f + 0.70f * t0);
        c->drawLine(CX + (int)(r0 * ca), CY + (int)(r0 * sa),
                    CX + (int)(r1 * ca), CY + (int)(r1 * sa), col);
    }

    int gx = CX + (int)(113 * ca), gy = CY + (int)(113 * sa);
    c->fillCircle(gx, gy, 4, CYBER::blend(accent, CYBER::BG, 0.45f));
    c->fillSmoothCircle(gx, gy, 2, CYBER::WHITE);
}

static void wf_text(LGFX_Sprite* c, const char* t, int y, uint32_t col,
                    const lgfx::IFont* font = CYBER::FONT_SMALL())
{
    CYBER::text(c, t, CX, y, font, col);
}

/* Claude usage, as on the Claude screen: same staleness rule. */
static const uint32_t USAGE_STALE_MS = 90000;

/* Phonebox's clock status-line colours: quiet below 80%, amber from 80%,
 * red from 95%. */
static uint32_t _usage_col(float pct)
{
    if (pct >= 95.0f) return CYBER::RED;
    if (pct >= 80.0f) return CYBER::AMBER;
    return CYBER::SLATE;
}

static void _fmt_mins(char* dst, size_t n, int mins)
{
    if (mins < 0) mins = 0;
    int d = mins / 1440, h = (mins % 1440) / 60, m = mins % 60;
    if (d > 0)      snprintf(dst, n, "%dd %dh", d, h);
    else if (h > 0) snprintf(dst, n, "%dh %02dm", h, m);
    else            snprintf(dst, n, "%dm", m);
}

/* Text bent along the bottom of the face, just inside the rim ticks: each
 * glyph is drawn upright at twice the size (DejaVu24) into one small reusable
 * sprite (2 KB, freed when the watch face closes) and pushed rotated and halved
 * with anti-aliasing onto a circle of radius ARC_R, reading left to right
 * with its top towards the centre. Supersampled like this, 12 px text stays
 * crisp at any angle; drawn at 12 px and rotated it came out jagged or blurred. */
static const float  ARC_R     = 93.0f;
static const int    GLYPH     = 32;   // 2x glyph box
static const uint32_t GLYPH_KEY = 0x0000FF;   // transparent: not a text colour
static LGFX_Sprite* s_glyph   = nullptr;

static void _arc_free()
{
    if (s_glyph)
    {
        s_glyph->deleteSprite();
        delete s_glyph;
        s_glyph = nullptr;
    }
}

static float _arc_width(LGFX_Sprite* c, const char* s)
{
    char ch[2] = {0, 0};
    float w = 0.0f;
    c->setFont(CYBER::FONT_VALUE());
    for (const char* p = s; *p; p++)
    {
        ch[0] = *p;
        w += c->textWidth(ch) / 2.0f;
    }
    return w;
}

/* Draws s from arc position pos (px along the arc from the left end, which
 * sits at start_deg) and advances pos past it. */
static void _arc_draw(LGFX_Sprite* c, const char* s, uint32_t col, float& pos, float start_deg)
{
    if (!s_glyph)
    {
        s_glyph = new LGFX_Sprite(c);
        s_glyph->setColorDepth(16);
        if (!s_glyph->createSprite(GLYPH, GLYPH))
        {
            delete s_glyph;
            s_glyph = nullptr;
            return;
        }
        s_glyph->setPivot(GLYPH / 2.0f, GLYPH / 2.0f);
    }
    s_glyph->setFont(CYBER::FONT_VALUE());
    s_glyph->setTextDatum(textdatum_t::middle_center);
    s_glyph->setTextColor(col);

    char ch[2] = {0, 0};
    for (const char* p = s; *p; p++)
    {
        ch[0] = *p;
        float w = s_glyph->textWidth(ch) / 2.0f;
        float a = start_deg - (pos + w / 2.0f) / ARC_R / DEG;
        pos += w;
        if (*p == ' ')
            continue;
        s_glyph->fillSprite(GLYPH_KEY);
        s_glyph->drawString(ch, GLYPH / 2, GLYPH / 2);
        s_glyph->pushRotateZoomWithAA(c, CX + ARC_R * cosf(a * DEG), CY + ARC_R * sinf(a * DEG),
                                      a - 90.0f, 0.5f, 0.5f, GLYPH_KEY);
    }
}

/* Claude usage along the bottom: "Claude 26% · Week 7%", or the pace
 * warning ("limit in 38m", amber) in place of the weekly figure when the
 * session limit lands before the reset. Only while the reading is fresh — a
 * clock must never show an old number as if it were current. */
static bool wf_usage(LGFX_Sprite* c)
{
    const PC_LINK::ClaudeUsageData& u = PC_LINK::claudeUsage;
    if (!u.valid || !PC_LINK::fresh(PC_LINK::claudeUsageAtMs, USAGE_STALE_MS))
        return false;

    char a[24], b[32], t[16];
    snprintf(a, sizeof(a), "Claude %d%%", (int)lroundf(u.session_pct));
    uint32_t ca = _usage_col(u.session_pct), cb;
    if (u.session_limit_mins >= 0)
    {
        _fmt_mins(t, sizeof(t), u.session_limit_mins);
        snprintf(b, sizeof(b), "limit in %s", t);
        cb = CYBER::AMBER;
    }
    else
    {
        snprintf(b, sizeof(b), "Week %d%%", (int)lroundf(u.weekly_pct));
        cb = _usage_col(u.weekly_pct);
    }

    /* Bent along the bottom of the face: up to ~110 degrees of arc. */
    const float GAP = 14.0f, MAX_LEN = ARC_R * 110.0f * DEG;
    float wa = _arc_width(c, a), wb = _arc_width(c, b);
    if (wa + GAP + wb > MAX_LEN && u.session_limit_mins >= 0)
    {
        snprintf(b, sizeof(b), "limit %s", t);
        wb = _arc_width(c, b);
    }
    /* Left to right along the bottom = decreasing angle from the left end. */
    float start = 90.0f + (wa + GAP + wb) / ARC_R / DEG / 2.0f;
    float pos = 0.0f;
    _arc_draw(c, a, ca, pos, start);
    float dot = (start - (pos + GAP / 2.0f) / ARC_R / DEG) * DEG;
    c->fillCircle(CX + (int)lroundf(ARC_R * cosf(dot)), CY + (int)lroundf(ARC_R * sinf(dot)), 1,
                  CYBER::blend(CYBER::SLATE, CYBER::BG, 0.6f));
    pos += GAP;
    _arc_draw(c, b, cb, pos, start);
    return true;
}


/* ---- views ---- */

void Watchface::_render_time(float sec_float)
{
    LGFX_Sprite* c = _data.hal->canvas;
    const uint32_t accent = CYBER::CYAN;
    const uint32_t hand_accent = CYBER::GOLD;   // sweep hand stays burnt-gold

    wf_background(c, accent);
    wf_sweep_trail(c, sec_float, hand_accent);   // under the rim
    wf_rim(c, sec_float, accent);
    wf_sweep_head(c, sec_float, hand_accent);    // over the rim

    /* Eyebrow, most important first: an alert from dial-agent or Claude
     * waiting on you; a clock that isn't synced; what Claude Code is up
     * to; "Top of the hour" at :00; otherwise the time-sync status. */
    {
        char line[32];
        uint32_t col;
        char sync[32];
        bool fresh = TIME_SYNC::statusLine(sync, sizeof(sync));
        bool claude = GLANCE::eyebrow(line, sizeof(line), col);
        if (claude && GLANCE::urgent())
            wf_text(c, line, 58, col);
        else if (!fresh)
            wf_text(c, sync, 58, CYBER::blend(CYBER::SLATE, CYBER::BG, 0.75f));
        else if (claude)
            wf_text(c, line, 58, col);
        else if (_data.now.tm_min == 0)
            wf_text(c, "Top of the hour", 58, CYBER::AMBER);
        else
            wf_text(c, sync, 58, CYBER::blend(CYBER::GREEN, CYBER::BG, 0.75f));
    }

    /* Centre HH:MM (Font7); colon blinks on the half-second.
     * On open it scrambles into place (shared boot-in decrypt). */
    uint32_t bootMs = millis() - _data.boot_start;
    char big[8];
    bool colon = (millis() - _data.sec_epoch) < 500;
    snprintf(big, sizeof(big), "%02d%c%02d",
             _data.now.tm_hour, colon ? ':' : ' ', _data.now.tm_min);
    char shown[8];
    CYBER::scrambleTime(shown, big, bootMs);
    CYBER::bigTime(c, shown, CYBER::WHITE);

    /* Weekday + date, the quiet seconds numeral, then Claude usage bent
     * along the bottom of the face. */
    char date[20];
    snprintf(date, sizeof(date), "%s %d %s",
             dow_name(_data.now.tm_wday), _data.now.tm_mday, mon_name(_data.now.tm_mon));
    wf_text(c, date, 164, CYBER::blend(accent, CYBER::WHITE, 0.45f), CYBER::FONT_LABEL());

    char secs[4];
    snprintf(secs, sizeof(secs), "%02d", _data.now.tm_sec);
    wf_text(c, secs, 190, CYBER::SLATE, CYBER::FONT_LABEL());

    wf_usage(c);

    _canvas_update();
}

void Watchface::_render_date()
{
    LGFX_Sprite* c = _data.hal->canvas;
    const uint32_t accent = CYBER::AMBER;   // amber = the secondary/info layer

    wf_background(c, accent);
    wf_rim(c, -1.0f, accent);               // dim rim, no hot tick

    /* Rim arc = progress through the month. */
    int   dim   = _days_in_month(_data.now.tm_mon, _data.now.tm_year);
    float frac  = dim > 0 ? (float)(_data.now.tm_mday - 1) / (float)dim : 0.0f;
    float sweep_to = -90.0f + frac * 360.0f;
    if (sweep_to > -90.0f)
        c->fillArc(CX, CY, 108, 112, -90.0f, sweep_to, accent);
    c->fillSmoothCircle(CX + (int)(110 * cosf(sweep_to * DEG)),
                        CY + (int)(110 * sinf(sweep_to * DEG)), 3, CYBER::WHITE);

    /* Full weekday as the hero, the date under it, then where we are in
     * the year. */
    wf_text(c, dow_long(_data.now.tm_wday), 92, CYBER::WHITE, CYBER::FONT_VALUE());

    char line[24];
    snprintf(line, sizeof(line), "%d %s %04d",
             _data.now.tm_mday, mon_long(_data.now.tm_mon), _data.now.tm_year);
    wf_text(c, line, 124, CYBER::blend(accent, CYBER::WHITE, 0.8f), CYBER::FONT_LABEL());

    char doy[24];
    snprintf(doy, sizeof(doy), "Day %d of %d", _day_of_year(_data.now),
             _days_in_month(1, _data.now.tm_year) == 29 ? 366 : 365);
    wf_text(c, doy, 152, CYBER::SLATE);

    /* How to get back — turn or press both return to the time view. */
    wf_text(c, "Turn or press for time", 190, CYBER::blend(CYBER::SLATE, CYBER::BG, 0.7f));

    _canvas_update();
}


/* ---- lifecycle ---- */

void Watchface::onSetup()
{
    setAppName("Watchface");
    setAllowBgRunning(false);

    WATCHFACE::Data_t default_data;
    _data = default_data;
    _data.hal = (HAL::HAL*)getUserData();
}

void Watchface::onCreate()
{
    _log("onCreate");
    _data.last_raw = _data.hal->encoder.getCount();
    _data.hal->rtc.getTime(_data.now);
    _data.last_sec   = _data.now.tm_sec;
    _data.sec_epoch  = millis();
    _data.boot_start = millis();
}

void Watchface::onRunning()
{
    /* Turn the dial -> flip between the time and date views. A single twist
     * spans several detents across frames, so lock out further turns briefly:
     * one twist = one switch, either direction. */
    if (_read_detents(_data.hal, _data.last_raw) != 0 &&
        (int32_t)(millis() - _data.turn_lock) >= 0)
    {
        _data.view      = (_data.view == WATCHFACE::TIME) ? WATCHFACE::DATE : WATCHFACE::TIME;
        _data.turn_lock = millis() + 350;
        if (_data.view == WATCHFACE::DATE)
            _data.date_until = millis() + 12000;   // safety auto-revert
    }

    /* Button: long press exits; short press is "home" -> back to the time. */
    int btn = _read_button(_data.hal);
    if (btn == 2)
    {
        destroyApp();
        return;
    }
    if (btn == 1)
        _data.view = WATCHFACE::TIME;

    /* Safety: don't get stuck on the date view. */
    if (_data.view == WATCHFACE::DATE && (int32_t)(millis() - _data.date_until) >= 0)
        _data.view = WATCHFACE::TIME;

    /* ~30 fps: read the RTC, interpolate seconds for a smooth sweep, render. */
    if (millis() - _data.last_render >= 33)
    {
        _data.last_render = millis();

        _data.hal->rtc.getTime(_data.now);
        if (_data.now.tm_sec != _data.last_sec)
        {
            _data.last_sec  = _data.now.tm_sec;
            _data.sec_epoch = millis();
        }

        if (_data.view == WATCHFACE::DATE)
        {
            _render_date();
        }
        else
        {
            float frac = (millis() - _data.sec_epoch) / 1000.0f;
            if (frac > 1.0f) frac = 1.0f;
            _render_time((float)_data.last_sec + frac);
        }
    }

    delay(4);
}

void Watchface::onDestroy()
{
    _log("onDestroy");
    _arc_free();   // internal RAM is tight; give the glyph sprite back
}
