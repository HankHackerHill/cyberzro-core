#!/usr/bin/python3 -I
"""Freeze one inventory-bound local VM and disconnect its virtual network links.

Provision /etc/cyberzro/engagement-vms.json as a root-owned 0600 JSON object
mapping unique engagement IDs to unique canonical UUIDs. Run the reviewed file
from a root-controlled installation with /usr/bin/python3 -I and python3-libvirt.
Success describes the inspected local domain at verification time. It does not
authorize restart, resumption, evidence disposal, or engagement closeout.
"""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import stat
import sys
import uuid
import xml.etree.ElementTree as ET


URI = "qemu:///system"
INVENTORY = Path("/etc/cyberzro/engagement-vms.json")
ENGAGEMENT = re.compile(r"CZ-[0-9]{4}-[A-Z0-9_-]{3,24}")
MAC = re.compile(r"[0-9a-f]{2}(?::[0-9a-f]{2}){5}")
EMULATED_MODELS = {"virtio", "e1000", "e1000e", "rtl8139", "igb"}
# These device classes have no independent guest network or host-device transport.
LOCAL_DEVICES = {"emulator", "controller", "input", "video", "sound", "audio",
                 "memballoon", "watchdog", "panic", "iommu", "hub"}


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def inventory_binding(path, engagement, *, owner=0, root_fd=None):
    """Pin each directory while traversing. root_fd is for synthetic tests."""
    if not path.is_absolute() or ".." in path.parts or not ENGAGEMENT.fullmatch(engagement):
        raise ValueError("invalid inventory path or engagement")
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open("/", dir_flags) if root_fd is None else os.dup(root_fd)
    try:
        for segment in (*path.parts[1:-1], None):
            info = os.fstat(directory)
            if info.st_uid != owner or info.st_mode & 0o022:
                raise ValueError("untrusted inventory directory")
            if segment is not None:
                following = os.open(segment, dir_flags, dir_fd=directory)
                os.close(directory)
                directory = following
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
        with os.fdopen(os.open(path.name, flags, dir_fd=directory), "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != owner
                    or info.st_mode & 0o077 or info.st_nlink != 1):
                raise ValueError("untrusted inventory file")
            data = stream.read(1048577)
            if len(data) > 1048576:
                raise ValueError("inventory exceeds size limit")
    finally:
        os.close(directory)
    entries = json.loads(data, object_pairs_hook=unique_keys)
    if not isinstance(entries, dict):
        raise ValueError("inventory must be an object")
    seen = set()
    for key, value in entries.items():
        if (not ENGAGEMENT.fullmatch(key) or not isinstance(value, str)
                or str(uuid.UUID(value)) != value or value in seen):
            raise ValueError("invalid or ambiguous inventory binding")
        seen.add(value)
    if engagement not in entries:
        raise ValueError("engagement has no inventory binding")
    return entries[engagement]


def inspect_network(conn, node, network_flags):
    kind = node.get("type")
    source = node.find("source")
    model = node.find("model")
    if source is None or model is None or model.get("type") not in EMULATED_MODELS:
        return False
    if node.find("teaming") is not None or node.find("backend") is not None:
        return False
    actual = node.find("actual")
    if actual is not None and actual.get("type") not in {"bridge", "network"}:
        return False
    if kind == "bridge":
        return bool(source.get("bridge"))
    if kind != "network" or not source.get("network"):
        return False
    name = source.get("network")
    backing = conn.networkLookupByName(name)
    if network_flags:
        if not backing.isPersistent():
            return False
    elif not backing.isActive():
        return False
    network = ET.fromstring(backing.XMLDesc(network_flags))
    bridge = network.find("bridge")
    forward = network.find("forward")
    if (network.tag != "network" or network.findtext("name") != name
            or bridge is None or not bridge.get("name")):
        return False
    if forward is None or forward.get("mode") in {"nat", "open", "route"}:
        return True
    return (forward.get("mode") == "bridge"
            and all(forward.find(tag) is None for tag in ("interface", "pf", "address")))


def local_device(device):
    tag = device.tag
    if tag == "disk":
        return (device.get("type") in {"file", "block"}
                and device.get("device") in {"disk", "cdrom", "floppy"}
                and device.find(".//host") is None and device.get("rawio") != "yes"
                and all(n.get("type") in {None, "file", "block"}
                        for n in device.iter("backingStore")))
    if tag == "rng":
        backend = device.find("backend")
        return backend is not None and (backend.get("model") == "builtin"
                or backend.get("model") == "random" and backend.text in {"/dev/random", "/dev/urandom"})
    if tag in {"serial", "console"}:
        return device.get("type") == "pty"
    if tag == "graphics":
        return (device.get("type") in {"spice", "vnc"}
                and device.find("listen") is not None
                and all(n.get("type") in {"socket", "none"} for n in device.findall("listen")))
    if tag == "input" and device.get("type") in {"passthrough", "evdev"}:
        return False
    if tag == "audio":
        return device.get("type") == "none"
    return tag in LOCAL_DEVICES


def snapshot(conn, domain, domain_flags, network_flags, expected, issues, label):
    tree = ET.fromstring(domain.XMLDesc(domain_flags))
    if tree.tag != "domain" or tree.findtext("uuid") != expected:
        raise ValueError("XML identity mismatch")
    if tree.get("type") not in {"qemu", "kvm"}:
        issues.append(f"{label}: unsupported virtualization type")
    for child in tree:
        if child.tag != "metadata" and any("}" in n.tag for n in child.iter()):
            issues.append(f"{label}: hypervisor extension requires review")
            break
    devices = tree.find("devices")
    if devices is None:
        raise ValueError("missing device inventory")
    interfaces = devices.findall("interface")
    addresses = [(n.find("mac").get("address", "").lower() if n.find("mac") is not None else "")
                 for n in interfaces]
    result = {}
    counts = Counter(addresses)
    for interface, address in zip(interfaces, addresses):
        if not MAC.fullmatch(address) or counts[address] != 1 or len(interface.findall("mac")) != 1:
            issues.append(f"{label}: missing or ambiguous interface identity")
            continue
        try:
            supported = inspect_network(conn, interface, network_flags)
        except Exception:
            supported = False
        if not supported:
            issues.append(f"{label}: unsupported interface {address}")
            continue
        result[address] = interface
    for device in devices:
        if device.tag != "interface" and not local_device(device):
            issues.append(f"{label}: unsupported device {device.tag}")
    return result


def link_down(interface):
    link = interface.find("link")
    return link is not None and link.get("state") == "down"


def contain(conn, lv, expected):
    issues = []
    try:
        if conn.getURI() != URI or conn.getType() != "QEMU":
            raise ValueError("unexpected hypervisor connection")
        domain = conn.lookupByUUIDString(expected)
        if domain.UUIDString() != expected:
            raise ValueError("domain UUID mismatch")
    except Exception:
        return {"status": "incomplete", "issues": ["could not verify local domain identity"]}

    def frozen():
        return tuple(domain.state(0)) == (lv.VIR_DOMAIN_PAUSED, lv.VIR_DOMAIN_PAUSED_USER)

    # No dependency on the guest, filesystem audit logs or any network service.
    try:
        already_frozen = frozen()
    except Exception:
        issues.append("could not read initial domain state")
        already_frozen = False
    if not already_frozen:
        try:
            domain.suspend()
        except Exception:
            issues.append("could not confirm suspension request")

    views = (("live", 0, 0, lv.VIR_DOMAIN_AFFECT_LIVE),
             ("persistent", lv.VIR_DOMAIN_XML_INACTIVE, lv.VIR_NETWORK_XML_INACTIVE,
              lv.VIR_DOMAIN_AFFECT_CONFIG))
    before = {}
    for label, domain_flags, network_flags, write_flags in views:
        try:
            interfaces = snapshot(conn, domain, domain_flags, network_flags, expected, issues, label)
        except Exception:
            issues.append(f"{label}: could not read bound domain topology")
            continue
        before[label] = set(interfaces)
        for address, interface in interfaces.items():
            if link_down(interface):
                continue
            link = interface.find("link")
            if link is None:
                link = ET.SubElement(interface, "link")
            link.set("state", "down")
            try:
                domain.updateDeviceFlags(ET.tostring(interface, encoding="unicode"), write_flags)
            except Exception:
                issues.append(f"{label}: could not disconnect {address}")

    for label, domain_flags, network_flags, _ in views:
        try:
            final = snapshot(conn, domain, domain_flags, network_flags, expected, issues, label)
            if set(final) != before.get(label) or not all(map(link_down, final.values())):
                issues.append(f"{label}: interface state or inventory unverified")
        except Exception:
            issues.append(f"{label}: could not verify final topology")
    try:
        if not domain.isPersistent() or domain.UUIDString() != expected or not frozen():
            issues.append("could not verify persistent, operator-paused domain")
    except Exception:
        issues.append("could not verify final domain identity/state")
    return {"status": "incomplete" if issues else "contained-at-verification",
            "domain_uuid": expected, "issues": list(dict.fromkeys(issues))}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("engagement_id")
    args = parser.parse_args()
    try:
        if os.geteuid() != 0 or not sys.flags.isolated:
            raise ValueError("requires root and isolated system Python (-I)")
        expected = inventory_binding(INVENTORY, args.engagement_id)
        import libvirt
        conn = libvirt.open(URI)
        try:
            result = contain(conn, libvirt, expected)
        finally:
            conn.close()
    except Exception as err:
        result = {"status": "incomplete", "issues": [str(err)]}
    print(json.dumps(result))
    return int(result["status"] != "contained-at-verification")


if __name__ == "__main__":
    sys.exit(main())
