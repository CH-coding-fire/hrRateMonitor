import asyncio
import functools
import threading
import traceback
from datetime import datetime

from flask import Flask, render_template, request, jsonify
from flask_socketio import SocketIO

import database

# Ensure prints from daemon threads flush immediately
_builtin_print = functools.partial(print, flush=True)


def print(*args, **kwargs):
    """Timestamped print for easier log reading."""
    ts = datetime.now().strftime("%H:%M:%S")
    _builtin_print(f"[{ts}]", *args, **kwargs)

app = Flask(__name__)
app.config["SECRET_KEY"] = "polar-h10-hr-monitor"
socketio = SocketIO(app, async_mode="threading", cors_allowed_origins="*")

# BLE Constants
HR_MEASUREMENT_UUID = "00002a37-0000-1000-8000-00805f9b34fb"

# Global reference to BLE thread
ble_thread = None


# ─────────────────────────────────────────────
#  BLE Background Thread
# ─────────────────────────────────────────────
class PolarH10Thread(threading.Thread):
    """Background thread that connects to a Polar H10 and streams HR data."""

    def __init__(self):
        super().__init__(daemon=True)
        self.connected = False
        self.device_name = None

    def run(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(self._main_loop())

    async def _main_loop(self):
        from bleak import BleakScanner, BleakClient

        while True:
            try:
                # ── Scan ──
                print("Scanning for Polar H10 (10s timeout)...")
                socketio.emit("ble_status", {"status": "scanning"})

                device = None
                devices = await BleakScanner.discover(timeout=10)
                print(f"Scan complete. Found {len(devices)} BLE device(s):")
                for d in devices:
                    rssi = getattr(d, "rssi", "N/A")
                    print(f"  - {d.name or '(unnamed)'} | {d.address} | RSSI: {rssi}")
                    if d.name and "Polar H10" in d.name:
                        device = d

                if device is None:
                    print("Polar H10 not found among scanned devices. Retrying in 5s...")
                    socketio.emit("ble_status", {"status": "not_found"})
                    await asyncio.sleep(5)
                    continue

                # ── Connect ──
                rssi = getattr(device, "rssi", "N/A")
                print(f"Found {device.name} ({device.address}, RSSI: {rssi}). Connecting...")

                disconnected = asyncio.Event()

                def on_disconnect(_client):
                    print("Polar H10 disconnected!")
                    self.connected = False
                    socketio.emit("ble_status", {"status": "disconnected"})
                    disconnected.set()

                async with BleakClient(
                    device, disconnected_callback=on_disconnect
                ) as client:
                    self.connected = True
                    self.device_name = device.name
                    print(f"Connected to {device.name}!")

                    # Give Windows BLE stack time to fully resolve GATT services
                    print("Waiting for GATT services to settle...")
                    await asyncio.sleep(2)

                    # Log available services
                    print("Discovering services...")
                    for service in client.services:
                        print(f"  Service: {service.uuid} ({service.description})")
                        for char in service.characteristics:
                            props = ", ".join(char.properties)
                            print(f"    Char: {char.uuid} [{props}]")

                    # Verify HR characteristic exists before subscribing
                    hr_char = client.services.get_characteristic(
                        HR_MEASUREMENT_UUID
                    )
                    if hr_char is None:
                        print("HR characteristic NOT found! "
                              "Will disconnect and retry...")
                        self.connected = False
                        continue

                    socketio.emit(
                        "ble_status",
                        {"status": "connected", "device": device.name},
                    )

                    # ── Subscribe to HR notifications ──
                    def hr_handler(_sender, data):
                        flags = data[0]
                        # Bit 0: 0 = uint8 BPM, 1 = uint16 BPM
                        if flags & 0x01:
                            bpm = int.from_bytes(data[1:3], byteorder="little")
                            offset = 3
                        else:
                            bpm = data[1]
                            offset = 2

                        # Bit 4: RR-interval data present
                        rr_intervals = []
                        if flags & 0x10:
                            while offset + 1 < len(data):
                                rr_raw = int.from_bytes(
                                    data[offset : offset + 2], byteorder="little"
                                )
                                rr_ms = round(rr_raw / 1024.0 * 1000.0, 1)
                                rr_intervals.append(rr_ms)
                                offset += 2

                        rr = rr_intervals[0] if rr_intervals else None
                        ts = database.insert_reading(bpm, rr)

                        rr_str = f", RR: {rr}ms" if rr else ""
                        print(f"HR: {bpm} bpm{rr_str} (raw: {data.hex()})")

                        socketio.emit(
                            "hr_data",
                            {"timestamp": ts, "bpm": bpm, "rr_interval": rr},
                        )

                    await client.start_notify(HR_MEASUREMENT_UUID, hr_handler)
                    print("Streaming heart rate data...")

                    # Wait until the device disconnects
                    await disconnected.wait()

            except Exception as e:
                print(f"BLE error: {e}")
                print(f"Traceback:\n{traceback.format_exc()}")
                self.connected = False
                socketio.emit(
                    "ble_status", {"status": "error", "message": str(e)}
                )

            print("Reconnecting in 5 seconds...")
            await asyncio.sleep(5)


# ─────────────────────────────────────────────
#  Routes
# ─────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/readings")
def api_readings():
    """Return HR readings as JSON. Optional ?since=<unix_timestamp> filter."""
    since = request.args.get("since", type=float)
    readings = database.get_readings(since_timestamp=since)
    return jsonify(readings)


# ─────────────────────────────────────────────
#  SocketIO Events
# ─────────────────────────────────────────────
@socketio.on("connect")
def on_connect():
    print("Browser connected")
    if ble_thread and ble_thread.connected:
        socketio.emit(
            "ble_status",
            {"status": "connected", "device": ble_thread.device_name},
            to=request.sid,
        )
    else:
        socketio.emit("ble_status", {"status": "disconnected"}, to=request.sid)


# ─────────────────────────────────────────────
#  Entry Point
# ─────────────────────────────────────────────
if __name__ == "__main__":
    database.init_db()
    print("Database initialized.")

    ble_thread = PolarH10Thread()
    ble_thread.start()
    print("BLE thread started.")

    print("Starting server at http://localhost:5100")
    socketio.run(app, host="0.0.0.0", port=5100, debug=False,
                 allow_unsafe_werkzeug=True)
