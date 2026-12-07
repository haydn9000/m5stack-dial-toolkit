#include "frame_hook.h"

namespace FRAME_HOOK
{
    static void (*s_fn)() = nullptr;
    static bool  s_busy   = false;   // Button::read() can re-enter via callbacks

    void set(void (*fn)()) { s_fn = fn; }

    void run()
    {
        if (s_fn == nullptr || s_busy) return;
        s_busy = true;
        s_fn();
        s_busy = false;
    }
}
