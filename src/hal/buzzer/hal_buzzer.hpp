/**
 * @file hal_buzzer.hpp
 * @author Forairaaaaa
 * @brief Piezo buzzer: sound mode (all / alerts only / off) and sound styles.
 * @version 0.2
 * @date 2023-05-21
 *
 * @copyright Copyright (c) 2023
 *
 * Every effect is a short sequence of square-wave tones and pitch sweeps,
 * the only thing the piezo can play. A style gives each effect its own
 * character; apps call the same fx helpers whatever the style. All of them
 * block for their (short) sequence, so call them on events, not per frame.
 * fxTick plays on every encoder detent and fxPress on every press, so those
 * stay under ~15 ms in every style or the dial feels sluggish. fxAlarm is
 * one burst that callers loop for a siren.
 */
#pragma once
#include <stdint.h>
#include <Arduino.h>


namespace BUZZER {

    /* What the buzzer may play (More > Sounds, NVS "settings"/"sound"):
     * everything; only alerts (timer / pomodoro alarms, phase complete,
     * Claude needs you / done, dial-agent alerts); or nothing. */
    enum Mode : uint8_t { SOUND_ALL = 0, SOUND_ALERTS = 1, SOUND_OFF = 2 };

    /* Sound styles (More > Sounds, NVS "settings"/"sound_style"). */
    enum Style : uint8_t { STYLE_NEON = 0, STYLE_GLITCH, STYLE_SYNTH, STYLE_ARCADE, STYLE_SOFT, STYLE_COUNT };

    inline const char* styleName(int s)
    {
        static const char* names[STYLE_COUNT] = {"Neon", "Glitch", "Synth", "Arcade", "Soft"};
        return (s >= 0 && s < STYLE_COUNT) ? names[s] : "?";
    }

    inline const char* styleBlurb(int s)
    {
        static const char* blurbs[STYLE_COUNT] = {
            "Electric zaps", "Broken-signal bursts", "Synthwave arpeggios",
            "8-bit blips", "Quiet, low clicks"};
        return (s >= 0 && s < STYLE_COUNT) ? blurbs[s] : "";
    }

    /* Musical notes (Hz) for the Synth and Arcade styles. */
    namespace NOTE {
        constexpr unsigned C6 = 1047, E6 = 1319, G6 = 1568, A6 = 1760, B6 = 1976;
        constexpr unsigned C7 = 2093, D7 = 2349, E7 = 2637, G7 = 3136, A7 = 3520, B7 = 3951;
        constexpr unsigned C8 = 4186, E8 = 5274, G8 = 6272;
    }

    class BUZZER {
        private:
            uint8_t  _pin;
            Mode     _mode  = SOUND_ALL;
            Style    _style = STYLE_SOFT;   // default: quiet enough for a desk
            uint32_t _seed  = 0x5EED1234;   // Glitch's pseudo-random stutter

            /* Clicks, pips and confirmations vs alarms and completions. */
            inline bool _ui_ok()    const { return _mode == SOUND_ALL; }
            inline bool _alert_ok() const { return _mode != SOUND_OFF; }

            /* Building blocks: a tone for ms, a silent gap, the end. */
            inline void _t(unsigned f, unsigned ms) { ::tone(_pin, f); delay(ms); }
            inline void _gap(unsigned ms)          { ::noTone(_pin); delay(ms); }
            inline void _end()                     { ::noTone(_pin); }
            inline void _sw(unsigned f0, unsigned f1, unsigned ms, int steps = 12)
            {
                unsigned dt = ms / steps; if (dt == 0) dt = 1;
                for (int i = 0; i <= steps; i++)
                    ::tone(_pin, (unsigned)((long)f0 + ((long)f1 - (long)f0) * i / steps)), delay(dt);
                ::noTone(_pin);
            }
            /* Glitch: a jittery pitch around f (+/- spread). */
            inline unsigned _jit(unsigned f, unsigned spread)
            {
                _seed = _seed * 1664525u + 1013904223u;
                return f - spread + (_seed >> 16) % (2 * spread + 1);
            }

        public:
            BUZZER() : _pin(15) {}

            inline void init(int8_t pin) { _pin = pin; }

            inline void setMode(Mode m) { _mode = (m <= SOUND_OFF) ? m : SOUND_ALL; if (!_alert_ok()) ::noTone(_pin); }
            inline Mode getMode() const { return _mode; }

            inline void  setStyle(Style s) { _style = (s < STYLE_COUNT) ? s : STYLE_SOFT; }
            inline Style getStyle() const  { return _style; }

            /* Wrap (counts as a UI sound) */
            inline void tone(unsigned int frequency, unsigned long duration = 0) { if (_ui_ok()) ::tone(_pin, frequency, duration); }
            inline void noTone() { ::noTone(_pin); }

            /* Pitch glissando f0 -> f1 over ~ms (a UI sound). */
            inline void sweep(unsigned int f0, unsigned int f1, unsigned int ms) { if (_ui_ok()) _sw(f0, f1, ms); }


            /* ---- Effects ---- */

            /* Generic button pip — the global press callback, so it stays short. */
            inline void fxPress()
            {
                if (!_ui_ok()) return;
                switch (_style)
                {
                    case STYLE_GLITCH: _t(_jit(4800, 400), 4); _gap(4); _t(_jit(4800, 400), 4); break;
                    case STYLE_SYNTH:  _t(NOTE::G7, 6); _t(NOTE::C8, 7); break;
                    case STYLE_ARCADE: _t(NOTE::B6, 5); _t(NOTE::E7, 7); break;
                    case STYLE_SOFT:   _t(1200, 5); break;
                    default:           _t(3200, 7); _t(6200, 9); break;
                }
                _end();
            }

            /* Encoder / field click — plays on every detent. */
            inline void fxTick(bool /*up*/)
            {
                if (!_ui_ok()) return;
                switch (_style)
                {
                    case STYLE_GLITCH: _t(_jit(6000, 1800), 3); _t(_jit(3000, 900), 3); _t(_jit(7600, 1200), 3); break;
                    case STYLE_SYNTH:  _t(NOTE::E8, 5); break;
                    case STYLE_ARCADE: _t(NOTE::A7, 4); _t(NOTE::E8, 4); break;
                    case STYLE_SOFT:   _t(900, 3); break;
                    default:           _t(5400, 6); _t(7000, 8); break;
                }
                _end();
            }

            /* Confirm / start / resume. */
            inline void fxConfirm()
            {
                if (!_ui_ok()) return;
                switch (_style)
                {
                    case STYLE_GLITCH:
                        _t(3000, 14); _gap(7); _t(4500, 14); _gap(7);
                        for (int i = 0; i < 4; i++) _t(_jit(8600, 700), 6);
                        break;
                    case STYLE_SYNTH:  _t(NOTE::C7, 32); _t(NOTE::E7, 32); _t(NOTE::G7, 32); _t(NOTE::C8, 60); break;
                    case STYLE_ARCADE: _t(NOTE::B6, 45); _t(NOTE::E7, 110); break;
                    case STYLE_SOFT:   _t(1000, 22); _t(1500, 34); break;
                    default:           _t(4400, 26); _t(6600, 26); _t(9200, 40); break;
                }
                _end();
            }

            /* Pause / back. */
            inline void fxCancel()
            {
                if (!_ui_ok()) return;
                switch (_style)
                {
                    case STYLE_GLITCH: _t(8000, 14); _gap(7); _t(4000, 14); _gap(7); _t(_jit(2000, 300), 26); break;
                    case STYLE_SYNTH:  _t(NOTE::G7, 40); _t(NOTE::C7, 70); break;
                    case STYLE_ARCADE: _sw(1400, 520, 90); break;
                    case STYLE_SOFT:   _t(1500, 22); _t(1000, 34); break;
                    default:           _t(7600, 24); _t(4600, 40); break;
                }
                _end();
            }

            /* Reset. */
            inline void fxReset()
            {
                if (!_ui_ok()) return;
                switch (_style)
                {
                    case STYLE_GLITCH: for (int i = 0; i < 8; i++) _t(_jit(7600 - i * 700, 500), 9); break;
                    case STYLE_SYNTH:  _t(NOTE::C8, 22); _t(NOTE::G7, 22); _t(NOTE::E7, 22); _t(NOTE::C7, 40); break;
                    case STYLE_ARCADE: _sw(2200, 380, 110); break;
                    case STYLE_SOFT:   _sw(1200, 700, 60); break;
                    default:           _sw(7000, 2600, 90); break;
                }
                _end();
            }

            /* Scan / read. */
            inline void fxScan()
            {
                if (!_ui_ok()) return;
                switch (_style)
                {
                    case STYLE_GLITCH: for (int i = 0; i < 10; i++) _t(i % 2 ? _jit(7000, 600) : _jit(3200, 400), 6); break;
                    case STYLE_SYNTH:  _sw(NOTE::C7, NOTE::C8, 70); break;
                    case STYLE_ARCADE: _t(NOTE::C7, 18); _t(NOTE::E7, 18); _t(NOTE::G7, 18); _t(NOTE::C8, 26); break;
                    case STYLE_SOFT:   _sw(700, 1200, 60); break;
                    default:           _sw(3800, 7600, 70); break;
                }
                _end();
            }

            /* One alarm burst (~140 ms) — callers loop it for a siren. */
            inline void fxAlarm()
            {
                if (!_alert_ok()) return;
                switch (_style)
                {
                    case STYLE_GLITCH:
                        for (int i = 0; i < 10; i++) _t(i % 2 ? _jit(5600, 500) : _jit(3000, 300), 14);
                        break;
                    case STYLE_SYNTH:  _t(NOTE::C8, 70); _t(NOTE::G7, 70); break;
                    case STYLE_ARCADE: _t(NOTE::A6, 60); _gap(10); _t(NOTE::E7, 70); break;
                    case STYLE_SOFT:   _t(1400, 110); _gap(30); break;
                    default:           _sw(3200, 5200, 70); _sw(5200, 3200, 70); break;
                }
                _end();
            }

            /* Session / phase complete, Claude done. */
            inline void fxComplete()
            {
                if (!_alert_ok()) return;
                switch (_style)
                {
                    case STYLE_GLITCH:
                        /* "decrypting..." stutter, then a clean lock-in */
                        for (int i = 0; i < 12; i++) _t(_jit(5000, 2600), 7);
                        _gap(20); _t(7400, 50); _t(9600, 120);
                        break;
                    case STYLE_SYNTH:
                        _t(NOTE::C7, 55); _t(NOTE::E7, 55); _t(NOTE::G7, 55);
                        _t(NOTE::B7, 55); _t(NOTE::C8, 180);
                        break;
                    case STYLE_ARCADE:
                        _t(NOTE::E7, 50); _t(NOTE::G7, 50); _t(NOTE::C8, 50);
                        _gap(30); _t(NOTE::G7, 50); _t(NOTE::C8, 160);
                        break;
                    case STYLE_SOFT:   _t(1000, 60); _t(1250, 60); _t(1500, 130); break;
                    default:
                        _sw(3000, 6200, 120);
                        _t(7400, 90); _t(9600, 140);
                        break;
                }
                _end();
            }

            /* A short demo of the current style for the Sounds screen: a
             * few clicks, a confirm and a completion. Plays whatever the
             * mode is (the user asked to hear it). */
            inline void demo()
            {
                Mode keep = _mode;
                _mode = SOUND_ALL;
                fxTick(true); delay(70); fxTick(true); delay(90);
                fxConfirm(); delay(140);
                fxComplete();
                _mode = keep;
            }
    };

}
