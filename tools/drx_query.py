#!/usr/bin/env python3
"""Ask a Savage DRX server for its public info (name, map, players). Read only.

    python3 tools/drx_query.py 127.0.0.1 11235
"""
import os
import socket
import sys
import time

if len(sys.argv) != 3 or not sys.argv[2].isdigit():
    sys.exit(__doc__)
host, port = sys.argv[1], int(sys.argv[2])
nonce = os.urandom(4)
request = bytes([0x9e, 0x4c, 0x23, 0, 0, 0xc8]) + nonce
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.settimeout(3.0)
started = time.perf_counter()
try:
    s.sendto(request, (host, port))
    data, _ = s.recvfrom(8192)
except OSError as error:
    sys.exit('No answer from %s:%d (%s). Is the server running, and is UDP port %d open?' % (host, port, error, port))
ok = len(data) > 11 and data[:5] == request[:5] and data[5] == 0xc9 and data[7:11] == nonce
print('answer from %s:%d in %.0f ms%s' % (host, port, (time.perf_counter() - started) * 1000, '' if ok else ' (not a server info reply)'))
for field in data[11:].split(b'\0')[0].split(b'\xff'):
    if b'\xfe' in field:
        key, value = field.split(b'\xfe', 1)
        print('  %-16s %s' % (key.decode('latin-1'), value.decode('latin-1')))
