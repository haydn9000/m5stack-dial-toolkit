/**
 * @file gui_ble_volume.h
 */
#pragma once
#include "../../utilities/gui_base/gui_base.h"


class GUI_BLE_Volume : public GUI_Base
{
    public:
        void init() override;
        /* link: 0 = waiting for a computer, 1 = Bluetooth HID host paired,
         *       2 = dial-agent on USB (volume synced both ways) */
        void renderPage(int link, int volume, bool muted);

    private:
        void _draw_gauge(int volume, bool muted);
        void _draw_status(int link);
        void _draw_center_number(int volume, bool muted);
};
