/**
 * @file app_sounds.h
 * @brief Sound setting (More menu): all sounds, alerts only, or off.
 *
 *  "Alerts only" silences the clicks and pips of turns and presses but keeps
 *  what you would not want to miss: timer / pomodoro alarms and completions,
 *  Claude needing you or finishing, and dial-agent's alerts.
 *
 *  Controls
 *   - Turn dial : change the mode (plays a sample of it)
 *   - Press     : save and exit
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
            struct Data_t
            {
                HAL::HAL* hal  = nullptr;
                int       mode = 0;          // BUZZER::Mode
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
