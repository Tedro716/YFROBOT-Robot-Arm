# main.py - Raspberry Pi Pico MicroPython controller
# Keep arm_6axis.py and pio_servo.py beside this file on the Pico.
#
# Serial commands:
#   JOG,<servo 1-6>,<direction -1 or 1>
#   MOVE,<six target offsets> (legacy synchronized format)\n#   MOVE,<SYNC|SEQUENTIAL>,<six servo numbers in order>,<six target offsets>
#   STOP
#   STATUS
#
# All positions are commanded offsets from the servo's center command.
# Offset 0 corresponds to the servo's nominal 90-degree command.

import sys
import time
import uselect

from arm_6axis import Arm_6

PIN_LIST = [16, 17, 18, 19, 20, 21]
DIR_LIST = [0, 1, 1, 0, 0, 1]

SERVO_COUNT = 6
CENTER_OFFSET = 0
MIN_OFFSET = -90
MAX_OFFSET = 90

# Motion tuning received from the Windows GUI.
JOG_STEP_INTERVAL_MS = 45
MOVE_STEP_INTERVAL_MS = 25
SMOOTH_STEPS = 8          # Number of 1-degree steps used for easing
RAMP_EXTRA_MS = 4         # Extra delay per ramp step
STARTUP_DELAY_MS = 200

jog_step_count = 0
move_axis_active = -1
move_step_index = 0
move_total_steps = 0
move_mode = "SYNC"
move_order = [0, 1, 2, 3, 4, 5]
move_start_positions = [CENTER_OFFSET] * SERVO_COUNT

positions = [CENTER_OFFSET] * SERVO_COUNT
active_axis = None
active_direction = 0
last_step = time.ticks_ms()

move_targets = None
move_axis = 0
last_move_step = time.ticks_ms()

arm = Arm_6(PIN_LIST, DIR_LIST)

poller = uselect.poll()
poller.register(sys.stdin, uselect.POLLIN)


def send(message):
    sys.stdout.write(message + "\n")


def stop_motion():
    global active_axis, active_direction, move_targets
    active_axis = None
    active_direction = 0
    move_targets = None


def axis_limits(axis):
    # All six joints use the same commanded offset range. Servo 2 has no
    # special software cap; offsets remain within the controller's normal
    # -90..+90 range (nominal servo commands 0..180 degrees).
    return MIN_OFFSET, MAX_OFFSET


def report_status():
    values = ",".join(str(value) for value in positions)
    send("STATUS," + values)


def command_axis(axis, target):
    low, high = axis_limits(axis)
    target = max(low, min(high, target))
    if target != positions[axis]:
        arm.set_single_angle(axis, target)
        arm.flesh_single(axis)
        positions[axis] = target


def start_move(targets, mode="SYNC", order=None):
    global move_targets, move_axis, last_move_step, active_axis, active_direction
    global move_axis_active, move_step_index, move_total_steps
    global move_mode, move_order, move_start_positions

    if order is None:
        order = [0, 1, 2, 3, 4, 5]
    if len(order) != SERVO_COUNT or sorted(order) != list(range(SERVO_COUNT)):
        send("ERROR,Servo order must contain each servo exactly once")
        return

    mode = mode.upper()
    if mode not in ("SYNC", "SEQUENTIAL"):
        send("ERROR,Movement mode must be SYNC or SEQUENTIAL")
        return

    for axis, target in enumerate(targets):
        low, high = axis_limits(axis)
        if target < low or target > high:
            send("ERROR,Target for Servo {} is outside its configured range".format(axis + 1))
            return

    active_axis = None
    active_direction = 0
    move_targets = targets[:]
    move_mode = mode
    move_order = order[:]
    move_start_positions = positions[:]
    move_axis = 0
    move_axis_active = -1
    move_step_index = 0
    if mode == "SYNC":
        move_total_steps = max(
            [abs(targets[i] - positions[i]) for i in range(SERVO_COUNT)] + [0]
        )
    else:
        move_total_steps = 0
    last_move_step = time.ticks_ms()
    send("OK,MOVE_STARTED," + mode)


def handle_command(line):
    global active_axis, active_direction, last_step
    global JOG_STEP_INTERVAL_MS, MOVE_STEP_INTERVAL_MS, SMOOTH_STEPS, jog_step_count

    parts = line.strip().split(",")
    if not parts or not parts[0]:
        return

    command = parts[0].upper()

    if command == "STOP":
        stop_motion()
        send("OK,STOPPED")
        report_status()

    elif command == "STATUS":
        report_status()

    elif command == "SETTINGS" and len(parts) == 4:
        try:
            move_interval = int(parts[1])
            jog_interval = int(parts[2])
            smooth_steps = int(parts[3])
        except ValueError:
            send("ERROR,Motion settings must be whole numbers")
            return

        MOVE_STEP_INTERVAL_MS = max(8, min(100, move_interval))
        JOG_STEP_INTERVAL_MS = max(8, min(120, jog_interval))
        SMOOTH_STEPS = max(0, min(20, smooth_steps))
        send("OK,SETTINGS,{},{},{}".format(
            MOVE_STEP_INTERVAL_MS, JOG_STEP_INTERVAL_MS, SMOOTH_STEPS
        ))

    elif command == "JOG" and len(parts) == 3:
        try:
            axis = int(parts[1]) - 1
            direction = int(parts[2])
        except ValueError:
            send("ERROR,Invalid JOG arguments")
            return

        if not 0 <= axis < SERVO_COUNT or direction not in (-1, 1):
            send("ERROR,Invalid servo or direction")
            return

        stop_motion()
        low, high = axis_limits(axis)
        if (positions[axis] <= low and direction < 0) or (positions[axis] >= high and direction > 0):
            send("ERROR,Joint is at its configured limit")
            return

        active_axis = axis
        active_direction = direction
        jog_step_count = 0
        last_step = time.ticks_ms()
        send("OK,JOGGING,{}".format(axis + 1))

    elif command == "MOVE" and len(parts) == SERVO_COUNT + 1:
        # Backward-compatible legacy command: MOVE,<six targets>
        try:
            targets = [int(value) for value in parts[1:]]
        except ValueError:
            send("ERROR,MOVE requires six whole-number offsets")
            return
        start_move(targets, "SYNC", [0, 1, 2, 3, 4, 5])

    elif command == "MOVE" and len(parts) == (2 + SERVO_COUNT + SERVO_COUNT):
        # MOVE,<mode>,<six servo numbers in order>,<six target offsets>
        try:
            mode = parts[1].upper()
            order = [int(value) - 1 for value in parts[2:2 + SERVO_COUNT]]
            targets = [int(value) for value in parts[2 + SERVO_COUNT:]]
        except ValueError:
            send("ERROR,MOVE contains invalid whole-number values")
            return
        start_move(targets, mode, order)

    else:
        send("ERROR,Unknown command")


# Startup centering: command every servo to its nominal 90-degree position
# (offset 0), one at a time, matching the prior console program's behavior.
# This is an open-loop command, not measured feedback. Ensure the arm has
# clearance and is safe to move before powering/restarting the Pico.
send("STARTUP,CENTERING")
for axis in range(SERVO_COUNT):
    arm.set_single_angle(axis, CENTER_OFFSET)
    arm.flesh_single(axis)
    positions[axis] = CENTER_OFFSET
    time.sleep_ms(STARTUP_DELAY_MS)

send("READY,Startup centering commands completed")
report_status()

while True:
    if poller.poll(0):
        try:
            line = sys.stdin.readline()
            if line:
                handle_command(line)
        except Exception as error:
            stop_motion()
            send("ERROR,Serial read: {}".format(error))

    now = time.ticks_ms()

    if active_axis is not None:
        jog_interval = JOG_STEP_INTERVAL_MS + max(0, SMOOTH_STEPS - jog_step_count) * RAMP_EXTRA_MS
        if time.ticks_diff(now, last_step) >= jog_interval:
            low, high = axis_limits(active_axis)
            proposed = positions[active_axis] + active_direction
            if proposed < low or proposed > high:
                stop_motion()
                send("LIMIT,Servo reached configured limit")
            else:
                command_axis(active_axis, proposed)
                jog_step_count += 1
            last_step = now

    if move_targets is not None:
        if move_mode == "SYNC":
            if move_total_steps <= 0:
                move_targets = None
                send("DONE,MOVE")
                report_status()
            elif time.ticks_diff(now, last_move_step) >= MOVE_STEP_INTERVAL_MS + max(
                    0, SMOOTH_STEPS - min(move_step_index, max(0, move_total_steps - move_step_index - 1))
                    ) * RAMP_EXTRA_MS:  # ease in and out
                move_step_index += 1
                step = min(move_step_index, move_total_steps)
                # Every joint advances on the same controller tick.
                for axis in move_order:
                    start_value = move_start_positions[axis]
                    delta = move_targets[axis] - start_value
                    if delta >= 0:
                        offset = (delta * step + move_total_steps // 2) // move_total_steps
                    else:
                        offset = -(((-delta) * step + move_total_steps // 2) // move_total_steps)
                    interpolated = start_value + offset
                    if interpolated != positions[axis]:
                        command_axis(axis, interpolated)
                last_move_step = now
                if step >= move_total_steps:
                    move_targets = None
                    send("DONE,MOVE")
                    report_status()
        else:
            while move_axis < SERVO_COUNT and positions[move_order[move_axis]] == move_targets[move_order[move_axis]]:
                move_axis += 1
                move_axis_active = -1

            if move_axis >= SERVO_COUNT:
                move_targets = None
                send("DONE,MOVE")
                report_status()
            else:
                axis = move_order[move_axis]
                current = positions[axis]
                target = move_targets[axis]
                if move_axis_active != axis:
                    move_axis_active = axis
                    move_step_index = 0
                    move_total_steps = abs(target - current)
                ramp_distance = min(move_step_index, max(0, move_total_steps - move_step_index - 1))
                extra_delay = max(0, SMOOTH_STEPS - ramp_distance) * RAMP_EXTRA_MS
                required_interval = MOVE_STEP_INTERVAL_MS + extra_delay
                if time.ticks_diff(now, last_move_step) >= required_interval:
                    direction = 1 if target > current else -1
                    command_axis(axis, current + direction)
                    move_step_index += 1
                    last_move_step = now

    time.sleep_ms(2)
