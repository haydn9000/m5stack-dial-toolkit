/**
 * @file hal.cpp
 * @author Forairaaaaa
 * @brief
 * @version 0.1
 * @date 2023-06-28
 *
 * @copyright Copyright (c) 2023
 *
 */
#include "hal.h"
#include <Arduino.h>
#include <Preferences.h>
#include <esp_log.h>
#include <esp_sleep.h>
#include <driver/gpio.h>
#include <driver/rtc_io.h>
#include "utils/dev_remote/dev_remote.h"
#include "../apps/utilities/cyber_ui/cyber_ui.hpp"
#include <string.h>
#include <cmath>
#include <cstdio>

namespace HAL
{
    const char* TAG = "hal";

    /* Blend two RGB888 colors (t in 0..1) */
    static uint32_t _lerp_color(uint32_t a, uint32_t b, float t)
    {
        if (t < 0.0f) t = 0.0f;
        if (t > 1.0f) t = 1.0f;
        int ar = (a >> 16) & 0xFF, ag = (a >> 8) & 0xFF, ab = a & 0xFF;
        int br = (b >> 16) & 0xFF, bg = (b >> 8) & 0xFF, bb = b & 0xFF;
        int r = ar + (int)((br - ar) * t);
        int g = ag + (int)((bg - ag) * t);
        int bl = ab + (int)((bb - ab) * t);
        return ((uint32_t)r << 16) | ((uint32_t)g << 8) | (uint32_t)bl;
    }

    void HAL::_display_init()
    {
        ESP_LOGI(TAG, "display init");
        display.init();

        /* Init tp right after lcd (sharing rst pin) */
        tp.init();
        i2c_scan(I2C_NUM_0);

        // display.setColorDepth(16);
        // display.setTextSize(3);
        // // display.setTextSize(1);
        // // display.setTextColor((uint32_t)0xF3E9D2);
        // // display.setFont(&fonts::efontCN_24);
        // display.setTextColor(TFT_WHITE);
        // display.drawCenterString("StampRing", display.width() / 2, display.height() / 2 - 32);
        // for (int i = 0; i < 128; i++)
        // {
        //     display.setBrightness(i);
        //     delay(4);
        // }
        // delay(200);

        /* Create canvas */
        canvas = new LGFX_Sprite(&display);
        canvas->createSprite(display.width(), display.height());
        DEV_REMOTE::attach(canvas, &encoder);
        // printf("free block: %d\n", heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));

        /* Simple start up anim */
        display.setBrightness(0);
        delay(100);

        /* ---- Synthwave splash ---- */
        {
            const uint32_t SKY_TOP = 0x2A0B47;  /* deep violet      */
            const uint32_t SKY_BOT = 0xFF6EC7;  /* pink at horizon  */
            const uint32_t BG_BOT  = 0x05010F;  /* near-black navy  */
            const uint32_t SUN_TOP = 0xFFE66D;  /* sun yellow       */
            const uint32_t SUN_BOT = 0xFF2D95;  /* sun magenta      */
            const uint32_t GRID    = 0x6C2DC7;  /* grid purple      */
            const uint32_t GRID_HI = 0x00E5FF;  /* horizon glow     */
            const uint32_t NEON    = 0x00E5FF;  /* title cyan       */
            const uint32_t NEON_MG = 0xFF2D95;  /* title magenta    */

            const int W = display.width();      /* 240 */
            const int H = display.height();     /* 240 */
            const int horizon = 150;

            /* Sky gradient: violet -> pink down to the horizon */
            for (int y = 0; y < horizon; y += 2)
            {
                uint32_t col = _lerp_color(SKY_TOP, SKY_BOT, (float)y / horizon);
                canvas->fillRect(0, y, W, 2, col);
            }
            /* Ground: dark, fading to black */
            for (int y = horizon; y < H; y += 2)
            {
                uint32_t col = _lerp_color(0x1A0826, BG_BOT, (float)(y - horizon) / (H - horizon));
                canvas->fillRect(0, y, W, 2, col);
            }

            /* Retro sun (gradient disc with horizontal slits) */
            const int sunCx = W / 2, sunCy = horizon - 26, sunR = 46;
            for (int dy = -sunR; dy <= sunR; dy++)
            {
                float t = (dy + sunR) / (2.0f * sunR);
                uint32_t col = _lerp_color(SUN_TOP, SUN_BOT, t);
                int half = (int)sqrtf((float)(sunR * sunR - dy * dy));
                canvas->drawFastHLine(sunCx - half, sunCy + dy, half * 2, col);
            }
            /* Slits across the lower half, widening downward */
            for (int i = 0; i < 8; i++)
            {
                int sy = sunCy + 4 + i * 4;
                int sh = 1 + i / 2;
                canvas->fillRect(sunCx - sunR, sy, sunR * 2, sh, SKY_BOT);
            }

            /* Perspective grid below the horizon */
            for (int gx = -260; gx <= 260; gx += 26)
                canvas->drawLine(W / 2, horizon, W / 2 + gx, H + 4, GRID);
            int yy = horizon, step = 4;
            for (int i = 0; i < 10; i++)
            {
                yy += step; step += 4;
                if (yy > H) break;
                canvas->drawFastHLine(0, yy, W, GRID);
            }
            /* Glowing horizon line */
            canvas->drawFastHLine(0, horizon,     W, GRID_HI);
            canvas->drawFastHLine(0, horizon + 1, W, GRID);

            /* Neon title with chromatic-aberration glow */
            canvas->setFont(CYBER::FONT_TITLE());   // smooth, not a scaled bitmap
            int tx = W / 2, ty = horizon + 28;
            canvas->setTextColor(NEON_MG);
            canvas->drawCenterString("M5-DIAL", tx + 2, ty);
            canvas->setTextColor(NEON);
            canvas->drawCenterString("M5-DIAL", tx - 2, ty);
            canvas->setTextColor(TFT_WHITE);
            canvas->drawCenterString("M5-DIAL", tx, ty);

            canvas->pushSprite(0, 0);
        }

        /* Restore saved brightness (persisted in NVS), default 127 */
        int saved_brightness = 127;
        {
            Preferences prefs;
            prefs.begin("settings", true);
            saved_brightness = prefs.getInt("bright", 127);
            /* Sound mode (More > Sounds): all / alerts only / off. */
            buzz.setMode((BUZZER::Mode)prefs.getUChar("sound", BUZZER::SOUND_ALL));
            buzz.setStyle((BUZZER::Style)prefs.getUChar("sound_style", BUZZER::STYLE_SOFT));
            prefs.end();
        }
        if (saved_brightness < 5)   saved_brightness = 5;   /* never fully dark on boot */
        if (saved_brightness > 255) saved_brightness = 255;

        /* Ramp up to the saved level */
        for (int i = 0; i <= saved_brightness; i++)
        {
            display.setBrightness(i);
            delay(4);
        }
        display.setBrightness(saved_brightness);
        delay(200);

        // display.setBrightness(128);
    }

    static int _last_count = 0;
    void HAL::_encoder_moved_callback(ESP32Encoder* encoder, void* userData)
    {
        int new_shit = static_cast<int>(encoder->getCount()) / 2;
        ((HAL*)userData)->buzz.fxTick(new_shit > _last_count);   // rising when CW
        _last_count = new_shit;
    }

    void HAL::_encoder_button_pressed_callback(Button* button, void* userData)
    {
        ((HAL*)userData)->buzz.fxPress();
    }

    void HAL::_encoder_init()
    {
        /* Encoder */
        // encoder.init(41, 40, 42);
        // encoder.init(HAL_PIN_ENCODER_A, HAL_PIN_ENCODER_B, HAL_PIN_PWR_WAKE_UP);
        encoder.attachHalfQuad(HAL_PIN_ENCODER_A, HAL_PIN_ENCODER_B);

        /* Set moved callback */
        // encoder.setMovedCallback(_encoder_moved_callback, this);
        encoder.setMovedCallback(_encoder_moved_callback, this);

        /* Set button pressed callback */
        // encoder.btn.setPressedCallback(_encoder_button_pressed_callback, this);
        encoder.btn.setPin(HAL_PIN_PWR_WAKE_UP);
        encoder.btn.setPressedCallback(_encoder_button_pressed_callback, this);
    }

    void HAL::_buzz_init()
    {
        /* Buzz */
        // buzz.init(3);
        buzz.init(HAL_PIN_BUZZER);

        // buzz.tone(4000, 50);
        // delay(100);
        // buzz.tone(4000, 50);
    }

    /* Day of week (0=Sun) via Sakamoto's algorithm. y = full year, m = 1-12. */
    static int _day_of_week(int y, int m, int d)
    {
        static const int t[] = {0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4};
        if (m < 3) y -= 1;
        return ((y + y / 4 - y / 100 + y / 400 + t[m - 1] + d) % 7 + 7) % 7;
    }

    /* Parse the firmware build timestamp (__DATE__ / __TIME__) into a tm. */
    static bool _build_time(tm& t)
    {
        char mon[4] = {0};
        int day = 0, year = 0, hh = 0, mm = 0, ss = 0;
        if (sscanf(__DATE__, "%3s %d %d", mon, &day, &year) != 3) return false;
        if (sscanf(__TIME__, "%d:%d:%d", &hh, &mm, &ss) != 3)     return false;
        const char* p = strstr("JanFebMarAprMayJunJulAugSepOctNovDec", mon);
        if (p == nullptr) return false;
        t.tm_year  = year;                 // full year; PCF8563::setTime does -2000
        t.tm_mon   = (int)(p - "JanFebMarAprMayJunJulAugSepOctNovDec") / 3;  // 0-11
        t.tm_mday  = day;
        t.tm_hour  = hh;
        t.tm_min   = mm;
        t.tm_sec   = ss;
        t.tm_wday  = _day_of_week(year, t.tm_mon + 1, day);
        t.tm_isdst = 0;
        return true;
    }

    /* Seed the RTC from the firmware's build time only if its current time is
     * implausible (fresh device with an uninitialized RTC, or time lost after
     * a full power loss with no backup battery). Once the RTC holds a
     * plausible time — whether seeded here or set by hand via Set Time —
     * reflashing never touches it again, including reflashing a newer build. */
    static void _rtc_seed_if_needed(PCF8563::PCF8563& rtc)
    {
        rtc.init();   // ensure the oscillator is running (clears the STOP bit)

        tm cur;
        bool time_implausible = !(rtc.getTime(cur) == ESP_OK &&
                                   cur.tm_year >= 2023 && cur.tm_mon >= 0 && cur.tm_mon <= 11);

        if (time_implausible)
        {
            tm bt = {};
            if (_build_time(bt))
            {
                rtc.setTime(bt);
                ESP_LOGI(TAG, "RTC seeded from build time: %04d-%02d-%02d %02d:%02d:%02d",
                         bt.tm_year, bt.tm_mon + 1, bt.tm_mday, bt.tm_hour, bt.tm_min, bt.tm_sec);
            }
        }
    }

    void HAL::init()
    {
        ESP_LOGI(TAG, "init");

        /* Start power holding */
        powerOn();

        _encoder_init();

        /* Init i2c port 0 (for Tp) */
        // i2c_init(I2C_NUM_0, 11, 12, 100000, true);
        i2c_init(I2C_NUM_0, HAL_PIN_TP_I2C_SDA, HAL_PIN_TP_I2C_SCL, 100000, true);

        /* Set the clock from build time on a fresh device (RTC shares I2C_NUM_0) */
        _rtc_seed_if_needed(rtc);

        /* Display init */
        _display_init();

        _buzz_init();

        // _encoder_init();
    }

    void HAL::powerOn()
    {
        gpio_num_t pin_pwr_holding = (gpio_num_t)HAL_PIN_PWR_HOLDING;

        /* Release any hold left over from deepSleep() before reconfiguring —
         * gpio_hold_en() latches a pin's level even across the reset that
         * follows a deep-sleep wake, and would otherwise silently block the
         * gpio_set_level() calls below (and any later powerOff()) from
         * taking effect. */
        gpio_hold_dis(pin_pwr_holding);

        gpio_reset_pin(pin_pwr_holding);
        gpio_set_direction(pin_pwr_holding, GPIO_MODE_OUTPUT);
        gpio_set_pull_mode(pin_pwr_holding, GPIO_PULLUP_PULLDOWN);

        /* Keep power on */
        gpio_set_level(pin_pwr_holding, 1);
    }

    void HAL::powerOff()
    {
        gpio_num_t pin_pwr_holding = (gpio_num_t)HAL_PIN_PWR_HOLDING;

        gpio_reset_pin(pin_pwr_holding);
        gpio_set_direction(pin_pwr_holding, GPIO_MODE_OUTPUT);
        gpio_set_pull_mode(pin_pwr_holding, GPIO_PULLUP_PULLDOWN);

        /* Release power holding */
        gpio_set_level(pin_pwr_holding, 0);
    }

    void HAL::deepSleep()
    {
        /* Always deep sleep, on battery or external power alike — HOLD
         * (GPIO46) is left asserted (set by powerOn() at boot) so the board
         * keeps running off battery through the whole sleep. A HOLD=0 hard
         * cutoff was tried here previously but, on battery alone, left the
         * board unrecoverable except by reconnecting external power — there
         * is no confirmed hardware path from the WAKE button back into the
         * power-hold circuit once everything is unpowered. See
         * docs/superpowers/specs/2026-07-13-deep-sleep-on-battery-design.md. */

        /* GPIO46 is outside the RTC domain (GPIO0-21 only on ESP32-S3), so
         * without an explicit hold its driven-high level is simply lost the
         * instant deep sleep begins — on battery alone that means the power
         * path collapses immediately, defeating the "keeps running" comment
         * above and leaving nothing able to wake it. gpio_hold_en() latches
         * the pin's current level through sleep; gpio_deep_sleep_hold_en()
         * is required in addition to make that hold actually apply during
         * deep sleep specifically (per driver/gpio.h). Released again by
         * powerOn() on the next boot. */
        gpio_num_t pin_pwr_holding = (gpio_num_t)HAL_PIN_PWR_HOLDING;
        gpio_hold_en(pin_pwr_holding);
        gpio_deep_sleep_hold_en();

        /* Cut backlight power before sleeping — it's LEDC-driven and stays lit
         * at whatever brightness was last set otherwise, defeating the point
         * of sleeping to save power. */
        display.setBrightness(0);

        esp_sleep_enable_ext0_wakeup(GPIO_NUM_14, 0);   // wake when TP_INT goes low (touch)

        /* Hold an RTC-domain pull-up on the wake pin during sleep. The touch
         * controller already drives TP_INT normally-high (idle) / low (touch),
         * so this is defense-in-depth, not a substitute for that drive — the
         * digital GPIO_PULLUP_ONLY pull configured by the touch driver is
         * powered down in deep sleep and ext0 wakeup does not enable one. */
        rtc_gpio_pullup_en(GPIO_NUM_14);
        rtc_gpio_pulldown_dis(GPIO_NUM_14);

        esp_deep_sleep_start();
    }

    void HAL::powerOffOrSleep()
    {
        powerOff();

        /* If we're still executing, HOLD had no effect — external power
         * (USB/DC) is present, since this board only honors HOLD=0 when
         * running off battery alone. Give the (no-op in that case) cutoff a
         * moment to settle, then fall back to the same touch-wakeable deep
         * sleep as deepSleep(); a genuine "off" isn't achievable here since
         * external power keeps the rail up regardless of HOLD. On battery
         * alone, execution never reaches past this delay() — the board is
         * already fully powered down, and only reconnecting external power
         * brings it back (no confirmed hardware path from the WAKE button
         * into the power-hold circuit once everything is unpowered). */
        delay(200);

        deepSleep();
    }

    bool i2c_init(i2c_port_t i2cPort, int sda, int scl, uint32_t clkSpeed, bool pullUpEnable)
    {
        ESP_LOGD(TAG, "init i2c");

        esp_err_t ret;

        /* I2C config */
        i2c_config_t conf;
        memset(&conf, 0, sizeof(i2c_config_t));
        conf.mode = I2C_MODE_MASTER;
        conf.sda_io_num = sda;
        conf.scl_io_num = scl;
        conf.master.clk_speed = clkSpeed;
        if (pullUpEnable)
        {
            conf.sda_pullup_en = GPIO_PULLUP_ENABLE;
            conf.scl_pullup_en = GPIO_PULLUP_ENABLE;
        }
        else
        {
            conf.sda_pullup_en = GPIO_PULLUP_DISABLE;
            conf.scl_pullup_en = GPIO_PULLUP_DISABLE;
        }
        conf.clk_flags = I2C_SCLK_SRC_FLAG_FOR_NOMAL;
        ret = i2c_param_config(i2cPort, &conf);
        if (ret != ESP_OK)
        {
            ESP_LOGE(TAG, "I2C config failed");
            return false;
        }
        ESP_LOGI(TAG, "I2C config ok");

        /* Install driver */
        ret = i2c_driver_install(i2cPort, I2C_MODE_MASTER, 0, 0, 0);
        if (ret != ESP_OK)
        {
            ESP_LOGE(TAG, "I2C driver install failed");
            return false;
        }
        ESP_LOGI(TAG, "I2C driver install ok");

        return true;
    }

    void encoder_test(HAL& hal)
    {
        // int shit = 0;
        // int old_shit = 0;
        // hal.encoder.resetPosition();

        // while (1)
        // {
        //     if (hal.encoder.wasMoved())
        //     {
        //         // printf("%d %d\n", hal.encoder.btn.read(), hal.encoder.getPosition());
        //         if (hal.encoder.getPosition() > old_shit)
        //         {
        //             shit++;
        //         }
        //         else
        //         {
        //             shit--;
        //         }
        //         printf("%d\n", shit);
        //         old_shit = hal.encoder.getPosition();
        //     }

        //     if (hal.encoder.btn.pressed())
        //     {
        //         // hal.encoder.resetPosition();
        //         // old_shit = 0;
        //         // printf("%d %d\n", hal.encoder.btn.read(), hal.encoder.getPosition());

        //         shit = 0;
        //         printf("%d\n", shit);

        //     }

        //     delay(1);
        // }
    }

    void tp_test(HAL& hal)
    {
        // // i2c_scan(I2C_NUM_0);
        // // while (1)
        // // {
        // //     i2c_scan(I2C_NUM_0);
        // //     delay(500);
        // // }

        // hell:
        // hal.display.fillScreen(TFT_WHITE);
        // hal.display.fillCircle(hal.display.width() / 2, hal.display.height() / 2, 2, TFT_WHITE);
        // hal.display.drawCircle(hal.display.width() / 2, hal.display.height() / 2, hal.display.width() / 2 - 1, TFT_GREEN);
        // hal.display.drawCircle(hal.display.width() / 2, hal.display.height() / 2, hal.display.width() / 4, TFT_GREEN);
        // hal.display.drawLine(0, hal.display.height() / 2, hal.display.width(), hal.display.height() / 2, TFT_GREEN);
        // hal.display.drawLine(hal.display.width() / 2, 0, hal.display.width() / 2, hal.display.height(), TFT_GREEN);

        // // uint8_t shit = 0;
        // while (1)
        // {
        //     // printf("%d %d %d\n", hal.tp.readPos().touch_num, hal.tp.readPos().x, hal.tp.readPos().y);
        //     // delay(5);

        //     if (hal.tp.isTouched())
        //     {
        //         hal.tp.update();
        //         printf("%d %d %d\n", hal.tp.getTouchPointBuffer().touch_num, hal.tp.getTouchPointBuffer().x,
        //         hal.tp.getTouchPointBuffer().y); hal.display.fillCircle(hal.tp.getTouchPointBuffer().x,
        //         hal.tp.getTouchPointBuffer().y, 2, TFT_BLUE);
        //     }

        //     if (hal.btn.pressed())
        //     {
        //         goto hell;
        //     }

        //     // shit++;
        //     // printf("%d\n", shit);
        //     delay(5);
        // }
    }

    void i2c_scan(i2c_port_t i2c_master_port)
    {

        uint8_t WRITE_BIT = I2C_MASTER_WRITE; /*!< I2C master write */
        // uint8_t READ_BIT = I2C_MASTER_READ;    /*!< I2C master read */
        uint8_t ACK_CHECK_EN = 0x1; /*!< I2C master will check ack from slave*/
        // uint8_t ACK_CHECK_DIS = 0x0;           /*!< I2C master will not check ack from slave */

        uint8_t address;
        printf("     0  1  2  3  4  5  6  7  8  9  a  b  c  d  e  f\r\n");
        for (int i = 0; i < 128; i += 16)
        {
            printf("%02x: ", i);
            for (int j = 0; j < 16; j++)
            {
                fflush(stdout);
                address = i + j;
                i2c_cmd_handle_t cmd = i2c_cmd_link_create();
                i2c_master_start(cmd);
                i2c_master_write_byte(cmd, (address << 1) | WRITE_BIT, ACK_CHECK_EN);
                i2c_master_stop(cmd);
                esp_err_t ret = i2c_master_cmd_begin(i2c_master_port, cmd, pdMS_TO_TICKS(50));
                i2c_cmd_link_delete(cmd);
                if (ret == ESP_OK)
                {
                    printf("%02x ", address);
                }
                else if (ret == ESP_ERR_TIMEOUT)
                {
                    printf("UU ");
                }
                else
                {
                    printf("-- ");
                }
            }
            printf("\r\n");
        }
        // i2c_driver_delete(i2c_master_port);
    }

    void rtc_test(HAL& hal)
    {
        // while (1)
        // {
        //     if (hal.encoder.btn.pressed())
        //         break;

        //     delay(50);
        // }

        // tm my_time;
        // while (1)
        // {
        //     hal.rtc.getTime(my_time);
        //     printf("%d:%d:%d\n", my_time.tm_hour, my_time.tm_min, my_time.tm_sec);

        //     delay(1000);
        // }
    }
} // namespace HAL
