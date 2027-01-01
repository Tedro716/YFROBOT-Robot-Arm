go to RELEASES, to download the latest version


# YFROBOT Advanced Robotic Arm Controller
(MakerFabs.com)
Source: https://www.makerfabs.com/raspberry-pi-pico-6-dof-robot-arm.html

A custom Windows GUI controller for the Makerfabs YFROBOT 6-DOF robotic arm, featuring individual servo control, position saving, and advanced programmable movement sequences.

This project expands the original Makerfabs control software with a more versatile graphical interface and sequence-building system.

## Features

- **6 Independent Servo Controls:** Control the base, shoulder, elbow, two wrist axes, and gripper.
- **Position Saving:** Save and recall up to 100 different arm positions.
- **Advanced Sequence Builder:** Create, edit, save, and replay complete movement sequences.
- **Sequence Timeline:** Organize movements and play individual steps.
- **Repeat Movements:** Repeat selected ranges of steps within a sequence.
- **Movement Customization:** Adjust movement speed, smoothness, and servo execution order.
- **Simultaneous or Sequential Movement:** Choose how the servos execute saved positions.
- **Persistent Sequences:** Save complete sequences for future use.

## Hardware Requirements

- Makerfabs YFROBOT 6-DOF Robotic Arm.
- Raspberry Pi Pico.
- Makerfabs Pico Servo Driver 1.2.
- Six compatible servos installed in the robotic arm.
- 5V DC / 6A servo power supply.
- USB cable for connecting the Pico to your computer.
- Windows PC.

## Software Requirements

- Windows 10 or Windows 11.
- Python 3 installed.
- Thonny IDE.
- Raspberry Pi Pico MicroPython firmware.
- Python package: `pyserial`.

## Installation

### 1. Extract the Project

Locate the included archive:

`arm controller.rar`

Right-click the archive and extract it to your Desktop.

You should now have access to the project files, including `arm_gui.py`.

### 2. Install Python

Install Python for Windows if you do not already have it.

During installation, make sure Python is added to your system PATH.

Verify the installation by opening Command Prompt and entering:

```bash
python --version
```

### 3. Install Required Python Package

Open Command Prompt and run:

```bash
py -m pip install pyserial
```

This installs the serial communication library required for the Windows GUI to communicate with the Raspberry Pi Pico.

### 4. Configure the Raspberry Pi Pico

The Pico must be running MicroPython.

1. Install Thonny IDE.
2. Connect your Raspberry Pi Pico to your computer.
3. Install the appropriate Raspberry Pi Pico MicroPython firmware if it has not already been installed.
4. Open Thonny.
5. Select **MicroPython (Raspberry Pi Pico)** as the interpreter.
6. Upload the following files to the Pico:

   - `arm_6axis.py`
   - `pio_servo.py`
   - `pico_controller.py`

7. Rename `pico_controller.py` to `main.py` when saving it directly onto the Pico.

The Pico should now contain:

```text
Raspberry Pi Pico/
├── main.py
├── arm_6axis.py
└── pio_servo.py
```

The Pico automatically executes `main.py` when it starts.

### 5. Start the Controller

1. Disconnect or restart the Pico after uploading its files.
2. Close Thonny so it does not occupy the Pico's serial connection.
3. Navigate to the extracted project folder on your Desktop.
4. Right-click `arm_gui.py`.
5. Select **Run with Python**.

The graphical controller should now open.

### 6. Connect to the Robotic Arm

1. Make sure the Pico is connected to your computer through USB.
2. Make sure the servo power supply and controller board are properly connected.
3. Find the Pico's assigned COM port in the GUI.
4. Select the correct COM port.
5. Click **Connect**.

The controller communicates with the Pico using a serial connection at **115200 baud**.

Once connected, you can begin controlling the robotic arm.

## Project Files

| File | Purpose |
|---|---|
| `arm_gui.py` | Main Windows graphical interface |
| `pico_controller.py` | MicroPython controller running on the Pico |
| `arm_6axis.py` | Robotic arm movement functions |
| `pio_servo.py` | Servo control and PIO communication |
| `arm_positions.txt` | Saved arm positions and associated data |

*Some files may be generated automatically as the application is used.*

## Important Notes

- The Pico must have all three required MicroPython files installed.
- Close Thonny before connecting through the Windows GUI.
- Always verify the correct COM port before connecting.
- Keep the robotic arm's movement area clear.
- Test new positions and sequences carefully to avoid mechanical collisions.
- Ensure the servo power supply is connected correctly before operating the arm.

## Credits

**Hardware:** [Makerfabs YFROBOT 6-DOF Robotic Arm](https://www.makerfabs.com/raspberry-pi-pico-6-dof-robot-arm.html)

**Original Makerfabs Software:** [PICO Mechanical Hand Driver](https://github.com/Makerfabs/PICO_Mechanical_Hand_Driver)

This is an independent software project developed for the Makerfabs YFROBOT robotic arm. It is not an official Makerfabs software release.

Developed as an extension of the original Makerfabs hardware and software ecosystem.
