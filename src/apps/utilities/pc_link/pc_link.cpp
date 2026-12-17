/**
 * @file pc_link.cpp
 * @brief See pc_link.h.
 */
#include "pc_link.h"
#include <Arduino.h>
#include <NimBLEDevice.h>
#include <string.h>
#include <stdlib.h>
#include <esp_log.h>

namespace PC_LINK
{
    static const char* TAG = "pc_link";

    #define PC_LINK_DEVICE_NAME  "M5DIAL-001"
    #define PC_LINK_SERVICE_UUID BLE_SERVICE_UUID
    #define PC_LINK_RX_CHAR_UUID "4d354449-414c-0000-0000-000000000002"

    ClaudeUsageData claudeUsage;
    uint16_t        claudeUsageVersion = 0;
    uint32_t        claudeUsageAtMs = 0;
    PcStatsData     pcStats;
    uint16_t        pcStatsVersion = 0;
    uint32_t        pcStatsAtMs = 0;
    HostVolumeData  hostVolume;
    uint16_t        hostVolumeVersion = 0;
    uint32_t        hostVolumeAtMs = 0;
    ClaudeCodeData  claudeCode;
    uint16_t        claudeCodeVersion = 0;
    uint32_t        claudeCodeAtMs = 0;
    AlertData       alert;
    uint16_t        alertVersion = 0;
    uint32_t        alertAtMs = 0;
    AskData         ask;
    uint16_t        askVersion = 0;
    uint32_t        askAtMs = 0;

    bool fresh(uint32_t atMs, uint32_t maxAgeMs)
    {
        return atMs != 0 && (millis() - atMs) < maxAgeMs;
    }

    uint32_t ageSeconds(uint32_t atMs)
    {
        return atMs ? (millis() - atMs) / 1000 : 0;
    }

    /* ---- BLE ---- */
    static NimBLEServer* s_server        = nullptr;
    static bool          s_active        = false;   // advertising desired by the open app
    static uint32_t      s_lastAdvTry    = 0;

    static volatile bool s_blePending = false;
    static char          s_bleBuf[512];

    class RxCallbacks : public NimBLECharacteristicCallbacks
    {
        void onWrite(NimBLECharacteristic* pChar) override
        {
            NimBLEAttValue val = pChar->getValue();
            size_t len = val.length();
            if (len > 0 && len < sizeof(s_bleBuf))
            {
                memcpy(s_bleBuf, val.c_str(), len);
                s_bleBuf[len] = '\0';
                s_blePending  = true;
            }
        }
    };

    /* ---- Parsing (hand-rolled, no JSON library — mirrors wiodeck) ---- */

    static bool parseClaudeUsageJson(const char* json)
    {
        const char* p;

        p = strstr(json, "\"s\":");
        if (!p) return false;
        claudeUsage.session_pct = (float)atoi(p + 4);

        p = strstr(json, "\"sr\":");
        if (!p) return false;
        claudeUsage.session_reset_mins = atoi(p + 5);

        p = strstr(json, "\"w\":");
        if (!p) return false;
        claudeUsage.weekly_pct = (float)atoi(p + 4);

        p = strstr(json, "\"wr\":");
        if (!p) return false;
        claudeUsage.weekly_reset_mins = atoi(p + 5);

        p = strstr(json, "\"sb\":");
        claudeUsage.session_limit_mins = p ? atoi(p + 5) : -1;

        claudeUsage.weekly_name[0] = '\0';
        p = strstr(json, "\"wn\":\"");
        if (p) {
            p += 6;
            int k = 0;
            while (*p && *p != '"' && k < (int)sizeof(claudeUsage.weekly_name) - 1) claudeUsage.weekly_name[k++] = *p++;
            claudeUsage.weekly_name[k] = '\0';
        }

        p = strstr(json, "\"st\":\"");
        if (!p) return false;
        p += 6;
        int i = 0;
        while (*p && *p != '"' && i < 15) claudeUsage.status[i++] = *p++;
        claudeUsage.status[i] = '\0';

        p = strstr(json, "\"srt\":\"");
        if (p) {
            p += 7;
            int i2 = 0;
            while (*p && *p != '"' && i2 < 55) claudeUsage.session_reset_str[i2++] = *p++;
            claudeUsage.session_reset_str[i2] = '\0';
        }

        p = strstr(json, "\"wrt\":\"");
        if (p) {
            p += 7;
            int i3 = 0;
            while (*p && *p != '"' && i3 < 55) claudeUsage.weekly_reset_str[i3++] = *p++;
            claudeUsage.weekly_reset_str[i3] = '\0';
        }

        claudeUsage.valid = true;
        claudeUsageVersion++;
        claudeUsageAtMs = millis();
        return true;
    }

    static bool parsePcStatsJson(const char* json)
    {
        const char* p;

        p = strstr(json, "\"cpu\":");
        if (!p) return false;
        pcStats.cpu_pct = atoi(p + 6);

        p = strstr(json, "\"ct\":");
        pcStats.cpu_temp = p ? atoi(p + 5) : -1;

        p = strstr(json, "\"ram\":");
        if (!p) return false;
        pcStats.ram_pct = atoi(p + 6);

        p = strstr(json, "\"rb\":\"");
        if (p) {
            p += 6;
            int i = 0;
            while (*p && *p != '"' && i < 19) pcStats.ram_str[i++] = *p++;
            pcStats.ram_str[i] = '\0';
        }

        p = strstr(json, "\"gpu\":");
        pcStats.gpu_pct = p ? atoi(p + 6) : -1;

        p = strstr(json, "\"gt\":");
        pcStats.gpu_temp = p ? atoi(p + 5) : -1;

        p = strstr(json, "\"gn\":\"");
        if (p) {
            p += 6;
            int i = 0;
            while (*p && *p != '"' && i < 31) pcStats.gpu_name[i++] = *p++;
            pcStats.gpu_name[i] = '\0';
        }

        pcStats.valid = true;
        pcStatsVersion++;
        pcStatsAtMs = millis();
        return true;
    }

    static bool parseHostVolumeJson(const char* json)
    {
        const char* p = strstr(json, "\"vol\":");
        if (!p) return false;
        int pct = atoi(p + 6);
        if (pct < 0) pct = 0;
        if (pct > 100) pct = 100;
        hostVolume.pct = pct;
        p = strstr(json, "\"mute\":");
        hostVolume.mute = p ? (atoi(p + 7) != 0) : false;
        hostVolume.valid = true;
        hostVolumeVersion++;
        hostVolumeAtMs = millis();
        return true;
    }

    static bool parseClaudeCodeJson(const char* json)
    {
        const char* p = strstr(json, "\"cc\":");
        if (!p) return false;
        int st = atoi(p + 5);
        claudeCode.state = (st < 0) ? 0 : (st > 3 ? 3 : st);
        claudeCode.project[0] = '\0';
        p = strstr(json, "\"ccp\":\"");
        if (p)
        {
            p += 7;
            int i = 0;
            while (*p && *p != '"' && i < (int)sizeof(claudeCode.project) - 1) claudeCode.project[i++] = *p++;
            claudeCode.project[i] = '\0';
        }
        claudeCode.valid = true;
        claudeCodeVersion++;
        claudeCodeAtMs = millis();
        return true;
    }

    static bool parseAlertJson(const char* json)
    {
        const char* p = strstr(json, "\"alert\":\"");
        if (!p) return false;
        p += 9;
        int i = 0;
        while (*p && *p != '"' && i < (int)sizeof(alert.text) - 1) alert.text[i++] = *p++;
        alert.text[i] = '\0';
        alert.valid = (i > 0);
        alertVersion++;
        alertAtMs = millis();
        return true;
    }

    /* Copy a JSON string value (no escapes needed: the agent sends ASCII). */
    static void copyStr(const char* p, char* dst, size_t n)
    {
        size_t i = 0;
        while (*p && *p != '"' && i < n - 1) dst[i++] = *p++;
        dst[i] = '\0';
    }

    static bool parseAskJson(const char* json)
    {
        const char* p = strstr(json, "\"ask\":\"");
        if (!p) return false;
        copyStr(p + 7, ask.text, sizeof(ask.text));
        ask.project[0] = '\0';
        p = strstr(json, "\"ap\":\"");
        if (p) copyStr(p + 6, ask.project, sizeof(ask.project));
        p = strstr(json, "\"aid\":");
        ask.id = p ? (uint16_t)atoi(p + 6) : 0;
        ask.valid = ask.text[0] != '\0';
        askVersion++;
        askAtMs = millis();
        return true;
    }

    static void dispatch(const char* line)
    {
        if (strstr(line, "\"ask\":"))
            parseAskJson(line);
        else if (strstr(line, "\"alert\":"))
            parseAlertJson(line);
        else if (strstr(line, "\"cc\":"))
            parseClaudeCodeJson(line);
        else if (strstr(line, "\"vol\":"))
            parseHostVolumeJson(line);
        else if (strstr(line, "\"hello\""))
        {
            /* dial-agent probes every Espressif serial port with this; the
             * reply tells it which one is the dial (and what it runs). */
            Serial.printf("{\"id\":\"m5dial\",\"fw\":\"%s\"}\n", __DATE__);
        }
        else if (strstr(line, "\"cpu\":"))
            parsePcStatsJson(line);
        else
            parseClaudeUsageJson(line);
    }

    /* ---- Serial ---- */
    static char serialBuf[512];
    static int  serialPos = 0;

    static void checkSerial()
    {
        while (Serial.available())
        {
            /* '~' lines belong to the DEV_REMOTE debug hook — leave them. */
            if (serialPos == 0 && Serial.peek() == '~') break;
            char c = (char)Serial.read();
            if (c == '\n' || c == '\r')
            {
                if (serialPos > 0)
                {
                    serialBuf[serialPos] = '\0';
                    dispatch(serialBuf);
                    serialPos = 0;
                }
            }
            else if (serialPos < (int)sizeof(serialBuf) - 1)
            {
                serialBuf[serialPos++] = c;
            }
            else
            {
                serialPos = 0;
            }
        }
    }

    static void checkBLE()
    {
        if (s_blePending)
        {
            s_blePending = false;
            dispatch(s_bleBuf);
        }

        /* Advertise while a screen wants data and no sender is connected.
         * Polled rather than driven by server callbacks: BleKeyboard replaces
         * the shared server's callbacks when the Volume app first opens. */
        if (s_active && s_server && s_server->getConnectedCount() == 0 &&
            !NimBLEDevice::getAdvertising()->isAdvertising() &&
            millis() - s_lastAdvTry > 1000)
        {
            s_lastAdvTry = millis();
            NimBLEDevice::startAdvertising();
        }
    }

    /* Builds the NimBLE server/service/characteristic + advertising config.
     * Called once at boot from init(), and again from setActive(true) if
     * another app (e.g. BLE Server) has torn the whole NimBLE stack down
     * via NimBLEDevice::deinit() since — mirrors BLE_Volume's
     * !NimBLEDevice::getInitialized() re-init guard. */
    /* Name + advert the senders look for ("M5DIAL-001" + our service). */
    static void _advertise_as_pc_link()
    {
        NimBLEDevice::setDeviceName(PC_LINK_DEVICE_NAME);
        NimBLEAdvertising* adv = NimBLEDevice::getAdvertising();
        adv->reset();   // re-reads the device name; keeps the UUID list
        adv->removeServiceUUID(NimBLEUUID((uint16_t)0x1812));   // BLE Volume's HID
        adv->removeServiceUUID(NimBLEUUID(PC_LINK_SERVICE_UUID));
        adv->addServiceUUID(PC_LINK_SERVICE_UUID);
        adv->setScanResponse(true);
        adv->setMinPreferred(0x06);
        adv->setMinPreferred(0x12);
    }

    static void _ble_setup()
    {
        NimBLEDevice::init(PC_LINK_DEVICE_NAME);

        s_server = NimBLEDevice::createServer();

        NimBLEService* svc = s_server->createService(PC_LINK_SERVICE_UUID);
        NimBLECharacteristic* rxChar = svc->createCharacteristic(
            PC_LINK_RX_CHAR_UUID,
            NIMBLE_PROPERTY::READ | NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::WRITE_NR
        );
        rxChar->setCallbacks(new RxCallbacks());
        svc->start();

        _advertise_as_pc_link();

        ESP_LOGI(TAG, "ble setup done, device name %s", PC_LINK_DEVICE_NAME);
    }

    /* ---- Public API ---- */

    void init()
    {
        Serial.begin(115200);
        _ble_setup();
        ESP_LOGI(TAG, "init done");
    }

    void setActive(bool active)
    {
        s_active = active;
        if (active)
        {
            /* Another app (e.g. BLE Server) may have called
             * NimBLEDevice::deinit() since boot, destroying our server/
             * service/characteristic along with the rest of NimBLE.
             * Re-create them before advertising. */
            if (!NimBLEDevice::getInitialized())
            {
                ESP_LOGW(TAG, "NimBLE was deinitialized; re-running ble setup");
                _ble_setup();
            }
            _advertise_as_pc_link();
            NimBLEDevice::startAdvertising();
        }
        else
        {
            NimBLEDevice::stopAdvertising();
        }
    }

    void poll()
    {
        checkSerial();
        checkBLE();
    }

    bool hostLinked()
    {
        return hostVolume.valid && fresh(hostVolumeAtMs, HOST_LINK_MS);
    }

    void sendLine(const char* json)
    {
        Serial.println(json);
    }

    const char* bleAddress()
    {
        static std::string addr;
        addr = NimBLEDevice::getAddress().toString();
        return addr.c_str();
    }
}
