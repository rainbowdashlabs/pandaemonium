#include "machine.h"

#include <ESP32Servo.h>
#include <FastAccelStepper.h>
#include <TMCStepper.h>

namespace {
FastAccelStepperEngine engine;
FastAccelStepper *feedWheel = nullptr;
FastAccelStepper *fieldWheel = nullptr;
FastAccelStepper *sled = nullptr;
TMC2209Stepper feedDriver(&Serial1, mechanics::DRIVER_SENSE_OHMS, mechanics::DRIVER_ADDRESS_FEED);
TMC2209Stepper fieldDriver(&Serial1, mechanics::DRIVER_SENSE_OHMS, mechanics::DRIVER_ADDRESS_FIELD);
TMC2209Stepper sledDriver(&Serial1, mechanics::DRIVER_SENSE_OHMS, mechanics::DRIVER_ADDRESS_SLED);
Servo tiltServo;
constexpr uint8_t LIGHT_CHANNEL = 7;
constexpr uint8_t LIGHT_CHANNEL_BITS = 8;
constexpr uint32_t LIGHT_FREQUENCY = 20000;
constexpr float HOMING_SPEED = 20.0;
constexpr uint8_t DRIVER_RESET_FLAG = 0x01;
constexpr uint8_t DRIVER_FLAGS = 0x07;

volatile bool homing = false;
volatile bool homeHit = false;
volatile int32_t homeHitAt = 0;

/** The home switch's interrupt: while homing, stops the sled at once and keeps where it was when the switch closed. */
void IRAM_ATTR switchClosed() {
    if (homing && sled != nullptr) {
        sled->forceStop();
        homeHitAt = sled->getCurrentPosition();
        homeHit = true;
        homing = false;
    }
}

FastAccelStepper *connect(uint8_t step, uint8_t dir, float speed, float acceleration, float stepsPerMm) {
    FastAccelStepper *stepper = engine.stepperConnectToPin(step);
    if (stepper != nullptr) {
        stepper->setDirectionPin(dir);
        stepper->setSpeedInHz(static_cast<uint32_t>(speed * stepsPerMm));
        stepper->setAcceleration(static_cast<int32_t>(acceleration * stepsPerMm));
    }
    return stepper;
}

bool setUpDriver(TMC2209Stepper &driver, uint16_t current) {
    driver.begin();
    driver.toff(4);
    driver.blank_time(24);
    driver.rms_current(current);
    driver.microsteps(static_cast<uint16_t>(mechanics::MICROSTEPS));
    driver.pwm_autoscale(true);
    driver.en_spreadCycle(false);
    driver.GSTAT(DRIVER_FLAGS);
    return driver.test_connection() == 0;
}

/** Whether a driver answers; one that was reset since its setup (its supply dropped) is set up again. */
bool readyDriver(TMC2209Stepper &driver, uint16_t current) {
    if (driver.test_connection() != 0) {
        return false;
    }
    if ((driver.GSTAT() & DRIVER_RESET_FLAG) != 0 || driver.microsteps() != mechanics::MICROSTEPS) {
        return setUpDriver(driver, current);
    }
    return true;
}

int32_t wheelSteps(float millimetres) { return static_cast<int32_t>(lroundf(millimetres * mechanics::WHEEL_STEPS_PER_MM)); }

int32_t sledSteps(float millimetres) { return static_cast<int32_t>(lroundf(millimetres * mechanics::SLED_STEPS_PER_MM)); }

float sledPosition() { return static_cast<float>(sled->getCurrentPosition()) / mechanics::SLED_STEPS_PER_MM; }

bool homeSwitchPressed() { return digitalRead(pins::HOME_SWITCH) == LOW; }
}

Machine::Machine(Settings &settings) : settings(settings) {}

bool Machine::begin() {
    pinMode(pins::DRIVERS_ENABLE, OUTPUT);
    digitalWrite(pins::DRIVERS_ENABLE, HIGH);
    pinMode(pins::HOME_SWITCH, INPUT_PULLUP);
    pinMode(pins::GLOSS_LED, OUTPUT);
    digitalWrite(pins::GLOSS_LED, LOW);
    ledcSetup(LIGHT_CHANNEL, LIGHT_FREQUENCY, LIGHT_CHANNEL_BITS);
    ledcAttachPin(pins::LIGHT, LIGHT_CHANNEL);
    ledcWrite(LIGHT_CHANNEL, 0);
    Serial1.begin(115200, SERIAL_8N1, pins::DRIVERS_RX, pins::DRIVERS_TX);
    driversAnswer = setUpDriver(feedDriver, defaults::WHEEL_CURRENT_MA);
    driversAnswer &= setUpDriver(fieldDriver, defaults::WHEEL_CURRENT_MA);
    driversAnswer &= setUpDriver(sledDriver, defaults::SLED_CURRENT_MA);
    engine.init();
    feedWheel = connect(pins::FEED_STEP, pins::FEED_DIR, defaults::WHEEL_SPEED, defaults::WHEEL_ACCELERATION,
                        mechanics::WHEEL_STEPS_PER_MM);
    fieldWheel = connect(pins::FIELD_STEP, pins::FIELD_DIR, defaults::WHEEL_SPEED, defaults::WHEEL_ACCELERATION,
                         mechanics::WHEEL_STEPS_PER_MM);
    sled = connect(pins::SLED_STEP, pins::SLED_DIR, defaults::SLED_SPEED, defaults::SLED_ACCELERATION,
                   mechanics::SLED_STEPS_PER_MM);
    attachInterrupt(digitalPinToInterrupt(pins::HOME_SWITCH), switchClosed, FALLING);
    tiltServo.setPeriodHertz(50);
    tiltServo.attach(pins::TILT_SERVO, 500, 2400);
    tiltServo.write(static_cast<int>(settings.tiltCentre));
    lastActive = millis();
    return driversAnswer && feedWheel && fieldWheel && sled;
}

bool Machine::prepareDrivers() {
    bool sledWasReset = sledDriver.test_connection() == 0 && (sledDriver.GSTAT() & DRIVER_RESET_FLAG) != 0;
    if (sledWasReset) {
        isHomed = false;
    }
    driversAnswer = readyDriver(feedDriver, defaults::WHEEL_CURRENT_MA) &&
                    readyDriver(fieldDriver, defaults::WHEEL_CURRENT_MA) &&
                    readyDriver(sledDriver, defaults::SLED_CURRENT_MA);
    return driversAnswer && feedWheel && fieldWheel && sled;
}

void Machine::enable() {
    digitalWrite(pins::DRIVERS_ENABLE, LOW);
    enabled = true;
    lastActive = millis();
}

void Machine::home() {
    enable();
    job = Job::HOME;
    isHomed = false;
    homeHit = false;
    sled->setSpeedInHz(static_cast<uint32_t>(HOMING_SPEED * mechanics::SLED_STEPS_PER_MM));
    if (homeSwitchPressed()) {
        sled->move(sledSteps(mechanics::HOME_BACKOFF * 2));
        phase = 1;
    } else {
        homing = true;
        sled->move(-sledSteps(mechanics::SLED_TRAVEL + mechanics::HOME_BACKOFF));
        phase = 0;
    }
}

bool Machine::route(uint8_t targetRow, uint8_t column) {
    if (targetRow >= mechanics::ROWS || column >= mechanics::COLUMNS || !isHomed) {
        return false;
    }
    enable();
    row = targetRow;
    job = Job::ROUTE;
    sled->moveTo(sledSteps(constrain(settings.columnDistance[column], 0.0f, mechanics::SLED_LIMIT)));
    return true;
}

namespace {
void setWheelSpeed(float speed) {
    uint32_t hertz = static_cast<uint32_t>(speed * mechanics::WHEEL_STEPS_PER_MM);
    feedWheel->setSpeedInHz(hertz);
    fieldWheel->setSpeedInHz(hertz);
}

/** Moves both wheels by their share of one stretch of the stroke, from `from` to `to` millimetres, at `speed`. */
void feedStretch(float from, float to, float handover, float speed) {
    setWheelSpeed(speed);
    float feedFrom = min(from, handover);
    float feedTo = min(to, handover);
    if (feedTo > feedFrom) {
        feedWheel->move(wheelSteps(feedTo - feedFrom));
    }
    fieldWheel->move(wheelSteps(to - from));
}
}

void Machine::feed() {
    enable();
    job = Job::FEED;
    phase = 0;
    feedStretch(0.0f, min(defaults::DROP_FROM, settings.feedStroke), settings.feedHandover, defaults::WHEEL_SPEED);
}

bool Machine::tilt(uint8_t targetRow) {
    if (targetRow >= mechanics::ROWS) {
        return false;
    }
    job = Job::TILT;
    startTilt(targetRow);
    return true;
}

bool Machine::jog(const String &axis, float millimetres) {
    FastAccelStepper *stepper = axis == "feed" ? feedWheel : axis == "field" ? fieldWheel : axis == "sled" ? sled : nullptr;
    if (stepper == nullptr) {
        return false;
    }
    if (stepper == sled) {
        float target = sledPosition() + millimetres;
        bool allowed = isHomed ? target >= 0.0f && target <= mechanics::SLED_LIMIT
                               : fabsf(millimetres) <= mechanics::UNHOMED_JOG_LIMIT;
        if (!allowed) {
            return false;
        }
    }
    enable();
    job = Job::JOG;
    stepper->move(stepper == sled ? sledSteps(millimetres) : wheelSteps(millimetres));
    return true;
}

void Machine::startTilt(uint8_t targetRow) {
    float angle = targetRow == 0 ? settings.tiltCentre + settings.tiltAngle : settings.tiltCentre - settings.tiltAngle;
    tiltServo.write(static_cast<int>(lroundf(angle)));
    phase = 10;
    phaseStarted = millis();
}

void Machine::stop() {
    homing = false;
    if (sled->isRunning()) {
        isHomed = false;
    }
    feedWheel->forceStop();
    fieldWheel->forceStop();
    sled->forceStop();
    setWheelSpeed(defaults::WHEEL_SPEED);
    tiltServo.write(static_cast<int>(settings.tiltCentre));
    job = Job::NONE;
    lastActive = millis();
}

void Machine::light(bool on, uint8_t brightness) { ledcWrite(LIGHT_CHANNEL, on ? brightness : 0); }

void Machine::gloss(bool on) { digitalWrite(pins::GLOSS_LED, on ? HIGH : LOW); }

bool Machine::idle() {
    if (enabled && job == Job::NONE && millis() - lastActive > defaults::IDLE_DISABLE_MS) {
        digitalWrite(pins::DRIVERS_ENABLE, HIGH);
        enabled = false;
        isHomed = false;
        return true;
    }
    return false;
}

bool Machine::finish(Outcome &outcome, bool ok, const char *error) {
    outcome = {job, ok, error};
    job = Job::NONE;
    lastActive = millis();
    return true;
}

bool Machine::update(Outcome &outcome) {
    switch (job) {
    case Job::NONE:
        return false;
    case Job::HOME:
        if (phase == 0) {
            if (homeHit) {
                homeHit = false;
                sled->setCurrentPosition(sled->getCurrentPosition() - homeHitAt);
                sled->moveTo(sledSteps(mechanics::HOME_BACKOFF));
                phase = 2;
            } else if (!sled->isRunning()) {
                homing = false;
                sled->setSpeedInHz(static_cast<uint32_t>(defaults::SLED_SPEED * mechanics::SLED_STEPS_PER_MM));
                return finish(outcome, false, "home_failed");
            }
        } else if (phase == 1 && !sled->isRunning()) {
            if (homeSwitchPressed()) {
                sled->setSpeedInHz(static_cast<uint32_t>(defaults::SLED_SPEED * mechanics::SLED_STEPS_PER_MM));
                return finish(outcome, false, "home_failed");
            }
            homing = true;
            sled->move(-sledSteps(mechanics::HOME_BACKOFF * 4));
            phase = 0;
        } else if (phase == 2 && !sled->isRunning()) {
            sled->setSpeedInHz(static_cast<uint32_t>(defaults::SLED_SPEED * mechanics::SLED_STEPS_PER_MM));
            isHomed = true;
            return finish(outcome, true);
        }
        return false;
    case Job::ROUTE:
    case Job::JOG:
        if (!sled->isRunning() && !feedWheel->isRunning() && !fieldWheel->isRunning()) {
            return finish(outcome, true);
        }
        return false;
    case Job::FEED:
        if (phase < 3 && !feedWheel->isRunning() && !fieldWheel->isRunning()) {
            float from = phase == 0 ? defaults::DROP_FROM : defaults::DROP_TO;
            float to = phase == 0 ? defaults::DROP_TO : settings.feedStroke;
            phase++;
            if (phase < 3 && settings.feedStroke > from) {
                feedStretch(from, min(to, settings.feedStroke), settings.feedHandover,
                            phase == 1 ? defaults::DROP_SPEED : defaults::WHEEL_SPEED);
            } else {
                setWheelSpeed(defaults::WHEEL_SPEED);
                startTilt(row);
            }
        } else if (phase >= 10) {
            break;
        }
        return false;
    case Job::TILT:
        break;
    }
    if (phase == 10 && millis() - phaseStarted >= defaults::TILT_HOLD_MS) {
        tiltServo.write(static_cast<int>(settings.tiltCentre));
        phase = 11;
        phaseStarted = millis();
    } else if (phase == 11 && millis() - phaseStarted >= defaults::TILT_RETURN_MS) {
        return finish(outcome, true);
    }
    return false;
}
