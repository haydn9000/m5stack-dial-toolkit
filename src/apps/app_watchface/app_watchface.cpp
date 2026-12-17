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
#include <string.h>
#include <algorithm>


using namespace MOONCAKE::USER_APP;


static const float DEG = 0.01745329f;
static const int   CX  = 120;
static const int   CY  = 120;

/* The date under the time is in capitals ("THU 17 DEC"), like a watch's
 * date window; the date layer spells it out in normal case. */
static const char* DOW[7]  = {"SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"};
static const char* MON[12] = {"JAN", "FEB", "MAR", "APR", "MAY", "JUN",
                              "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"};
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

static int _wrap(LGFX_Sprite* c, const char* t, int width, char lines[][48], int max_lines);

/* Claude usage, as on the Claude screen: same staleness rule. */
static const uint32_t USAGE_STALE_MS = 90000;
static const uint32_t CLAUDE_CORAL   = 0xD97757;   // the Claude screen's accent

/* Level colours, like phonebox's clock: Claude's coral below 80%, amber
 * from 80%, red from 95%. */
static uint32_t _level_col(float pct, uint32_t normal)
{
    if (pct >= 95.0f) return CYBER::RED;
    if (pct >= 80.0f) return CYBER::AMBER;
    return normal;
}

/* "2h32m" / "38m" / "3d4h": as short as possible for the big readout. */
static void _fmt_short(char* dst, size_t n, int mins)
{
    if (mins < 0) mins = 0;
    int d = mins / 1440, h = (mins % 1440) / 60, m = mins % 60;
    if (d > 0)      snprintf(dst, n, "%dd%dh", d, h);
    else if (h > 0) snprintf(dst, n, "%dh%02dm", h, m);
    else            snprintf(dst, n, "%dm", m);
}

static bool _usage_fresh()
{
    return PC_LINK::claudeUsage.valid &&
           PC_LINK::fresh(PC_LINK::claudeUsageAtMs, USAGE_STALE_MS);
}

/* Rings: the session ring lies on the rim, over the ticks (no track, so the
 * unfilled part still shows them); the weekly ring sits just inside it with a
 * dim track. Text keeps to the circle inside both (radius CLEAR_R). */
static const int SESSION_R0 = 107, SESSION_R1 = 113;
static const int WEEK_R0    = 100, WEEK_R1    = 104;
static const int CLEAR_R    = 97;

/* Width clear of the rings for a line of text occupying rows y0..y1. */
static int _clear_width(int y0, int y1)
{
    int dy = std::max(abs(y0 - CY), abs(y1 - CY));
    if (dy >= CLEAR_R) return 0;
    return (int)(2.0f * sqrtf((float)(CLEAR_R * CLEAR_R - dy * dy)));
}

/* Session % and weekly %, both from 12 o'clock clockwise. From across the
 * desk the colour and length carry the level without reading a word. */
static void wf_usage_rings(LGFX_Sprite* c)
{
    const PC_LINK::ClaudeUsageData& u = PC_LINK::claudeUsage;

    float s = fminf(fmaxf(u.session_pct, 0.0f), 100.0f);
    if (s >= 0.5f)
        c->fillArc(CX, CY, SESSION_R0, SESSION_R1, -90.0f, -90.0f + 3.6f * s,
                   _level_col(s, CLAUDE_CORAL));

    float w = fminf(fmaxf(u.weekly_pct, 0.0f), 100.0f);
    c->fillArc(CX, CY, WEEK_R0, WEEK_R1, 0.0f, 360.0f, CYBER::blend(CYBER::BORDER, CYBER::BG, 0.7f));
    if (w >= 0.5f)
        c->fillArc(CX, CY, WEEK_R0, WEEK_R1, -90.0f, -90.0f + 3.6f * w,
                   _level_col(w, CYBER::blend(CYBER::CYAN, CYBER::BG, 0.8f)));
}

/* The session % big under the date in Claude's coral (like its ring, and
 * apart from the white time), amber / red past 80 / 95%; with the time
 * left at the current pace beside it (amber) when the agent's forecast says
 * the limit lands before the reset, if that fits inside the rings — the
 * amber ring already says so when it does not. */
static void wf_usage_number(LGFX_Sprite* c, int y)
{
    const PC_LINK::ClaudeUsageData& u = PC_LINK::claudeUsage;
    char a[8];
    snprintf(a, sizeof(a), "%d%%", (int)lroundf(u.session_pct));
    uint32_t ca = _level_col(u.session_pct, CLAUDE_CORAL);

    c->setFont(CYBER::FONT_LABEL());
    int wa = c->textWidth(a), h = c->fontHeight();
    char b[12] = "";
    int wb = 0;
    const int GAP = 8;
    if (u.session_limit_mins >= 0)
    {
        _fmt_short(b, sizeof(b), u.session_limit_mins);
        c->setFont(CYBER::FONT_BODY());
        wb = c->textWidth(b);
        if (wa + GAP + wb > _clear_width(y - h / 2, y + h / 2))
            b[0] = 0, wb = 0;
    }
    if (!b[0])
    {
        wf_text(c, a, y, ca, CYBER::FONT_LABEL());
        return;
    }
    int x0 = CX - (wa + GAP + wb) / 2;
    CYBER::text(c, a, x0, y, CYBER::FONT_LABEL(), ca, textdatum_t::middle_left);
    CYBER::text(c, b, x0 + wa + GAP, y + 1, CYBER::FONT_BODY(), CYBER::AMBER, textdatum_t::middle_left);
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
    bool usage = _usage_fresh();
    if (usage)
        wf_usage_rings(c);                       // over the trail, under the hand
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
        const char* t;
        uint32_t tc;
        if (claude && GLANCE::urgent())
            t = line, tc = col;
        else if (!fresh)
            t = sync, tc = CYBER::blend(CYBER::SLATE, CYBER::WHITE, 0.6f);
        else if (claude)
            t = line, tc = col;
        else if (_data.now.tm_min == 0)
            t = "Top of the hour", tc = CYBER::AMBER;
        else
            t = sync, tc = CYBER::GREEN;
        /* Body size (15 px); the small size if it would not fit inside
         * the rings at this height; and two small lines above the time if
         * even that is too wide (a long `dial-agent notify` line). */
        const int EY = 70;
        c->setFont(CYBER::FONT_BODY());
        int eh = c->fontHeight();
        int width = _clear_width(EY - eh / 2, EY + eh / 2);
        if (c->textWidth(t) <= width)
            wf_text(c, t, EY, tc, CYBER::FONT_BODY());
        else
        {
            c->setFont(CYBER::FONT_SMALL());
            if (c->textWidth(t) <= width)
                wf_text(c, t, EY, tc, CYBER::FONT_SMALL());
            else
            {
                const int Y0 = 61, Y1 = 77;          // both clear of the 7-segment digits
                char lines[2][48];
                int n = _wrap(c, t, _clear_width(Y0 - 6, Y0 + 6), lines, 2);
                for (int i = 0; i < n; i++)
                    wf_text(c, lines[i], i == 0 ? Y0 : Y1, tc, CYBER::FONT_SMALL());
            }
        }
    }

    /* Centre HH:MM (seven-segment); the colon blinks on the half-second.
     * On open it scrambles into place (shared boot-in decrypt). */
    uint32_t bootMs = millis() - _data.boot_start;
    char big[8];
    bool colon = (millis() - _data.sec_epoch) < 500;
    snprintf(big, sizeof(big), "%02d:%02d", _data.now.tm_hour, _data.now.tm_min);
    char shown[8];
    CYBER::scrambleTime(shown, big, bootMs);

    /* HH:MM with the seconds beside it, smaller and quieter, on the same
     * baseline, like a digital watch. Hours, colon and minutes go at fixed
     * positions and the colon blinks by dimming to a ghost segment, as on an
     * LCD clock: swapping it for a space moved the minutes, because
     * LovyanGFX draws a smooth font's space at its own width, not the
     * font's. */
    char secs[4];
    snprintf(secs, sizeof(secs), "%02d", _data.now.tm_sec);
    const int TY = 118, SGAP = 5;
    c->setFont(CYBER::FONT_SEG());
    int wd = c->textWidth("88"), wc = c->textWidth(":"), th = c->fontHeight();
    int wt = wd + wc + wd;
    c->setFont(CYBER::FONT_LABEL());
    int ws = c->textWidth("88");
    int x0 = CX - (wt + SGAP + ws) / 2;
    char hh[3] = {shown[0], shown[1], 0}, mm[3] = {shown[3], shown[4], 0};
    CYBER::text(c, hh, x0, TY, CYBER::FONT_SEG(), CYBER::WHITE, textdatum_t::middle_left);
    CYBER::text(c, ":", x0 + wd, TY, CYBER::FONT_SEG(),
                colon ? CYBER::WHITE : CYBER::blend(CYBER::WHITE, CYBER::BG, 0.18f), textdatum_t::middle_left);
    CYBER::text(c, mm, x0 + wd + wc, TY, CYBER::FONT_SEG(), CYBER::WHITE, textdatum_t::middle_left);
    CYBER::text(c, secs, x0 + wt + SGAP, TY + th / 2 - 1, CYBER::FONT_LABEL(), CYBER::SLATE,
                textdatum_t::baseline_left);

    /* Weekday + date, then the Claude session % big at the bottom. */
    char date[20];
    snprintf(date, sizeof(date), "%s %d %s",
             dow_name(_data.now.tm_wday), _data.now.tm_mday, mon_name(_data.now.tm_mon));
    wf_text(c, date, usage ? 160 : 166, CYBER::blend(accent, CYBER::WHITE, 0.45f), CYBER::FONT_LABEL());

    if (usage)
        wf_usage_number(c, 186);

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

/* Word-wrap `t` into at most `max_lines` lines that fit `width` px in the
 * current font; the last line is cut with a tilde if it still overflows. */
static int _wrap(LGFX_Sprite* c, const char* t, int width, char lines[][48], int max_lines)
{
    int n = 0;
    const char* p = t;
    while (*p && n < max_lines)
    {
        char* line = lines[n];
        int len = 0;
        line[0] = '\0';
        const char* word = p;
        while (*word)
        {
            const char* end = word;
            while (*end && *end != ' ') end++;
            char trial[48];
            int wl = (int)(end - word);
            int tl = len + (len ? 1 : 0) + wl;
            if (tl >= (int)sizeof(trial)) break;
            snprintf(trial, sizeof(trial), "%s%s%.*s", line, len ? " " : "", wl, word);
            if (len && c->textWidth(trial) > width) break;
            strcpy(line, trial);
            len = tl;
            word = end;
            while (*word == ' ') word++;
        }
        if (len == 0)                          // one word wider than the line
        {
            int i = 0;
            while (p[i] && p[i] != ' ' && i < 46) { line[i] = p[i]; i++; }
            line[i] = '\0';
            word = p + i;
            while (*word == ' ') word++;
        }
        p = word;
        n++;
    }
    if (*p && n == max_lines)                  // did not all fit: mark the cut
    {
        char* last = lines[n - 1];
        while (c->textWidth(last) > width - 8 && strlen(last) > 1) last[strlen(last) - 1] = '\0';
        strcat(last, "~");
    }
    return n;
}

/* A permission prompt from Claude Code: what it wants, and Deny / Allow
 * pills that the dial turns between. Coral, like the Claude screen. */
void Watchface::_render_ask()
{
    LGFX_Sprite* c = _data.hal->canvas;
    const uint32_t accent = CLAUDE_CORAL;

    wf_background(c, accent);
    wf_rim(c, -1.0f, accent);

    wf_text(c, "Claude asks", 58, CYBER::WHITE, CYBER::FONT_LABEL());
    const char* proj = GLANCE::askProject();
    if (proj[0])
        wf_text(c, proj, 80, CYBER::blend(accent, CYBER::WHITE, 0.7f), CYBER::FONT_SMALL());

    char lines[2][48];
    c->setFont(CYBER::FONT_BODY());
    int n = _wrap(c, GLANCE::askText(), _clear_width(96, 134), lines, 2);
    int y = (n == 1) ? 112 : 104;
    for (int i = 0; i < n; i++)
        wf_text(c, lines[i], y + i * 18, CYBER::WHITE, CYBER::FONT_BODY());

    /* The two choices; the turned-to one fills in its colour. */
    struct { const char* label; int x; uint32_t col; WATCHFACE::Choice_t id; } pills[2] = {
        { "Deny",  CX - 42, CYBER::RED,   WATCHFACE::DENY  },
        { "Allow", CX + 42, CYBER::GREEN, WATCHFACE::ALLOW },
    };
    const int PW = 68, PH = 30, PY = 150;
    for (auto& pl : pills)
    {
        bool on = _data.ask_choice == pl.id;
        int x = pl.x - PW / 2;
        if (on)
            c->fillRoundRect(x, PY, PW, PH, 8, pl.col);
        else
            c->drawRoundRect(x, PY, PW, PH, 8, CYBER::blend(pl.col, CYBER::BG, 0.6f));
        CYBER::text(c, pl.label, pl.x, PY + PH / 2, CYBER::FONT_LABEL(), on ? CYBER::BG : pl.col);
    }

    const char* hint = _data.ask_choice == WATCHFACE::NONE ? "Turn to choose" : "Press to send";
    wf_text(c, hint, 196, CYBER::blend(CYBER::SLATE, CYBER::WHITE, 0.6f));
    wf_text(c, "Hold to leave it", 212, CYBER::blend(CYBER::SLATE, CYBER::BG, 0.7f));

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
    /* A permission prompt from Claude Code takes the face over until it is
     * answered, dismissed, or withdrawn by the agent. */
    if (GLANCE::askActive())
    {
        if (_data.view != WATCHFACE::ASK || _data.ask_id != GLANCE::askId())
        {
            _data.view       = WATCHFACE::ASK;
            _data.ask_id     = GLANCE::askId();
            _data.ask_choice = WATCHFACE::NONE;
            _data.last_raw   = _data.hal->encoder.getCount();   // drop turns made before it appeared
            _data.last_render = 0;
        }
    }
    else if (_data.view == WATCHFACE::ASK)
        _data.view = WATCHFACE::TIME;

    if (_data.view == WATCHFACE::ASK)
    {
        int d = _read_detents(_data.hal, _data.last_raw);
        if (d > 0)      _data.ask_choice = WATCHFACE::ALLOW;    // clockwise = right pill
        else if (d < 0) _data.ask_choice = WATCHFACE::DENY;
        if (d != 0) _data.last_render = 0;

        int btn = _read_button(_data.hal);
        if (btn == 2)
        {
            GLANCE::dismissAsk();
            _data.hal->buzz.fxCancel();
            _data.view = WATCHFACE::TIME;
        }
        else if (btn == 1 && _data.ask_choice != WATCHFACE::NONE)
        {
            bool allow = _data.ask_choice == WATCHFACE::ALLOW;
            GLANCE::answerAsk(allow);
            if (allow) _data.hal->buzz.fxConfirm(); else _data.hal->buzz.fxCancel();
            _data.view = WATCHFACE::TIME;
        }
        if (_data.view == WATCHFACE::ASK && millis() - _data.last_render >= 100)
        {
            _data.last_render = millis();
            _render_ask();
        }
        delay(4);
        return;
    }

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
}
