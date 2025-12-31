import asyncio
import datetime
import logging
import os
import struct
from typing import Dict, Optional
import time
from bleak import BleakClient, BleakScanner
from websockets.sync.client import connect

# ======================
# CONFIGURATION
# ======================

NU7_MACS = [
    "00:18:80:72:47:91",
    "00:18:80:AF:58:63",
]

QUAT_CHAR_UUID = "12345678-1234-1234-1234-1234567890AC"
MTU_REQUEST_SIZE = 70

LOG_FILE = f"nu7_log_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
LOG_TO_FILE = False

# How often to forward accumulated IMU data to the websocket (milliseconds)
SEND_INTERVAL_MS = 50  # e.g., 50 ms ≈ 20 Hz

# Reduce log spam for high-rate notifications
LOG_EVERY_N_NOTIFS = 20

# Cache clearing configuration
ENABLE_CACHE_CLEARING = True  # Set to False to disable cache clearing
CACHE_CLEAR_INTERVAL_SEC = 10  # Clear cache every N seconds

# Pre-built struct for faster unpacking
QUAT_STRUCT = struct.Struct("<hhhh")

# ======================
# STATE
# ======================

connected_devices: Dict[str, BleakClient] = {}
quaternion_data: Dict[str, Dict[int, bytes]] = {}
notif_counts: Dict[str, int] = {}
device_names: Dict[str, str] = {}
last_cache_clear_time = time.time()  # Track last clear time

clear = lambda: os.system("cls" if os.name == "nt" else "clear")

# ======================
# LOGGING SETUP
# ======================

logger = logging.getLogger()
logger.setLevel(logging.INFO)

ch = logging.StreamHandler()
ch.setLevel(logging.INFO)
fmt = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
ch.setFormatter(fmt)
logger.addHandler(ch)

if LOG_TO_FILE:
    fh = logging.FileHandler(LOG_FILE)
    fh.setLevel(logging.INFO)
    fh.setFormatter(fmt)
    logger.addHandler(fh)


def enable_file_logging(enable: bool):
    """Toggle file logging at runtime."""
    global LOG_TO_FILE
    LOG_TO_FILE = bool(enable)

    # remove existing file handlers
    for h in list(logger.handlers):
        if isinstance(h, logging.FileHandler):
            logger.removeHandler(h)

    if LOG_TO_FILE:
        fh = logging.FileHandler(LOG_FILE)
        fh.setLevel(logging.INFO)
        fh.setFormatter(fmt)
        logger.addHandler(fh)


# ======================
# HELPERS
# ======================

def format_quaternion_data(device_mac: str) -> str:
    imu_map = quaternion_data.get(device_mac, {})
    name = device_names.get(device_mac, "Unknown")
    lines = [f"Data from {device_mac} ({name}):"]
    for imu_id in sorted(imu_map.keys()):
        data = imu_map[imu_id]
        qx, qy, qz, qw = QUAT_STRUCT.unpack(data)
        lines.append(
            f"IMU{imu_id} qx = {qx/16384.0:.4f} qy = {qy/16384.0:.4f} "
            f"qz = {qz/16384.0:.4f} qw = {qw/16384.0:.4f}"
        )
    return "\n".join(lines)


def send_all_device_data_to_websocket():
    """Collect data from all connected devices and push as one message."""
    global last_cache_clear_time
    
    if not quaternion_data:
        return

    all_lines = []
    for device_mac in sorted(quaternion_data.keys()):
        imu_map = quaternion_data[device_mac]
        name = device_names.get(device_mac, "Unknown")
        all_lines.append(f"Data from {device_mac} ({name}):")
        for imu_id in sorted(imu_map.keys()):
            data = imu_map[imu_id]
            qx, qy, qz, qw = QUAT_STRUCT.unpack(data)
            all_lines.append(
                f"IMU{imu_id} qx = {qx/16384.0:.4f} qy = {qy/16384.0:.4f} "
                f"qz = {qz/16384.0:.4f} qw = {qw/16384.0:.4f}"
            )

    if all_lines:
        msg = "\n".join(all_lines)
        try:
            with connect("ws://localhost:8001/ble") as ws:
                ws.send(msg)
        except Exception as e:
            logging.error(f"WebSocket send error: {e}")

    # Clear cache if enabled and interval exceeded
    if ENABLE_CACHE_CLEARING:
        current_time = time.time()
        if current_time - last_cache_clear_time >= CACHE_CLEAR_INTERVAL_SEC:
            quaternion_data.clear()
            notif_counts.clear()
            last_cache_clear_time = current_time
            logging.info(f"Cache cleared (interval: {CACHE_CLEAR_INTERVAL_SEC}s)")

def notification_handler(mac: str):
    mv_slice = memoryview  # local bind for speed

    def handler(sender, data: bytes):
        try:
            mv = mv_slice(data)
            offset = 0
            local = {}
            ln = len(mv)
            while offset + 9 <= ln:
                imu_id = mv[offset]
                imu_data = mv[offset + 1 : offset + 9].tobytes()  # small copy, safer than view
                local[imu_id] = imu_data
                offset += 9
            if local:
                quaternion_data[mac] = local
                c = notif_counts.get(mac, 0) + 1
                notif_counts[mac] = c
                if c % LOG_EVERY_N_NOTIFS == 0:
                    logging.info(f"{mac}: received {len(local)} IMU packets (x{LOG_EVERY_N_NOTIFS})")
        except Exception as e:
            logging.error(f"{mac}: Notification parse error: {e}")

    return handler


# ======================
# BLE CONNECTION FLOW
# ======================


async def connect_to_nu7(mac: str) -> bool:
    try:
        logging.info(f"Attempting to connect to {mac}...")
        client = BleakClient(mac)
        await client.connect()
        logging.info(f"Connected to {mac}. (MTU negotiation not supported on Windows)")
        connected_devices[mac] = client
        return True
    except Exception as e:
        logging.error(f"Connection failed for {mac}: {e}")
        return False


async def disconnect_all():
    for mac, client in list(connected_devices.items()):
        try:
            await client.stop_notify(QUAT_CHAR_UUID)
        except Exception:
            pass
        try:
            await client.disconnect()
            logging.info(f"Disconnected from {mac}")
        except Exception as e:
            logging.warning(f"Error disconnecting {mac}: {e}")
    connected_devices.clear()


async def stop_notifications():
    for mac, client in list(connected_devices.items()):
        try:
            await client.stop_notify(QUAT_CHAR_UUID)
            logging.info(f"Stopped notify from {mac}")
        except Exception as e:
            logging.warning(f"Notify stop failed for {mac}: {e}")


async def reconnect_lost():
    for mac in list(connected_devices):
        client = connected_devices[mac]
        if not client.is_connected:
            logging.warning(f"{mac} disconnected. Attempting to reconnect...")
            try:
                await client.connect()
                await client.start_notify(QUAT_CHAR_UUID, notification_handler(mac))
                logging.info(f"{mac} reconnected successfully")
            except Exception as e:
                logging.error(f"Reconnection failed for {mac}: {e}")
                del connected_devices[mac]


async def get_advertised_names():
    devices = await BleakScanner.discover(timeout=5.0)
    return {
        dev.address.upper(): dev.name
        for dev in devices
        if dev.name and dev.name.startswith("NU7")
    }


async def scan_and_connect() -> bool:
    global device_names
    logging.info("Attempting direct connection to known NU7 MACs.")
    found = False

    adv_map = await get_advertised_names()

    for mac in NU7_MACS:
        if mac in connected_devices:
            logging.info(f"Already connected to NU7 MAC {mac} ({device_names.get(mac, 'NU7')}).")
            continue

        if mac not in adv_map:
            logging.info(f"NU7 MAC {mac} not found in scan results.")
            continue

        try:
            logging.info(f"Attempting direct connection to known NU7 MAC {mac} ({adv_map.get(mac, 'NU7')}).")
            result = await connect_to_nu7(mac)
            if result:
                found = True
                device_names[mac] = adv_map.get(mac, "NU7")
                logging.info(f"Connected to {mac} ({device_names[mac]})")
            else:
                logging.info(f"NU7 MAC {mac} device not found.")
            if len(connected_devices) >= 2:
                break
        except Exception as e:
            logging.error(f"Direct connect error for {mac}: {e}")

    return found


# ======================
# INTERACTIVE STAGE 2
# ======================


async def stage2():
    import threading

    for mac, client in connected_devices.items():
        await client.start_notify(QUAT_CHAR_UUID, notification_handler(mac))
        logging.info(f"Started notify on {mac} in stage 2.")

    user_choice: Optional[str] = None

    def read_input():
        nonlocal user_choice
        while user_choice not in ("1", "2"):
            choice = input().strip()
            if choice in ("1", "2"):
                user_choice = choice

    input_thread = threading.Thread(target=read_input, daemon=True)
    input_thread.start()

    try:
        while user_choice not in ("1", "2"):
            clear()
            print("option 1: stop\noption 2: exit\n")
            for mac in connected_devices:
                fmt_data = format_quaternion_data(mac)
                print(fmt_data)
                logging.info(fmt_data)

            send_all_device_data_to_websocket()
            print("\n(Type your choice and press Enter)")

            await reconnect_lost()
            await asyncio.sleep(max(SEND_INTERVAL_MS / 1000.0, 0.001))
    finally:
        if user_choice == "1":
            await stop_notifications()
        elif user_choice == "2":
            await disconnect_all()


# ======================
# MAIN MENU LOOP
# ======================


async def main_loop():
    while True:
        if not connected_devices:
            print("option 1: scan and connect NU7 devices\noption 2: exit")
            choice = input().strip()
            if choice == "1":
                await scan_and_connect()
            elif choice == "2":
                await disconnect_all()
                break
        elif len(connected_devices) < 2:
            print("option 1: scan and connect to 2nd NU7 device\noption 2: Start readings\noption 3: exit")
            choice = input().strip()
            if choice == "1":
                await scan_and_connect()
            elif choice == "2":
                await stage2()
            elif choice == "3":
                await disconnect_all()
                break
        else:
            print("Both device are connected")
            print("option 1: Start readings\noption 2: exit")
            choice = input().strip()
            if choice == "1":
                await stage2()
            elif choice == "2":
                await disconnect_all()
                break


if __name__ == "__main__":
    try:
        asyncio.run(main_loop())
    except KeyboardInterrupt:
        asyncio.run(disconnect_all())
        print("\nExited cleanly.")
        