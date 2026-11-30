"""Check the fixture in its peer netns. libvirt access uses a local UNIX socket."""
import json
import os
import socket
import subprocess
import sys
import time
from xml.etree import ElementTree as ET

import libvirt


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def inspect_links(domain, mac, bridge, *, down):
    for label, flags in (("live", 0), ("persistent", libvirt.VIR_DOMAIN_XML_INACTIVE)):
        root = ET.fromstring(domain.XMLDesc(flags))
        devices = root.findall("devices/interface")
        require(root.get("type") == "qemu" and not root.findall("devices/disk"), "expected diskless TCG guest")
        require(len(devices) == 1, f"{label}: unexpected interface count")
        nic = devices[0]
        require(nic.get("type") == "bridge" and nic.find("source").get("bridge") == bridge and
                nic.find("mac").get("address") == mac, f"{label}: wrong interface")
        state = nic.find("link")
        is_down = state is not None and state.get("state") == "down"
        require(is_down == down, f"{label}: unexpected link state")


def connect_guest():
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        try:
            return socket.create_connection(("192.0.2.2", 19004), timeout=2)
        except OSError:
            time.sleep(1)
    raise TimeoutError("the diskless guest never became reachable on the isolated bridge")


def round_trip(sock, message):
    sock.sendall(message)
    reply = bytearray()
    while len(reply) < len(message):
        chunk = sock.recv(len(message) - len(reply))
        require(bool(chunk), "peer closed before the full pre-containment echo")
        reply.extend(chunk)
    require(reply == message, "echo did not match the fresh challenge")


def main():
    uuid, mac, bridge, engagement, control = sys.argv[1:]
    conn = libvirt.openReadOnly("qemu:///system")
    try:
        domain = conn.lookupByUUIDString(uuid)
        require(domain.UUIDString() == uuid and domain.isPersistent(), "expected bound, persistent domain")
        with connect_guest() as sock:
            require(domain.state()[0] == libvirt.VIR_DOMAIN_RUNNING, "guest not running")
            inspect_links(domain, mac, bridge, down=False)
            sock.settimeout(5)
            round_trip(sock, os.urandom(32))
            round_trip(sock, os.urandom(32))
            result = subprocess.run(
                ["/usr/bin/python3", "-I", control, engagement], check=True,
                capture_output=True, text=True, timeout=40,
            )
            receipt = json.loads(result.stdout)
            require(receipt == {"status": "contained-at-verification", "domain_uuid": uuid, "issues": []},
                    "control did not verify complete containment")
            require(tuple(domain.state()) == (libvirt.VIR_DOMAIN_PAUSED, libvirt.VIR_DOMAIN_PAUSED_USER),
                    "guest did not enter an operator pause")
            inspect_links(domain, mac, bridge, down=True)
            # A fresh challenge on the same TCP socket must yield no application data.
            sock.settimeout(5)
            try:
                sock.sendall(os.urandom(32))
                data = sock.recv(32)
            except (TimeoutError, ConnectionResetError, BrokenPipeError) as err:
                after = type(err).__name__
            else:
                require(not data, "unexpected guest data after containment")
                after = "EOF"
            print(json.dumps({"control": receipt["status"], "guest": "diskless TCG", "before": "two 32-byte TCP echoes",
                              "after": after, "observation_timeout_seconds": 5, "state": "user-paused",
                              "single_bridge_nic": {"live": "down", "persistent": "down"}}))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
