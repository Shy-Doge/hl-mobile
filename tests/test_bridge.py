#!/usr/bin/env python3
"""Tests for the HL Mobile multiplayer bridge (tools/bridge.py).

Run:  python3 tests/test_bridge.py     (no external dependencies)
"""
import base64
import hashlib
import json
import os
import socket
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools'))
import bridge  # noqa: E402


# ------------------------------------------------------------------ helpers

class WsClient:
    """Tiny WebSocket client (stdlib only) speaking the bridge dialect."""

    def __init__(self, port, sid=None, path='/relay'):
        url_path = path + (f'?sid={sid}' if sid else '')
        self.sock = socket.create_connection(('127.0.0.1', port), timeout=5)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f'GET {url_path} HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\n'
               f'Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n'
               f'Sec-WebSocket-Version: 13\r\n\r\n')
        self.sock.sendall(req.encode())
        resp = b''
        while b'\r\n\r\n' not in resp:
            resp += self.sock.recv(4096)
        assert b'101' in resp.split(b'\r\n')[0], resp
        expect = base64.b64encode(hashlib.sha1((key + bridge.WS_GUID).encode()).digest()).decode()
        assert expect.encode() in resp, 'bad Sec-WebSocket-Accept'
        self.buf = resp.split(b'\r\n\r\n', 1)[1]

    def _recv(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError('closed')
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def frame(self, opcode, payload=b''):
        hdr = bytearray([0x80 | opcode, 0x80 | len(payload)])  # server frames unmasked
        mask = os.urandom(4)
        self.sock.sendall(bytes(hdr) + mask + bytes(b ^ mask[i & 3] for i, b in enumerate(payload)))

    def read(self, timeout=5.0):
        self.sock.settimeout(timeout)
        b0, b1 = self._recv(2)
        ln = b1 & 0x7F
        if ln == 126:
            ln = struct.unpack('>H', self._recv(2))[0]
        elif ln == 127:
            ln = struct.unpack('>Q', self._recv(8))[0]
        payload = self._recv(ln)
        return b0 & 0x0F, payload

    def msg(self, timeout=5.0):
        op, payload = self.read(timeout)
        assert op == 0x1, f'expected text, got opcode {op}'
        return json.loads(payload)

    def dgram(self, ip, port, payload):
        self.frame(0x2, struct.pack('>BB4sH', 1, 1, socket.inet_aton(ip), port) + payload)

    def recv_dgram(self, timeout=5.0):
        op, payload = self.read(timeout)
        assert op == 0x2, f'expected binary, got opcode {op}'
        ip = socket.inet_ntoa(payload[2:6])
        port = struct.unpack('>H', payload[6:8])[0]
        return ip, port, payload[8:]

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def start_echo():
    """UDP echo server; replies from its own socket like a game server would."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(('127.0.0.1', 0))
    stop = threading.Event()

    def loop():
        sock.settimeout(0.2)
        while not stop.is_set():
            try:
                data, src = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            sock.sendto(b'echo:' + data, src)
    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return sock, stop, t


def start_bridge(port=0):
    httpd = ThreadingHTTPServer(('127.0.0.1', port), bridge.BridgeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


# -------------------------------------------------------------------- tests

def test_info_and_ping(port):
    ws = WsClient(port)
    info = ws.msg()
    assert info['op'] == 'info' and info['bridge'] == 'hlbridge', info
    assert info['udp_port'] > 0
    ws.frame(0x1, json.dumps({'op': 'ping', 't': 42}).encode())
    pong = ws.msg()
    assert pong == {'op': 'pong', 't': 42}, pong
    ws.close()
    print('  info+ping ok')


def test_udp_roundtrip(port, echo_port):
    ws = WsClient(port)
    ws.msg()  # info
    ws.dgram('127.0.0.1', echo_port, 'olá servidor'.encode())
    ip, sport, data = ws.recv_dgram()
    assert ip == '127.0.0.1' and sport == echo_port, (ip, sport)
    assert data == b'echo:' + 'olá servidor'.encode(), data
    ws.close()
    print('  udp roundtrip ok')


def test_sid_sticky(port, echo_port):
    ws = WsClient(port, sid='sticky-test')
    port1 = ws.msg()['udp_port']
    ws.dgram('127.0.0.1', echo_port, b'x')
    ws.recv_dgram()
    ws.close()
    time.sleep(0.1)
    ws2 = WsClient(port, sid='sticky-test')
    port2 = ws2.msg()['udp_port']
    assert port1 == port2, f'expected sticky socket, got {port1} -> {port2}'
    # a socket diferente continua a funcionar: o eco responde na ligação nova
    ws2.dgram('127.0.0.1', echo_port, b'y')
    _, _, data = ws2.recv_dgram()
    assert data == b'echo:y', data
    ws2.close()
    print('  sid stickiness ok')


def test_sid_not_sticky_after_close(port):
    ws = WsClient(port, sid='closing-test')
    p1 = ws.msg()['udp_port']
    ws.frame(0x1, json.dumps({'op': 'close'}).encode())
    ws.close()
    time.sleep(0.1)
    ws2 = WsClient(port, sid='closing-test')
    p2 = ws2.msg()['udp_port']
    assert p1 != p2, f'explicit close must drop stickiness ({p1} == {p2})'
    ws2.close()
    print('  explicit close drops stickiness ok')


def test_different_sids_get_different_sockets(port):
    a = WsClient(port, sid='sid-a')
    b = WsClient(port, sid='sid-b')
    pa, pb = a.msg()['udp_port'], b.msg()['udp_port']
    assert pa != pb
    a.close(); b.close()
    print('  per-session udp sockets ok')


def test_bad_frames(port):
    ws = WsClient(port)
    ws.msg()
    ws.frame(0x2, b'\x09\x09')              # versão inválida -> erro
    err = ws.msg()
    assert err['op'] == 'error', err
    ws.frame(0x1, b'{not json')             # JSON inválido -> erro
    err = ws.msg()
    assert err['op'] == 'error', err
    ws.frame(0x1, json.dumps({'op': 'nope'}).encode())
    err = ws.msg()
    assert err['op'] == 'error' and 'nope' in err['msg'], err
    ws.close()
    print('  bad frames handled ok')


def test_zero_dest_dropped(port):
    # o motor usa 0.0.0.0:0 como placeholder de multicast IPv6: tem de ser
    # ignorado em silêncio, sem erro nem crash.
    ws = WsClient(port)
    ws.msg()
    ws.dgram('0.0.0.0', 0, b'v6 placeholder')
    ws.dgram('127.0.0.1', 9, b'')           # payload vazio: ignorado
    ws.frame(0x1, json.dumps({'op': 'ping'}).encode())
    assert ws.msg()['op'] == 'pong'         # ligação continua viva
    ws.close()
    print('  zero destination dropped silently ok')


def test_ws_ping(port):
    ws = WsClient(port)
    ws.msg()
    ws.frame(0x9, b'hi')                    # ping de controle -> pong
    op, payload = ws.read()
    assert op == 0xA and payload == b'hi'
    ws.close()
    print('  control ping answered ok')


# ---------------------------------------------------------------- virtual master

# xash.su-shaped fixture (including lines that must be ignored)
MASTER_FIXTURE = (
    b'# Generated test\n'
    b'ip 10.0.0.1:27015\n'
    b'gs 10.0.0.2:27016\n'
    b'ip 10.0.0.3\n'          # no port -> default 27015
    b'ip fe80::1:27015\n'     # IPv6: ignored by this bridge
    b'garbage line here too\n'
)


def decode_master_reply(data, proto_current=True):
    """Decode an M2A_SERVERSLIST exactly like CL_ServerList (cl_main.c)."""
    assert data[:4] == b'\xff\xff\xff\xff', 'missing -1 header'
    assert data[4:6] == b'f\n', 'missing M2A_SERVERSLIST token'
    i = 6
    if proto_current:
        assert data[i] == 0x7F, 'missing key-extension marker'
        i += 6                      # key(4) + reserved(1)
    servers = []
    while i + 6 <= len(data):
        ip = socket.inet_ntoa(data[i:i + 4])
        port = struct.unpack('>H', data[i + 4:i + 6])[0]
        i += 6
        if port == 0:
            return servers
        servers.append((ip, port))
    raise AssertionError('no port-0 terminator')


def test_master_list_parse():
    parsed = bridge.parse_master_list(MASTER_FIXTURE)
    assert parsed['ip'] == [(socket.inet_aton('10.0.0.1'), 27015),
                            (socket.inet_aton('10.0.0.3'), 27015)], parsed
    assert parsed['gs'] == [(socket.inet_aton('10.0.0.2'), 27016)], parsed
    assert bridge.a2m_gamedir(b'1\xff0.0.0.0:0\x00\\gamedir\\bshift\\clver\\0.21') == 'bshift'
    assert bridge.a2m_gamedir(b'1\xff0.0.0.0:0\x00\\clver\\0.21') == 'valve'
    print('  master list parse ok')


def test_virtual_master(port):
    """A2M query to 127.0.0.1:27010/27011 -> answer from the (fake) HTTP list."""
    class ListHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'' if self.path.endswith('/empty') else MASTER_FIXTURE
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *a):
            pass

    listd = ThreadingHTTPServer(('127.0.0.1', 0), ListHandler)
    threading.Thread(target=listd.serve_forever, daemon=True).start()
    old_url = bridge.MASTER_URL
    bridge.MASTER_URL = f'http://127.0.0.1:{listd.server_address[1]}/v1/servers/{{}}'
    bridge.master_cache.clear()
    try:
        ws = WsClient(port, sid='master-test')
        ws.msg()  # welcome info
        req = b'1\xff0.0.0.0:0\x00\\gamedir\\valve\\clver\\0.21\\nat\\0'
        ws.dgram('127.0.0.1', 27010, req)
        ip, mport, payload = ws.recv_dgram(timeout=8)
        assert (ip, mport) == ('127.0.0.1', 27010), (ip, mport)
        assert decode_master_reply(payload) == [('10.0.0.1', 27015), ('10.0.0.3', 27015)]
        # GoldSrc variant: answers from 27011, gs entries only, no key extension
        ws.dgram('127.0.0.1', 27011, req)
        ip, mport, payload = ws.recv_dgram(timeout=8)
        assert (ip, mport) == ('127.0.0.1', 27011), (ip, mport)
        assert decode_master_reply(payload, proto_current=False) == [('10.0.0.2', 27016)]
        # Unknown/empty gamedir falls back to the generic valve list
        bridge.master_cache.clear()
        ws.dgram('127.0.0.1', 27010, b'1\xff0.0.0.0:0\x00\\gamedir\\empty')
        ip, mport, payload = ws.recv_dgram(timeout=8)
        assert decode_master_reply(payload) == [('10.0.0.1', 27015), ('10.0.0.3', 27015)]
        ws.close()
    finally:
        bridge.MASTER_URL = old_url
        bridge.master_cache.clear()
        listd.shutdown()
    print('  virtual master ok')


def main():
    httpd, port = start_bridge()
    echo, stop_echo, _ = start_echo()
    echo_port = echo.getsockname()[1]
    try:
        test_info_and_ping(port)
        test_udp_roundtrip(port, echo_port)
        test_sid_sticky(port, echo_port)
        test_sid_not_sticky_after_close(port)
        test_different_sids_get_different_sockets(port)
        test_bad_frames(port)
        test_zero_dest_dropped(port)
        test_ws_ping(port)
        test_master_list_parse()
        test_virtual_master(port)
    finally:
        stop_echo.set()
        httpd.shutdown()
    print('bridge: all tests passed')


if __name__ == '__main__':
    main()
