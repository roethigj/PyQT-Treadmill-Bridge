from __future__ import annotations
import time
from PySide6.QtBluetooth import (
    QBluetoothUuid,
    QLowEnergyAdvertisingData,
    QLowEnergyAdvertisingParameters,
    QLowEnergyCharacteristicData,
    QLowEnergyController,
    QLowEnergyServiceData,
    QLowEnergyConnectionParameters,
    QLowEnergyDescriptorData,
    QLowEnergyCharacteristic,
)
from PySide6.QtCore import QByteArray, QTimer, Signal, QThread

from qt_ftms import services as ftms_services
from datetime import datetime as DateTime

class WriteEmitter(QThread):
    control_point = Signal(bytearray)
    peripheral_output = Signal(str)
    peripheral_co_signal = Signal(bool)

    def __init__(self, parent=None, runner=False):
        super().__init__(parent)
        self.runner = runner

    def run(self):
        while self.runner:
            QThread.msleep(200)

    def emit_data(self, data: bytearray):
        self.control_point.emit(data)

    def emit_peripheral_co_signal(self, data: bool):
        self.peripheral_co_signal.emit(data)

    def emit_peripheral_output(self, data: str):
        self.peripheral_output.emit(DateTime.now().strftime('%H:%M:%S') + " Peripheral: " + data)

    def stop(self):
        self.runner = False


class FtmsPeripheral:
    control_point = Signal(bytearray)

    def __init__(self, local_device=None):
        super().__init__()

        # ----------------------------------------------------
        # Advertising-Daten
        # ----------------------------------------------------
        self.advertising_data = QLowEnergyAdvertisingData()
        self.advertising_data.setDiscoverability(
            QLowEnergyAdvertisingData.Discoverability.DiscoverabilityGeneral
        )
        self.advertising_data.setIncludePowerLevel(True)
        self.advertising_data.setLocalName("BLE_Bridge")
        self.advertising_data.setServices(
            (QBluetoothUuid(0x180A), QBluetoothUuid(0x1826))
        )

        self.local_device = local_device
        self.le_controller = QLowEnergyController.createPeripheral(self.local_device)
        self.le_controller.connected.connect(self.connected)
        self.le_controller.disconnected.connect(self.reconnect)
        self.le_controller.stateChanged.connect(self.connected)

        # Connection Parameters
        self.connection_parameters = QLowEnergyConnectionParameters()
        self.connection_parameters.setIntervalRange(24, 40)
        self.connection_parameters.setLatency(0)
        self.connection_parameters.setSupervisionTimeout(400)

        # FTMS Values
        self.ftms_value = QByteArray(
            b"\x8C\x05"
            b"\x00\x00\x00\x00\x00\x00\x00\x00"
            b"\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
        )
        self.ftms_status = QByteArray(b"\x00")
        self.training_status = QByteArray(b"\x02\x01")

        self.emitter = WriteEmitter(runner=True)
        self.peripheral_connected = False
        self.notification_timer = QTimer()
        self.services = []

        # ----------------------------------------------------
        # GATT-Services + Characteristics
        # ----------------------------------------------------
        for s_uuid, characteristics in ftms_services.items():
            service_data = QLowEnergyServiceData()
            service_data.setType(
                QLowEnergyServiceData.ServiceType.ServiceTypePrimary
            )
            service_data.setUuid(QBluetoothUuid(s_uuid))

            for c_uuid, prop in characteristics.items():
                char_data = QLowEnergyCharacteristicData()
                char_data.setUuid(QBluetoothUuid(c_uuid))
                char_data.setValue(prop[0])
                char_data.setProperties(prop[1])

                # ------------------------------------------------
                # CCCD hinzufügen, falls Notify unterstützt wird
                # ------------------------------------------------
                if QLowEnergyCharacteristic.PropertyType.Notify in prop[1]:
                    cccd = QLowEnergyDescriptorData(
                        QBluetoothUuid(QBluetoothUuid.DescriptorType.ClientCharacteristicConfiguration),
                        QByteArray(b"\x00\x00"),
                    )
                    # Qt6/PySide6: Berechtigungen für Descriptor setzen
                    cccd.setReadPermissions(True)
                    cccd.setWritePermissions(True)
                    char_data.addDescriptor(cccd)

                service_data.addCharacteristic(char_data)

            service = self.le_controller.addService(service_data)
            service.characteristicChanged.connect(self.write_cb)
            self.services.append(service)

        # Periodische Notifications
        self.notification_timer.timeout.connect(self.notification_provider)
        self.notification_timer.start(500)

    def run(self):
        self.le_controller.startAdvertising(
            QLowEnergyAdvertisingParameters(),
            self.advertising_data,
            self.advertising_data,
        )
        self.emitter.start()

    def connected(self, state):
        if state == QLowEnergyController.ControllerState.ConnectedState:
            self.peripheral_connected = True
            self.emitter.emit_peripheral_output("Connected.")
        elif state == QLowEnergyController.ControllerState.UnconnectedState:
            self.peripheral_connected = False
            self.emitter.emit_peripheral_co_signal(False)

    def reconnect(self):
        self.emitter.emit_peripheral_output("Connection lost.")
        self.peripheral_connected = False
        self.emitter.emit_peripheral_co_signal(False)

    def notification_provider(self):
        for service in self.services:
            for char in service.characteristics():
                if QLowEnergyCharacteristic.PropertyType.Notify in char.properties():
                    if char.uuid() == QBluetoothUuid(0x2ACD):
                        service.writeCharacteristic(char, self.ftms_value)
                    elif char.uuid() == QBluetoothUuid(0x2ADA):
                        service.writeCharacteristic(char, self.ftms_status)
                    elif char.uuid() == QBluetoothUuid(0x2AD3):
                        service.writeCharacteristic(char, self.training_status)

    def write_cb(self, char, value):
        self.emitter.emit_data(value)

    def stop(self):
        """Sicheres Beenden: Advertising, Timer, Disconnect und Referenzen löschen."""
        print("FtmsPeripheral: Stopping all components...")
        print("FtmsPeripheral: Stopping...")
        self.emitter.stop()
        self.emitter.wait(2000)  # Länger warten
        self.notification_timer.stop()
        try:
            self.le_controller.stopAdvertising()
            time.sleep(0.5)
            self.le_controller.disconnectFromDevice()
            time.sleep(1.0)  # BlueZ Reset-Zeit
        except:
            pass
        self.le_controller = None
        self.services.clear()
        self.services = []

        self.peripheral_connected = False

        print("FtmsPeripheral: All components stopped safely.")
