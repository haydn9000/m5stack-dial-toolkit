/**
 * @file more_menu_selected_callback.cpp
 * @author Forairaaaaa
 * @brief 
 * @version 0.1
 * @date 2023-08-10
 * 
 * @copyright Copyright (c) 2023
 * 
 */
#include "app_more_menu.h"
#include "../common_define.h"


using namespace MOONCAKE::USER_APP;



void MoreMenu::_run_app(MOONCAKE::APP_BASE* app, uint32_t themeColor, const uint16_t* iconPic)
{
    if (app == nullptr)
        return;

    /* Init gui module if the app has one */
    if (app->getGui() != nullptr)
    {
        if (iconPic != nullptr)
            _app_icon.pushImage(0, 0, 42, 42, iconPic);
        app->getGui()->setThemeColor(themeColor);
        app->getGui()->init(_data.hal->canvas, &_app_icon);
    }

    /* Run lifecycle until the app asks to quit */
    app->setUserData((void*)_data.hal);
    app->onSetup();
    app->onCreate();
    while (1)
    {
        app->onRunning();
        if (app->isGoingDestroy())
        {
            app->resetGoingDestroyFlag();
            app->onDestroy();
            break;
        }
    }

    delete app;

    /* Turns used inside the app shouldn't scroll the menu */
    _data.hal->encoder.resetMoved();
}


void MoreMenu::_item_selected_callback(uint8_t selectedNum)
{
    // _log("%d", selectedNum);
    // _log("selected: %s\n", _data.menu->getMenu()->getItemList()[selectedNum]->tag.c_str());

    std::string selected_item_tag = _data.menu->getMenu()->getItemList()[selectedNum]->tag.c_str();
    _log("selected: %s", selected_item_tag.c_str());


    if (selected_item_tag == "Quit")
    {
        destroyApp();
        return;
    }


    if (selected_item_tag == "Set Time")
    {
        _run_app(new MOONCAKE::USER_APP::SetTime, 0x33B5C4, image_data_icon_rtc);
        return;
    }
    if (selected_item_tag == "Sounds")
    {
        _run_app(new MOONCAKE::USER_APP::SoundsApp, 0xFF9E00, image_data_icon_sound);
        return;
    }
    if (selected_item_tag == "Internet Time")
    {
        _run_app(new MOONCAKE::USER_APP::TimeSyncApp, 0x00FF9F, image_data_icon_wifi);
        return;
    }
    if (selected_item_tag == "Deep Sleep")
    {
        _data.hal->canvas->fillScreen(TFT_BLACK);
        _canvas_update();


        _data.hal->rtc.clearIRQ();
        _data.hal->rtc.disableIRQ();

        delay(500);

        _data.hal->deepSleep();
    }


    if (selected_item_tag == "Power Off")
    {
        _data.hal->canvas->fillScreen(TFT_BLACK);
        _canvas_update();


        _data.hal->rtc.clearIRQ();
        _data.hal->rtc.disableIRQ();

        delay(500);

        _data.hal->powerOffOrSleep();
    }

}
