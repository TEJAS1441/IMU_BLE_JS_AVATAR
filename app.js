const http = require('http');
const fs = require('fs');
const path = require('path');
const { URL } = require('url');
const { WebSocketServer } = require('ws');

// Cache clearing configuration
const ENABLE_CACHE_CLEARING = true;  // Set to false to disable cache clearing
const CACHE_CLEAR_INTERVAL_MS = 10000;  // Clear cache every N milliseconds (10s)

// =========================
// MIME TYPE MAPPING
// =========================
const MIME_TYPES = {
  '.html': 'text/html',
  '.js': 'text/javascript',
  '.mjs': 'text/javascript',
  '.css': 'text/css',
  '.json': 'application/json',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.svg': 'image/svg+xml',
  '.wasm': 'application/wasm',
  '.glb': 'model/gltf-binary',
  '.gltf': 'model/gltf+json',
};

function getMimeType(filePath) {
  const ext = path.extname(filePath).toLowerCase();
  return MIME_TYPES[ext] || 'application/octet-stream';
}

// =========================
// HTTP SERVER (PORT 8000)
// =========================
const HTTP_PORT = 8000;
const WEB_ROOT = process.cwd();

const httpServer = http.createServer((req, res) => {
  const requestUrl = new URL(req.url, `http://${req.headers.host}`);
  let pathname = decodeURIComponent(requestUrl.pathname);

  if (pathname.endsWith('/')) {
    pathname = path.join(pathname, 'index.html');
  }

  const filePath = path.join(WEB_ROOT, pathname);

  if (!filePath.startsWith(WEB_ROOT)) {
    res.writeHead(403);
    res.end('Forbidden');
    return;
  }

  fs.stat(filePath, (err, stats) => {
    if (err || !stats.isFile()) {
      res.writeHead(404);
      res.end('Not found');
      return;
    }

    const mimeType = getMimeType(filePath);
    res.writeHead(200, { 'Content-Type': mimeType });
    const stream = fs.createReadStream(filePath);
    stream.on('error', () => {
      res.writeHead(500);
      res.end('Server error');
    });
    stream.pipe(res);
  });
});

httpServer.listen(HTTP_PORT, '0.0.0.0', () => {
  console.log(`HTTP server running at http://localhost:${HTTP_PORT}`);
});

// =========================
// IMU PARSER
// =========================
const RE_IMU = /IMU\s*(\d+)\s+qx\s*=\s*([-0-9.eE]+)\s+qy\s*=\s*([-0-9.eE]+)\s+qz\s*=\s*([-0-9.eE]+)\s+qw\s*=\s*([-0-9.eE]+)/g;

function parseImuText(text) {
  const records = [];
  for (const match of text.matchAll(RE_IMU)) {
    records.push({
      imu: Number(match[1]),
      x: Number(match[2]),
      y: Number(match[3]),
      z: Number(match[4]),
      w: Number(match[5]),
    });
  }
  return records;
}

// =========================
// WEBSOCKET STATE (PORT 8001)
// =========================
const WS_PORT = 8001;
const browserClients = new Set();
const imuCache = {};  // Store IMU data per BLE client
let lastCacheClearTime = Date.now();

console.log(`WebSocket server running on ws://localhost:${WS_PORT}`);
console.log(`  Browser -> ws://localhost:${WS_PORT}/ws`);
console.log(`  BLE     -> ws://localhost:${WS_PORT}/ble`);
console.log(`Cache clearing: ${ENABLE_CACHE_CLEARING ? 'ENABLED' : 'DISABLED'} (interval: ${CACHE_CLEAR_INTERVAL_MS}ms)`);

const wss = new WebSocketServer({ host: '0.0.0.0', port: WS_PORT });

wss.on('connection', (ws, req) => {
  const { pathname } = new URL(req.url, 'ws://localhost');
  console.log(`WebSocket connected: ${pathname}`);

  if (pathname === '/ws') {
    browserClients.add(ws);
    console.log('Browser connected');

    ws.on('close', () => {
      browserClients.delete(ws);
      console.log('Browser disconnected');
    });
  } else if (pathname === '/ble') {
    console.log('BLE client connected');

    ws.on('message', (raw) => {
      const msg = typeof raw === 'string' ? raw : raw.toString();
      if (!msg) return;

      console.log('\nBLE MESSAGE:\n', msg);
      const records = parseImuText(msg);

      const payload = { sensors: {} };
      for (const r of records) {
        payload.sensors[`IMU${r.imu}`] = {
          x: r.x,
          y: r.y,
          z: r.z,
          w: r.w,
        };
      }

      const text = JSON.stringify(payload);
      console.log('Broadcasting:', text);

      for (const client of Array.from(browserClients)) {
        if (client.readyState === client.OPEN) {
          client.send(text);
        } else {
          browserClients.delete(client);
        }
      }

      // Clear cache if enabled and interval exceeded
      if (ENABLE_CACHE_CLEARING) {
        const currentTime = Date.now();
        if (currentTime - lastCacheClearTime >= CACHE_CLEAR_INTERVAL_MS) {
          Object.keys(imuCache).forEach(key => delete imuCache[key]);
          lastCacheClearTime = currentTime;
          console.log(`Cache cleared (interval: ${CACHE_CLEAR_INTERVAL_MS}ms)`);
        }
      }
    });

    ws.on('close', () => {
      console.log('BLE client disconnected');
    });
  } else {
    ws.close();
  }

  ws.on('error', (err) => {
    console.error('WebSocket error:', err.message);
  });
});