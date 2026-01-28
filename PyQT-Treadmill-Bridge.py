import sys
import struct
import time

import antstride
import central
import peripheral

from PySide6 import QtWidgets, QtGui
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSizePolicy, QStyleFactory, QTextEdit
from PySide6.QtBluetooth import (QBluetoothAddress, QBluetoothLocalDevice, QBluetoothHostInfo)
from datetime import datetime as DateTime


def get_adapters() -> list[QBluetoothHostInfo]:
    """Returns list of available Bluetooth adapters."""
    return list(QBluetoothLocalDevice.allDevices())


class TreadmillGUI(QtWidgets.QWidget):
    """Main GUI for treadmill controller with Bluetooth central/peripheral and ANT+ integration."""

    def __init__(self):
        super().__init__()
        self._init_ui()
        self._init_variables()
        self._init_threads()
        self._create_widgets()

    def _init_ui(self) -> None:
        """Initialize main window and layout."""
        self.setWindowTitle("Treadmill Controller")
        self.layout = QtWidgets.QGridLayout()
        self.layout.setRowStretch(1, 3)  # Data display
        self.layout.setRowStretch(2, 1)  # Controls
        self.layout.setRowStretch(9, 8)  # Output (unused)
        self.setLayout(self.layout)

    def _init_variables(self) -> None:
        """Initialize treadmill state variables and Bluetooth adapters."""
        # Treadmill data
        self.speed = 0.0
        self.pace = "00:00"
        self.distance = 0.000
        self.time_elapsed = "00:00:00"
        self.incline = 0.0
        self.calories = 0
        self.values = []

        # Bluetooth state
        self.treadmill_dongle = None  # Central adapter (treadmill)
        self.peripheral_dongle = None  # Peripheral adapter (FTMS server)
        self.ftms_connected = False
        self.running = False

        # UI elements (initialized later)
        self.output_text = None
        self.adapters = get_adapters()
        self.central_adapter_box = None
        self.peripheral_adapter_box = None
        self.data_fields = []
        self.pace_buttons = []
        self.incline_buttons = []

        # Thread management
        self.thread = {}

    def _init_threads(self) -> None:
        """Placeholder for thread initialization (called in connect)."""
        pass

    def _create_widgets(self) -> None:
        """Create all UI widgets in correct order."""
        self.create_connect_disconnect_buttons()
        self.create_data_display()
        self.create_control_buttons()
        self.create_pace_buttons()
        self.create_incline_buttons()
        self.create_output()
        self.set_button_states(False)

    def create_output(self) -> None:
        """Create output text area for debug logging."""
        output_group = QtWidgets.QGroupBox("Output")
        output_layout = QtWidgets.QGridLayout()
        output_group.setLayout(output_layout)
        output_group.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)

        self.output_text = QTextEdit()
        self.output_text.setFont(QtGui.QFont("Courier", 10))
        self.output_text.setReadOnly(True)
        self.output_text.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.output_text.setLineWrapMode(QTextEdit.NoWrap)
        output_layout.addWidget(self.output_text, 0, 0, 4, 2)
        self.layout.addWidget(output_group, 5, 0, 10, 4)

    def write_output(self, text: str) -> None:
        """Append text to output area."""
        if self.output_text:
            self.output_text.append(text)

    def create_connect_disconnect_buttons(self) -> None:
        """Create Bluetooth adapter selection and connect/disconnect buttons."""
        group = QtWidgets.QGroupBox("Connect / Disconnect")
        layout = QtWidgets.QGridLayout(group)

        # Central adapter (for treadmill connection)
        layout.addWidget(QtWidgets.QLabel("Adapter for Treadmill (Central):"), 0, 0)
        self.central_adapter_box = QtWidgets.QComboBox()
        for dev in self.adapters:
            self.central_adapter_box.addItem(
                f"{dev.address().toString()} - {dev.name()}",
                dev.address().toString()
            )
        layout.addWidget(self.central_adapter_box, 0, 1)

        # Peripheral adapter (for FTMS server) - only if multiple adapters available
        self._setup_peripheral_combo(layout)

        # Connect adapter change handlers
        self.central_adapter_box.setCurrentIndex(0)
        self.treadmill_dongle = self.central_adapter_box.currentData()
        self.central_adapter_box.currentIndexChanged.connect(self.on_central_adapter_changed)
        self.on_central_adapter_changed(0)

        # Connect/Disconnect buttons
        self.connect_btn = QtWidgets.QPushButton("Connect")
        self.disconnect_btn = QtWidgets.QPushButton("Close")
        layout.addWidget(self.connect_btn, 0, 2)
        layout.addWidget(self.disconnect_btn, 0, 3)

        self.connect_btn.clicked.connect(self.connect_button)
        self.disconnect_btn.clicked.connect(self.disconnect_button)

        self.layout.addWidget(group, 0, 0, 1, 4)

    def _setup_peripheral_combo(self, layout: QtWidgets.QGridLayout) -> None:
        """Setup peripheral adapter combobox (only shown if >1 adapter)."""
        self.peripheral_adapter_box = None
        self.peripheral_dongle = None

        if len(self.adapters) > 1:
            layout.addWidget(QtWidgets.QLabel("Adapter for Peripheral:"), 1, 0)
            self.peripheral_adapter_box = QtWidgets.QComboBox()
            layout.addWidget(self.peripheral_adapter_box, 1, 1)

    def on_central_adapter_changed(self, index: int) -> None:
        """Handle central adapter selection change."""
        self.treadmill_dongle = self.central_adapter_box.itemData(index)

        if len(self.adapters) == 1:
            self.peripheral_dongle = None
            return

        # Rebuild peripheral combobox excluding selected central adapter
        self._rebuild_peripheral_combo()

    def _rebuild_peripheral_combo(self) -> None:
        """Rebuild peripheral adapter list excluding central adapter."""
        if not self.peripheral_adapter_box:
            return

        self.peripheral_adapter_box.blockSignals(True)
        self.peripheral_adapter_box.clear()

        other_adapters = [
            dev for dev in self.adapters
            if dev.address().toString() != self.treadmill_dongle
        ]

        for dev in other_adapters:
            self.peripheral_adapter_box.addItem(
                f"{dev.address().toString()} - {dev.name()}",
                dev.address().toString()
            )

        # Auto-select if exactly 2 adapters (disable selection)
        if len(self.adapters) == 2:
            self.peripheral_adapter_box.setCurrentIndex(0)
            self.peripheral_adapter_box.setEnabled(False)
        else:
            self.peripheral_adapter_box.setEnabled(True)
            self._restore_peripheral_selection()

        self.peripheral_dongle = self.peripheral_adapter_box.currentData()

        # Connect change handler
        self.peripheral_adapter_box.currentIndexChanged.connect(
            self.on_peripheral_adapter_changed
        )

        self.peripheral_adapter_box.blockSignals(False)

    def _restore_peripheral_selection(self) -> None:
        """Restore previous peripheral selection if still valid."""
        previous = self.peripheral_dongle
        if previous:
            for i in range(self.peripheral_adapter_box.count()):
                if self.peripheral_adapter_box.itemData(i) == previous:
                    self.peripheral_adapter_box.setCurrentIndex(i)
                    return
        self.peripheral_adapter_box.setCurrentIndex(0)

    def on_peripheral_adapter_changed(self, index: int) -> None:
        """Handle peripheral adapter selection change."""
        self.peripheral_dongle = self.peripheral_adapter_box.itemData(index)

    def connect_button(self) -> None:
        """Handle connect button press - start Bluetooth central and ANT+ threads."""
        self.connect_btn.setDisabled(True)
        # self.disconnect_btn.setDisabled(True)

        central_addr = QBluetoothAddress(self.treadmill_dongle)
        peripheral_addr = QBluetoothAddress(self.peripheral_dongle)

        # Start BLE Central (treadmill connection)
        self.thread[1] = central.BleCentral(
            local_device=central_addr,
            blacklist_address=peripheral_addr
        )
        self.thread[1].run()
        self.ftms_connected = True

        # Connect central signals
        self.thread[1].emitter.ftms_td_signal.connect(self.ftms_td)
        self.thread[1].emitter.ftms_st_signal.connect(self.ftms_st)
        self.thread[1].emitter.ftms_ts_signal.connect(self.ftms_ts)
        self.thread[1].emitter.ftms_co_signal.connect(self.test_connect)
        self.thread[1].emitter.central_output.connect(self.received_output)

        # Start ANT+ thread if not running
        if 2 not in self.thread:
            self.thread[2] = antstride.AntSend()
            self.thread[2].start()
            self.thread[2].finished.connect(self.ant_died)

    def received_output(self, data: str) -> None:
        """Handle output from BLE threads."""
        self.write_output(data)

    def ant_died(self) -> None:
        """Restart ANT+ thread if it dies while FTMS connected."""
        if self.ftms_connected:
            if hasattr(self.thread[2], 'stop'):
                self.thread[2].stop()
            self.write_output(DateTime.now().strftime('%H:%M:%S') + " Ant died... reconnect")
            self.thread[2] = antstride.AntSend()
            self.thread[2].start()

    def control_point(self, data: bytes) -> None:
        """Forward control point updates to central thread."""
        if 1 in self.thread:
            self.thread[1].update_ftms(data)

    def test_connect(self, data_is: bool, data_should: bool) -> None:
        """
        Monitor FTMS connection state and handle reconnect/disconnect.

        Args:
            data_is: Current connection state
            data_should: Desired connection state
        """
        self.ftms_connected = data_should

        if data_is and data_should:
            self.connected(data_is)
        elif data_should and not data_is:
            self._reconnect_central()
        elif not data_is and not data_should:
            print("disconnect  - todo")
            #self._handle_disconnect()

        else:
            self.write_output(f"Unknown state: is={data_is}, should={data_should}")
            self.connect_btn.setEnabled(True)
            self.disconnect_btn.setEnabled(True)

    def _reconnect_central(self) -> None:
        """Reconnect central thread after unintended disconnect."""
        self.write_output(DateTime.now().strftime('%H:%M:%S') + " FTMS disconnected unintended... reconnect.")
        if 1 in self.thread:
            self.thread[1].stop()

        central_addr = QBluetoothAddress(self.treadmill_dongle)
        peripheral_addr = QBluetoothAddress(self.peripheral_dongle)
        self.thread[1] = central.BleCentral(
            local_device=central_addr,
            blacklist_address=peripheral_addr
        )
        self.thread[1].run()

        # Reconnect signals
        self.thread[1].emitter.ftms_td_signal.connect(self.ftms_td)
        self.thread[1].emitter.ftms_st_signal.connect(self.ftms_st)
        self.thread[1].emitter.ftms_ts_signal.connect(self.ftms_ts)
        self.thread[1].emitter.ftms_co_signal.connect(self.test_connect)
        self.thread[1].emitter.central_output.connect(self.received_output)

    def _handle_disconnect(self) -> None:
        """Handle intentional disconnect."""
        if 1 in self.thread:
            self.thread[1].stop()
        if 3 in self.thread:
            self.thread[3].stop()

        self.connect_btn.setDisabled(False)
        self.set_button_states(False)
        self.ftms_connected = False
        self.write_output(DateTime.now().strftime('%H:%M:%S') + " No FTMS connected... retry?")

    def connected(self, data: bool) -> None:
        """Handle successful FTMS connection - start peripheral if needed."""
        if self.peripheral_dongle and data:
            self.thread[3] = peripheral.FtmsPeripheral(
                local_device=QBluetoothAddress(self.peripheral_dongle)
            )

        self.disconnect_btn.setDisabled(False)
        self.set_button_states(True)
        self.stop()

        if 3 in self.thread:
            self.thread[3].run()
            self.thread[3].emitter.control_point.connect(self.control_point)
            self.thread[3].emitter.peripheral_output.connect(self.received_output)
            self.thread[3].emitter.peripheral_co_signal.connect(self.peripheral_connected)

    def peripheral_connected(self, data: bool) -> None:
        """Handle peripheral connection state changes."""
        if not data and self.ftms_connected:
            self.write_output(DateTime.now().strftime('%H:%M:%S') + " Peripheral disconnected... rebuild peripheral.")
            if 3 in self.thread:
                self.thread[3].stop()
            time.sleep(1)
            self.thread[3] = peripheral.FtmsPeripheral(
                local_device=QBluetoothAddress(self.peripheral_dongle)
            )
            self.thread[3].run()
            self.thread[3].emitter.control_point.connect(self.control_point)
            self.thread[3].emitter.peripheral_output.connect(self.received_output)
            self.thread[3].emitter.peripheral_co_signal.connect(self.peripheral_connected)

    def ftms_td(self, data: bytes) -> None:
        """Handle FTMS treadmill data update."""
        # Forward to peripheral if running
        if 3 in self.thread:
            self.thread[3].ftms_value = data

        # Parse treadmill data
        payload = data[2:]
        fmt = '<HHBHHHHBBH'  # Speed, Distance, ..., Calories
        self.values = list(struct.unpack(fmt, bytes(payload[:struct.calcsize(fmt)])))

        # Update ANT+ thread
        self.thread[2].treadmill_speed = self.values[0] / 360  # Convert to m/s
        self.thread[2].treadmill_distance = self.values[1]
        self.thread[2].calories = self.values[5]

        self.update_data(self.values)

    def ftms_st(self, data: bytes) -> None:
        """Handle FTMS status update."""
        if 3 in self.thread:
            self.thread[3].ftms_status = data

    def ftms_ts(self, data: bytes) -> None:
        """Handle FTMS training status update."""
        if 3 in self.thread:
            self.thread[3].training_status = data

    def update_data(self, data: list[int]) -> None:
        """Update treadmill data display fields."""
        # Speed in km/h (data[0] is in 0.01 km/h)
        self.speed = data[0] / 100

        # Calculate pace (min/km)
        if data[0] != 0:
            minutes = 6000 / data[0]  # 6000 = 100 * 60 (convert km/h to min/km)
            self.pace = f"{int(minutes)}:{int((minutes - int(minutes)) * 60):02d}"
        else:
            self.pace = "00:00"

        self.distance = data[1] / 1000  # km
        elapsed_seconds = data[9]

        # Format elapsed time
        if elapsed_seconds < 60:
            self.time_elapsed = f"00:{elapsed_seconds:02d}"
        elif elapsed_seconds < 3600:
            self.time_elapsed = f"{elapsed_seconds // 60:02d}:{elapsed_seconds % 60:02d}"
        else:
            hours = elapsed_seconds // 3600
            minutes = (elapsed_seconds % 3600) // 60
            seconds = elapsed_seconds % 60
            self.time_elapsed = f"{hours}:{minutes:02d}:{seconds:02d}"

        self.incline = data[3] / 10  # %
        self.calories = data[5]

        # Update display fields
        display_values = [
            str(round(self.speed, 1)),
            self.pace,
            str(round(self.distance, 3)),
            self.time_elapsed,
            str(round(self.incline, 1)),
            str(self.calories)
        ]

        for field, value in zip(self.data_fields, display_values):
            field.setText(value)

    def disconnect_button(self) -> None:
        """Handle disconnect/close button."""
        if self.disconnect_btn.text() == "Disconnect":
            self._perform_disconnect()
        else:
            self.write_output(DateTime.now().strftime('%H:%M:%S') + " shutting down ...")
            self.stop()
            self.close()

    def _perform_disconnect(self) -> None:
        """Perform disconnect sequence."""
        self.ftms_connected = False

        if 1 in self.thread:
            print("stoppe 1")
            self.thread[1].stop()

        if 3 in self.thread:
            self.thread[3].stop()

        self.set_button_states(False)
        self.connect_btn.setEnabled(True)

        self.disconnect_btn.setEnabled(True)

    def create_data_display(self) -> None:
        """Create treadmill data display section."""
        data_group = QtWidgets.QGroupBox("Treadmill Data")
        data_layout = QtWidgets.QGridLayout()
        data_group.setLayout(data_layout)
        data_group.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)

        data_labels = [
            "Speed (km/h):", "Pace (min/km):", "Distance (km):",
            "Time Elapsed:", "Incline (%):", "Calories Burned:"
        ]

        # Initialize value labels
        data_values = [
            str(self.speed), self.pace, str(self.distance),
            self.time_elapsed, str(self.incline), str(self.calories)
        ]

        self.data_fields = []
        for i, (label, value) in enumerate(zip(data_labels, data_values)):
            lbl = QtWidgets.QLabel(label)
            val = QtWidgets.QLabel(value)
            lbl.setFont(QtGui.QFont("Arial", 16))
            val.setFont(QtGui.QFont("Arial", 20, QtGui.QFont.Bold))
            data_layout.addWidget(lbl, i, 0)
            data_layout.addWidget(val, i, 1)
            self.data_fields.append(val)

        self.layout.addWidget(data_group, 1, 1, 1, 2)

    def create_control_buttons(self) -> None:
        """Create main control buttons (speed, incline, start/pause, stop)."""
        control_group = QtWidgets.QGroupBox("Controls")
        control_layout = QtWidgets.QGridLayout()
        control_group.setLayout(control_layout)

        # Create buttons
        self.increase_speed_button = QtWidgets.QPushButton("Increase Speed")
        self.decrease_speed_button = QtWidgets.QPushButton("Decrease Speed")
        self.increase_incline_button = QtWidgets.QPushButton("Increase Incline")
        self.decrease_incline_button = QtWidgets.QPushButton("Decrease Incline")
        self.start_pause_button = QtWidgets.QPushButton("Start/Pause")
        self.stop_button = QtWidgets.QPushButton("Stop")

        # Configure button styling
        buttons = [
            self.increase_speed_button, self.decrease_speed_button,
            self.increase_incline_button, self.decrease_incline_button,
            self.start_pause_button, self.stop_button
        ]

        for button in buttons:
            button.setMinimumSize(40, 40)
            button.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Expanding)

        # Layout
        control_layout.addWidget(self.increase_speed_button, 0, 2)
        control_layout.addWidget(self.decrease_speed_button, 1, 2)
        control_layout.addWidget(self.increase_incline_button, 0, 0)
        control_layout.addWidget(self.decrease_incline_button, 1, 0)
        control_layout.addWidget(self.start_pause_button, 0, 1)
        control_layout.addWidget(self.stop_button, 1, 1)

        # Connect signals
        self.increase_speed_button.clicked.connect(self.increase_speed)
        self.decrease_speed_button.clicked.connect(self.decrease_speed)
        self.increase_incline_button.clicked.connect(self.increase_incline)
        self.decrease_incline_button.clicked.connect(self.decrease_incline)
        self.start_pause_button.clicked.connect(self.start_pause)
        self.stop_button.clicked.connect(self.stop)

        self.layout.addWidget(control_group, 2, 0, 1, 4)

    def create_pace_buttons(self) -> None:
        """Create preset pace selection buttons."""
        pace_group = QtWidgets.QGroupBox("Pace Selection")
        pace_layout = QtWidgets.QVBoxLayout()
        pace_group.setLayout(pace_layout)

        self.pace_buttons = []
        for pace in ["4:00", "4:30", "5:00", "5:30", "6:00"]:
            btn = QtWidgets.QPushButton(f"Set Pace {pace}")
            btn.setMinimumSize(60, 60)
            btn.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
            btn.clicked.connect(lambda checked, p=pace: self.set_pace(p))
            self.pace_buttons.append(btn)
            pace_layout.addWidget(btn)

        self.layout.addWidget(pace_group, 1, 0, 1, 1)

    def create_incline_buttons(self) -> None:
        """Create preset incline selection buttons."""
        incline_group = QtWidgets.QGroupBox("Incline Selection")
        incline_layout = QtWidgets.QVBoxLayout()
        incline_group.setLayout(incline_layout)

        self.incline_buttons = []
        for incline in [0, 2, 4, 6, 8]:
            btn = QtWidgets.QPushButton(f"Set Incline {incline}%")
            btn.setMinimumSize(60, 60)
            btn.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
            btn.clicked.connect(lambda checked, i=incline: self.set_incline(i))
            self.incline_buttons.append(btn)
            incline_layout.addWidget(btn)

        self.layout.addWidget(incline_group, 1, 3, 1, 1)

    def set_button_states(self, enabled: bool) -> None:
        """Enable/disable control buttons based on connection state."""
        # Control buttons + preset buttons
        buttons = [
                      self.increase_speed_button, self.decrease_speed_button,
                      self.increase_incline_button, self.decrease_incline_button,
                      self.start_pause_button, self.stop_button
                  ] + self.pace_buttons + self.incline_buttons

        # Update disconnect button text
        if enabled:
            self.disconnect_btn.setText("Disconnect")
        else:
            self.disconnect_btn.setText("Close")

        # Set control button states
        for button in buttons:
            button.setEnabled(enabled)

        # Disable connect button when connected
        self.connect_btn.setDisabled(enabled)

    def set_pace(self, pace: str) -> None:
        """Set target pace (convert to speed command)."""
        minutes, seconds = map(int, pace.split(":"))
        target_speed_kmh = 3600 / (minutes * 60 + seconds)  # km/h
        speed_cmd = bytearray([0x02]) + int(target_speed_kmh * 100).to_bytes(2, 'little')
        if 1 in self.thread:
            self.thread[1].update_ftms(speed_cmd)

    def set_incline(self, incline: int) -> None:
        """Set target incline."""
        incline_cmd = bytearray([0x03]) + int(incline * 10).to_bytes(2, 'little')
        if 1 in self.thread:
            self.thread[1].update_ftms(incline_cmd)

    def increase_speed(self) -> None:
        """Increase speed by 0.2 km/h."""
        if not self.values or len(self.values) < 1:
            return
        new_speed = self.values[0] + 20  # 20 = 0.2 km/h * 100
        speed_cmd = bytearray([0x02]) + int(new_speed).to_bytes(2, 'little')
        if 1 in self.thread:
            self.thread[1].update_ftms(speed_cmd)

    def decrease_speed(self) -> None:
        """Decrease speed by 0.2 km/h."""
        if not self.values or len(self.values) < 1:
            return
        new_speed = max(0, self.values[0] - 20)
        speed_cmd = bytearray([0x02]) + int(new_speed).to_bytes(2, 'little')
        if 1 in self.thread:
            self.thread[1].update_ftms(speed_cmd)

    def increase_incline(self) -> None:
        """Increase incline by 0.5%. """
        if not self.values or len(self.values) < 4:
            return
        new_incline = self.values[3] + 5  # 5 = 0.5% * 10
        incline_cmd = bytearray([0x03]) + int(new_incline).to_bytes(2, 'little')
        if 1 in self.thread:
            self.thread[1].update_ftms(incline_cmd)

    def decrease_incline(self) -> None:
        """Decrease incline by 0.5%."""
        if not self.values or len(self.values) < 4:
            return
        new_incline = max(0, self.values[3] - 5)
        incline_cmd = bytearray([0x03]) + int(new_incline).to_bytes(2, 'little')
        if 1 in self.thread:
            self.thread[1].update_ftms(incline_cmd)

    def start_pause(self) -> None:
        """Toggle treadmill start/pause."""
        if 1 in self.thread:
            if not self.running:
                self.thread[1].update_ftms(bytearray([0x07]))  # Start
                self.running = True
            else:
                self.thread[1].update_ftms(bytearray([0x08, 0x02]))  # Pause
                self.running = False

    def stop(self) -> None:
        """Send stop sequence to treadmill."""
        if 1 in self.thread:
            # FTMS stop sequence
            if self.running:
                cmds = [
                    bytearray([0x08, 0x01]),  # Stop
                    # bytearray([0x00]),  # Reset
                    # bytearray([0x01]),  # ?
                    # bytearray([0x00])  # ?
                ]
            else:
                cmds = [
                    bytearray([0x08, 0x01]),  # Stop
                    bytearray([0x00]),  # Reset
                ]
            for cmd in cmds:
                self.thread[1].update_ftms(cmd)
                time.sleep(0.25)

        self.running = False

    def closing(self) -> None:
        """Graceful shutdown - stop all threads."""
        self.ftms_connected = False
        print("Closing...")
        for thread_id, thread in self.thread.items():
            if hasattr(thread, 'stop'):
                thread.stop()
                print(f"Thread {thread_id} stopped.")
        time.sleep(1.5)
        self.close()


    def closeEvent(self, event) -> None:
        """Handle window close event."""
        self.closing()
        event.accept()


if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    app.setStyle(QStyleFactory.create("Fusion"))
    window = TreadmillGUI()
    window.show()
    sys.exit(app.exec())
