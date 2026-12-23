#pragma once

#include <Arduino.h>

#include "settings.h"

/**
 * The sorter's moving parts and the one job they run at a time.
 *
 * A job is started by one command and finishes on its own while `update` is called from the loop:
 * homing the sled, moving it to a column, a feed stroke followed by tipping the tilt board, or a
 * single test move. The wheels and the sled stay powered with holding current while the machine is
 * in use, which keeps the field wheel from turning back; after IDLE_DISABLE_MS without a job the
 * drivers are switched off.
 */
class Machine {
  public:
    enum class Job { NONE, HOME, ROUTE, FEED, TILT, JOG };

    /** The result of a finished job: whether it succeeded, and an error code if not. */
    struct Outcome {
        Job job;
        bool ok;
        const char *error;
    };

    explicit Machine(Settings &settings);

    /** Sets up the drivers, the servo and the outputs; returns false when a driver does not answer on its UART. */
    bool begin();

    /** Drives the running job forward; returns true once, when it has just finished, and fills `outcome`. */
    bool update(Outcome &outcome);

    bool busy() const { return job != Job::NONE; }
    bool homed() const { return isHomed; }
    bool driversReady() const { return driversAnswer; }

    /**
     * Checks that all three drivers answer and sets up any that lost its settings (after the motor
     * supply came back); false, and no job starts, when one does not answer. A reset sled driver
     * left the sled without torque, so the sled counts as not homed then.
     */
    bool prepareDrivers();

    /** Homes the sled against its switch; the switch stops the sled from an interrupt, at the point it triggers. */
    void home();

    /** Moves the sled so `column` stands under the tilt board, and remembers `row` for the next feed. */
    bool route(uint8_t row, uint8_t column);

    /**
     * One feed stroke in three stretches, the middle one slow while the card in the field tips over
     * the drop edge (DROP_FROM to DROP_TO), then the tilt board tips to the remembered row and back.
     */
    void feed();

    /** Tips the tilt board to `row` and back, without feeding. */
    bool tilt(uint8_t row);

    /**
     * Turns the feed or field wheel, or moves the sled, by `millimetres`, for setting the machine up.
     * The sled stays within 0 and SLED_LIMIT of the switch once homed, and moves at most
     * UNHOMED_JOG_LIMIT at a time before.
     */
    bool jog(const String &axis, float millimetres);

    /**
     * Stops every motor at once, keeps them powered and abandons the running job. A sled stopped in
     * motion may have lost steps, so it counts as not homed afterwards.
     */
    void stop();

    void light(bool on, uint8_t brightness);
    void gloss(bool on);

    /** Switches the drivers off after IDLE_DISABLE_MS without a job; true once, when it just did. */
    bool idle();

  private:
    Settings &settings;
    Job job = Job::NONE;
    uint8_t phase = 0;
    uint32_t phaseStarted = 0;
    uint32_t lastActive = 0;
    bool isHomed = false;
    bool enabled = false;
    bool driversAnswer = false;
    uint8_t row = 0;

    void enable();
    void startTilt(uint8_t row);
    bool finish(Outcome &outcome, bool ok, const char *error = nullptr);
};
