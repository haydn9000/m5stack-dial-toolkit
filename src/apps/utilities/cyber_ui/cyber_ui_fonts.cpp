/**
 * @file cyber_ui_fonts.cpp
 * @brief The smooth fonts behind CYBER::FONT_SMALL / BODY / LABEL / VALUE /
 *        TITLE and the seven-segment FONT_SEG.
 *
 * The VLW data (fonts/gsans_*.h, from tools/gen_vlw_fonts.py) lives in this
 * one translation unit so it is in flash once, not once per app that
 * includes cyber_ui.hpp. Each font is loaded on first use and kept: loading
 * reads the glyph table into RAM (about 1 KB per size), drawing then reads
 * the bitmaps straight from flash.
 */
#include "cyber_ui.hpp"
#include "fonts/gsans_12.h"
#include "fonts/gsans_15.h"
#include "fonts/gsans_18.h"
#include "fonts/gsans_24.h"
#include "fonts/gsans_36.h"
#include "fonts/seg7_44.h"


namespace CYBER
{
    namespace
    {
        struct SmoothFont
        {
            const uint8_t*      data;
            size_t              size;
            const lgfx::IFont*  fallback;
            lgfx::PointerWrapper wrapper;
            lgfx::VLWfont       font;
            int8_t              state;       // 0 = not tried, 1 = loaded, -1 = failed

            SmoothFont(const uint8_t* d, size_t n, const lgfx::IFont* fb)
                : data(d), size(n), fallback(fb), state(0) {}

            const lgfx::IFont* get()
            {
                if (state == 0)
                {
                    wrapper.set(data, size);
                    state = font.loadFont(&wrapper) ? 1 : -1;
                }
                return state == 1 ? (const lgfx::IFont*)&font : fallback;
            }
        };

        SmoothFont s12(gsans_12, sizeof(gsans_12), &fonts::DejaVu12);
        SmoothFont s15(gsans_15, sizeof(gsans_15), &fonts::DejaVu12);
        SmoothFont s18(gsans_18, sizeof(gsans_18), &fonts::DejaVu18);
        SmoothFont s24(gsans_24, sizeof(gsans_24), &fonts::DejaVu24);
        SmoothFont s36(gsans_36, sizeof(gsans_36), &fonts::DejaVu40);
        SmoothFont seg(seg7_44, sizeof(seg7_44), &fonts::Font7);
    }

    const lgfx::IFont* smoothFont(int px)
    {
        if (px <= 12) return s12.get();
        if (px <= 15) return s15.get();
        if (px <= 18) return s18.get();
        if (px <= 24) return s24.get();
        return s36.get();
    }

    const lgfx::IFont* segFont() { return seg.get(); }
}
