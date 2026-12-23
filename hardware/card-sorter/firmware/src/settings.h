#pragma once

#include <Arduino.h>

#include "config.h"

/**
 * What the sorter keeps across restarts in the ESP32's NVS: its link to the server (address and
 * device token, or a pairing code until it has a token) and its calibration.
 */
struct Settings {
    String server;
    String token;
    String pairingCode;
    float feedStroke = defaults::FEED_STROKE;
    float feedHandover = defaults::FEED_HANDOVER;
    float tiltAngle = defaults::TILT_ANGLE;
    float tiltCentre = defaults::TILT_CENTRE;
    float columnDistance[mechanics::COLUMNS] = {defaults::COLUMN_DISTANCE[0], defaults::COLUMN_DISTANCE[1],
                                                defaults::COLUMN_DISTANCE[2]};

    /** Reads the stored settings, keeping the defaults for whatever was never stored. */
    void load();

    /** Stores the link to the server. */
    void saveLink() const;

    /** Stores the calibration. */
    void saveCalibration() const;

    /** Forgets the link and the calibration, for a new setup. */
    static void erase();
};
