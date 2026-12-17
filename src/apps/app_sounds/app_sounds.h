/**
 * @file app_sounds.h
 * @brief Sound settings (More menu): when the dial makes sounds, and in
 *        which style.
 *
 *  Sounds: all, alerts only, or off. "Alerts only" silences the clicks and
 *  pips of turns and presses but keeps what you would not want to miss:
 *  timer / pomodoro alarms and completions, Claude needing you or
 *  finishing, and dial-agent's alerts.
 *
 *  Style: Neon, Glitch, Synth, Arcade or Soft (BUZZER::Style); each one
 *  plays a short demo while you choose, even with sounds off.
 *
 *  Controls
 *   - Turn dial  : change the highlighted setting
 *   - Short press: next setting
 *   - Long press : save and exit
 */
#pragma once
#include "../app.h"
#include "../../hal/hal.h"


namespace MOONCAKE
{
    namespace USER_APP
    {
        namespace SOUNDS
        {
            enum Field_t { F_MODE = 0, F_STYLE, F_COUNT };

            struct Data_t
            {
                HAL::HAL* hal   = nullptr;
                int       field = F_MODE;
                int       mode  = 0;         // BUZZER::Mode
                int       style = 0;         // BUZZER::Style
                int64_t   last_raw = 0;
            };
        }

        class SoundsApp : public APP_BASE
        {
            private:
                const char* _tag = "Sounds";

                void _render();
                void _sample();

            public:
                SOUNDS::Data_t _data;

                void onSetup();
                void onCreate();
                void onRunning();
                void onDestroy();
        };
    }
}
