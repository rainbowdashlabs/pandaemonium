/**
 * Firmware of the Pandaemonium card sorter (ESP32-S3).
 *
 * The loop drives the running job, the WebSocket link to the server and the serial port, on which
 * the same JSON commands arrive one per line for setting the machine up and testing it without a
 * server. The serial port is ready before the WLAN setup, so a machine without WLAN can still be
 * tested over USB. When the drivers are switched off for idling, a `status` goes out on both.
 */
#include <Arduino.h>

#include "commands.h"
#include "link.h"
#include "machine.h"
#include "settings.h"

namespace {
Settings settings;
Machine machine(settings);
Commands commands(machine, settings);
Link serverLink(commands, settings);
String line;
constexpr size_t MAX_LINE = 512;

void serialReply(const String &text) { Serial.println(text); }

void readSerial() {
    while (Serial.available() > 0) {
        char character = static_cast<char>(Serial.read());
        if (character == '\n' || character == '\r') {
            if (line.length() > 0) {
                commands.handle(line, serialReply, false);
                line = "";
            }
        } else if (line.length() < MAX_LINE) {
            line += character;
        }
    }
}
}

void setup() {
    Serial.begin(115200);
    settings.load();
    if (!machine.begin()) {
        Serial.println(R"({"type":"error","code":"driver"})");
    }
    Serial.println(commands.hello());
    serverLink.begin();
}

void loop() {
    readSerial();
    commands.update();
    serverLink.update();
    if (machine.idle()) {
        String status = commands.status(0);
        serverLink.send(status);
        Serial.println(status);
    }
}
