#!/usr/bin/env python3
# -*- encoding: utf-8 -*-

import os
import socket
import struct
import time
from urllib.parse import urlsplit


class ScannerOffline(RuntimeError):
    pass


def is_reachable(target_url, timeout=1.0):
    """
    Check whether the scanner is switched on. Uses an unprivileged ICMP echo, because it does not
    touch the scanner's web server; falls back to a TCP connect where ICMP sockets are not allowed.
    """
    parts = urlsplit(target_url)
    host = parts.hostname
    port = parts.port or 80
    try:
        return _ping(host, timeout)
    except PermissionError:
        pass
    except OSError:
        return False
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _ping(host, timeout):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP) as sock:
        sock.settimeout(timeout)
        sock.connect((host, 0))
        sequence = int.from_bytes(os.urandom(2), "big")
        # Type 8 = echo request; the kernel fills in the identifier for datagram ICMP sockets.
        header = struct.pack("!BBHHH", 8, 0, 0, 0, sequence)
        sock.send(struct.pack("!BBHHH", 8, 0, _checksum(header), 0, sequence))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            reply = sock.recv(1024)
            if len(reply) >= 8 and reply[0] == 0 and reply[6:8] == struct.pack("!H", sequence):
                return True
    return False


def _checksum(data):
    total = sum(struct.unpack("!%dH" % (len(data) // 2), data))
    total = (total >> 16) + (total & 0xffff)
    total += total >> 16
    return ~total & 0xffff


def wait_until_reachable(target_url, interval_seconds):
    while not is_reachable(target_url):
        time.sleep(interval_seconds)
