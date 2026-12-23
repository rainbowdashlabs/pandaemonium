#include "link.h"

#include <ArduinoJson.h>
#include <WiFi.h>
#include <WiFiManager.h>

#include "certs.h"

namespace {
WebSocketsClient socket;
WiFiManager manager;
WiFiManagerParameter serverField("server", "Server-Adresse (z. B. wss://karten.example.org)", "", 128);
WiFiManagerParameter pairingField("pairing", "Kopplungscode aus Pandaemonium", "", 16);
Link *active = nullptr;
String headers;
bool portalSaved = false;
constexpr const char *DEVICE_PATH = "/api/sorter/device";
constexpr uint32_t SETUP_HOLD_MS = 3000;
constexpr uint32_t RECONNECT_MS = 5000;
constexpr uint32_t MAX_RECONNECT_MS = 60000;
constexpr uint16_t PORTAL_SECONDS = 180;
constexpr uint16_t WLAN_CONNECT_SECONDS = 20;
constexpr uint32_t WLAN_RETRY_MS = 30000;

struct Address {
    bool secure = true;
    String host;
    uint16_t port = 443;
    String path;
};

/** Splits a server address such as `wss://cards.example.org` or `ws://192.168.1.20:8080/base` into its parts. */
bool parse(const String &server, Address &address) {
    String rest = server;
    rest.trim();
    if (rest.startsWith("wss://") || rest.startsWith("https://")) {
        address.secure = true;
        address.port = 443;
    } else if (rest.startsWith("ws://") || rest.startsWith("http://")) {
        address.secure = false;
        address.port = 80;
    } else {
        return false;
    }
    rest = rest.substring(rest.indexOf("//") + 2);
    int slash = rest.indexOf('/');
    String authority = slash < 0 ? rest : rest.substring(0, slash);
    String base = slash < 0 ? "" : rest.substring(slash);
    while (base.endsWith("/")) {
        base.remove(base.length() - 1);
    }
    int colon = authority.indexOf(':');
    if (colon >= 0) {
        address.port = static_cast<uint16_t>(authority.substring(colon + 1).toInt());
        authority = authority.substring(0, colon);
    }
    address.host = authority;
    address.path = base + DEVICE_PATH;
    return address.host.length() > 0 && address.port > 0;
}

/** Whether a pairing code or token holds only letters, digits and `-_.`, so it cannot break the header line. */
bool headerSafe(const String &value) {
    for (char character : value) {
        if (!isalnum(static_cast<unsigned char>(character)) && character != '-' && character != '_' && character != '.') {
            return false;
        }
    }
    return true;
}

String accessPointName() {
    String mac = WiFi.macAddress();
    mac.replace(":", "");
    return "Pandaemonium-Sorter-" + mac.substring(mac.length() - 4);
}

void event(WStype_t type, uint8_t *payload, size_t length) {
    if (active != nullptr) {
        active->onEvent(type, payload, length);
    }
}
}

Link::Link(Commands &commands, Settings &settings) : commands(commands), settings(settings) {}

bool Link::configured() const {
    Address address;
    bool credential = (settings.token.length() > 0 && headerSafe(settings.token)) ||
                      (settings.pairingCode.length() > 0 && headerSafe(settings.pairingCode));
    return parse(settings.server, address) && credential;
}

void Link::begin() {
    active = this;
    pinMode(pins::SETUP_BUTTON, INPUT_PULLUP);
    WiFi.mode(WIFI_STA);
    serverField.setValue(settings.server.c_str(), 128);
    manager.addParameter(&serverField);
    manager.addParameter(&pairingField);
    manager.setTitle("Pandaemonium-Sortierer");
    manager.setConfigPortalBlocking(false);
    manager.setConnectTimeout(WLAN_CONNECT_SECONDS);
    manager.setSaveParamsCallback([]() { portalSaved = true; });
    manager.setSaveConfigCallback([]() { portalSaved = true; });
    lastWlanAttempt = millis();
    if (!configured()) {
        openPortal();
        return;
    }
    manager.setConfigPortalTimeout(PORTAL_SECONDS);
    if (manager.autoConnect(accessPointName().c_str())) {
        connect();
    }
}

void Link::openPortal() {
    manager.setConfigPortalTimeout(0);
    manager.startConfigPortal(accessPointName().c_str());
}

void Link::takePortalValues() {
    portalSaved = false;
    String server = serverField.getValue();
    server.trim();
    String code = pairingField.getValue();
    code.trim();
    code.toUpperCase();
    if (server != settings.server) {
        settings.token = "";
        settings.pairingCode = "";
    }
    settings.server = server;
    if (code.length() > 0 && headerSafe(code)) {
        settings.pairingCode = code;
        settings.token = "";
    }
    settings.saveLink();
}

void Link::connect() {
    Address address;
    if (!configured() || !parse(settings.server, address)) {
        openPortal();
        return;
    }
    socket.disconnect();
    headers = settings.token.length() > 0 ? "Authorization: Bearer " + settings.token : "X-Pairing-Code: " + settings.pairingCode;
    socket.setExtraHeaders(headers.c_str());
    if (address.secure) {
        socket.beginSslWithCA(address.host.c_str(), address.port, address.path.c_str(), SERVER_ROOT_CERTIFICATES);
    } else {
        socket.begin(address.host.c_str(), address.port, address.path.c_str());
    }
    socket.onEvent(event);
    reconnectDelay = RECONNECT_MS;
    socket.setReconnectInterval(reconnectDelay);
    socket.enableHeartbeat(15000, 3000, 2);
    connecting = true;
}

void Link::send(const String &text) {
    if (connecting && socket.isConnected()) {
        String copy = text;
        socket.sendTXT(copy);
    }
}

void Link::received(const String &text) {
    JsonDocument message;
    if (deserializeJson(message, text) == DeserializationError::Ok) {
        String type = message["type"] | "";
        if (type == "paired" && message["token"].is<const char *>()) {
            String token = message["token"].as<const char *>();
            if (headerSafe(token)) {
                settings.token = token;
                settings.pairingCode = "";
                settings.saveLink();
                reconnectWanted = true;
            }
            return;
        }
        if (type == "unpaired") {
            settings.token = "";
            settings.pairingCode = "";
            settings.saveLink();
            ESP.restart();
        }
    }
    commands.handle(
        text,
        [](const String &reply) {
            String copy = reply;
            socket.sendTXT(copy);
        },
        true);
}

void Link::onEvent(WStype_t type, const uint8_t *payload, size_t length) {
    switch (type) {
    case WStype_CONNECTED: {
        reconnectDelay = RECONNECT_MS;
        socket.setReconnectInterval(reconnectDelay);
        String hello = commands.hello();
        socket.sendTXT(hello);
        break;
    }
    case WStype_TEXT:
        received(String(reinterpret_cast<const char *>(payload), length));
        break;
    case WStype_DISCONNECTED:
        commands.abandon(true);
        reconnectDelay = min(reconnectDelay * 2, MAX_RECONNECT_MS);
        socket.setReconnectInterval(reconnectDelay);
        break;
    default:
        break;
    }
}

void Link::update() {
    if (connecting) {
        socket.loop();
        if (reconnectWanted) {
            reconnectWanted = false;
            connect();
        }
    } else {
        manager.process();
        if (portalSaved) {
            takePortalValues();
            if (!configured()) {
                openPortal();
            }
        }
        if (WiFi.status() == WL_CONNECTED && !manager.getConfigPortalActive()) {
            connect();
        } else if (!manager.getConfigPortalActive() && configured() && millis() - lastWlanAttempt > WLAN_RETRY_MS) {
            lastWlanAttempt = millis();
            manager.setConfigPortalTimeout(PORTAL_SECONDS);
            if (manager.autoConnect(accessPointName().c_str())) {
                connect();
            }
        }
    }
    if (digitalRead(pins::SETUP_BUTTON) == LOW) {
        if (buttonSince == 0) {
            buttonSince = millis();
        } else if (millis() - buttonSince > SETUP_HOLD_MS) {
            Settings::erase();
            manager.resetSettings();
            ESP.restart();
        }
    } else {
        buttonSince = 0;
    }
}
