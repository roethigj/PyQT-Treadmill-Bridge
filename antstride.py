import time
import threading

from openant.easy.node import Node
from openant.easy.channel import Channel

from PySide6.QtCore import QThread

# Fictive Config of Treadmill

# Definition of Variables
NETWORK_KEY = [0xB9, 0xA5, 0x21, 0xFB, 0xBD, 0x72, 0xC3, 0x45]
Device_Type = 124  # 124 = Stride & Distance Sensor
Device_Number = 12345  # Change if you need.
Channel_Period = 8134
Channel_Frequency = 57


class AntSend(QThread):

    def __init__(self):
        super(AntSend, self).__init__()
        self.ant_message_count = 0
        self.data_page_count = 0

        # Init Variables, needed
        self.last_stride_time = 0
        self.strides_done = 0
        self.distance_accu = 0
        self.distance_last = 0
        self.speed_last = 0
        self.time_rollover = 0
        self.time_rollover_h = 0
        self.time_rollover_l_hex = 0
        self.treadmill_distance_old = 0
        self.treadmill_speed = 0  # m/s
        self.treadmill_cadence = 160
        self.treadmill_distance = 0

        self.treadmill_distance_delta = 0

        self.last_time_event = time.time()
        self.node = Node()
        self.node_thread = None
        self.channel = self.node.new_channel(
            Channel.Type.BIDIRECTIONAL_TRANSMIT, 0x00, 0x00
        )  # Set Channel, Master TX (Bidirectional for interference avoidance)
        self.runner = True

    # Building up the Data Pages
    def create_next_datapage(self):
        # Define Variables
        update_latency = 0

        self.ant_message_count += 1

        # Time Calculations
        elapsed_seconds = time.time() - self.last_time_event
        self.last_time_event = time.time()
        update_latency += elapsed_seconds  # 1Second / 32 = 0,03125
        update_latency = int(update_latency / 0.03125)
        if update_latency > 255:
            update_latency = 255

        # Stride Count, Accumulated strides.
        # This value is incremented once for every two footfalls.
        stride_count_up_value = 60.0 / (self.treadmill_cadence / 2.0)  # In our Example 0,75
        while self.last_stride_time > stride_count_up_value:
            self.strides_done += 1
            self.last_stride_time -= stride_count_up_value
        self.last_stride_time += elapsed_seconds
        if self.strides_done > 255:
            self.strides_done = self.strides_done % 256

        # DISTANCE
        # Accumulated distance, in m-Meters, Rollover = 256
        self.treadmill_distance_delta = self.treadmill_distance - self.treadmill_distance_old
        self.treadmill_distance_old = self.treadmill_distance
        self.distance_accu += self.treadmill_distance_delta
        if self.distance_accu > 255:
            self.distance_accu = self.distance_accu % 256

        distance_h = int(self.distance_accu)  # Integer part
        distance_low_hex = int((self.distance_accu - distance_h) * 16)
        if distance_low_hex > 15:
            distance_low_hex = 15

        # SPEED - Calculation
        var_speed_ms_h = int(self.treadmill_speed)  # INT-Value
        if var_speed_ms_h > 15:
            var_speed_ms_h = 15
        var_speed_ms_l_hex = int((self.treadmill_speed - var_speed_ms_h) * 256)
        if var_speed_ms_l_hex > 255:
            var_speed_ms_l_hex = 255

        # TIME (changes to Distance or Speed will affect if this byte needs to be calculated)
        if self.speed_last != self.treadmill_speed or self.distance_last != self.distance_accu:
            self.time_rollover += elapsed_seconds
            if self.time_rollover > 255:
                self.time_rollover = self.time_rollover % 256

        self.time_rollover_h = int(self.time_rollover)
        if self.time_rollover_h > 255:
            self.time_rollover_h = 255
        self.time_rollover_l_hex = int((self.time_rollover - self.time_rollover_h) * 200)
        if self.time_rollover_l_hex > 255:
            self.time_rollover_l_hex = 255

        self.speed_last = self.treadmill_speed
        self.distance_last = self.distance_accu

        ant_message_payload = [0, 0, 0, 0, 0, 0, 0, 0]

        # Common Data Pages - Send every 65th message, twice consecutively
        if self.ant_message_count == 65 or self.ant_message_count == 66:
            ant_message_payload[0] = 80  # DataPage 80 - Manufacturer Info
            ant_message_payload[1] = 0xFF
            ant_message_payload[2] = 0xFF  # Reserved
            ant_message_payload[3] = 1  # HW Revision
            ant_message_payload[4] = 0xFF  # Manufacturer ID LSB (0xFF = Development)
            ant_message_payload[5] = 0xFF  # Manufacturer ID MSB
            ant_message_payload[6] = 0x01  # Model Number LSB
            ant_message_payload[7] = 0x00  # Model Number MSB

        elif self.ant_message_count == 130 or self.ant_message_count == 131:
            ant_message_payload[0] = 81  # DataPage 81 - Product Info
            ant_message_payload[1] = 0xFF
            ant_message_payload[2] = 0xFF  # Reserved
            ant_message_payload[3] = 1  # SW Revision Supplemental
            ant_message_payload[4] = 0x01  # Serial Number Byte 0 (LSB)
            ant_message_payload[5] = 0x00  # Serial Number Byte 1
            ant_message_payload[6] = 0x00  # Serial Number Byte 2
            ant_message_payload[7] = 0x00  # Serial Number Byte 3 (MSB)

        else:
            # Main Data Page 1
            ant_message_payload[0] = 0x01  # Data Page 1
            ant_message_payload[1] = self.time_rollover_l_hex  # Time Fractional (1/200 sec)
            ant_message_payload[2] = self.time_rollover_h  # Time Integer (seconds)
            ant_message_payload[3] = distance_h  # Distance Integer (meters)
            # Byte 4 - Distance Fractional (upper 4 bits) + Speed Integer (lower 4 bits)
            ant_message_payload[4] = (distance_low_hex << 4) | var_speed_ms_h
            ant_message_payload[5] = var_speed_ms_l_hex  # Speed Fractional (1/256 m/s)
            ant_message_payload[6] = self.strides_done  # Stride Count (required field)
            ant_message_payload[7] = update_latency  # Update Latency (1/32 sec)

        # Reset message count after 131 messages (65 + 65 + 1)
        if self.ant_message_count >= 131:
            self.ant_message_count = 0

        return ant_message_payload

    # TX Event
    def on_event_tx(self, data):
        ant_message_payload = self.create_next_datapage()
        try:
            self.channel.send_broadcast_data(ant_message_payload)
        except OverflowError as e:
            print('overflow-error: Watch disconnected?', e)
            time.sleep(1)
            print('restarting...')
            self.stop()
        except Exception as e:
            print(f'ANT+ transmission error: {e}')

    def node_handler(self):
        self.node.start()

    # Open Channel
    def run(self):
        print("ANT+ Channel is opening...")
        self.node_thread = None

        # CHANNEL CONFIGURATION
        self.node.set_network_key(0x00, NETWORK_KEY)  # Set network key

        self.channel.set_id(
            Device_Number, Device_Type, 5
        )  # Set channel id as <Device Number, Device Type, Transmission Type>
        self.channel.set_period(Channel_Period)  # Set Channel Period (8134 = 4.03 Hz)
        self.channel.set_rf_freq(Channel_Frequency)  # Set Channel Frequency (57 = 2457 MHz)

        # Callback function for each TX event
        self.channel.on_broadcast_tx_data = self.on_event_tx

        self.channel.open()  # Open the ANT-Channel with given configuration
        print("ANT+ Channel is open")

        self.node_thread = threading.Thread(target=self.node_handler)
        self.node_thread.daemon = True
        self.node_thread.start()

        while self.runner:
            QThread.msleep(200)

    def stop(self):
        self.runner = False
        if not self.channel.id:
            print("Closing ANT+ Channel...")
            self.channel.close()
        if self.node:
            print("Closing ANT+ Node...")
            self.node.stop()

        print("Closed ANT+ Channel")
