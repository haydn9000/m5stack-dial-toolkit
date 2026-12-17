/**
 * @file pc_link.h
 * @brief Data channel from the host's `dial-agent` (tools/dial_agent) to the
 *        Claude Usage and PC Stats apps: one compact JSON line per reading,
 *        over USB serial (preferred) or BLE. The agent finds the dial over
 *        USB by sending {"hello":1}; the dial answers {"id":"m5dial",...}.
 *        Wire schema and hand-rolled parsing came from the wiodeck project.
 */
#pragma once
#include <stdint.h>

namespace PC_LINK
{
    struct ClaudeUsageData
    {
        float session_pct        = 0.0f;
        int   session_reset_mins = 0;
        float weekly_pct         = 0.0f;
        int   weekly_reset_mins  = 0;
        /* "sb": minutes until the session hits 100% at the current pace,
         * -1 when it will not get there before the reset. */
        int   session_limit_mins = -1;
        /* "wn": model a scoped weekly limit applies to ("Fable"), "" for
         * the plain all-models weekly. */
        char  weekly_name[16]    = "";
        char  status[16]         = "unknown";
        char  session_reset_str[56] = "";
        char  weekly_reset_str[56]  = "";
        bool  valid = false;
    };

    struct PcStatsData
    {
        int  cpu_pct     = 0;
        int  cpu_temp    = -1;
        int  ram_pct     = 0;
        char ram_str[20] = "";
        int  gpu_pct     = -1;
        int  gpu_temp    = -1;
        char gpu_name[32] = "";
        bool valid = false;
    };

    /* The computer's output volume, reported by dial-agent whenever it
     * changes (and every few seconds as a heartbeat). While this is fresh
     * the Volume app shows it and sets the volume through the agent with
     * sendLine() instead of BLE media keys. */
    struct HostVolumeData
    {
        int  pct   = 0;
        bool mute  = false;
        bool valid = false;
    };

    /* Claude Code session state relayed from its hooks by dial-agent
     * ("cc": 0 none, 1 done, 2 working, 3 needs you; "ccp": project). */
    struct ClaudeCodeData
    {
        int  state        = 0;
        char project[24]  = "";
        bool valid        = false;
    };

    /* A threshold alert from dial-agent ({"alert":"CPU hot: 92C"}), shown
     * briefly on the watch face with a beep. */
    struct AlertData
    {
        char text[32] = "";
        bool valid    = false;
    };

    /* A Claude Code permission prompt relayed by dial-agent
     * ({"ask":"Bash: git push","aid":7,"ap":"my-project"}, repeated every
     * 2 s while it is open; "ask":"" when it closes). The dial answers with
     * sendLine({"answer":"allow","aid":7}). */
    struct AskData
    {
        char     text[48]    = "";
        char     project[24] = "";
        uint16_t id          = 0;
        bool     valid       = false;   // false once closed ("ask":"")
    };

    /* GATT service the senders write to. The BLE Volume app shares the one
     * NimBLE stack and must drop this from the advert while it advertises as
     * a keyboard (and PC_LINK puts it back in setActive(true)). */
    constexpr const char* BLE_SERVICE_UUID = "4d354449-414c-0000-0000-000000000001";

    extern ClaudeUsageData claudeUsage;
    extern uint16_t        claudeUsageVersion;
    extern uint32_t        claudeUsageAtMs;   // millis() of the last good line
    extern PcStatsData     pcStats;
    extern uint16_t        pcStatsVersion;
    extern uint32_t        pcStatsAtMs;
    extern HostVolumeData  hostVolume;
    extern uint16_t        hostVolumeVersion;
    extern uint32_t        hostVolumeAtMs;
    extern ClaudeCodeData  claudeCode;
    extern uint16_t        claudeCodeVersion;
    extern uint32_t        claudeCodeAtMs;
    extern AlertData       alert;
    extern uint16_t        alertVersion;
    extern uint32_t        alertAtMs;
    extern AskData         ask;
    extern uint16_t        askVersion;
    extern uint32_t        askAtMs;       // millis() of the last ask line (heartbeat)

    /* dial-agent is on USB and syncing the volume (a report arrived within
     * the last HOST_LINK_MS; the agent's heartbeat is 5 s). */
    constexpr uint32_t HOST_LINK_MS = 12000;
    bool hostLinked();

    /* Send one JSON line to the agent over USB serial, e.g. {"setvol":42}
     * or {"setmute":1}. A newline is appended. */
    void sendLine(const char* json);

    /* True while the reading is younger than maxAgeMs. */
    bool fresh(uint32_t atMs, uint32_t maxAgeMs);
    /* Seconds since the reading arrived (0 if never). */
    uint32_t ageSeconds(uint32_t atMs);

    /* Call once, from main.cpp's setup() after hal.init(): starts Serial
     * and prepares (but does not advertise) the BLE GATT service. */
    void init();

    /* Start/stop BLE advertising. Call setActive(true) from an app's
     * onCreate() and setActive(false) from its onDestroy(). setActive(true)
     * re-applies PC_LINK's own name and advert, since the BLE Volume app
     * re-purposes the shared stack as a keyboard while it is open. */
    void setActive(bool active);

    /* Drains pending serial/BLE data and updates claudeUsage/pcStats + their
     * version counters. main.cpp registers it as the FRAME_HOOK, so it runs
     * on every frame of every app. */
    void poll();

    /* BLE MAC address string, for the no-data screen's "ADDR:" line. */
    const char* bleAddress();
}
