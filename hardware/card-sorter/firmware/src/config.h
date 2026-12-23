/**
 * Pins, mechanics and defaults of the card sorter.
 *
 * Distances are in millimetres, as in build_sorter.py. The feed and field wheels are 24 mm across;
 * the sled runs on a 20-tooth GT2 pulley (40 mm per turn). Every TMC2209 runs at 16 microsteps.
 * The column distances are measured from the home switch to each bin column under the tilt board;
 * column 0 is the farthest from the switch, row 0 the back row (the servo turns to centre + angle).
 * The sled may go at most SLED_LIMIT from the switch, where it reaches the right rod holders.
 * Between DROP_FROM and DROP_TO of a feed stroke the card in the field tips over the drop edge;
 * both wheels run at DROP_SPEED there, so it tips instead of being thrown onto the tilt board. The
 * window holds for strokes of about 60 to 75 mm; a stroke calibrated far outside that moves the
 * moment the card tips (about 105.6 mm minus the stroke) out of it.
 */
#pragma once

#include <Arduino.h>

namespace pins {
constexpr uint8_t FEED_STEP = 4;
constexpr uint8_t FEED_DIR = 5;
constexpr uint8_t FIELD_STEP = 6;
constexpr uint8_t FIELD_DIR = 7;
constexpr uint8_t SLED_STEP = 15;
constexpr uint8_t SLED_DIR = 16;
constexpr uint8_t DRIVERS_ENABLE = 17;
constexpr uint8_t DRIVERS_TX = 18;
constexpr uint8_t DRIVERS_RX = 8;
constexpr uint8_t TILT_SERVO = 9;
constexpr uint8_t HOME_SWITCH = 10;
constexpr uint8_t GLOSS_LED = 11;
constexpr uint8_t LIGHT = 12;
constexpr uint8_t SETUP_BUTTON = 0;
}

namespace mechanics {
constexpr float MICROSTEPS = 16;
constexpr float FULL_STEPS = 200;
constexpr float WHEEL_DIAMETER = 24.0;
constexpr float WHEEL_STEPS_PER_MM = FULL_STEPS * MICROSTEPS / (PI * WHEEL_DIAMETER);
constexpr float SLED_STEPS_PER_MM = FULL_STEPS * MICROSTEPS / 40.0;
constexpr float SLED_TRAVEL = 175.0;
constexpr float SLED_LIMIT = 165.0;
constexpr float UNHOMED_JOG_LIMIT = 20.0;
constexpr float HOME_BACKOFF = 3.0;
constexpr uint8_t COLUMNS = 3;
constexpr uint8_t ROWS = 2;
constexpr uint8_t DRIVER_ADDRESS_FEED = 0;
constexpr uint8_t DRIVER_ADDRESS_FIELD = 1;
constexpr uint8_t DRIVER_ADDRESS_SLED = 2;
constexpr float DRIVER_SENSE_OHMS = 0.11;
}

namespace defaults {
constexpr float FEED_STROKE = 69.6;
constexpr float FEED_HANDOVER = 55.0;
constexpr float TILT_ANGLE = 30.0;
constexpr float TILT_CENTRE = 90.0;
constexpr float COLUMN_DISTANCE[mechanics::COLUMNS] = {158.5, 84.5, 10.5};
constexpr float WHEEL_SPEED = 120.0;
constexpr float WHEEL_ACCELERATION = 600.0;
constexpr float DROP_FROM = 30.0;
constexpr float DROP_TO = 46.0;
constexpr float DROP_SPEED = 30.0;
constexpr float SLED_SPEED = 150.0;
constexpr float SLED_ACCELERATION = 400.0;
constexpr uint16_t WHEEL_CURRENT_MA = 700;
constexpr uint16_t SLED_CURRENT_MA = 600;
constexpr uint32_t TILT_HOLD_MS = 450;
constexpr uint32_t TILT_RETURN_MS = 300;
constexpr uint32_t IDLE_DISABLE_MS = 60000;
}
