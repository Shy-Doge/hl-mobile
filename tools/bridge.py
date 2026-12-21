#!/usr/bin/env python3
"""hlbridge — small WebSocket<->UDP bridge that gives HL Mobile a network.

Browsers cannot send UDP, but the Xash3D engine inside the WASM build asks
JavaScript for every datagram it wants to send (see js/relay.js). This bridge
runs on the same machine as the browser (phone: Termux; PC: any Python) and
forwards those datagrams to real Half-Life servers over plain UDP.

Why localhost works from https:// GitHub Pages: browsers exempt ws://127.0.0.1
from the mixed-content rule, so a secure page may open a plain WebSocket to a
helper running on the same device.

Datagram frame (binary WebSocket message, same layout in both directions):
    byte 0     version (1)
    byte 1     address family (1 = IPv4)
    bytes 2-5  IPv4 address
    bytes 6-7  port, big-endian
    bytes 8..  payload
Replies from the bridge carry the SOURCE address of the server that answered.

Text WebSocket messages are JSON control messages:
    {"op": "ping"}            -> {"op": "pong", "t": <echo>}
    {"op": "info"}            -> {"op": "info", "bridge": "hlbridge",
                                  "version": ..., "udp_port": N, "sid": "..."}
    {"op": "close"}           -> tear this session down (socket + grace entry)
    Anything else             -> {"op": "error", "msg": "..."}

Virtual master server (in-game "Servidores Internet" menu): the Xash engine
queries UDP masters with an A2M request ("1\xff"+info) and never speaks HTTP
itself. When a datagram arrives addressed to 127.0.0.1:27010 (xash servers) or
127.0.0.1:27011 (GoldSrc/Steam servers) starting with "1\xff", the bridge does
NOT forward it: it answers with the FWGS public list (https://xash.su/server-
list, cached MASTER_CACHE_SECONDS) encoded in the engine's binary M2A format.
js/app.js registers both with `addmaster` once the engine is up. The engine
then A2S-probes the servers through the normal forwarding path above.

Session stickiness (?sid=<id> in the WebSocket URL): every browser page gets a
private UDP socket (the Holder below) so several players can share one bridge.
If the page reloads and reconnects with the same sid within GRACE_SECONDS the
SAME UDP socket is reused and stays listening the whole time; otherwise the
game server sees a new client address and drops the connection. The sid never
leaves the device.

Usage:
    python3 tools/bridge.py                 # ws://127.0.0.1:8090/relay
    python3 tools/bridge.py 9000 --lan      # also reachable from the LAN
"""
import argparse
import base64
import hashlib
import json
import re
import socket
import struct
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlparse

VERSION = '1.1.0'
WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
FRAME_HDR = 8            # version + af + ip(4) + port(2)
MAX_DGRAM = 4096         # largest payload we accept (engine packets are < 1400)
RATE_PER_SEC = 3000      # datagrams per session per second (burst = same)
GRACE_SECONDS = 180.0    # keep the UDP socket alive for a sid this long

# ---- virtual master server (see module docstring) ----
A2M_REQUEST = b'1\xff'               # engine/common/protocol.h A2M_SCAN_REQUEST
M2A_SERVERSLIST = b'f\n'             # engine/common/protocol.h M2A_SERVERSLIST
MASTER_PORTS = (27010, 27011)        # 27010 = xash (proto 49), 27011 = GoldSrc/Steam (48)
MASTER_URL = 'https://xash.su/server-list/v1/servers/{}'
MASTER_CACHE_SECONDS = 120.0         # upstream sends max-age=600; refresh sooner
MASTER_MAX_SERVERS = 220             # keeps the answer inside one datagram

holders_lock = threading.Lock()
holders = {}             # sid -> Holder
master_lock = threading.Lock()
master_cache = {}        # gamedir -> (monotonic time, {'ip': [...], 'gs': [...]})


def log(*a):
    print(time.strftime('[%H:%M:%S]'), *a, flush=True)


# ---------------------------------------------------------------- WebSocket

def ws_handshake(h):
    """Complete the RFC6455 handshake on a BaseHTTPRequestHandler. True on success."""
    if (h.headers.get('Upgrade') or '').lower() != 'websocket':
        h.send_error(426, 'WebSocket upgrade required')
        return False
    key = h.headers.get('Sec-WebSocket-Key')
    if not key:
        h.send_error(400, 'missing Sec-WebSocket-Key')
        return False
    accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
    h.send_response(101, 'Switching Protocols')
    h.send_header('Upgrade', 'websocket')
    h.send_header('Connection', 'Upgrade')
    h.send_header('Sec-WebSocket-Accept', accept)
    h.end_headers()
    return True


class WsConn:
    """Minimal RFC6455 endpoint over an already-upgraded socket (server side)."""

    def __init__(self, sock, rfile):
        self.sock = sock
        self.rfile = rfile
        self.lock = threading.Lock()
        self.alive = True

    def _recv(self, n):
        data = bytearray()
        while len(data) < n:
            chunk = self.rfile.read(n - len(data))
            if not chunk:
                raise ConnectionError('socket closed')
            data += chunk
        return data

    def read_frame(self):
        b0, b1 = self._recv(2)
        opcode = b0 & 0x0F
        fin = bool(b0 & 0x80)
        masked = bool(b1 & 0x80)
        ln = b1 & 0x7F
        if ln == 126:
            ln = struct.unpack('>H', self._recv(2))[0]
        elif ln == 127:
            ln = struct.unpack('>Q', self._recv(8))[0]
            if ln > MAX_DGRAM * 4:
                raise ConnectionError('frame too large')
        mask = self._recv(4) if masked else None
        payload = self._recv(ln) if ln else b''
        if mask:
            payload = bytes(c ^ mask[i & 3] for i, c in enumerate(payload))
        return opcode, fin, payload

    def send_frame(self, opcode, payload):
        if not self.alive:
            return False
        hdr = bytearray([0x80 | opcode])
        n = len(payload)
        if n < 126:
            hdr.append(n)
        elif n < 65536:
            hdr += b'\x7e' + struct.pack('>H', n)
        else:
            hdr += b'\x7f' + struct.pack('>Q', n)
        with self.lock:
            try:
                self.sock.sendall(bytes(hdr) + payload)
                return True
            except OSError:
                self.alive = False
                return False

    def send_text(self, obj):
        return self.send_frame(0x1, json.dumps(obj).encode())

    def send_binary(self, data):
        return self.send_frame(0x2, data)

    def close(self, code=1000):
        # Best effort: a close frame with the status code, then mark dead.
        self.send_frame(0x8, struct.pack('>H', code))
        self.alive = False


# ---------------------------------------------------------------- virtual master


def parse_master_list(body):
    """Parse 'ip <a>:<p>' / 'gs <a>:<p>' lines (xash.su format).

    Returns {'ip': [(packed_ip, port)], 'gs': [...]}. Entries we cannot make
    sense of (IPv6, junk) are skipped: this relay is IPv4-only anyway.
    """
    out = {'ip': [], 'gs': []}
    for line in body.decode('utf-8', 'replace').splitlines():
        parts = line.split()
        if len(parts) != 2 or parts[0] not in out:
            continue
        host, sep, port = parts[1].rpartition(':')
        if not sep:
            host, port = parts[1], '27015'   # no port -> default HL server port
        try:
            out[parts[0]].append((socket.inet_aton(host), int(port)))
        except (OSError, ValueError):
            continue
    return out


def a2m_gamedir(payload):
    """Extract \\gamedir\\<dir> from an A2M_SCAN_REQUEST payload."""
    m = re.search(rb'\\gamedir\\([^\\\s]+)', payload)
    return m.group(1).decode('ascii', 'replace') if m else 'valve'


def fetch_masterlist(gamedir):
    """Master list for a gamedir, cached in memory.

    Anything unknown or failing falls back to the generic 'valve' list — FWGS
    only publishes a handful of game folders. A stale cache beats an empty
    menu when the network is having a bad day.
    """
    key = gamedir or 'valve'
    with master_lock:
        hit = master_cache.get(key)
        if hit and time.monotonic() - hit[0] < MASTER_CACHE_SECONDS:
            return hit[1]
    try:
        with urllib.request.urlopen(MASTER_URL.format(quote(key, safe='')), timeout=5) as r:
            parsed = parse_master_list(r.read(262144))
        if key != 'valve' and not (parsed['ip'] or parsed['gs']):
            return fetch_masterlist('valve')
    except Exception as e:
        if key != 'valve':
            return fetch_masterlist('valve')
        parsed = hit[1] if hit else {'ip': [], 'gs': []}
        log(f'master: fetch falhou, sirvo {"cache" if hit else "lista vazia"} ({e})')
    with master_lock:
        master_cache[key] = (time.monotonic(), parsed)
    return parsed


def build_master_reply(servers, proto_current=True):
    """Encode servers the way CL_ServerList (engine/client/cl_main.c) reads them:

    0xFFFFFFFF + "f\\n" + [0x7f + key(4) + reserved(1), xash proto only]
    + (ip[4] + port BE[2])* + terminator 0.0.0.0:0 (the engine reads 4+2 bytes
      per record and stops when the port is 0, so the terminator is a full one).
    """
    reply = b'\xff\xff\xff\xff' + M2A_SERVERSLIST
    if proto_current:
        reply += b'\x7f' + struct.pack('<I', 0) + b'\x00'   # key ext: dead, but parsed
    for packed, port in servers[:MASTER_MAX_SERVERS]:
        reply += packed + struct.pack('>H', port)
    return reply + b'\x00' * 6


# ---------------------------------------------------------------- holder

class Holder:
    """One sid: a private UDP socket plus its permanent reader thread.

    The reader outlives WebSocket connections; it forwards packets to whatever
    ws is currently attached (None while the page is reloading). This is what
    makes reconnects race-free: the socket keeps listening the whole time and
    there is never an old reader stealing packets from a new connection.
    """

    def __init__(self, sid):
        self.sid = sid
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(('0.0.0.0', 0))
        self.sock.settimeout(0.25)
        self.ws = None                # currently attached connection or None
        self.lock = threading.Lock()  # guards ws/swapping, not frame writes
        self.stop = threading.Event()
        self.tokens = RATE_PER_SEC
        self.last_refill = time.monotonic()
        self.sent = self.recv = self.dropped = 0

    # ----- rate limit (token bucket, burst = RATE_PER_SEC)
    def _allow(self):
        now = time.monotonic()
        self.tokens = min(RATE_PER_SEC, self.tokens + (now - self.last_refill) * RATE_PER_SEC)
        self.last_refill = now
        if self.tokens >= 1:
            self.tokens -= 1
            return True
        self.dropped += 1
        return False

    def send_to_ws(self, frame):
        with self.lock:
            ws = self.ws
        return ws.send_binary(frame) if ws else False

    def error(self, msg):
        with self.lock:
            ws = self.ws
        if ws:
            ws.send_text({'op': 'error', 'msg': msg})

    def reader(self):
        while not self.stop.is_set():
            try:
                data, src = self.sock.recvfrom(MAX_DGRAM)
            except socket.timeout:
                continue
            except OSError:
                break  # socket closed by reaper/explicit close
            frame = struct.pack('>BB4sH', 1, 1, socket.inet_aton(src[0]), src[1]) + data
            self.recv += 1
            if not self.send_to_ws(frame):
                # nobody attached (page mid-reload) or dead socket: UDP-like drop
                self.dropped += 1
        self.sock.close()

    # ----- WebSocket datagram frame -> UDP
    def handle_dgram(self, frame):
        if len(frame) < FRAME_HDR or frame[0] != 1 or frame[1] != 1:
            self.error('bad datagram frame')
            return
        ip = '.'.join(str(b) for b in frame[2:6])
        port = struct.unpack('>H', frame[6:8])[0]
        payload = bytes(frame[FRAME_HDR:])
        if not payload or port == 0 or ip == '0.0.0.0':
            return  # engine's IPv6/multicast placeholder: drop quietly
        if ip == '127.0.0.1' and port in MASTER_PORTS and payload.startswith(A2M_REQUEST):
            # In-game server-list query for the virtual master: answer off-thread
            # (the HTTP fetch must never stall the WebSocket pump).
            threading.Thread(target=self._answer_master,
                             args=(port, payload), daemon=True).start()
            return
        if not self._allow():
            return
        if ip == '255.255.255.255':
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            self.sock.sendto(payload, (ip, port))
            self.sent += 1
        except OSError as e:
            self.error(f'sendto {ip}:{port}: {e}')

    def _answer_master(self, port, payload):
        """Reply to an engine A2M query straight from the cached HTTP list."""
        gs = port == MASTER_PORTS[1]
        servers = fetch_masterlist(a2m_gamedir(payload))['gs' if gs else 'ip']
        reply = build_master_reply(servers, proto_current=not gs)
        frame = struct.pack('>BB4sH', 1, 1, socket.inet_aton('127.0.0.1'), port) + reply
        self.recv += 1
        if not self.send_to_ws(frame):
            self.dropped += 1   # page mid-reload: UDP-like drop, engine will retry

    def destroy(self):
        """Stop the reader and close the socket (idempotent)."""
        self.stop.set()
        try:
            self.sock.close()  # unblocks recvfrom
        except OSError:
            pass


def get_holder(sid):
    """Look up or create the holder for sid (starts its reader once)."""
    with holders_lock:
        h = holders.get(sid)
        fresh = h is None
        if fresh:
            h = Holder(sid)
            holders[sid] = h
            threading.Thread(target=h.reader, daemon=True).start()
    log(f'ws open sid={sid} udp=:{h.sock.getsockname()[1]} new={fresh}')
    return h


def detach(holder, ws):
    """The connection went away: keep the holder warm for a reconnect."""
    def reap(sid, h):
        time.sleep(GRACE_SECONDS)
        with holders_lock:
            cur = holders.get(sid)
            if cur is h and h.ws is None:
                del holders[sid]
        h.destroy()
    with holder.lock:
        if holder.ws is ws:
            holder.ws = None
        else:
            return  # a newer connection already took this holder over
    log(f'ws closed sid={holder.sid} (socket kept for {int(GRACE_SECONDS)}s) '
        f'sent={holder.sent} recv={holder.recv} dropped={holder.dropped}')
    threading.Thread(target=reap, args=(holder.sid, holder), daemon=True).start()


def close_holder(sid):
    """{"op":"close"}: tear down the holder and its UDP socket for good."""
    with holders_lock:
        h = holders.pop(sid, None)
    if h:
        h.destroy()


# ---------------------------------------------------------------- handler

def serve_ws(h, path):
    """Take over an HTTP request that asked for /relay and run the bridge loop."""
    # Some browsers reject a 101 that comes back as HTTP/1.0; the connection
    # is hijacked for WebSocket anyway, so claim 1.1 for the response line.
    h.protocol_version = 'HTTP/1.1'
    if not ws_handshake(h):
        return
    sid = None
    for kv in urlparse(path).query.split('&'):
        if kv.startswith('sid=') and kv[4:]:
            sid = kv[4:64]
    if not sid:
        sid = 'anon-' + base64.urlsafe_b64encode(
            hashlib.sha1(str(time.time_ns()).encode()).digest())[:10].decode()
    ws = WsConn(h.connection, h.rfile)
    holder = get_holder(sid)
    with holder.lock:
        holder.ws = ws  # replaces any stale connection for this sid
    frag = None
    try:
        ws.send_text({'op': 'info', 'bridge': 'hlbridge', 'version': VERSION,
                      'udp_port': holder.sock.getsockname()[1], 'sid': sid})
        while True:
            opcode, fin, payload = ws.read_frame()
            if opcode == 0x8:            # close
                break
            if opcode == 0x9:            # control ping -> pong
                ws.send_frame(0xA, payload[:125])
                continue
            if opcode == 0xA:            # control pong
                continue
            if opcode in (0x0, 0x1, 0x2):
                if frag is None:
                    frag = bytearray(payload)
                    frag_op = opcode
                else:
                    frag += payload
                if not fin:
                    continue
                data, op = bytes(frag), frag_op
                frag = None
                if op == 0x2:
                    holder.handle_dgram(data)
                elif op == 0x1:
                    try:
                        msg = json.loads(data.decode('utf-8', 'replace'))
                    except (ValueError, UnicodeDecodeError):
                        ws.send_text({'op': 'error', 'msg': 'bad json'})
                        continue
                    if msg.get('op') == 'ping':
                        ws.send_text({'op': 'pong', 't': msg.get('t')})
                    elif msg.get('op') == 'info':
                        ws.send_text({'op': 'info', 'bridge': 'hlbridge', 'version': VERSION,
                                      'udp_port': holder.sock.getsockname()[1], 'sid': sid})
                    elif msg.get('op') == 'close':
                        with holder.lock:
                            if holder.ws is ws:
                                holder.ws = None
                        close_holder(sid)
                        break
                    else:
                        ws.send_text({'op': 'error', 'msg': f'unknown op {msg.get("op")!r}'})
    except (ConnectionError, OSError):
        pass
    finally:
        ws.alive = False
        detach(holder, ws)


class BridgeHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if urlparse(self.path).path == '/relay':
            serve_ws(self, self.path)
        else:
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.end_headers()
            self.wfile.write(b'hlbridge: WebSocket endpoint at /relay\n')

    def log_message(self, format, *a):  # the noisy access log is useless here
        pass


def main():
    ap = argparse.ArgumentParser(description='HL Mobile multiplayer bridge (WebSocket <-> UDP)')
    ap.add_argument('port', nargs='?', type=int, default=8090)
    ap.add_argument('--lan', action='store_true', help='bind 0.0.0.0 (reachable from the LAN)')
    ap.add_argument('--bind', default=None, help='explicit bind address (default 127.0.0.1)')
    args = ap.parse_args()
    bind = args.bind or ('0.0.0.0' if args.lan else '127.0.0.1')
    httpd = ThreadingHTTPServer((bind, args.port), BridgeHandler)
    log(f'hlbridge v{VERSION} on ws://{bind}:{args.port}/relay  (Ctrl+C para parar)')
    if bind == '127.0.0.1':
        log('Dica: usa --lan para permitir ligações a partir de outros aparelhos da rede.')
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
