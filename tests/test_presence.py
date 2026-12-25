"""Runs the bridge against a simulated scanner that is switched off and on."""
import http.server
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
EP_REF = "urn:uuid:00000000-0000-0000-0000-000000000001"
NS = ('xmlns:soap="http://www.w3.org/2003/05/soap-envelope" '
      'xmlns:wsa="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
      'xmlns:wse="http://schemas.xmlsoap.org/ws/2004/08/eventing" '
      'xmlns:wsdp="http://schemas.xmlsoap.org/ws/2006/02/devprof" '
      'xmlns:wsx="http://schemas.xmlsoap.org/ws/2004/09/mex" '
      'xmlns:pnpx="http://schemas.microsoft.com/windows/pnpx/2005/10" '
      'xmlns:wscn="http://schemas.microsoft.com/windows/2006/08/wdp/scan"')
DIALECT = "http://schemas.xmlsoap.org/ws/2006/02/devprof/"


def metadata(port):
    return (
        '<wsx:Metadata>'
        '<wsx:MetadataSection Dialect="{d}ThisModel"><wsdp:ThisModel>'
        '<wsdp:Manufacturer>X</wsdp:Manufacturer><wsdp:ModelName>X</wsdp:ModelName>'
        '<pnpx:DeviceCategory>Scanners</pnpx:DeviceCategory></wsdp:ThisModel></wsx:MetadataSection>'
        '<wsx:MetadataSection Dialect="{d}ThisDevice"><wsdp:ThisDevice>'
        '<wsdp:FriendlyName>X</wsdp:FriendlyName><wsdp:FirmwareVersion>1</wsdp:FirmwareVersion>'
        '<wsdp:SerialNumber>1</wsdp:SerialNumber></wsdp:ThisDevice></wsx:MetadataSection>'
        '<wsx:MetadataSection Dialect="{d}Relationship"><wsdp:Relationship Type="{d}host">'
        '<wsdp:Hosted><wsa:EndpointReference><wsa:Address>http://127.0.0.1:{p}/WDP/SCAN'
        '</wsa:Address></wsa:EndpointReference><wsdp:Types>wscn:ScannerServiceType</wsdp:Types>'
        '<wsdp:ServiceId>1</wsdp:ServiceId></wsdp:Hosted></wsdp:Relationship>'
        '</wsx:MetadataSection></wsx:Metadata>').format(d=DIALECT, p=port)


class Scanner(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = self.rfile.read(int(self.headers["Content-Length"])).decode()
        action = re.search(r"Action>\s*(\S+?)\s*<", request).group(1)
        self.server.actions.append(action.rsplit("/", 1)[1])
        if action.endswith("/Get"):
            body = metadata(self.server.server_port)
        elif action.endswith("/Subscribe"):
            body = ('<wse:Identifier>urn:1</wse:Identifier>'
                    '<wscn:DestinationToken>t</wscn:DestinationToken>')
        else:
            body = ""
        reply = ("<soap:Envelope %s><soap:Header/><soap:Body>%s</soap:Body></soap:Envelope>"
                 % (NS, body)).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def switch_on(port):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Scanner)
    server.actions = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def switch_off(server):
    server.shutdown()
    server.server_close()


def wait_for(condition, timeout):
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        if condition():
            return time.monotonic() - start
        time.sleep(0.05)
    raise AssertionError("timeout")


def test_profiles_return_after_power_cycle(tmp_path):
    (tmp_path / "scan.yaml").write_text(
        "id: scan\nname: Scan\nspool:\n  root: %s\n" % (tmp_path / "spool"))
    port = free_port()
    # Force the TCP check: 127.0.0.1 always answers ICMP.
    code = ("import runpy, sys; sys.path.insert(0, '.'); import presence\n"
            "def no_icmp(*a): raise PermissionError\n"
            "presence._ping = no_icmp\n"
            "sys.argv = ['wsd-scan.py', 'start']; runpy.run_path('wsd-scan.py', run_name='__main__')")
    env = dict(os.environ, NO_PROXY="127.0.0.1", PYTHONUNBUFFERED="1",
               WSD_SCANNER_TARGET="http://127.0.0.1:%d/WSD/DEVICE" % port,
               WSD_SCANNER_EP_REF=EP_REF, WSD_CALLBACK_URL="http://127.0.0.1:1/wsd",
               WSD_LISTEN_HOST="127.0.0.1", WSD_LISTEN_PORT=str(free_port()),
               WSD_PROFILES_DIR=str(tmp_path), WSD_PRESENCE_INTERVAL_SECONDS="1",
               WSD_RENEW_INTERVAL_SECONDS="4")
    log = open(tmp_path / "log.txt", "w+")
    bridge = subprocess.Popen([sys.executable, "-c", code], cwd=SRC, env=env,
                              stdout=log, stderr=subprocess.STDOUT)
    try:
        time.sleep(3)  # bridge starts while the scanner is off
        for _ in range(2):
            scanner = switch_on(port)
            wait_for(lambda: "Subscribe" in scanner.actions, 5)
            wait_for(lambda: "Renew" in scanner.actions, 10)  # still renewed while it is on
            assert scanner.actions.count("Subscribe") == 1  # and not registered again
            switch_off(scanner)
            offline = (tmp_path / "log.txt").read_text().count("Scanner is offline")
            wait_for(lambda: (tmp_path / "log.txt").read_text().count("Scanner is offline")
                     > offline, 10)
    finally:
        bridge.terminate()
        bridge.wait(20)
        log.close()
        print((tmp_path / "log.txt").read_text())
