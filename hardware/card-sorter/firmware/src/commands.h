#pragma once

#include <Arduino.h>
#include <functional>

#include "machine.h"
#include "settings.h"

/**
 * The sorter's protocol: one JSON object per message, each with a `type` and a `seq` that every
 * answer to it repeats. The same messages arrive from the server over the WebSocket and, for setting
 * up and testing, as lines on the USB serial port; each answer goes back where its command came
 * from.
 *
 * Commands: `home`, `route` (`row`, `column`), `feed`, `tilt` (`row`), `jog` (`axis`, `mm`), `stop`,
 * `light` (`on`, `brightness`), `gloss` (`on`), `calibrate` (any of the calibration fields), `status`.
 * Moving commands answer once their job has finished (`homed`, `ready`, `fed`, `tilted`, `jogged`);
 * while a job runs, only `stop`, `status`, `light` and `gloss` go through, every other command is
 * refused with `busy`. Errors carry a
 * `code`: `busy`, `not_homed`, `bad_request`, `unknown_command`, `invalid_json`, `home_failed`,
 * `driver` when a driver does not answer, and `stopped` for a pending job that a later `stop` ended.
 * A `status` without `seq` goes out on its own when the drivers were switched off for idling.
 */
class Commands {
  public:
    using Reply = std::function<void(const String &)>;

    Commands(Machine &machine, Settings &settings);

    /**
     * Handles one message and answers through `reply`, now or when its job has finished;
     * `fromServer` distinguishes the WebSocket from the serial port.
     */
    void handle(const String &text, Reply reply, bool fromServer);

    /** Answers whoever started a job once it has finished; call from the loop. */
    void update();

    /** Drops the answer of the running job, as when its channel is gone; the job itself finishes. */
    void abandon(bool fromServer);

    /** The `hello` the sorter sends when it connects. */
    String hello() const;

    /** The sorter's state and calibration as the `status` answer. */
    String status(uint32_t seq) const;

  private:
    Machine &machine;
    Settings &settings;
    uint32_t pendingSeq = 0;
    Reply pendingReply;
    bool pendingFromServer = false;

};
