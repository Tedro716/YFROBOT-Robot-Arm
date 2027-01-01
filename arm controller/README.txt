6-DOF Robotic Arm - Synchronized / Sequential Position Movement

CONTENTS
- arm_gui.py: Windows Tkinter GUI
- pico_controller.py: MicroPython controller for the Raspberry Pi Pico

INSTALLATION
1. Close the Windows GUI and disconnect the Pico serial connection.
2. Back up your current arm_gui.py and the Pico's current main.py.
3. Replace the Windows arm_gui.py with the included arm_gui.py.
4. Open Thonny and copy pico_controller.py to the Raspberry Pi Pico.
5. Save the Pico file as main.py (replace the old main.py).
6. Keep arm_6axis.py and pio_servo.py on the Pico alongside main.py.
7. Restart the Pico, close Thonny's serial connection, then launch the GUI.

NEW POSITION-MOVEMENT OPTIONS
- Checked: all six joints use synchronized interpolation and finish on the same controller step.
- Unchecked: joints move one at a time.
- In sequential mode, select a servo in the order list and use Move up / Move down.
  The top servo moves first; the bottom servo moves last.
- These settings apply to saved-position recall and sequence playback.
- Manual arrow jogging is unchanged.

The controller also accepts the previous MOVE,<six offsets> serial command for compatibility;
it interprets that legacy command as synchronized movement.

TESTING
Test with the arm clear of obstacles, at a low speed, and with a hand near STOP / Escape.
The position values are commanded offsets, not physical feedback from servo sensors.
In synchronized mode, target updates for all joints are issued in the same control
cycle; individual servo channels are still written one after another by the existing
arm_6axis interface.
