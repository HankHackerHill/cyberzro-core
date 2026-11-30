"""Only synthetic local libvirt objects are used. Never opens a hypervisor."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

SCRIPT = Path(__file__).resolve().parents[1] / "security/controls/contain_vm.py"
spec = importlib.util.spec_from_file_location("cz_contain_vm", SCRIPT)
control = importlib.util.module_from_spec(spec)
spec.loader.exec_module(control)


DOMAIN = "b8948d70-4e70-44a0-9ba8-69de4cafa0c6"
OTHER = "ef2ef135-6599-47c9-9af8-80adaa44d92e"
ID = "CZ-2026-TEST"
MACS = ["52:54:00:11:22:01", "52:54:00:11:22:02"]


class Flags:
    VIR_DOMAIN_PAUSED = 3
    VIR_DOMAIN_PAUSED_USER = 1
    VIR_DOMAIN_AFFECT_LIVE = 1
    VIR_DOMAIN_AFFECT_CONFIG = 2
    VIR_DOMAIN_XML_INACTIVE = 2
    VIR_NETWORK_XML_INACTIVE = 1


def topology():
    root = ET.fromstring(f"<domain type='kvm'><uuid>{DOMAIN}</uuid><devices/></domain>")
    for mac in MACS:
        root.find("devices").append(ET.fromstring(
            f"<interface type='bridge'><mac address='{mac}'/><model type='virtio'/>"
            "<source bridge='br-fixture'/></interface>"))
    return root


class Domain:
    def __init__(self):
        self.trees = {0: topology(), Flags.VIR_DOMAIN_XML_INACTIVE: topology()}
        self.state_value = [1, 0]
        self.history = []
        self.fail = set()
        self.ignored_writes = set()
        self.uuid = DOMAIN
        self.persistent = True

    def UUIDString(self):
        return self.uuid

    def isPersistent(self):
        return self.persistent

    def state(self, flags):
        return self.state_value

    def suspend(self):
        self.history.append("suspend")
        if "suspend" in self.fail:
            raise RuntimeError()
        self.state_value = [Flags.VIR_DOMAIN_PAUSED, Flags.VIR_DOMAIN_PAUSED_USER]

    def XMLDesc(self, flags):
        self.history.append(("read", flags))
        return ET.tostring(self.trees[flags], encoding="unicode")

    def updateDeviceFlags(self, xml, flags):
        new = ET.fromstring(xml)
        mac = new.find("mac").get("address")
        self.history.append((mac, flags))
        assert new.find("link").get("state") == "down"
        if (mac, flags) in self.fail:
            raise RuntimeError()
        if (mac, flags) in self.ignored_writes:
            return
        devices = self.trees[0 if flags == Flags.VIR_DOMAIN_AFFECT_LIVE else 2].find("devices")
        previous = next(n for n in devices.findall("interface") if n.find("mac").get("address") == mac)
        devices.remove(previous)
        devices.append(new)


class Network:
    def __init__(self):
        nat = "<network><name>default</name><forward mode='nat'/><bridge name='virbr0'/></network>"
        self.views = {0: nat, Flags.VIR_NETWORK_XML_INACTIVE: nat}
        self.persistent = True
        self.active = True
        self.reads = []

    def isPersistent(self):
        return self.persistent

    def isActive(self):
        return self.active

    def XMLDesc(self, flags):
        self.reads.append(flags)
        return self.views[flags]


class Connection:
    def __init__(self):
        self.domain = Domain()
        self.uri = control.URI
        self.network = Network()

    def getURI(self):
        return self.uri

    def getType(self):
        return "QEMU"

    def lookupByUUIDString(self, domain_uuid):
        assert DOMAIN == domain_uuid
        return self.domain

    def networkLookupByName(self, name):
        assert name == "default"
        return self.network


class VMContainment(unittest.TestCase):
    def setUp(self):
        self.conn = Connection()
        self.vm = self.conn.domain

    def result(self):
        return control.contain(self.conn, Flags, DOMAIN)

    def test_suspends_before_network_updates_and_verifies_both_views(self):
        self.assertEqual(self.result()["status"], "contained-at-verification")
        self.assertEqual(self.vm.history[0], "suspend")
        for flags in [1, 2]:
            for mac in MACS:
                self.assertIn((mac, flags), self.vm.history)
        self.assertEqual(self.vm.history.count(("read", 0)), 2)
        self.assertEqual(self.vm.history.count(("read", 2)), 2)
        self.vm.history.clear()
        self.assertEqual(self.result()["status"], "contained-at-verification")
        self.assertEqual(self.vm.history, [("read", 0), ("read", 2)] * 2)

    def test_partial_errors_do_not_skip_other_nics_or_config(self):
        self.vm.fail = {"suspend", (MACS[0], 1)}
        self.assertEqual(self.result()["status"], "incomplete")
        for flags in [1, 2]:
            for mac in MACS:
                self.assertIn((mac, flags), self.vm.history)

    def test_device_and_opaque_extension_block_claim_but_siblings_disconnected(self):
        for tag in ["<hostdev/>", "<vsock/>", "<channel type='tcp'/>", "<filesystem/>",
                    "<disk type='block' device='lun'/>"]:
            with self.subTest(tag=tag):
                self.setUp()
                self.vm.trees[0].find("devices").append(ET.fromstring(tag))
                self.assertEqual(self.result()["status"], "incomplete")
                self.assertIn((MACS[1], 1), self.vm.history)
        self.setUp()
        self.vm.trees[0].append(ET.Element("{http://libvirt.org/schemas/domain/qemu/1.0}commandline"))
        self.assertEqual(self.result()["status"], "incomplete")

    def test_identity_uri_and_persistence_fail_closed(self):
        self.conn.uri = "qemu:///session"
        self.assertEqual(self.result()["status"], "incomplete")
        self.assertEqual(self.vm.history, [])
        self.conn.uri = control.URI
        self.vm.uuid = OTHER
        self.assertEqual(self.result()["status"], "incomplete")
        self.assertEqual(self.vm.history, [])
        self.vm.uuid = DOMAIN
        self.vm.persistent = False
        self.assertEqual(self.result()["status"], "incomplete")

    def test_xml_binding_and_final_readback(self):
        self.vm.trees[2].find("uuid").text = OTHER
        self.vm.ignored_writes.add((MACS[0], 1))
        result = self.result()
        self.assertEqual(result["status"], "incomplete")
        self.assertFalse(any((mac, 2) in self.vm.history for mac in MACS))
        self.assertTrue(any("live: interface state" in issue for issue in result["issues"]))

    def test_new_nic_during_operation_prevents_success(self):
        original = self.vm.XMLDesc
        def changed(flags):
            if flags == 0 and ("read", 0) in self.vm.history:
                tree = self.vm.trees[0].find("devices")
                node = copy.deepcopy(tree.find("interface"))
                node.find("mac").set("address", "52:54:00:11:22:03")
                tree.append(node)
            return original(flags)
        with patch.object(self.vm, "XMLDesc", side_effect=changed):
            self.assertEqual(self.result()["status"], "incomplete")

    def attach_network(self):
        for tree in self.vm.trees.values():
            nic = tree.find(".//interface")
            nic.set("type", "network")
            nic.find("source").attrib = {"network": "default"}
        return self.conn.network

    def test_live_and_persistent_virtual_networks_checked_independently(self):
        network = self.attach_network()
        self.assertEqual(self.result()["status"], "contained-at-verification")
        self.assertEqual(network.reads, [0, Flags.VIR_NETWORK_XML_INACTIVE] * 2)

    def test_hostdev_or_missing_persistent_network_definition_fails_closed(self):
        for missing in [True, False]:
            with self.subTest(missing=missing):
                self.setUp()
                network = self.attach_network()
                pending = Flags.VIR_NETWORK_XML_INACTIVE
                if missing:
                    del network.views[pending]
                else:
                    network.views[pending] = network.views[0].replace("'nat'", "'hostdev'")
                self.assertEqual(self.result()["status"], "incomplete")
                self.assertIn((MACS[0], Flags.VIR_DOMAIN_AFFECT_LIVE), self.vm.history)
                self.assertNotIn((MACS[0], Flags.VIR_DOMAIN_AFFECT_CONFIG), self.vm.history)
                self.assertIn((MACS[1], Flags.VIR_DOMAIN_AFFECT_CONFIG), self.vm.history)
                self.assertEqual(network.reads, [0, pending] * 2)

    def test_transient_network_cannot_back_verified_persistent_interface(self):
        network = self.attach_network()
        network.persistent = False
        self.assertEqual(self.result()["status"], "incomplete")
        self.assertIn((MACS[0], Flags.VIR_DOMAIN_AFFECT_LIVE), self.vm.history)
        self.assertNotIn((MACS[0], Flags.VIR_DOMAIN_AFFECT_CONFIG), self.vm.history)
        self.assertEqual(network.reads, [0, 0])

    def test_inactive_or_hostdev_live_network_cannot_certify_even_if_pending_is_nat(self):
        for active in [True, False]:
            with self.subTest(active=active):
                self.setUp()
                network = self.attach_network()
                network.active = active
                if active:
                    network.views[0] = network.views[0].replace("'nat'", "'hostdev'")
                self.assertEqual(self.result()["status"], "incomplete")
                self.assertNotIn((MACS[0], Flags.VIR_DOMAIN_AFFECT_LIVE), self.vm.history)
                self.assertIn((MACS[0], Flags.VIR_DOMAIN_AFFECT_CONFIG), self.vm.history)
                self.assertIn((MACS[1], Flags.VIR_DOMAIN_AFFECT_LIVE), self.vm.history)

    def test_unknown_initial_state_still_attempts_suspension(self):
        with patch.object(self.vm, "state", side_effect=[RuntimeError(), [3, 1]]):
            self.assertEqual(self.result()["status"], "incomplete")
        self.assertIn("suspend", self.vm.history)

    def test_driver_failure_and_paused_reason_fail_closed(self):
        with patch.object(self.conn, "lookupByUUIDString", side_effect=RuntimeError()):
            self.assertEqual(self.result()["status"], "incomplete")
            self.assertEqual(self.vm.history, [])
        with patch.object(self.vm, "state", return_value=[3, 0]):
            self.assertEqual(self.result()["status"], "incomplete")

    def test_ambiguous_mac_does_not_update_wrong_device(self):
        other = self.vm.trees[0].findall(".//interface")[1]
        other.find("mac").set("address", MACS[0])
        self.assertEqual(self.result()["status"], "incomplete")
        self.assertNotIn((MACS[0], 1), self.vm.history)


class Inventory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.root_fd = os.open(self.root, os.O_DIRECTORY | os.O_RDONLY)
        self.addCleanup(os.close, self.root_fd)
        self.etc = self.root / "etc"
        self.etc.mkdir(mode=0o750)
        self.directory = self.etc / "cyberzro"
        self.directory.mkdir(mode=0o700)
        self.file = self.directory / "engagement-vms.json"
        self.file.write_text(json.dumps({ID: DOMAIN}))
        self.file.chmod(0o600)

    def lookup(self, key=ID):
        return control.inventory_binding(control.INVENTORY, key, owner=os.getuid(), root_fd=self.root_fd)

    def test_unambiguous_bound_identity(self):
        self.assertEqual(self.lookup(), DOMAIN)
        for key in ["CZ-2026-OTHER", "../guest", DOMAIN]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.lookup(key)
        for raw in [json.dumps({ID: DOMAIN, "CZ-2026-OTHER": DOMAIN}),
                    f'{{"{ID}":"{DOMAIN}","{ID}":"{OTHER}"}}',
                    json.dumps({ID: DOMAIN.upper()}), json.dumps({ID: "guest-name"})]:
            self.file.write_text(raw)
            with self.assertRaises(ValueError):
                self.lookup()

    def test_symlinks_and_writable_ancestor(self):
        self.etc.chmod(0o770)
        with self.assertRaises(ValueError):
            self.lookup()
        self.etc.chmod(0o750)
        target = self.directory.with_name("real")
        self.directory.rename(target)
        self.directory.symlink_to(target)
        with self.assertRaises(OSError):
            self.lookup()
        self.directory.unlink()
        target.rename(self.directory)
        actual = self.file.with_suffix(".actual")
        self.file.rename(actual)
        self.file.symlink_to(actual)
        with self.assertRaises(OSError):
            self.lookup()

    def test_file_privacy_owner_hardlinks_and_nonregular_files(self):
        self.file.chmod(0o640)
        with self.assertRaises(ValueError):
            self.lookup()
        self.file.chmod(0o600)
        with self.assertRaises(ValueError):
            control.inventory_binding(control.INVENTORY, ID, owner=os.getuid() + 1, root_fd=self.root_fd)
        os.link(self.file, self.file.with_suffix(".other"))
        with self.assertRaises(ValueError):
            self.lookup()
        self.file.unlink()
        os.mkfifo(self.file)
        with self.assertRaises(ValueError):
            self.lookup()


if __name__ == "__main__":
    unittest.main()
