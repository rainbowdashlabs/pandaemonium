#include "settings.h"

#include <Preferences.h>

namespace {
constexpr const char *NAMESPACE = "sorter";
}

void Settings::load() {
    Preferences store;
    store.begin(NAMESPACE, true);
    server = store.getString("server", "");
    token = store.getString("token", "");
    pairingCode = store.getString("pairing", "");
    feedStroke = store.getFloat("stroke", feedStroke);
    feedHandover = store.getFloat("handover", feedHandover);
    tiltAngle = store.getFloat("tilt", tiltAngle);
    tiltCentre = store.getFloat("centre", tiltCentre);
    for (uint8_t column = 0; column < mechanics::COLUMNS; column++) {
        columnDistance[column] = store.getFloat(("column" + String(column)).c_str(), columnDistance[column]);
    }
    store.end();
}

void Settings::saveLink() const {
    Preferences store;
    store.begin(NAMESPACE, false);
    store.putString("server", server);
    store.putString("token", token);
    store.putString("pairing", pairingCode);
    store.end();
}

void Settings::saveCalibration() const {
    Preferences store;
    store.begin(NAMESPACE, false);
    store.putFloat("stroke", feedStroke);
    store.putFloat("handover", feedHandover);
    store.putFloat("tilt", tiltAngle);
    store.putFloat("centre", tiltCentre);
    for (uint8_t column = 0; column < mechanics::COLUMNS; column++) {
        store.putFloat(("column" + String(column)).c_str(), columnDistance[column]);
    }
    store.end();
}

void Settings::erase() {
    Preferences store;
    store.begin(NAMESPACE, false);
    store.clear();
    store.end();
}
