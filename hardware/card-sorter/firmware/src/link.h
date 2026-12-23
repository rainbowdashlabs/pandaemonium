#pragma once

#include <Arduino.h>
#include <WebSocketsClient.h>

#include "commands.h"
#include "settings.h"

/**
 * The sorter's link to the Pandaemonium server.
 *
 * Without stored WLAN credentials, a valid server address and either a device token or a pairing
 * code, the sorter opens the access point "Pandaemonium-Sorter-XXXX" with a captive portal, where
 * the WLAN, the server's address and the pairing code that the server shows under "Sortierer
 * koppeln" are entered; the portal stays open until both are valid. A new server address drops the
 * stored token, so a token only ever goes to the server it was issued by.
 *
 * It then holds a WebSocket to `<server>/api/sorter/device`: with its device token once it has one,
 * before that with the pairing code, which the server answers with a `paired` message carrying the
 * token. wss:// servers are checked against SERVER_ROOT_CERTIFICATES; ws:// is accepted for a
 * server on the local network. A lost connection is retried after RECONNECT_MS, doubling up to
 * MAX_RECONNECT_MS; the running job finishes, its answer is dropped.
 *
 * A configured sorter whose WLAN cannot be reached at boot opens the portal for PORTAL_SECONDS only,
 * then tries its WLAN again, and so on; each such attempt holds the loop for up to
 * WLAN_CONNECT_SECONDS. The portal runs alongside the loop, so the serial port keeps working during
 * the setup. Holding the BOOT button for SETUP_HOLD_MS forgets everything and
 * restarts into the portal.
 */
class Link {
  public:
    Link(Commands &commands, Settings &settings);

    void begin();
    void update();

    /** Sends a message to the server, if connected. */
    void send(const String &text);

    /** Handles an event of the WebSocket: sends the `hello` on connecting, passes messages on, drops the job's answer on losing it. */
    void onEvent(WStype_t type, const uint8_t *payload, size_t length);

  private:
    Commands &commands;
    Settings &settings;
    uint32_t buttonSince = 0;
    uint32_t lastWlanAttempt = 0;
    uint32_t reconnectDelay = 0;
    bool connecting = false;
    bool reconnectWanted = false;

    bool configured() const;
    void openPortal();
    void connect();
    void takePortalValues();
    void received(const String &text);
};
