#include "commands.h"

#include <ArduinoJson.h>
#include <WiFi.h>

namespace {
String answer(uint32_t seq, const char *type) {
    JsonDocument document;
    document["seq"] = seq;
    document["type"] = type;
    String text;
    serializeJson(document, text);
    return text;
}

String failure(uint32_t seq, const char *code) {
    JsonDocument document;
    document["seq"] = seq;
    document["type"] = "error";
    document["code"] = code;
    String text;
    serializeJson(document, text);
    return text;
}

const char *finishedType(Machine::Job job) {
    switch (job) {
    case Machine::Job::HOME:
        return "homed";
    case Machine::Job::ROUTE:
        return "ready";
    case Machine::Job::FEED:
        return "fed";
    case Machine::Job::TILT:
        return "tilted";
    case Machine::Job::JOG:
        return "jogged";
    default:
        return "done";
    }
}

/**
 * Whether a calibration is safe to drive: the handover within the stroke, a tilt that keeps the
 * servo in range, and every column within the sled's travel.
 */
bool plausible(const Settings &settings) {
    bool feed = settings.feedStroke > 0 && settings.feedStroke < 100 && settings.feedHandover > 0 &&
                settings.feedHandover <= settings.feedStroke;
    bool tilt = settings.tiltAngle > 0 && settings.tiltAngle <= 60 && settings.tiltCentre - settings.tiltAngle >= 0 &&
                settings.tiltCentre + settings.tiltAngle <= 180;
    for (float distance : settings.columnDistance) {
        if (distance < 0 || distance > mechanics::SLED_LIMIT) {
            return false;
        }
    }
    return feed && tilt;
}

void writeCalibration(JsonObject target, const Settings &settings) {
    target["feedStroke"] = settings.feedStroke;
    target["feedHandover"] = settings.feedHandover;
    target["tiltAngle"] = settings.tiltAngle;
    target["tiltCentre"] = settings.tiltCentre;
    JsonArray columns = target["columns"].to<JsonArray>();
    for (float distance : settings.columnDistance) {
        columns.add(distance);
    }
}
}

Commands::Commands(Machine &machine, Settings &settings) : machine(machine), settings(settings) {}

String Commands::hello() const {
    JsonDocument document;
    document["type"] = "hello";
    document["firmware"] = FIRMWARE_VERSION;
    document["device"] = WiFi.macAddress();
    document["bins"] = mechanics::ROWS * mechanics::COLUMNS;
    document["homed"] = machine.homed();
    document["drivers"] = machine.driversReady();
    String text;
    serializeJson(document, text);
    return text;
}

String Commands::status(uint32_t seq) const {
    JsonDocument document;
    if (seq != 0) {
        document["seq"] = seq;
    }
    document["type"] = "status";
    document["firmware"] = FIRMWARE_VERSION;
    document["busy"] = machine.busy();
    document["homed"] = machine.homed();
    document["drivers"] = machine.driversReady();
    writeCalibration(document["calibration"].to<JsonObject>(), settings);
    String text;
    serializeJson(document, text);
    return text;
}

void Commands::handle(const String &text, Reply reply, bool fromServer) {
    JsonDocument request;
    if (deserializeJson(request, text) != DeserializationError::Ok || !request["type"].is<const char *>()) {
        reply(failure(0, "invalid_json"));
        return;
    }
    uint32_t seq = request["seq"] | 0;
    String type = request["type"].as<const char *>();
    if (type == "stop") {
        machine.stop();
        if (pendingReply && (pendingSeq != seq || pendingFromServer != fromServer)) {
            pendingReply(failure(pendingSeq, "stopped"));
        }
        pendingReply = nullptr;
        reply(answer(seq, "stopped"));
        return;
    }
    if (type == "status") {
        reply(status(seq));
        return;
    }
    if (type == "light") {
        machine.light(request["on"] | false, static_cast<uint8_t>(constrain(request["brightness"] | 255, 0, 255)));
        reply(answer(seq, "ok"));
        return;
    }
    if (type == "gloss") {
        machine.gloss(request["on"] | false);
        reply(answer(seq, "ok"));
        return;
    }
    if (machine.busy()) {
        reply(failure(seq, "busy"));
        return;
    }
    bool moving = type == "home" || type == "route" || type == "feed" || type == "jog";
    if (moving && !machine.prepareDrivers()) {
        reply(failure(seq, "driver"));
        return;
    }
    bool started = true;
    if (type == "home") {
        machine.home();
    } else if (type == "route") {
        if (!request["row"].is<int>() || !request["column"].is<int>()) {
            reply(failure(seq, "bad_request"));
            return;
        }
        if (!machine.homed()) {
            reply(failure(seq, "not_homed"));
            return;
        }
        started = machine.route(request["row"].as<int>(), request["column"].as<int>());
    } else if (type == "feed") {
        machine.feed();
    } else if (type == "tilt") {
        started = request["row"].is<int>() && machine.tilt(request["row"].as<int>());
    } else if (type == "jog") {
        started = request["axis"].is<const char *>() && request["mm"].is<float>() &&
                  machine.jog(request["axis"].as<const char *>(), request["mm"].as<float>());
    } else if (type == "calibrate") {
        Settings changed = settings;
        changed.feedStroke = request["feedStroke"] | settings.feedStroke;
        changed.feedHandover = request["feedHandover"] | settings.feedHandover;
        changed.tiltAngle = request["tiltAngle"] | settings.tiltAngle;
        changed.tiltCentre = request["tiltCentre"] | settings.tiltCentre;
        JsonArray columns = request["columns"].as<JsonArray>();
        for (uint8_t column = 0; column < mechanics::COLUMNS && column < columns.size(); column++) {
            changed.columnDistance[column] = columns[column] | settings.columnDistance[column];
        }
        if (!plausible(changed)) {
            reply(failure(seq, "bad_request"));
            return;
        }
        settings = changed;
        settings.saveCalibration();
        JsonDocument document;
        document["seq"] = seq;
        document["type"] = "calibration";
        writeCalibration(document["calibration"].to<JsonObject>(), settings);
        String text;
        serializeJson(document, text);
        reply(text);
        return;
    } else {
        reply(failure(seq, "unknown_command"));
        return;
    }
    if (!started) {
        reply(failure(seq, "bad_request"));
        return;
    }
    pendingSeq = seq;
    pendingReply = reply;
    pendingFromServer = fromServer;
}

void Commands::update() {
    Machine::Outcome outcome;
    if (!machine.update(outcome) || !pendingReply) {
        return;
    }
    pendingReply(outcome.ok ? answer(pendingSeq, finishedType(outcome.job)) : failure(pendingSeq, outcome.error));
    pendingReply = nullptr;
}

void Commands::abandon(bool fromServer) {
    if (pendingReply && pendingFromServer == fromServer) {
        pendingReply = nullptr;
    }
}
