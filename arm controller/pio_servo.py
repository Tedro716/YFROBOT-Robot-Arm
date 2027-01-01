from rp2 import PIO, StateMachine, asm_pio
from machine import Pin


# The original controller uses an 800 kHz PIO clock and a 4000-count
# frame. Each count takes approximately four PIO cycles, giving a
# nominal 20 ms servo frame (about 50 Hz).
PIO_FREQUENCY = 800_000
FRAME_COUNTS = 4000

# Preserve the original pulse-width calibration:
# 0.5 ms -> 3900, 2.5 ms -> 3500.
MIN_PULSE_MS = 0.5
MAX_PULSE_MS = 2.5
MIN_PIO_COUNT = 3500
MAX_PIO_COUNT = 3900


@asm_pio(set_init=PIO.OUT_LOW)
def servo_ctrl():
    # At the start of each frame, try to read a new pulse value.
    # If the TX FIFO is empty, non-blocking PULL copies X into OSR.
    # X is loaded with the previous Y value first, so the last pulse
    # setting is retained without stopping the state machine.
    mov(osr, y)
    mov(x, y)
    pull(noblock)
    mov(y, osr)

    # Restore the frame counter and generate the pulse.
    mov(x, isr)
    set(pins, 1)

    label("frame_loop")
    jmp(not_x, "frame_done")
    jmp(x_not_y, "pulse_still_high")
    set(pins, 0)

    label("pulse_still_high")
    jmp(x_dec, "continue")

    label("continue")
    jmp("frame_loop")

    label("frame_done")
    nop()[3]


class PIO_SERVO:
    def __init__(self, sm_id, pin):
        self._sm = StateMachine(
            sm_id,
            servo_ctrl,
            freq=PIO_FREQUENCY,
            set_base=Pin(pin)
        )

        # Start at the center pulse (1.5 ms), using the same calibration
        # as the original driver. Load the fixed frame count into ISR.
        self._current_count = self._ms_to_count(1.5)
        self._sm.put(self._current_count)
        self._sm.exec("pull()")
        self._sm.exec("mov(y, osr)")

        self._sm.put(FRAME_COUNTS)
        self._sm.exec("pull()")
        self._sm.exec("mov(isr, osr)")

        self._sm.active(1)

    @staticmethod
    def _ms_to_count(ms):
        if ms < MIN_PULSE_MS:
            ms = MIN_PULSE_MS
        elif ms > MAX_PULSE_MS:
            ms = MAX_PULSE_MS

        # This is deliberately the original mapping, not a new calibration.
        return int(3900 - (ms - 0.5) * 200)

    def set(self, pio_cycle):
        # Do not stop/restart the state machine. The new value is picked
        # up at the next frame boundary, keeping the PWM signal continuous.
        if pio_cycle < MIN_PIO_COUNT:
            pio_cycle = MIN_PIO_COUNT
        elif pio_cycle > MAX_PIO_COUNT:
            pio_cycle = MAX_PIO_COUNT

        self._current_count = int(pio_cycle)
        self._sm.put(self._current_count)

    def set_ms(self, ms):
        self.set(self._ms_to_count(ms))

    def set_angle(self, angle):
        if angle < -90.0:
            angle = -90.0
        elif angle > 90.0:
            angle = 90.0

        # Keep the original angle-to-pulse mapping exactly.
        ms = (angle + 90.0) / 90.0 + 0.5
        self.set_ms(ms)
