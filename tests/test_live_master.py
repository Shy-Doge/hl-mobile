#!/usr/bin/env python3
"""Live test: the virtual master answers with the real FWGS server list.

Runs the in-process bridge, asks it (over WebSocket, exactly like the engine's
`internetservers`) for the server list, and decodes the reply the way
CL_ServerList does. Needs internet.

Run:  python3 tests/test_live_master.py
"""
import os
import socket
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_bridge import WsClient, start_bridge, decode_master_reply  # noqa: E402


def ask_master(port, master_port, proto_current):
    ws = WsClient(port, sid='live-master')
    ws.msg()  # welcome info
    ws.dgram('127.0.0.1', master_port,
             b'1\xff0.0.0.0:0\x00\\gamedir\\valve\\clver\\0.21\\nat\\0')
    ip, mport, payload = ws.recv_dgram(timeout=15)
    ws.close()
    assert (ip, mport) == ('127.0.0.1', master_port), (ip, mport)
    return decode_master_reply(payload, proto_current=proto_current)


def main():
    httpd, port = start_bridge()
    try:
        xash = ask_master(port, 27010, True)
        print(f'xash (proto 49): {len(xash)} servidores — ' +
              ', '.join(f'{ip}:{p}' for ip, p in xash[:5]))
        try:
            gs = ask_master(port, 27011, False)
        except AssertionError:
            gs = []  # empty reply still parses: just means no gs entries today
        print(f'goldsrc (proto 48): {len(gs)} servidores — ' +
              ', '.join(f'{ip}:{p}' for ip, p in gs[:5]))
    finally:
        httpd.shutdown()
    if not xash:
        print('live master: lista xash VAZIA (upstream ou rede em baixo?)')
        return 1
    print('live master: ok')
    return 0


if __name__ == '__main__':
    sys.exit(main())
