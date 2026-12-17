/**
 * @file cyber_ui_fonts.cpp
 * @brief The smooth fonts behind CYBER::FONT_SMALL / BODY / LABEL / VALUE.
 *
 * The VLW data (fonts/inter_*.h, from tools/gen_vlw_fonts.py) lives in this
 * one translation unit so it is in flash once, not once per app that
 * includes cyber_ui.hpp. Each font is loaded on first use and kept: loading
 * reads the glyph table into RAM (about 1 KB per size), drawing then reads
 * the bitmaps straight from flash.
 */
#include "cyber_ui.hpp"
#include "fonts/inter_12.h"
#include "fonts/inter_15.h"
#include "fonts/inter_18.h"
#include "fonts/inter_24.h"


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

        SmoothFont s12(inter_12, sizeof(inter_12), &fonts::DejaVu12);
        SmoothFont s15(inter_15, sizeof(inter_15), &fonts::DejaVu12);
        SmoothFont s18(inter_18, sizeof(inter_18), &fonts::DejaVu18);
        SmoothFont s24(inter_24, sizeof(inter_24), &fonts::DejaVu24);
    }

    const lgfx::IFont* smoothFont(int px)
    {
        if (px <= 12) return s12.get();
        if (px <= 15) return s15.get();
        if (px <= 18) return s18.get();
        return s24.get();
    }
}
