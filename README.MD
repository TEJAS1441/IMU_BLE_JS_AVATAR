# nu7 Avatar BLE — README

Short description
- Small demo that reads quaternion IMU packets from NU7 BLE devices, forwards them to a local WebSocket hub, and serves a browser app that visualises the data on a 3D avatar.

Components
- python/ble_client.py — BLE client that connects to NU7 devices, parses notifications, and forwards text payloads to the WebSocket hub.
- python/app.js — Node.js WebSocket + static HTTP server (serves the web UI, accepts BLE publisher messages on `/ble` and broadcasts to browser clients on `/ws`).
- 1_js_experiment/* — front-end (script.js, index.html, avatar assets, three.js usage).

Ports
- HTTP (static files): 8000
- WebSocket hub: 8001

Requirements
- Linux (tested with BlueZ for BLE)
- Node.js (>=16)
- Python 3.8+
- System BLE backend (BlueZ), and appropriate permissions to access BLE (may require sudo)

Node dependencies
- ws (WebSocket server)
- optional: three (if serving local node_modules copies)

Python dependencies
- bleak
- websockets
- standard library modules: asyncio, struct, logging, etc.

Quick setup

1. Open a terminal and go to the project folder:
```bash
cd /home/tejas/Documents/nu7/avatar_ble/1_js_experiment
```

2. Install Node deps (from project root):
```bash
# If package.json exists
npm install

# Or install minimal required packages directly
npm install ws three
```

3. Create / activate a Python virtual environment and install Python deps:
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install bleak websockets
```

Configuration (easy toggles)
- BLE client (python/ble_client.py)
  - SEND_INTERVAL_MS — forward cadence in milliseconds (default 50)
  - ENABLE_CACHE_CLEARING — True/False to enable automatic clearing of in-memory cache
  - CACHE_CLEAR_INTERVAL_SEC — interval in seconds between cache clears (default 10)
  - LOG_EVERY_N_NOTIFS — rate-limit logging to avoid I/O stalls

- Node WebSocket server (python/app.js)
  - ENABLE_CACHE_CLEARING — toggle server-side cache clearing
  - CACHE_CLEAR_INTERVAL_MS — interval in milliseconds to clear cache
  - HTTP_PORT / WS_PORT — ports to serve on (defaults 8000 and 8001)

Edit these constants at the top of the respective files to change behavior.

Run the services

1. Start the Node server (static files + WS hub):
```bash
# from project root
node python/app.js
# or, if app.js is at project root:
# node app.js
```
- The server prints the listening ports. Ensure your browser connects to http://localhost:8000.

2. Start the BLE client (python):
```bash
# from project root, with virtualenv active
python3 python/ble_client.py
```
- On Linux, BLE access may require root. If you hit permissions errors, try:
```bash
sudo python3 python/ble_client.py
```

What happens
- ble_client.py connects to configured NU7 MAC addresses, subscribes to the quaternion characteristic, buffers parsed IMU packets into an in-memory cache, and forwards aggregated textual data to ws://localhost:8001/ble at the configured cadence.
- python/app.js accepts incoming `/ble` messages, parses IMU text into JSON { sensors: { IMU1: {x,y,z,w}, ... } } and broadcasts to any connected browser clients at `/ws`.
- Both sides optionally clear their in-memory caches every N seconds/milliseconds (configurable).

Troubleshooting
- Browser shows `Failed to load module script` — ensure the Node static server returns correct Content-Type headers. Restart node server after edits.
- No BLE data — ensure your device is powered and MAC addresses in NU7_MACS are correct; on Linux you may need to run with sudo.
- High CPU / memory growth — enable cache clearing in both files or increase cache clear frequency.
- Check logs:
  - Node console for WebSocket and HTTP requests.
  - Python console for BLE connection and notification logs.

Notes
- The BLE notification rate is determined by the NU7 device firmware and connection parameters. The Python script throttles forwarding to the WS hub via SEND_INTERVAL_MS but cannot force the device to emit faster.
- For production use, consider persisting messages or applying backpressure if browser clients lag.

If you need a sample values or a small script to toggle the config values via environment variables, say which file you want to make dynamic and I will provide the snippet.