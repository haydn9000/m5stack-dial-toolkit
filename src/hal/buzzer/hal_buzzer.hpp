/**
 * @file hal_buzzer.hpp
 * @author Forairaaaaa
 * @brief 
 * @version 0.1
 * @date 2023-05-21
 * 
 * @copyright Copyright (c) 2023
 * 
 */
#pragma once
#include <stdint.h>
#include <Arduino.h>


namespace BUZZER {

    /* What the buzzer may play (More > Sounds, NVS "settings"/"sound"):
     * everything; only alerts (timer / pomodoro alarms, phase complete,
     * Claude needs you / done, dial-agent alerts); or nothing. */
    enum Mode : uint8_t { SOUND_ALL = 0, SOUND_ALERTS = 1, SOUND_OFF = 2 };

    class BUZZER {
        private:
            uint8_t _pin;
            Mode    _mode = SOUND_ALL;

            /* Clicks, pips and confirmations vs alarms and completions. */
            inline bool _ui_ok()    const { return _mode == SOUND_ALL; }
            inline bool _alert_ok() const { return _mode != SOUND_OFF; }

        public:
            BUZZER() : _pin(15) {}

            inline void init(int8_t pin) { _pin = pin; }

            inline void setMode(Mode m) { _mode = (m <= SOUND_OFF) ? m : SOUND_ALL; if (!_alert_ok()) ::noTone(_pin); }
            inline Mode getMode() const { return _mode; }

            /* Wrap (counts as a UI sound) */
            inline void tone(unsigned int frequency, unsigned long duration = 0) { if (_ui_ok()) ::tone(_pin, frequency, duration); }
            inline void noTone() { ::noTone(_pin); }


            /* ---- Cyberpunk SFX: quick pitch sweeps & arps, not flat beeps ---- */

            /* Pitch glissando f0 -> f1 over ~ms — the core "zap" texture. */
            inline void sweep(unsigned int f0, unsigned int f1, unsigned int ms)
            {
                const int steps = 12;
                unsigned int dt = ms / steps; if (dt == 0) dt = 1;
                for (int i = 0; i <= steps; i++)
                {
                    long f = (long)f0 + (long)((int)f1 - (int)f0) * i / steps;
                    ::tone(_pin, (unsigned int)f);
                    delay(dt);
                }
                ::noTone(_pin);
            }

            /* Generic short button "pip" — used by the global press callback, so
             * it must stay short to not clash with an app's own action sound. */
            inline void fxPress()
            {
                if (!_ui_ok()) return;
                ::tone(_pin, 3200); delay(7);
                ::tone(_pin, 6200); delay(9);
                ::noTone(_pin);
            }

            /* Encoder / field click — a tiny two-step blip. Same sound both
             * directions (the reverse rising-pitch variant read as too shrill). */
            inline void fxTick(bool /*up*/)
            {
                if (!_ui_ok()) return;
                ::tone(_pin, 5400); delay(6);
                ::tone(_pin, 7000); delay(8);
                ::noTone(_pin);
            }

            /* Confirm / start / resume — bright rising arpeggio. */
            inline void fxConfirm()
            {
                if (!_ui_ok()) return;
                ::tone(_pin, 4400); delay(26);
                ::tone(_pin, 6600); delay(26);
                ::tone(_pin, 9200); delay(40);
                ::noTone(_pin);
            }

            /* Pause / back — short falling pair. */
            inline void fxCancel()
            {
                if (!_ui_ok()) return;
                ::tone(_pin, 7600); delay(24);
                ::tone(_pin, 4600); delay(40);
                ::noTone(_pin);
            }

            /* Reset — quick downward zap. */
            inline void fxReset() { if (_ui_ok()) sweep(7000, 2600, 90); }

            /* Scan / read — quick upward chirp. */
            inline void fxScan() { if (_ui_ok()) sweep(3800, 7600, 70); }

            /* One alarm burst — aggressive up/down warble (loop it for a siren). */
            inline void fxAlarm()
            {
                if (!_alert_ok()) return;
                sweep(3200, 5200, 70);
                sweep(5200, 3200, 70);
            }

            /* Session / phase complete — rising sweep into a two-note stab. */
            inline void fxComplete()
            {
                if (!_alert_ok()) return;
                sweep(3000, 6200, 120);
                ::tone(_pin, 7400); delay(90);
                ::tone(_pin, 9600); delay(140);
                ::noTone(_pin);
            }

    };

}
