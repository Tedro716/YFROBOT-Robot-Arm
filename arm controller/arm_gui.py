# arm_gui.py - Full-screen Windows GUI for the Raspberry Pi Pico arm
# Install once on Windows: py -m pip install pyserial

import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from pathlib import Path
import json
import traceback
import serial
from serial.tools import list_ports

BAUD_RATE = 115200
SERVO_COUNT = 6
POSITION_FILE = Path(__file__).with_name("arm_positions.txt")
SEQUENCE_FILE = Path(__file__).with_name("arm_sequences.json")
BACKUP_FILE = Path(__file__).with_name("arm_positions_backup.txt")

SERVO_NAMES = ["Base", "Shoulder", "Elbow", "Wrist 1", "Wrist 2", "Gripper"]


class ArmGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("6-DOF Robotic Arm Controller")
        self.root.configure(padx=12, pady=10)
        self.root.minsize(640, 420)
        # Never open larger than the screen; scrollbars cover anything hidden.
        width = min(1360, self.root.winfo_screenwidth() - 40)
        height = min(820, self.root.winfo_screenheight() - 90)
        self.root.geometry("{}x{}".format(width, height))

        self.connection = None
        self.positions = [0] * SERVO_COUNT
        self.saved = {}
        self.selected_servo = tk.IntVar(value=1)
        self.selected_slot = tk.StringVar(value="1")
        # Safety default: require confirmation before recalling a saved pose.
        self.play_pose_without_prompt = tk.BooleanVar(value=False)
        self.slot_buttons = {}
        self.port_text = tk.StringVar()
        self.status_text = tk.StringVar(value="Disconnected")
        self.position_text = tk.StringVar(value="Commanded offsets: waiting for Pico")
        self.sequence = []
        self.sequence_playing = False
        self.sequence_index = 0
        self.current_move_kind = None
        self.last_status_request = 0
        self.jog_active = False
        self.synchronized_moves = tk.BooleanVar(value=True)
        self.servo_order = [1, 2, 3, 4, 5, 6]
        self.advanced_steps = []
        self.advanced_playing = False
        self.advanced_step_index = 0
        self.advanced_wait_id = None
        self.advanced_loop = None
        self.advanced_loop_remaining = 0
        self.saved_sequences = {}
        self.selected_saved_sequence = tk.StringVar(value="")
        self.advanced_step_mode = False
        self.jog_window = None

        self.load_positions()
        self.load_saved_sequences()
        self.build_ui()
        self.refresh_ports()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Escape>", lambda event: self.stop_all())
        self.root.after(100, self.read_serial)

        # Start at a compact, resizable size so controls fit on common displays.

    def make_scrollable_area(self, parent=None):
        """Return a frame that scrolls both ways inside its parent."""
        parent = parent or self.root
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)

        background = ttk.Style().lookup("TFrame", "background") or self.root.cget("bg")
        self.canvas = tk.Canvas(parent, highlightthickness=0, background=background)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        y_scroll = ttk.Scrollbar(parent, orient="vertical", command=self.canvas.yview)
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll = ttk.Scrollbar(parent, orient="horizontal", command=self.canvas.xview)
        x_scroll.grid(row=1, column=0, sticky="ew")
        self.canvas.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)

        self.content = ttk.Frame(self.canvas)
        self.content_window = self.canvas.create_window((0, 0), window=self.content, anchor="nw")
        self.content.bind("<Configure>", self.resize_scroll_area)
        self.canvas.bind("<Configure>", self.resize_scroll_area)
        self.root.bind_all("<MouseWheel>", self.on_mousewheel)
        self.root.bind_all("<Shift-MouseWheel>", self.on_shift_mousewheel)
        return self.content

    def resize_scroll_area(self, event=None):
        # Fill the window when there is room, otherwise keep full size and scroll.
        width = max(self.canvas.winfo_width(), self.content.winfo_reqwidth())
        height = max(self.canvas.winfo_height(), self.content.winfo_reqheight())
        self.canvas.itemconfigure(self.content_window, width=width, height=height)
        self.canvas.configure(scrollregion=(0, 0, width, height))

    def wheel_belongs_to_widget(self, widget):
        # Lists and drop-downs handle the mouse wheel themselves.
        return not isinstance(widget, tk.Misc) or widget.winfo_class() in ("Listbox", "TCombobox")

    def _active_scroll_area(self):
        """Return the scroll area belonging to the currently selected tab."""
        if (hasattr(self, "advanced_tab") and hasattr(self, "advanced_canvas")
                and self.notebook.select() == str(self.advanced_tab)):
            return self.advanced_canvas, self.advanced_body
        return self.canvas, self.content

    def on_mousewheel(self, event):
        if not self.wheel_belongs_to_widget(event.widget):
            canvas, content = self._active_scroll_area()
            if content.winfo_reqheight() > canvas.winfo_height():
                canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def on_shift_mousewheel(self, event):
        if not self.wheel_belongs_to_widget(event.widget):
            canvas, content = self._active_scroll_area()
            if content.winfo_reqwidth() > canvas.winfo_width():
                canvas.xview_scroll(-1 if event.delta > 0 else 1, "units")

    def build_ui(self):
        self.notebook = ttk.Notebook(self.root)
        self.notebook.grid(row=0, column=0, sticky="nsew")
        self.root.rowconfigure(0, weight=1)
        self.root.columnconfigure(0, weight=1)
        basic_tab = ttk.Frame(self.notebook)
        self.notebook.add(basic_tab, text="Main Controls")
        page = self.make_scrollable_area(basic_tab)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(2, weight=1)

        header = ttk.Frame(page)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text="6-DOF ROBOTIC ARM", font=("Segoe UI", 18, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Button(header, text="❔ Help / How to use", command=self.open_help_window).grid(
            row=0, column=1, padx=(8, 12), sticky="e")
        ttk.Label(header, textvariable=self.status_text, font=("Segoe UI", 10, "bold")).grid(row=0, column=2, sticky="e")

        connection = ttk.LabelFrame(page, text="USB connection", padding=8)
        connection.grid(row=0, column=1, sticky="e", padx=(10, 0), pady=(0, 8))
        self.port_box = ttk.Combobox(connection, textvariable=self.port_text, state="readonly", width=12)
        self.port_box.grid(row=0, column=0, padx=3)
        ttk.Button(connection, text="Refresh", command=self.refresh_ports).grid(row=0, column=1, padx=3)
        self.connect_button = ttk.Button(connection, text="Connect", command=self.toggle_connection)
        self.connect_button.grid(row=0, column=2, padx=3)

        quickstart = ttk.LabelFrame(page, text="Getting started — follow these steps in order", padding=8)
        quickstart.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ttk.Label(
            quickstart,
            text=("1. Connect the Pico  →  2. Select a joint and gently test the arrows  →  "
                  "3. Save a pose  →  4. Add poses to a sequence  →  5. Preview, then Play."),
            wraplength=1100, justify="left"
        ).pack(anchor="w")
        ttk.Label(
            quickstart,
            text="Safety: keep the arm clear, start slowly, and use STOP if movement is unexpected. "
                 "The software cannot detect obstacles or physical joint position.",
            wraplength=1100, justify="left", foreground="#9a4b00"
        ).pack(anchor="w", pady=(4, 0))

        main = ttk.Frame(page)
        main.grid(row=2, column=0, columnspan=2, sticky="nsew")
        main.columnconfigure(0, weight=1, minsize=235)
        main.columnconfigure(1, weight=1, minsize=260)
        main.columnconfigure(2, weight=2, minsize=430)
        main.rowconfigure(0, weight=1)

        # Left: joint selection and live commanded positions.
        joints = ttk.LabelFrame(main, text="1. Choose a joint", padding=7)
        joints.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        joints.columnconfigure(0, weight=1)
        ttk.Label(joints, text="Choose which joint the arrow buttons will move:").grid(row=0, column=0, sticky="w", pady=(0, 5))
        for i, name in enumerate(SERVO_NAMES, start=1):
            ttk.Radiobutton(
                joints, text="Servo {} — {}".format(i, name),
                value=i, variable=self.selected_servo
            ).grid(row=i, column=0, sticky="w", pady=4)

        ttk.Separator(joints).grid(row=7, column=0, sticky="ew", pady=10)
        ttk.Label(joints, text="Commanded position offsets").grid(row=8, column=0, sticky="w")
        self.position_labels = []
        for i, name in enumerate(SERVO_NAMES):
            line = ttk.Frame(joints)
            line.grid(row=9 + i, column=0, sticky="ew", pady=3)
            line.columnconfigure(1, weight=1)
            ttk.Label(line, text="{}: {}".format(i + 1, name), width=19).grid(row=0, column=0, sticky="w")
            value = ttk.Label(line, text="0°", width=7, anchor="e")
            value.grid(row=0, column=1, sticky="e")
            self.position_labels.append(value)

        # Center: arrows intentionally placed on the right half of this panel.
        center = ttk.Frame(main)
        center.grid(row=0, column=1, sticky="nsew", padx=8)
        center.columnconfigure(0, weight=1)
        center.rowconfigure(1, weight=1)

        movement = ttk.LabelFrame(center, text="2. Move one joint manually", padding=8)
        movement.grid(row=0, column=0, sticky="ew")
        movement.columnconfigure(0, weight=1)
        ttk.Label(
            movement,
            text="Choose a joint on the left. Press and hold an arrow to move it; release to stop.",
            wraplength=320, justify="left"
        ).grid(row=0, column=0, sticky="w", pady=(0, 4))

        move_area = ttk.Frame(movement)
        move_area.grid(row=1, column=0, sticky="nsew")
        move_area.columnconfigure(0, weight=1)
        move_area.columnconfigure(1, weight=1)
        arrow_pad = ttk.Frame(move_area)
        arrow_pad.grid(row=0, column=1, sticky="n", padx=(20, 5))
        self.make_hold_button(arrow_pad, "▲", 0, 1, 1)
        self.make_hold_button(arrow_pad, "◀", 1, 0, -1)
        ttk.Label(arrow_pad, text="JOG", width=8, anchor="center").grid(row=1, column=1, padx=8, pady=6)
        self.make_hold_button(arrow_pad, "▶", 1, 2, 1)
        self.make_hold_button(arrow_pad, "▼", 2, 1, -1)

        ttk.Button(movement, text="STOP ALL MOVEMENT  (Esc)", command=self.stop_all).grid(
            row=2, column=0, sticky="ew", pady=(6, 0)
        )

        # Right: saved positions and sequence playback.
        memory = ttk.LabelFrame(main, text="3. Save poses and build a sequence", padding=8)
        memory.grid(row=0, column=2, sticky="nsew", padx=(8, 0))
        memory.columnconfigure(0, weight=1)

        ttk.Label(
            memory,
            text="A slot stores the current six-joint pose. A check mark means the slot is saved."
        ).grid(row=0, column=0, sticky="w")
        self.slot_notebook = ttk.Notebook(memory)
        self.slot_notebook.grid(row=1, column=0, sticky="ew", pady=5)
        for page_number in range(4):
            first_slot = page_number * 25 + 1
            last_slot = first_slot + 24
            slots = ttk.Frame(self.slot_notebook, padding=4)
            self.slot_notebook.add(
                slots, text="{}–{}".format(first_slot, last_slot))
            for slot in range(first_slot, last_slot + 1):
                button = ttk.Button(
                    slots, text=str(slot), width=5,
                    command=lambda s=slot: self.select_slot(s)
                )
                button.grid(row=(slot - first_slot) // 5,
                            column=(slot - first_slot) % 5,
                            padx=2, pady=2, sticky="ew")
                self.slot_buttons[slot] = button
            for column in range(5):
                slots.columnconfigure(column, weight=1)

        slot_buttons = ttk.Frame(memory)
        slot_buttons.grid(row=2, column=0, sticky="ew", pady=(3, 7))
        ttk.Label(slot_buttons, text="Selected slot:").pack(side="left", padx=(0, 4))
        self.slot_selector = ttk.Combobox(
            slot_buttons, textvariable=self.selected_slot,
            values=[str(slot) for slot in range(1, 101)],
            state="readonly", width=4
        )
        self.slot_selector.pack(side="left", padx=(0, 6))
        self.slot_selector.bind(
            "<<ComboboxSelected>>",
            lambda event: self.select_slot(int(self.selected_slot.get()))
        )
        ttk.Button(slot_buttons, text="Save pose", command=self.save_slot).pack(side="left", padx=2)
        ttk.Button(slot_buttons, text="Move to pose", command=self.recall_slot).pack(side="left", padx=2)
        ttk.Button(slot_buttons, text="Delete pose", command=self.delete_slot).pack(side="left", padx=2)
        ttk.Button(slot_buttons, text="Add as sequence step", command=self.add_to_sequence).pack(side="left", padx=2)
        ttk.Checkbutton(
            memory,
            text="Play selected pose without confirmation (unchecked = ask first)",
            variable=self.play_pose_without_prompt
        ).grid(row=3, column=0, sticky="w", pady=(0, 6))

        ttk.Button(memory, text="Delete Poses", command=self.delete_all_poses).grid(
            row=4, column=0, sticky="ew", pady=(0, 8))

        movement_options = ttk.LabelFrame(memory, text="How should the arm move between poses?", padding=8)
        movement_options.grid(row=5, column=0, sticky="ew", pady=(0, 8))
        ttk.Checkbutton(
            movement_options,
            text="Move all six servos together (uncheck for one at a time)",
            variable=self.synchronized_moves
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 5))
        ttk.Label(
            movement_options,
            text="Sequential order (top moves first):"
        ).grid(row=1, column=0, sticky="w")
        self.servo_order_list = tk.Listbox(
            movement_options, height=6, width=25, exportselection=False
        )
        self.servo_order_list.grid(row=2, column=0, rowspan=2, sticky="w", padx=(0, 8))
        order_buttons = ttk.Frame(movement_options)
        order_buttons.grid(row=2, column=1, sticky="n")
        ttk.Button(
            order_buttons, text="Move up",
            command=lambda: self.move_servo_order(-1)
        ).pack(fill="x", pady=3)
        ttk.Button(
            order_buttons, text="Move down",
            command=lambda: self.move_servo_order(1)
        ).pack(fill="x", pady=3)
        ttk.Label(
            movement_options,
            text="The custom order applies when the checkbox is off.\n"
                 "Together mode starts all joints in the same movement cycle.",
            wraplength=220, justify="left"
        ).grid(row=2, column=2, sticky="nw", padx=8)
        self.refresh_servo_order_display()

        seq = ttk.LabelFrame(center, text="4. Sequence steps — play from top to bottom", padding=8)
        seq.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        seq.columnconfigure(0, weight=1)
        seq.rowconfigure(2, weight=1)
        self.sequence_list = tk.Listbox(seq, height=5, exportselection=False)
        self.sequence_list.grid(row=0, column=0, rowspan=3, sticky="nsew", padx=(0, 8))
        seq_buttons = ttk.Frame(seq)
        seq_buttons.grid(row=0, column=1, sticky="ns")
        seq_buttons.columnconfigure(0, weight=1)
        ttk.Button(seq_buttons, text="Remove", command=self.remove_from_sequence).pack(fill="x", pady=2)
        ttk.Button(seq_buttons, text="Move ↑", command=lambda: self.move_sequence_item(-1)).pack(fill="x", pady=2)
        ttk.Button(seq_buttons, text="Move ↓", command=lambda: self.move_sequence_item(1)).pack(fill="x", pady=2)
        ttk.Button(seq_buttons, text="Clear all", command=self.clear_sequence).pack(fill="x", pady=2)
        playback = ttk.Frame(seq)
        playback.grid(row=1, column=1, sticky="ew", pady=(5, 0))
        ttk.Button(playback, text="▶ PLAY", command=self.play_sequence).pack(fill="x", pady=2)
        ttk.Button(playback, text="STOP", command=self.stop_all).pack(fill="x", pady=2)

        footer = ttk.LabelFrame(page, text="5. Movement speed and smoothness", padding=7)
        footer.grid(row=3, column=0, columnspan=3, sticky="nsew", pady=(8, 0))
        footer.columnconfigure(0, weight=1)
        footer.columnconfigure(1, weight=1)

        self.speed_value = tk.IntVar(value=5)
        self.smoothness_value = tk.IntVar(value=8)
        self.speed_text = tk.StringVar(value="5 / 10")
        self.smoothness_text = tk.StringVar(value="8 ramp steps")

        ttk.Label(footer, text="Movement speed (1 = slowest, 10 = fastest)").grid(row=0, column=0, sticky="w")
        ttk.Scale(
            footer, from_=1, to=10, orient="horizontal", variable=self.speed_value,
            command=self.update_motion_labels
        ).grid(row=1, column=0, sticky="ew", padx=(0, 18), pady=4)
        ttk.Label(footer, textvariable=self.speed_text).grid(row=2, column=0, sticky="w")

        ttk.Label(footer, text="Ramp smoothness (higher = gentler starts and stops)").grid(row=0, column=1, sticky="w")
        ttk.Scale(
            footer, from_=0, to=20, orient="horizontal", variable=self.smoothness_value,
            command=self.update_motion_labels
        ).grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Label(footer, textvariable=self.smoothness_text).grid(row=2, column=1, sticky="w")

        ttk.Label(
            footer,
            text=("Positions are commanded offsets, not sensor readings. All six joints, including "
                  "Servo 2, use the same software range of -90° to +90° from center. "
                  "Ensure the arm has clearance before powering it."),
            wraplength=780, justify="left", foreground="#8a4b08"
        ).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))

        self.refresh_slot_display()
        ttk.Button(movement, text="Open separate manual-control window",
                   command=self.open_jog_window).grid(row=3, column=0, sticky="ew", pady=(5, 0))
        self.build_advanced_tab()


    def open_help_window(self):
        """Open a plain-language guide without blocking the main controls."""
        if getattr(self, "help_window", None) and self.help_window.winfo_exists():
            self.help_window.deiconify()
            self.help_window.lift()
            return

        win = tk.Toplevel(self.root)
        self.help_window = win
        win.title("Robotic Arm Controller — Help Guide")
        win.geometry("760x680")
        win.minsize(560, 460)
        outer = ttk.Frame(win, padding=12)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)
        ttk.Label(outer, text="How to use the robotic arm controller",
                  font=("Segoe UI", 16, "bold")).grid(row=0, column=0, sticky="w", pady=(0, 8))

        canvas = tk.Canvas(outer, highlightthickness=0)
        scrollbar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.grid(row=1, column=0, sticky="nsew")
        scrollbar.grid(row=1, column=1, sticky="ns")
        guide = ttk.Frame(canvas, padding=(2, 2, 12, 8))
        window_id = canvas.create_window((0, 0), window=guide, anchor="nw")
        guide.columnconfigure(0, weight=1)

        def resize_help(event=None):
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.itemconfigure(window_id, width=canvas.winfo_width())
        guide.bind("<Configure>", resize_help)
        canvas.bind("<Configure>", resize_help)

        sections = [
            ("1. Connect to the Pico",
             "Connect the Pico to the computer by USB. Choose its COM port, click Refresh if it is missing, "
             "then click Connect. The status at the top should show that the Pico is connected."),
            ("2. Choose a joint and jog it",
             "Select Base, Shoulder, Elbow, Wrist 1, Wrist 2, or Gripper. Press and hold an arrow to jog that "
             "joint; release to stop. The separate manual-control window can stay open while you use the other "
             "tab. The displayed angles are commanded offsets from software center, not measured physical angles."),
            ("3. Save a pose",
             "Select a memory slot (1–25), then click Save pose. A check mark means that slot contains a pose. "
             "Move to pose sends the arm toward that stored pose after confirmation. Delete pose removes it. "
             "Saved poses are stored in arm_positions.txt beside this program."),
            ("4. Build a basic sequence",
             "Select a saved slot and click Add as sequence step. Repeat for each pose. The list plays from top "
             "to bottom. Select a step and use Move up or Move down to change the order, or Remove to remove it. "
             "Clear all empties the sequence. PLAY starts after a confirmation."),
            ("5. Movement options",
             "Move all joints together starts the joints in the same movement cycle. If turned off, the arm "
             "approaches the pose one joint at a time using the order list. Speed controls how quickly movement "
             "commands are issued. Higher smoothness uses more ramp steps for gentler starts and stops. Begin slowly."),
            ("6. Advanced Sequence Builder",
             "The timeline shows one row for each basic sequence step. Drag a row to reorder it. Select a row and "
             "use Insert selected slot, Duplicate step, Edit delay / speed / smoothness, or Delete step. Right-click a row to change its smoothness. Delay is the pause "
             "after that pose is reached. Speed is set per step. Preview shows the plan without moving the arm."),
            ("7. Repeat a section",
             "Enter the first and last step numbers and the total number of times to run that range, then click "
             "Apply loop to playback. Check the step numbers in Preview before playing. Avoid combining loops "
             "with backward conditional jumps unless you understand the resulting path."),
            ("8. Save and replay a complete sequence",
              "In the Advanced Sequence Builder, use Save current sequence to store the entire timeline, "
              "including step order, pauses, speeds, conditional jumps, and the repeat range. Choose a saved "
              "sequence and click Load selected to edit it, or Play selected to load and run it. Saved sequences "
              "are kept in arm_sequences.json beside the GUI. Its poses are saved with it, and loading it replaces all pose slots with them. "
              "The previous slots are copied to arm_positions_backup.txt."),
            ("9. Conditional jump",
             "Select a timeline step, enter a destination step and a Gripper threshold, then click Set branch on "
             "selected step. After that step finishes, the sequence jumps when the saved commanded Gripper offset "
             "is greater than or equal to the threshold. A destination of 0 means continue normally. This is not "
             "sensor feedback and cannot confirm the physical gripper position."),
            ("10. Play one step at a time",
             "Play next step only sends the next step. Wait for the movement to finish before clicking again. "
             "This is useful for checking a sequence gradually."),
            ("11. Stop and safety",
             "STOP ALL MOVEMENT (or Esc while the main window is active) sends the stop command and cancels "
             "sequence playback. Keep the physical power switch accessible. Software stop is not a substitute "
             "for cutting servo power if the arm behaves unexpectedly. Keep the workspace clear and test slowly. "
             "The software cannot detect collisions, hard stops, or servo strain."),
        ]
        for heading, body_text in sections:
            section = ttk.LabelFrame(guide, text=heading, padding=8)
            section.pack(fill="x", expand=True, pady=5)
            ttk.Label(section, text=body_text, wraplength=680, justify="left").pack(anchor="w")

        ttk.Button(outer, text="Close help", command=win.destroy).grid(
            row=2, column=0, sticky="e", pady=(8, 0))
        win.bind("<Escape>", lambda event: win.destroy())

    def build_advanced_tab(self):
        tab = ttk.Frame(self.notebook, padding=10)
        self.advanced_tab = tab
        self.notebook.add(tab, text="Advanced Sequence Builder")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(2, weight=1)
        ttk.Label(tab, text="Advanced sequence builder — optional tools", font=("Segoe UI", 16, "bold")).grid(
            row=0, column=0, sticky="w", pady=(0, 8))
        ttk.Label(
            tab, text="New to the controller? Start on Main Controls. These optional tools add pauses, "
                      "per-step speed, repeats, and conditional jumps.",
            wraplength=1000, justify="left"
        ).grid(row=1, column=0, sticky="w", pady=(0, 8))
        ttk.Button(tab, text="Open the help guide", command=self.open_help_window).grid(
            row=0, column=1, sticky="e", pady=(0, 8))
        # The advanced editor has its own vertical and horizontal scroll area.
        # Keep the title/help row visible while the complete editor scrolls below it.
        scroll_host = ttk.Frame(tab)
        scroll_host.grid(row=2, column=0, columnspan=2, sticky="nsew")
        scroll_host.columnconfigure(0, weight=1)
        scroll_host.rowconfigure(0, weight=1)
        self.advanced_canvas = tk.Canvas(scroll_host, highlightthickness=0,
                                         background=ttk.Style().lookup("TFrame", "background"))
        self.advanced_canvas.grid(row=0, column=0, sticky="nsew")
        advanced_ybar = ttk.Scrollbar(scroll_host, orient="vertical", command=self.advanced_canvas.yview)
        advanced_ybar.grid(row=0, column=1, sticky="ns")
        advanced_xbar = ttk.Scrollbar(scroll_host, orient="horizontal", command=self.advanced_canvas.xview)
        advanced_xbar.grid(row=1, column=0, sticky="ew")
        self.advanced_canvas.configure(yscrollcommand=advanced_ybar.set,
                                       xscrollcommand=advanced_xbar.set)
        body = ttk.Frame(self.advanced_canvas)
        self.advanced_body = body
        self.advanced_canvas_window = self.advanced_canvas.create_window((0, 0), window=body, anchor="nw")
        def update_advanced_scrollregion(event=None):
            requested_width = max(self.advanced_canvas.winfo_width(), body.winfo_reqwidth())
            self.advanced_canvas.itemconfigure(self.advanced_canvas_window, width=requested_width)
            self.advanced_canvas.configure(scrollregion=self.advanced_canvas.bbox("all"))
        body.bind("<Configure>", update_advanced_scrollregion)
        self.advanced_canvas.bind("<Configure>", update_advanced_scrollregion)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)
        editor = ttk.LabelFrame(body, text="Sequence timeline — drag a row to reorder steps", padding=8)
        editor.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        editor.columnconfigure(0, weight=1); editor.rowconfigure(0, weight=1)
        cols = ("step", "repeat", "slot", "delay", "speed", "smooth", "branch")
        self.advanced_tree = ttk.Treeview(editor, columns=cols, show="headings", height=14)
        for col, label, width in [("step","Step #",60),("repeat","Repeat range",105),
                                  ("slot","Pose slot",80),("delay","Pause after step (s)",130),
                                  ("speed","Speed (1–10)",100),("smooth","Smoothness (0–20)",125),("branch","If condition is true…",180)]:
            self.advanced_tree.heading(col, text=label)
            self.advanced_tree.column(col, width=width, anchor="center")
        self.advanced_tree.tag_configure("repeat_range", background="#e8f2ff")
        self.advanced_tree.tag_configure("repeat_start", background="#d5e8ff")
        self.advanced_tree.tag_configure("repeat_end", background="#d5e8ff")
        self.advanced_tree.tag_configure("current_step", background="#b8e6bd", foreground="#123b18")
        self.advanced_tree.grid(row=0, column=0, sticky="nsew")
        self.loop_status_text = tk.StringVar(value="No repeat range active")
        ttk.Label(editor, textvariable=self.loop_status_text, foreground="#175a9b").grid(
            row=1, column=0, sticky="w", pady=(4, 0))
        self.advanced_tree.bind("<ButtonPress-1>", self.timeline_drag_start)
        self.advanced_tree.bind("<B1-Motion>", self.timeline_drag_motion)
        self.advanced_tree.bind("<ButtonRelease-1>", self.timeline_drag_end)
        self.advanced_tree.bind("<ButtonPress-3>", self.timeline_right_click)
        self.advanced_tree.bind("<Double-1>", self.edit_advanced_step)
        controls = ttk.Frame(editor); controls.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        for label, command in [("Insert selected slot", self.insert_advanced_position),
                               ("Duplicate step", self.duplicate_advanced_step),
                               ("Edit delay / speed / smoothness", self.edit_advanced_step),
                               ("Delete step", self.delete_advanced_step)]:
            ttk.Button(controls, text=label, command=command).pack(side="left", padx=2)
        ttk.Button(controls, text="Delete Poses", command=self.delete_all_poses).pack(side="right", padx=2)
        right = ttk.Frame(body); right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        loop = ttk.LabelFrame(right, text="Repeat a range of steps", padding=8)
        loop.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.loop_start = tk.IntVar(value=1); self.loop_end = tk.IntVar(value=1)
        self.loop_count = tk.IntVar(value=2)
        row = ttk.Frame(loop); row.pack(fill="x")
        ttk.Label(row,text="From step").pack(side="left"); ttk.Spinbox(row,from_=1,to=999,width=5,textvariable=self.loop_start).pack(side="left",padx=3)
        ttk.Label(row,text="To").pack(side="left"); ttk.Spinbox(row,from_=1,to=999,width=5,textvariable=self.loop_end).pack(side="left",padx=3)
        ttk.Label(row,text="Repeats").pack(side="left"); ttk.Spinbox(row,from_=1,to=99,width=5,textvariable=self.loop_count).pack(side="left",padx=3)
        ttk.Button(loop,text="Apply loop to playback",command=self.apply_advanced_loop).pack(fill="x",pady=(6,0))
        ttk.Button(loop,text="Remove repeat range",command=self.clear_advanced_loop).pack(fill="x",pady=(4,0))
        branch = ttk.LabelFrame(right, text="Optional conditional jump", padding=8)
        branch.grid(row=1,column=0,sticky="ew",pady=(0,8))
        ttk.Label(
            branch,
            text="After this step, jump to another step if the commanded Gripper offset is at or above the "
                 "threshold. This is a saved command value, not physical sensor feedback.",
            wraplength=330, justify="left"
        ).pack(anchor="w")
        self.branch_target=tk.IntVar(value=0); self.branch_threshold=tk.IntVar(value=0)
        br=ttk.Frame(branch); br.pack(fill="x",pady=4)
        ttk.Label(br,text="Jump to step").pack(side="left")
        ttk.Spinbox(br,from_=0,to=999,width=5,textvariable=self.branch_target).pack(side="left",padx=4)
        ttk.Label(br,text="when Gripper ≥").pack(side="left")
        ttk.Spinbox(br,from_=-90,to=90,width=5,textvariable=self.branch_threshold).pack(side="left",padx=4)
        ttk.Button(branch,text="Set branch on selected step",command=self.set_advanced_branch).pack(fill="x")
        playback=ttk.LabelFrame(right,text="Advanced playback",padding=8)
        playback.grid(row=2,column=0,sticky="ew",pady=(0,8))
        ttk.Button(playback,text="▶ Play advanced sequence",command=self.play_advanced_sequence).pack(fill="x",pady=2)
        ttk.Button(playback,text="Play next step only",command=self.advance_one_step).pack(fill="x",pady=2)
        ttk.Button(playback,text="Stop playback",command=self.stop_advanced_sequence).pack(fill="x",pady=2)
        ttk.Button(playback,text="Preview steps (no movement)",command=self.preview_advanced_sequence).pack(fill="x",pady=2)

        library = ttk.LabelFrame(right, text="Saved complete sequences", padding=8)
        library.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(library, text="Save the whole timeline and its poses. Loading a saved sequence replaces ALL pose slots with its poses.",
                  wraplength=330, justify="left").pack(anchor="w")
        self.saved_sequence_box = ttk.Combobox(
            library, textvariable=self.selected_saved_sequence, state="readonly", width=34)
        self.saved_sequence_box.pack(fill="x", pady=5)
        library_buttons = ttk.Frame(library)
        library_buttons.pack(fill="x")
        ttk.Button(library_buttons, text="Save current sequence…",
                   command=self.save_advanced_sequence).pack(fill="x", pady=2)
        ttk.Button(library_buttons, text="Load selected",
                   command=self.load_selected_advanced_sequence).pack(fill="x", pady=2)
        ttk.Button(library_buttons, text="▶ Play selected",
                   command=self.play_selected_advanced_sequence).pack(fill="x", pady=2)
        ttk.Button(library_buttons, text="Rename / Delete…",
                   command=self.manage_saved_advanced_sequence).pack(fill="x", pady=2)

        self.advanced_status=tk.StringVar(value="Ready")
        ttk.Label(right,textvariable=self.advanced_status,wraplength=340).grid(row=4,column=0,sticky="ew")
        self.refresh_saved_sequence_choices()
        self.refresh_advanced_tree()

    def slider_smoothness(self):
        """Current value of the Main Controls smoothness slider."""
        if not hasattr(self, "smoothness_value"):
            return 8
        return max(0, min(20, int(self.smoothness_value.get())))

    def step_smoothness(self, meta):
        return max(0, min(20, int(meta.get("smooth", self.slider_smoothness()))))

    def refresh_advanced_tree(self):
        if not hasattr(self, "advanced_tree"):
            return
        self.advanced_tree.delete(*self.advanced_tree.get_children())
        while len(self.advanced_steps) < len(self.sequence):
            self.advanced_steps.append({"delay": 0.0, "speed": 5, "smooth": self.slider_smoothness(),
                                        "branch_to": 0, "branch_if_gripper_ge": None})
        self.advanced_steps = self.advanced_steps[:len(self.sequence)]
        loop = self.advanced_loop
        for i, (slot, meta) in enumerate(zip(self.sequence, self.advanced_steps), 1):
            branch = ("→ step {}".format(meta["branch_to"]) if meta.get("branch_to") else "Continue")
            repeat_text = ""
            tags = ()
            if loop and loop[0] <= i - 1 <= loop[1]:
                if i - 1 == loop[0]:
                    repeat_text = "↻ START ×{}".format(loop[2])
                    tags = ("repeat_start",)
                elif i - 1 == loop[1]:
                    repeat_text = "↻ END ×{}".format(loop[2])
                    tags = ("repeat_end",)
                else:
                    repeat_text = "↻ ×{}".format(loop[2])
                    tags = ("repeat_range",)
            if self.advanced_playing and i - 1 == self.advanced_step_index:
                tags = tags + ("current_step",)
            self.advanced_tree.insert(
                "", "end", iid=str(i - 1),
                values=(i, repeat_text, slot, "{:.1f}".format(meta["delay"]), meta["speed"], meta["smooth"], branch),
                tags=tags
            )
        if hasattr(self, "loop_status_text"):
            if loop:
                self.loop_status_text.set(
                    "↻ REPEAT ACTIVE: steps {}–{} · {} total passes".format(
                        loop[0] + 1, loop[1] + 1, loop[2]))
            else:
                self.loop_status_text.set("No repeat range active")

    def timeline_drag_start(self,event):
        if self.advanced_playing:
            self._drag_row = None
            return
        row = self.advanced_tree.identify_row(event.y)
        if not row:
            self._drag_row = None
            return
        self._drag_row = row
        self._drag_origin = (event.x_root, event.y_root)
        values = self.advanced_tree.item(row, "values")
        self._drag_text = "Step {}  ·  Pose {}  ·  Pause {}s  ·  Speed {}  ·  Smooth {}".format(
            values[0], values[2], values[3], values[4], values[5])
        self._drag_ghost = None

    def timeline_drag_motion(self,event):
        if not getattr(self, "_drag_row", None):
            return
        if not getattr(self, "_drag_ghost", None):
            ghost = tk.Toplevel(self.root)
            ghost.overrideredirect(True)
            ghost.attributes("-topmost", True)
            label = tk.Label(
                ghost, text=self._drag_text, padx=12, pady=7,
                bg="#fff2c6", fg="#202020", relief="solid", bd=1,
                font=("Segoe UI", 10, "bold")
            )
            label.pack()
            self._drag_ghost = ghost
        self._drag_ghost.geometry("+{}+{}".format(event.x_root + 14, event.y_root + 12))
        target = self.advanced_tree.identify_row(event.y)
        if target:
            self.advanced_tree.selection_set(target)

    def timeline_drag_end(self,event):
        ghost = getattr(self, "_drag_ghost", None)
        if ghost:
            ghost.destroy()
            self._drag_ghost = None
        row = getattr(self, "_drag_row", None)
        if not row:
            return
        target = self.advanced_tree.identify_row(event.y)
        try:
            old = int(row)
            new = int(target)
        except (TypeError, ValueError):
            self._drag_row = None
            return
        self._drag_row = None
        if old == new or not (0 <= old < len(self.sequence) and 0 <= new < len(self.sequence)):
            return
        self.sequence.insert(new, self.sequence.pop(old))
        self.advanced_steps.insert(new, self.advanced_steps.pop(old))
        self.refresh_sequence_display()
        self.refresh_advanced_tree()
        self.advanced_tree.selection_set(str(new))
        self.advanced_tree.see(str(new))

    def timeline_right_click(self,event):
        if self.advanced_playing:
            return
        row = self.advanced_tree.identify_row(event.y)
        column = self.advanced_tree.identify_column(event.x)
        if not row:
            return
        self.advanced_tree.selection_set(row)
        index = int(row)
        # Treeview columns: #1 step, #2 repeat marker, #3 slot, #4 delay, #5 speed, #6 smoothness, #7 branch.
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="▶ Play this pose now", command=lambda i=index: self.play_timeline_pose(i))
        menu.add_separator()
        if column == "#4":
            menu.add_command(
                label="Change pause after this step…",
                command=lambda i=index: self.edit_advanced_value(i, "delay")
            )
            menu.add_command(
                label="Set pause to 0 seconds",
                command=lambda i=index: self.set_advanced_value(i, "delay", 0.0)
            )
        elif column == "#5":
            menu.add_command(
                label="Change movement speed…",
                command=lambda i=index: self.edit_advanced_value(i, "speed")
            )
            menu.add_command(
                label="Set speed to 5 (medium)",
                command=lambda i=index: self.set_advanced_value(i, "speed", 5)
            )
        elif column != "#6":
            menu.add_command(label="Edit this step…", command=self.edit_advanced_step)
        menu.add_command(
            label="Change smoothness level…",
            command=lambda i=index: self.edit_step_smoothness(i)
        )
        menu.tk_popup(event.x_root, event.y_root)

    def play_timeline_pose(self, index):
        """Move to the pose belonging to one selected advanced-timeline row."""
        if self.advanced_playing or self.sequence_playing:
            messagebox.showinfo("Playback active", "Stop the current sequence before playing one timeline pose.")
            return
        if not self.connection or not self.connection.is_open:
            messagebox.showwarning("Not connected", "Connect to the Pico first.")
            return
        if not 0 <= index < len(self.sequence):
            return
        slot = self.sequence[index]
        if slot not in self.saved or not self.valid_position(self.saved[slot]):
            messagebox.showerror("Pose unavailable", "The pose slot for this timeline step is missing or invalid.")
            return
        speed = max(1, min(10, int(self.advanced_steps[index].get("speed", 5))))
        interval = 70 - (speed - 1) * 6
        self.send("SETTINGS,{},{},{}".format(
            interval, min(120, interval + 10), self.step_smoothness(self.advanced_steps[index])))
        self.current_move_kind = "timeline_pose"
        self.send_position_move(self.saved[slot])
        self.advanced_status.set("Playing timeline step {} (pose slot {}).".format(index + 1, slot))

    def set_advanced_value(self,index,key,value):
        if not 0 <= index < len(self.advanced_steps):
            return
        self.advanced_steps[index][key] = value
        self.refresh_advanced_tree()
        self.advanced_tree.selection_set(str(index))

    def edit_advanced_value(self,index,key):
        if self.advanced_playing or not 0 <= index < len(self.advanced_steps):
            return
        meta = self.advanced_steps[index]
        win = tk.Toplevel(self.root)
        win.title("Change step {} {}".format(index + 1, "pause" if key == "delay" else "speed"))
        win.resizable(False,False)
        win.transient(self.root)
        win.grab_set()
        value = tk.DoubleVar(value=meta[key]) if key == "delay" else tk.IntVar(value=meta[key])
        if key == "delay":
            heading = "Pause after step {} (seconds)".format(index + 1)
            control = ttk.Spinbox(win, from_=0, to=120, increment=0.5, textvariable=value, width=12)
            hint = "0 means continue as soon as the pose is reached."
        else:
            heading = "Movement speed for step {} (1–10)".format(index + 1)
            control = ttk.Spinbox(win, from_=1, to=10, increment=1, textvariable=value, width=12)
            hint = "1 is slowest; 10 is fastest."
        ttk.Label(win,text=heading).grid(row=0,column=0,padx=12,pady=(12,5),sticky="w")
        control.grid(row=1,column=0,padx=12,sticky="w")
        ttk.Label(win,text=hint).grid(row=2,column=0,padx=12,pady=6,sticky="w")
        def save_value():
            try:
                new_value = float(value.get()) if key == "delay" else int(value.get())
            except (ValueError,tk.TclError):
                messagebox.showerror("Invalid value","Enter a valid number.",parent=win)
                return
            if key == "delay" and not 0 <= new_value <= 120:
                messagebox.showerror("Out of range","Pause must be between 0 and 120 seconds.",parent=win)
                return
            if key == "speed" and not 1 <= new_value <= 10:
                messagebox.showerror("Out of range","Speed must be between 1 and 10.",parent=win)
                return
            meta[key] = new_value
            self.refresh_advanced_tree()
            self.advanced_tree.selection_set(str(index))
            win.destroy()
        buttons=ttk.Frame(win)
        buttons.grid(row=3,column=0,padx=12,pady=12,sticky="e")
        ttk.Button(buttons,text="Cancel",command=win.destroy).pack(side="right",padx=(5,0))
        ttk.Button(buttons,text="Apply",command=save_value).pack(side="right")
        control.focus_set()
        control.selection_range(0,"end")

    def edit_step_smoothness(self, index):
        if self.advanced_playing or not 0 <= index < len(self.advanced_steps):
            return
        meta = self.advanced_steps[index]
        win = tk.Toplevel(self.root)
        win.title("Step {} smoothness".format(index + 1))
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()
        value = tk.IntVar(value=self.step_smoothness(meta))
        text = tk.StringVar(value="{} ramp steps".format(value.get()))
        ttk.Label(win, text="Ramp smoothness (higher = gentler starts and stops)").pack(padx=12, pady=(12, 5))
        ttk.Scale(
            win, from_=0, to=20, orient="horizontal", variable=value, length=300,
            command=lambda v: text.set("{} ramp steps".format(int(float(v))))
        ).pack(padx=12, fill="x")
        ttk.Label(win, textvariable=text).pack(padx=12, pady=4)
        def apply_value():
            meta["smooth"] = int(value.get())
            self.refresh_advanced_tree()
            self.advanced_tree.selection_set(str(index))
            win.destroy()
        ttk.Button(win, text="Apply", command=apply_value).pack(pady=(4, 12))

    def selected_advanced_index(self):
        sel=self.advanced_tree.selection()
        if not sel: return None
        return int(sel[0])

    def edit_advanced_step(self,event=None):
        if self.advanced_playing: return
        i=self.selected_advanced_index()
        if i is None: return
        meta=self.advanced_steps[i]
        win=tk.Toplevel(self.root); win.title("Edit sequence step"); win.resizable(False,False)
        win.transient(self.root); win.grab_set()
        delay=tk.DoubleVar(value=meta["delay"]); speed=tk.IntVar(value=meta["speed"])
        ttk.Label(win,text="Wait after this position (seconds)").grid(row=0,column=0,sticky="w",padx=10,pady=8)
        ttk.Spinbox(win,from_=0,to=120,increment=.5,textvariable=delay,width=10).grid(row=0,column=1,padx=10)
        ttk.Label(win,text="Movement speed (1–10)").grid(row=1,column=0,sticky="w",padx=10,pady=8)
        ttk.Spinbox(win,from_=1,to=10,textvariable=speed,width=10).grid(row=1,column=1,padx=10)
        smooth=tk.IntVar(value=self.step_smoothness(meta))
        ttk.Label(win,text="Smoothness (0–20)").grid(row=2,column=0,sticky="w",padx=10,pady=8)
        tk.Scale(win,from_=0,to=20,orient="horizontal",variable=smooth,length=140).grid(row=2,column=1,padx=10)
        def save():
            try: d=float(delay.get()); v=int(speed.get())
            except (ValueError,tk.TclError): messagebox.showerror("Invalid values","Enter a valid delay and speed.",parent=win); return
            if not 0<=d<=120 or not 1<=v<=10: messagebox.showerror("Out of range","Delay must be 0–120 seconds and speed 1–10.",parent=win); return
            meta["delay"]=d; meta["speed"]=v; meta["smooth"]=int(smooth.get()); self.refresh_advanced_tree(); win.destroy()
        ttk.Button(win,text="Save",command=save).grid(row=3,column=0,columnspan=2,pady=10)

    def insert_advanced_position(self):
        if self.advanced_playing: return
        slot=int(self.selected_slot.get())
        if slot not in self.saved: messagebox.showinfo("Empty slot","Save a position in the selected slot first."); return
        i=self.selected_advanced_index()
        at=len(self.sequence) if i is None else i
        self.sequence.insert(at,slot)
        self.advanced_steps.insert(at,{"delay":0.0,"speed":int(self.speed_value.get()),"smooth":self.slider_smoothness(),"branch_to":0,"branch_if_gripper_ge":None})
        self.refresh_sequence_display(); self.refresh_advanced_tree(); self.advanced_tree.selection_set(str(at))

    def duplicate_advanced_step(self):
        if self.advanced_playing: return
        i=self.selected_advanced_index()
        if i is None: return
        self.sequence.insert(i+1,self.sequence[i]); self.advanced_steps.insert(i+1,self.advanced_steps[i].copy())
        self.refresh_sequence_display(); self.refresh_advanced_tree(); self.advanced_tree.selection_set(str(i+1))

    def delete_advanced_step(self):
        if self.advanced_playing: return
        i=self.selected_advanced_index()
        if i is None: return
        self.sequence.pop(i); self.advanced_steps.pop(i)
        self.refresh_sequence_display(); self.refresh_advanced_tree()

    def set_advanced_branch(self):
        if self.advanced_playing: return
        i=self.selected_advanced_index()
        if i is None: messagebox.showinfo("Select a step","Select a timeline step first."); return
        target=self.branch_target.get(); threshold=self.branch_threshold.get()
        if target<0 or target>len(self.sequence): messagebox.showerror("Invalid branch","Target must be 0 (continue) or an existing step number."); return
        self.advanced_steps[i]["branch_to"]=target
        self.advanced_steps[i]["branch_if_gripper_ge"]=threshold if target else None
        self.refresh_advanced_tree()

    def apply_advanced_loop(self):
        a=self.loop_start.get(); b=self.loop_end.get(); count=self.loop_count.get()
        if not (1<=a<=b<=len(self.sequence)) or not 1<=count<=99:
            messagebox.showerror("Invalid loop","Choose a valid step range and 1–99 repeats."); return
        self.advanced_loop = (a - 1, b - 1, count)
        self.refresh_advanced_tree()
        self.advanced_status.set("Repeat range active: steps {}–{}, {} total passes.".format(a, b, count))

    def clear_advanced_loop(self):
        if self.advanced_playing:
            messagebox.showinfo("Playback active", "Stop playback before removing the repeat range.")
            return
        if self.advanced_loop is None:
            self.advanced_status.set("No repeat range is currently active.")
            return
        self.advanced_loop = None
        self.refresh_advanced_tree()
        self.advanced_status.set("Repeat range removed. The sequence will play without repeating a range.")

    def load_saved_sequences(self):
        """Load named complete advanced sequences from the companion JSON file."""
        self.saved_sequences = {}
        try:
            with open(SEQUENCE_FILE, "r", encoding="utf-8") as file:
                data = json.load(file)
            if isinstance(data, dict):
                for name, item in data.items():
                    if (isinstance(name, str) and isinstance(item, dict)
                            and isinstance(item.get("sequence"), list)
                            and isinstance(item.get("steps"), list)):
                        self.saved_sequences[name] = item
        except (OSError, ValueError, TypeError):
            pass

    def write_saved_sequences(self):
        try:
            with open(SEQUENCE_FILE, "w", encoding="utf-8") as file:
                json.dump(self.saved_sequences, file, indent=2)
            return True
        except OSError as error:
            messagebox.showerror("Save failed", "Could not save sequence library:\\n{}".format(error))
            return False

    def refresh_saved_sequence_choices(self):
        if not hasattr(self, "saved_sequence_box"):
            return
        names = sorted(self.saved_sequences, key=str.casefold)
        self.saved_sequence_box["values"] = names
        if self.selected_saved_sequence.get() not in self.saved_sequences:
            self.selected_saved_sequence.set(names[0] if names else "")

    def save_advanced_sequence(self):
        if self.advanced_playing:
            messagebox.showinfo("Playback active", "Stop playback before saving or editing sequences.")
            return
        if not self.sequence:
            messagebox.showinfo("Empty sequence", "Add at least one step before saving.")
            return
        if not all(slot in self.saved and self.valid_position(self.saved[slot]) for slot in self.sequence):
            messagebox.showerror("Invalid sequence", "A pose used by this sequence is missing or invalid.")
            return
        name = simpledialog.askstring("Save complete sequence", "Name this sequence:", parent=self.root)
        if name is None:
            return
        name = name.strip()
        if not name:
            messagebox.showwarning("Name required", "Enter a name for the saved sequence.")
            return
        if name in self.saved_sequences and not messagebox.askyesno(
                "Replace sequence?", "A sequence named '{}' already exists. Replace it?".format(name)):
            return
        loop = list(self.advanced_loop) if self.advanced_loop else None
        self.saved_sequences[name] = {
            "sequence": list(self.sequence),
            "poses": {str(slot): list(values) for slot, values in sorted(self.saved.items())},
            "steps": [dict(step) for step in self.advanced_steps],
            "loop": loop
        }
        if self.write_saved_sequences():
            self.selected_saved_sequence.set(name)
            self.refresh_saved_sequence_choices()
            self.advanced_status.set("Saved complete sequence: {}".format(name))

    def _get_selected_saved_sequence(self):
        name = self.selected_saved_sequence.get().strip()
        if not name or name not in self.saved_sequences:
            messagebox.showinfo("Select a saved sequence", "Choose a saved sequence from the list first.")
            return None
        item = self.saved_sequences[name]
        seq = item.get("sequence", [])
        steps = item.get("steps", [])
        if not seq or len(seq) != len(steps):
            messagebox.showerror("Invalid saved sequence", "This saved sequence is empty or incomplete.")
            return None
        poses = None  # None = older save without stored poses
        if "poses" in item:
            try:
                poses = {int(k): [int(x) for x in v] for k, v in item["poses"].items()}
                if not all(1 <= k <= 100 and self.valid_position(v) for k, v in poses.items()):
                    raise ValueError
            except (TypeError, ValueError, AttributeError):
                messagebox.showerror("Invalid saved sequence", "The stored poses are invalid.")
                return None
        available = self.saved if poses is None else poses
        if not all(isinstance(slot, int) and slot in available and self.valid_position(available[slot])
                   for slot in seq):
            messagebox.showerror(
                "Missing pose slot",
                "This sequence refers to a pose slot that is missing or invalid. Restore that pose before loading."
            )
            return None
        clean_steps = []
        try:
            for step in steps:
                delay = float(step.get("delay", 0))
                speed = int(step.get("speed", 5))
                smooth = self.step_smoothness(step)
                branch_to = int(step.get("branch_to", 0))
                threshold = step.get("branch_if_gripper_ge")
                threshold = None if threshold is None else int(threshold)
                if not 0 <= delay <= 120 or not 1 <= speed <= 10 or not 0 <= branch_to <= len(seq):
                    raise ValueError
                if threshold is not None and not -90 <= threshold <= 90:
                    raise ValueError
                clean_steps.append({"delay": delay, "speed": speed, "smooth": smooth,
                                    "branch_to": branch_to, "branch_if_gripper_ge": threshold})
        except (TypeError, ValueError, AttributeError):
            messagebox.showerror("Invalid saved sequence", "One or more saved step settings are invalid.")
            return None
        loop = item.get("loop")
        if loop is not None:
            try:
                a, b, count = (int(v) for v in loop)
                if not (0 <= a <= b < len(seq) and 1 <= count <= 99):
                    raise ValueError
                loop = (a, b, count)
            except (TypeError, ValueError):
                messagebox.showerror("Invalid repeat range", "The saved repeat range is invalid.")
                return None
        return name, list(seq), clean_steps, loop, poses

    def _apply_saved_sequence(self):
        """Load the selected sequence and replace all pose slots with its poses."""
        if self.advanced_playing or self.sequence_playing:
            messagebox.showinfo("Playback active", "Stop playback before loading a sequence.")
            return None
        item = self._get_selected_saved_sequence()
        if not item:
            return None
        name, seq, steps, loop, poses = item
        if poses is not None:
            previous = self.saved
            if previous and previous != poses:
                try:
                    with open(BACKUP_FILE, "w", encoding="utf-8") as file:
                        for slot in sorted(previous):
                            file.write(",".join(str(v) for v in [slot] + previous[slot]) + "\n")
                except OSError as error:
                    messagebox.showerror("Backup failed", str(error))
                    return None
            self.saved = poses
            if not self.write_positions():
                self.saved = previous
                return None
        self.sequence = seq
        self.advanced_steps = steps
        self.advanced_loop = loop
        self._advanced_step_index_manual = 0
        self.refresh_slot_display()
        self.refresh_advanced_tree()
        if poses is None:
            self.advanced_status.set(
                "Loaded '{}'. It has no stored poses, so slots are unchanged. Save it again to add them.".format(name))
        else:
            self.advanced_status.set("Loaded '{}' — {} steps, {} pose slots.".format(name, len(seq), len(poses)))
        return name

    def load_selected_advanced_sequence(self):
        self._apply_saved_sequence()

    def play_selected_advanced_sequence(self):
        if self._apply_saved_sequence():
            self.play_advanced_sequence()

    def manage_saved_advanced_sequence(self):
        item = self._get_selected_saved_sequence()
        if not item:
            return
        old_name = item[0]
        action = messagebox.askyesnocancel(
            "Saved sequence",
            "Yes: rename this sequence.\\nNo: delete it.\\nCancel: do nothing.",
            parent=self.root
        )
        if action is None:
            return
        if action:
            new_name = simpledialog.askstring(
                "Rename sequence", "New name:", initialvalue=old_name, parent=self.root)
            if new_name is None:
                return
            new_name = new_name.strip()
            if not new_name:
                messagebox.showwarning("Name required", "Enter a name.")
                return
            if new_name != old_name and new_name in self.saved_sequences:
                messagebox.showerror("Name already used", "Choose a different sequence name.")
                return
            self.saved_sequences[new_name] = self.saved_sequences.pop(old_name)
            self.selected_saved_sequence.set(new_name)
        else:
            if not messagebox.askyesno("Delete sequence", "Delete '{}' permanently?".format(old_name)):
                return
            del self.saved_sequences[old_name]
            self.selected_saved_sequence.set("")
        if self.write_saved_sequences():
            self.refresh_saved_sequence_choices()
            self.advanced_status.set("Saved sequence library updated.")

    def preview_advanced_sequence(self):
        if not self.sequence: messagebox.showinfo("Empty","Add positions to the sequence first."); return
        lines=[]
        for i,(slot,m) in enumerate(zip(self.sequence,self.advanced_steps),1):
            branch=("; if gripper ≥ {}°, jump to step {}".format(m["branch_if_gripper_ge"],m["branch_to"]) if m.get("branch_to") else "")
            lines.append("{}. Slot {} — speed {}, smoothness {}, wait {:.1f}s{}".format(i,slot,m["speed"],self.step_smoothness(m),m["delay"],branch))
        messagebox.showinfo("Playback preview","\n".join(lines))

    def play_advanced_sequence(self):
        if not self.connection or not self.connection.is_open:
            messagebox.showwarning("Not connected","Connect to the Pico first."); return
        if not self.sequence: messagebox.showinfo("Empty","Add positions first."); return
        if not all(slot in self.saved and self.valid_position(self.saved[slot]) for slot in self.sequence):
            messagebox.showerror("Invalid sequence","A saved position is missing or invalid."); return
        if not messagebox.askyesno("Confirm playback","Play {} steps? Keep the arm and surrounding area clear.".format(len(self.sequence))): return
        self.stop_all(); self.advanced_playing=True; self.advanced_step_mode=False; self.advanced_step_index=0
        self._advanced_pass=1; self._advanced_loop_counts={}
        self._send_advanced_step()

    def _send_advanced_step(self):
        if not self.advanced_playing: return
        if self.advanced_step_index>=len(self.sequence):
            self.advanced_playing=False
            self.advanced_status.set("Sequence completed")
            self.refresh_advanced_tree()
            return
        i=self.advanced_step_index; slot=self.sequence[i]; meta=self.advanced_steps[i]
        self.refresh_advanced_tree()
        if hasattr(self, "advanced_tree") and self.advanced_tree.exists(str(i)):
            self.advanced_tree.selection_set(str(i))
            self.advanced_tree.focus(str(i))
            self.advanced_tree.see(str(i))
        speed=max(1,min(10,int(meta["speed"])))
        move_interval=70-(speed-1)*6
        self.send("SETTINGS,{},{},{}".format(move_interval,min(120,move_interval+10),self.step_smoothness(meta)))
        self.send_position_move(self.saved[slot])
        self.current_move_kind="advanced"
        self.advanced_status.set("Moving step {} of {} (slot {})".format(i+1,len(self.sequence),slot))

    def _advanced_move_done(self):
        i=self.advanced_step_index; meta=self.advanced_steps[i]
        if i < len(self.sequence) and self.sequence[i] in self.saved:
            self.positions = self.saved[self.sequence[i]].copy()
        delay=max(0.0,float(meta["delay"]))
        self.advanced_status.set("Step {} complete — waiting {:.1f}s".format(i+1,delay))
        if self.advanced_step_mode:
            self.advanced_playing=False; self.advanced_status.set("Step {} complete. Press Play / pause one step to continue.".format(i+1)); return
        self.advanced_wait_id=self.root.after(int(delay*1000),self._advanced_next_step)

    def _advanced_next_step(self):
        if not self.advanced_playing: return
        i=self.advanced_step_index; meta=self.advanced_steps[i]
        threshold=meta.get("branch_if_gripper_ge")
        if meta.get("branch_to") and threshold is not None and self.positions[5]>=threshold:
            self.advanced_step_index=meta["branch_to"]-1
        else:
            self.advanced_step_index+=1
        if self.advanced_loop:
            start,end,total=self.advanced_loop
            if self.advanced_step_index>end:
                used=self._advanced_loop_counts.get((start,end),1)
                if used<total:
                    self._advanced_loop_counts[(start,end)]=used+1; self.advanced_step_index=start
                else: self.advanced_loop=None
        self._send_advanced_step()

    def advance_one_step(self):
        if self.advanced_playing:
            self.advanced_playing=False
            return
        if getattr(self,"advanced_single_busy",False):
            self.advanced_status.set("Wait for the current step and its delay to finish.")
            return
        if not self.connection or not self.connection.is_open:
            messagebox.showwarning("Not connected","Connect to the Pico first."); return
        if not self.sequence: return
        if not hasattr(self,"_advanced_step_index_manual"): self._advanced_step_index_manual=0
        if self._advanced_step_index_manual>=len(self.sequence): self._advanced_step_index_manual=0
        i=self._advanced_step_index_manual; slot=self.sequence[i]; meta=self.advanced_steps[i]
        speed=max(1,min(10,int(meta["speed"]))); interval=70-(speed-1)*6
        self.send("SETTINGS,{},{},{}".format(interval,min(120,interval+10),self.step_smoothness(meta)))
        self.current_move_kind="advanced_step"
        self.advanced_single_busy=True
        self.send_position_move(self.saved[slot])
        self.advanced_status.set("Single-step playback: step {} of {}".format(i+1,len(self.sequence)))
        self._advanced_step_index_manual=(i+1)%len(self.sequence)

    def _finish_advanced_single_step(self):
        self.advanced_single_busy=False
        self.advanced_status.set("Ready for the next single step.")

    def stop_advanced_sequence(self):
        if self.advanced_wait_id:
            try: self.root.after_cancel(self.advanced_wait_id)
            except tk.TclError: pass
            self.advanced_wait_id=None
        self.advanced_playing=False
        self.advanced_single_busy=False
        self.stop_all()
        self.refresh_advanced_tree()
        self.advanced_status.set("Advanced playback stopped")

    def open_jog_window(self):
        if self.jog_window and self.jog_window.winfo_exists():
            self.jog_window.deiconify()
            self.jog_window.attributes("-topmost", True)
            self.jog_window.lift()
            return

        win = tk.Toplevel(self.root)
        self.jog_window = win
        win.title("Manual Control — Jog & Saved Poses")
        # Keep the manual controls visible above the main application and other windows.
        win.attributes("-topmost", True)
        win.geometry("430x570")
        win.minsize(390, 520)
        win.protocol("WM_DELETE_WINDOW", lambda: (self.stop_jog(), win.destroy()))

        # Joint selection lives in this window so the user never needs to
        # switch back to Main Controls while manually positioning the arm.
        joint_box = ttk.LabelFrame(win, text="1. Choose a joint", padding=10)
        joint_box.pack(fill="x", padx=12, pady=(12, 6))
        for index, name in enumerate(SERVO_NAMES, start=1):
            ttk.Radiobutton(
                joint_box, text=name, value=index, variable=self.selected_servo
            ).grid(row=(index - 1) // 3, column=(index - 1) % 3,
                   sticky="w", padx=8, pady=5)

        jog_box = ttk.LabelFrame(win, text="2. Manual jog", padding=10)
        jog_box.pack(fill="x", padx=12, pady=6)
        ttk.Label(
            jog_box,
            text="Press and hold an arrow to move the selected joint. Release to stop.",
            wraplength=370, justify="left"
        ).pack(anchor="w")
        pad = ttk.Frame(jog_box)
        pad.pack(pady=12)
        self.make_hold_button(pad, "▲", 0, 1, 1)
        self.make_hold_button(pad, "◀", 1, 0, -1)
        ttk.Label(pad, text="JOG", width=8, anchor="center").grid(
            row=1, column=1, padx=8, pady=6)
        self.make_hold_button(pad, "▶", 1, 2, 1)
        self.make_hold_button(pad, "▼", 2, 1, -1)

        pose_box = ttk.LabelFrame(win, text="3. Saved pose controls", padding=10)
        pose_box.pack(fill="x", padx=12, pady=6)
        self.manual_pose_status = tk.StringVar(value="Selected pose: none")
        ttk.Label(pose_box, textvariable=self.manual_pose_status).pack(anchor="w", pady=(0, 8))

        nav = ttk.Frame(pose_box)
        nav.pack(fill="x", pady=3)
        ttk.Button(
            nav, text="◀ Previous pose", command=lambda: self.step_saved_pose(-1)
        ).pack(side="left", expand=True, fill="x", padx=(0, 4))
        ttk.Button(
            nav, text="Next pose ▶", command=lambda: self.step_saved_pose(1)
        ).pack(side="left", expand=True, fill="x", padx=(4, 0))

        ttk.Button(
            pose_box, text="▶  PLAY SELECTED POSE", command=self.recall_slot
        ).pack(fill="x", pady=(7, 4), ipady=4)
        ttk.Button(
            pose_box, text="Save current position to next empty slot",
            command=self.save_to_next_open_slot
        ).pack(fill="x", pady=4, ipady=3)
        ttk.Label(
            pose_box,
            text="The save button automatically uses the first empty slot (1–100). "
                 "Next/Previous changes the selected saved pose; Play moves the arm to it.",
            wraplength=370, justify="left"
        ).pack(anchor="w", pady=(5, 0))

        ttk.Button(
            win, text="STOP ALL MOVEMENT  (Esc)", command=self.stop_all
        ).pack(fill="x", padx=12, pady=(8, 12), ipady=3)
        self.update_manual_pose_status()

    def update_manual_pose_status(self):
        if not hasattr(self, "manual_pose_status"):
            return
        try:
            slot = int(self.selected_slot.get())
        except (TypeError, ValueError):
            return
        if slot in self.saved:
            self.manual_pose_status.set("Selected pose: Slot {}  ✓".format(slot))
        else:
            self.manual_pose_status.set("Selected pose: Slot {} (empty)".format(slot))

    def step_saved_pose(self, direction):
        """Select the next or previous populated pose slot, wrapping at the ends."""
        available = sorted(self.saved)
        if not available:
            self.status_text.set("No saved poses are available yet")
            self.update_manual_pose_status()
            return
        current = int(self.selected_slot.get())
        if current in available:
            index = available.index(current)
            next_index = (index + direction) % len(available)
        elif direction > 0:
            next_index = next((i for i, slot in enumerate(available) if slot > current), 0)
        else:
            next_index = next((i for i in range(len(available) - 1, -1, -1)
                               if available[i] < current), len(available) - 1)
        self.select_slot(available[next_index])
        self.update_manual_pose_status()

    def save_to_next_open_slot(self):
        if not self.connection or not self.connection.is_open:
            messagebox.showwarning("Not connected", "Connect to the Pico before saving a position.")
            return
        available = next((slot for slot in range(1, 101) if slot not in self.saved), None)
        if available is None:
            messagebox.showwarning(
                "All pose slots are full",
                "All 100 saved pose slots are in use. Delete a pose before saving another."
            )
            return
        self.send("STATUS")
        self.root.after(150, lambda slot=available: self._save_to_open_slot_after_status(slot))

    def _save_to_open_slot_after_status(self, slot):
        # Recheck in case another action filled the slot while STATUS was pending.
        if slot in self.saved:
            slot = next((number for number in range(1, 101) if number not in self.saved), None)
        if slot is None:
            messagebox.showwarning("All pose slots are full", "All 100 saved pose slots are in use.")
            return
        self.saved[slot] = self.positions.copy()
        if self.write_positions():
            self.select_slot(slot)
            self.refresh_slot_display()
            self.update_manual_pose_status()
            self.status_text.set("Saved current position to first open slot {}".format(slot))

    def make_hold_button(self, parent, label, row, col, direction):
        button = ttk.Button(parent, text=label, width=9)
        button.grid(row=row, column=col, padx=5, pady=2, ipadx=4, ipady=3)

        # Start only on the mouse-down event; stop on mouse-up.
        # Do not stop on <Leave>: Tk can generate that while the user is
        # still holding the mouse button, which prematurely cancels a jog.
        button.bind(
            "<ButtonPress-1>",
            lambda event, d=direction: self.start_jog(d)
        )
        button.bind(
            "<ButtonRelease-1>",
            lambda event: self.stop_jog()
        )
        return button

    def refresh_servo_order_display(self):
        if not hasattr(self, "servo_order_list"):
            return
        self.servo_order_list.delete(0, "end")
        for servo in self.servo_order:
            self.servo_order_list.insert("end", "Servo {} — {}".format(
                servo, SERVO_NAMES[servo - 1]
            ))
        if self.servo_order:
            self.servo_order_list.selection_set(0)

    def move_servo_order(self, direction):
        selection = self.servo_order_list.curselection()
        if not selection:
            return
        old_index = selection[0]
        new_index = old_index + direction
        if not 0 <= new_index < len(self.servo_order):
            return
        self.servo_order[old_index], self.servo_order[new_index] = (
            self.servo_order[new_index], self.servo_order[old_index]
        )
        self.refresh_servo_order_display()
        self.servo_order_list.selection_clear(0, "end")
        self.servo_order_list.selection_set(new_index)
        self.servo_order_list.activate(new_index)

    def send_position_move(self, targets):
        mode = "SYNC" if self.synchronized_moves.get() else "SEQUENTIAL"
        order = ",".join(str(value) for value in self.servo_order)
        values = ",".join(str(value) for value in targets)
        self.send("MOVE,{},{},{}".format(mode, order, values))

    def load_positions(self):
        self.saved = {}
        try:
            with open(POSITION_FILE, "r", encoding="utf-8") as file:
                for line in file:
                    parts = line.strip().split(",")
                    if len(parts) != 7:
                        continue
                    try:
                        slot = int(parts[0])
                        values = [int(x) for x in parts[1:]]
                    except ValueError:
                        continue
                    if 1 <= slot <= 100 and self.valid_position(values):
                        self.saved[slot] = values
        except OSError:
            pass

    def write_positions(self):
        try:
            with open(POSITION_FILE, "w", encoding="utf-8") as file:
                for slot in sorted(self.saved):
                    file.write(str(slot) + "," + ",".join(str(v) for v in self.saved[slot]) + "\n")
            return True
        except OSError as error:
            messagebox.showerror("Save failed", str(error))
            return False

    def valid_position(self, values):
        if len(values) != SERVO_COUNT:
            return False
        for value in values:
            if not -90 <= value <= 90:
                return False
        return True

    def select_slot(self, slot):
        """Select the active memory slot."""
        self.selected_slot.set(str(slot))
        if hasattr(self, "slot_notebook"):
            self.slot_notebook.select((slot - 1) // 25)
        for number, button in self.slot_buttons.items():
            button.state(["pressed"] if number == slot else ["!pressed"])
        if slot in self.saved:
            self.status_text.set("Selected saved position {}".format(slot))
        else:
            self.status_text.set("Slot {} is empty — save a position here first".format(slot))
        self.update_manual_pose_status()

    def refresh_slot_display(self):
        """Show which of the 25 memory slots contain saved positions."""
        active = int(self.selected_slot.get())
        for slot, button in self.slot_buttons.items():
            button.configure(text="{}  ✓".format(slot) if slot in self.saved else str(slot))
            button.state(["pressed"] if slot == active else ["!pressed"])
        if hasattr(self, "slot_notebook"):
            self.slot_notebook.select((active - 1) // 25)
        self.update_manual_pose_status()
        self.refresh_sequence_display()

    def refresh_sequence_display(self):
        if not hasattr(self, "sequence_list"):
            return
        self.sequence_list.delete(0, "end")
        for index, slot in enumerate(self.sequence, start=1):
            self.sequence_list.insert("end", "{}. Slot {}".format(index, slot))

    def refresh_ports(self):
        ports = list(list_ports.comports())
        values = [p.device for p in ports]
        self.port_box["values"] = values
        if values and self.port_text.get() not in values:
            self.port_text.set(values[0])
        elif not values:
            self.port_text.set("")

    def toggle_connection(self):
        if self.connection and self.connection.is_open:
            self.stop_all()
            self.connection.close()
            self.connection = None
            self.status_text.set("Disconnected")
            self.connect_button.config(text="Connect")
            return

        port = self.port_text.get().strip()
        if not port:
            messagebox.showwarning("Select a port", "Connect the Pico and select its COM port.")
            return
        try:
            self.connection = serial.Serial(port, BAUD_RATE, timeout=0)
            self.connect_button.config(text="Disconnect")
            self.status_text.set("Connected to " + port)
            self.root.after(1600, self.apply_all_settings)
        except serial.SerialException as error:
            self.connection = None
            messagebox.showerror("Connection failed", str(error))

    def send(self, command):
        if self.connection and self.connection.is_open:
            try:
                self.connection.write((command + "\n").encode("utf-8"))
            except serial.SerialException as error:
                self.status_text.set("Serial error: " + str(error))

    def start_jog(self, direction):
        if not self.connection or not self.connection.is_open:
            self.status_text.set("Connect to the Pico first")
            return
        if self.sequence_playing:
            self.status_text.set("Stop sequence playback before manual jogging")
            return

        # Avoid sending duplicate JOG commands if Tk reports repeated presses.
        self.jog_active = True
        servo = self.selected_servo.get()
        self.send("JOG,{},{}".format(servo, direction))
        self.status_text.set("Jogging Servo {} — {}".format(servo, direction))

    def stop_jog(self):
        if self.jog_active:
            self.jog_active = False
            if self.connection and self.connection.is_open:
                self.send("STOP")

    def stop_all(self):
        self.jog_active = False
        self.sequence_playing = False
        self.advanced_playing = False
        if self.advanced_wait_id:
            try: self.root.after_cancel(self.advanced_wait_id)
            except tk.TclError: pass
            self.advanced_wait_id = None
        self.current_move_kind = None
        self.sequence_index = 0
        self.send("STOP")
        self.status_text.set("Movement stopped")

    def update_positions(self, values):
        if len(values) != SERVO_COUNT:
            return
        self.positions = values
        for label, value in zip(self.position_labels, values):
            label.config(text="{}°".format(value))
        self.position_text.set("Commanded offsets: " + " | ".join(
            "S{} {}".format(i + 1, value) for i, value in enumerate(values)
        ))

    def save_slot(self):
        if not self.connection or not self.connection.is_open:
            messagebox.showwarning("Not connected", "Connect to the Pico before saving a position.")
            return
        self.send("STATUS")
        self.root.after(150, self._save_slot_after_status)

    def _save_slot_after_status(self):
        slot = int(self.selected_slot.get())
        self.saved[slot] = self.positions.copy()
        if self.write_positions():
            self.refresh_slot_display()
            self.status_text.set("Saved current position to slot {}".format(slot))

    def delete_slot(self):
        slot = int(self.selected_slot.get())
        if slot not in self.saved:
            self.status_text.set("Slot {} is already empty".format(slot))
            return
        del self.saved[slot]
        keep = [i for i, item in enumerate(self.sequence) if item != slot]
        self.sequence = [self.sequence[i] for i in keep]
        self.advanced_steps = [self.advanced_steps[i] for i in keep if i < len(self.advanced_steps)]
        self.write_positions()
        self.refresh_slot_display()
        self.status_text.set("Deleted slot {}".format(slot))

    def delete_all_poses(self):
        if self.advanced_playing or self.sequence_playing:
            messagebox.showinfo("Playback active", "Stop playback before deleting poses.")
            return
        if not messagebox.askyesno(
                "Delete Poses",
                "Are you sure you want to remove all poses? You will have to load a previously "
                "saved sequence, or re-set each position individually again.",
                icon="warning", default="no", parent=self.root):
            return
        previous = self.saved
        self.saved = {}
        if not self.write_positions():
            self.saved = previous
            return
        self.sequence = []
        self.advanced_steps = []
        self.advanced_loop = None
        self._advanced_step_index_manual = 0
        self.refresh_slot_display()
        self.refresh_advanced_tree()
        self.status_text.set("All poses deleted")
        self.advanced_status.set("All poses deleted and timeline cleared.")

    def recall_slot(self):
        slot = int(self.selected_slot.get())
        if slot not in self.saved:
            messagebox.showinfo("Empty slot", "Slot {} has no saved position.".format(slot))
            return
        if not self.connection or not self.connection.is_open:
            messagebox.showwarning("Not connected", "Connect to the Pico before recalling a position.")
            return
        if not self.valid_position(self.saved[slot]):
            messagebox.showerror("Position outside limits", "This saved position exceeds the current shoulder limit.")
            return
        if not self.play_pose_without_prompt.get():
            if not messagebox.askyesno(
                    "Recall position", "Move the arm to saved slot {}?".format(slot),
                    parent=self.root, default="no"):
                return
        self.sequence_playing = False
        self.send_motion_settings()
        self.current_move_kind = "recall"
        self.send_position_move(self.saved[slot])
        self.status_text.set("Recalling slot {}".format(slot))

    def add_to_sequence(self):
        if self.advanced_playing or self.sequence_playing:
            messagebox.showinfo("Playback active","Stop playback before editing the sequence."); return
        slot = int(self.selected_slot.get())
        if slot not in self.saved:
            messagebox.showinfo(
                "Empty slot",
                "Slot {} has no saved position. Save a position there first.".format(slot)
            )
            return
        self.sequence.append(slot)
        self.advanced_steps.append({"delay": 0.0, "speed": int(self.speed_value.get()) if hasattr(self, "speed_value") else 5,
                                    "smooth": self.slider_smoothness(),
                                    "branch_to": 0, "branch_if_gripper_ge": None})
        self.refresh_sequence_display()
        if hasattr(self, "advanced_tree"):
            self.refresh_advanced_tree()
        last = len(self.sequence) - 1
        self.sequence_list.selection_clear(0, "end")
        self.sequence_list.selection_set(last)
        self.sequence_list.see(last)
        self.status_text.set("Added slot {} as step {}".format(slot, len(self.sequence)))

    def remove_from_sequence(self):
        if self.advanced_playing or self.sequence_playing:
            messagebox.showinfo("Playback active","Stop playback before editing the sequence."); return
        selection = self.sequence_list.curselection()
        if not selection:
            messagebox.showinfo("Select a step", "Click a sequence step first, then choose Remove.")
            return
        index = selection[0]
        removed_slot = self.sequence.pop(index)
        if index < len(self.advanced_steps): self.advanced_steps.pop(index)
        self.refresh_sequence_display()
        if hasattr(self, "advanced_tree"): self.refresh_advanced_tree()
        if self.sequence:
            self.sequence_list.selection_set(min(index, len(self.sequence) - 1))
        self.status_text.set("Removed slot {} from the sequence".format(removed_slot))

    def move_sequence_item(self, direction):
        if self.advanced_playing or self.sequence_playing: return
        selection = self.sequence_list.curselection()
        if not selection:
            return
        old = selection[0]
        new = old + direction
        if not 0 <= new < len(self.sequence):
            return
        item = self.sequence.pop(old)
        self.sequence.insert(new, item)
        if old < len(self.advanced_steps):
            meta = self.advanced_steps.pop(old); self.advanced_steps.insert(new, meta)
        self.refresh_sequence_display()
        if hasattr(self, "advanced_tree"): self.refresh_advanced_tree()
        self.sequence_list.selection_set(new)

    def clear_sequence(self):
        if self.sequence_playing or self.advanced_playing:
            self.stop_all()
        self.sequence = []
        self.advanced_steps = []
        self.refresh_sequence_display()
        if hasattr(self, "advanced_tree"): self.refresh_advanced_tree()
        self.status_text.set("Sequence cleared")

    def play_sequence(self):
        if not self.connection or not self.connection.is_open:
            messagebox.showwarning("Not connected", "Connect to the Pico before playing a sequence.")
            return
        if not self.sequence:
            messagebox.showinfo(
                "Empty sequence",
                "Select a saved slot, then click 'Add to sequence'. Repeat for each step. "
                "Use Move up and Move down to set the playback order."
            )
            return
        for slot in self.sequence:
            if slot not in self.saved or not self.valid_position(self.saved[slot]):
                messagebox.showerror("Invalid sequence", "Slot {} is missing or outside the current limits.".format(slot))
                return
        if not messagebox.askyesno(
            "Play sequence",
            "Play {} saved positions in order? Keep the arm clear.".format(len(self.sequence))
        ):
            return
        self.send_motion_settings()
        self.sequence_playing = True
        self.sequence_index = 0
        self.current_move_kind = "sequence"
        self.status_text.set("Starting sequence: {} steps".format(len(self.sequence)))
        self.send_next_sequence_position()

    def send_next_sequence_position(self):
        if not self.sequence_playing:
            return
        if self.sequence_index >= len(self.sequence):
            self.sequence_playing = False
            self.current_move_kind = None
            self.status_text.set("Sequence completed")
            return
        slot = self.sequence[self.sequence_index]
        self.status_text.set("Sequence: position {} of {} (slot {})".format(
            self.sequence_index + 1, len(self.sequence), slot
        ))
        self.send_position_move(self.saved[slot])

    def handle_line(self, line):
        if line.startswith("STATUS,"):
            parts = line.split(",")
            try:
                values = [int(x) for x in parts[1:7]]
            except ValueError:
                return
            self.update_positions(values)
        elif line.startswith("READY,"):
            self.status_text.set("Pico ready — startup centering completed")
        elif line.startswith("STARTUP,"):
            self.status_text.set("Pico is centering servos at startup")
        elif line.startswith("DONE,MOVE"):
            if self.current_move_kind == "sequence" and self.sequence_playing:
                self.sequence_index += 1
                self.send_next_sequence_position()
            elif self.current_move_kind == "advanced" and self.advanced_playing:
                self._advanced_move_done()
            elif self.current_move_kind == "advanced_step":
                i=getattr(self,"_advanced_step_index_manual",1)-1
                delay=self.advanced_steps[i]["delay"] if i < len(self.advanced_steps) else 0
                self.advanced_status.set("Step complete — wait {:.1f}s".format(delay))
                self.root.after(int(delay*1000),self._finish_advanced_single_step)
            else:
                self.current_move_kind = None
                self.status_text.set("Position reached")
        elif line.startswith("ERROR,"):
            self.status_text.set(line[6:])
            if self.sequence_playing:
                self.stop_all()
        elif line.startswith("LIMIT,"):
            self.status_text.set(line[6:])

    def read_serial(self):
        if self.connection and self.connection.is_open:
            try:
                while self.connection.in_waiting:
                    line = self.connection.readline().decode("utf-8", errors="replace").strip()
                    if line:
                        self.handle_line(line)
            except serial.SerialException as error:
                self.status_text.set("Serial error: " + str(error))
        self.root.after(60, self.read_serial)

    def update_motion_labels(self, value=None):
        speed = max(1, min(10, int(float(self.speed_value.get()))))
        smoothness = max(0, min(20, int(float(self.smoothness_value.get()))))
        self.speed_text.set("{} / 10".format(speed))
        self.smoothness_text.set("{} ramp steps".format(smoothness))
        # Apply live while connected; the Pico clamps all received values.
        if self.connection and self.connection.is_open:
            self.send_motion_settings()

    def send_motion_settings(self):
        speed = max(1, min(10, int(self.speed_value.get())))
        smoothness = max(0, min(20, int(self.smoothness_value.get())))
        # Higher slider values mean shorter intervals (faster movement).
        move_interval = 70 - (speed - 1) * 6
        jog_interval = min(120, move_interval + 10)
        self.send("SETTINGS,{},{},{}".format(move_interval, jog_interval, smoothness))

    def apply_all_settings(self):
        self.send_motion_settings()
        self.send("STATUS")

    def close(self):
        self.stop_all()
        if self.connection and self.connection.is_open:
            self.connection.close()
        self.root.destroy()


if __name__ == "__main__":
    try:
        root = tk.Tk()
        app = ArmGUI(root)
        root.mainloop()
    except Exception as error:
        details = traceback.format_exc()
        try:
            import tkinter.messagebox as startup_messagebox
            startup_messagebox.showerror(
                "Robotic Arm GUI failed to start",
                "The GUI could not start. Check that Python and pyserial are installed.\n\n"
                "Error: {}\n\nDetails were also printed to the console.".format(error))
        except Exception:
            pass
        print(details)
