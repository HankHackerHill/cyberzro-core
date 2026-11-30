"""Offline closeout regressions. All cryptographic material is disposable and synthetic."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "security/controls/verify_audit.py"
spec = importlib.util.spec_from_file_location("cz_verify_audit", SCRIPT)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class FinalCheckpointTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.log = self.root / "audit.jsonl"
        self.cp = self.root / "final.json"
        self.sig = self.root / "final.sig"
        self.case = "synthetic-case"
        self.stream = "synthetic-telemetry"
        self.nonce = secrets.token_hex(32)
        self.events = b'{"event":"start"}\n{"event":"observe"}\n{"event":"finish"}\n'
        self.log.write_bytes(self.events)
        self.openssl("genpkey", "-algorithm", "Ed25519", "-out", "collector.pem")
        der = self.openssl("pkey", "-in", "collector.pem", "-pubout", "-outform", "DER")
        self.assertEqual(der[:-32], audit.ED25519_SPKI_PREFIX)
        self.key = der[-32:].hex()
        self.fields = {"type": audit.TYPE, "engagement_id": self.case, "stream_id": self.stream,
                       "closeout_nonce": self.nonce, "event_count": 3,
                       "log_sha256": hashlib.sha256(self.events).hexdigest()}
        self.sign_fixture()

    def openssl(self, *args):
        return subprocess.run(["/usr/bin/openssl", *args], cwd=self.root, check=True, timeout=10,
                              capture_output=True, env={"LC_ALL": "C", "OPENSSL_CONF": "/dev/null"}).stdout

    def sign_fixture(self, raw=None, domain=None):
        checkpoint = raw if raw is not None else json.dumps(self.fields).encode()
        self.cp.write_bytes(checkpoint)
        (self.root / "synthetic-message").write_bytes((audit.DOMAIN if domain is None else domain) + checkpoint)
        self.openssl("pkeyutl", "-sign", "-rawin", "-inkey", "collector.pem", "-in", "synthetic-message", "-out", str(self.sig))

    def verify(self, **overrides):
        args = dict(evidence=self.log, checkpoint=self.cp, signature=self.sig, trusted_public_key=self.key,
                    engagement_id=self.case, stream_id=self.stream, expected_closeout_nonce=self.nonce)
        return audit.verify(**{**args, **overrides})

    def test_signed_final_stream_and_read_only_repeat(self):
        before = [path.read_bytes() for path in (self.log, self.cp, self.sig)]
        receipt = self.verify()
        self.assertEqual(receipt, self.verify())
        self.assertEqual(receipt["result"], "verified_final_evidence")
        self.assertEqual(receipt["event_count"], 3)
        self.assertEqual(receipt["log_sha256"], hashlib.sha256(self.events).hexdigest())
        self.assertEqual(before, [path.read_bytes() for path in (self.log, self.cp, self.sig)])
        self.assertEqual(receipt["checkpoint_sha256"], hashlib.sha256(self.cp.read_bytes()).hexdigest())

    def test_truncation_append_reorder_same_count_rewrite_and_byte_only_change(self):
        records = self.events.splitlines(keepends=True)
        for altered in (b"".join(records[:2]), self.events + records[1],
                        b"".join((records[0], records[2], records[1])),
                        self.events.replace(b"observe", b"revised"), self.events.replace(b":", b": ")):
            with self.subTest(altered=altered):
                self.log.write_bytes(altered)
                with self.assertRaises(audit.VerificationError):
                    self.verify()

    def test_recomputed_workload_checkpoint_lacks_the_collector_signature(self):
        altered = self.events.replace(b"observe", b"rewritten")
        self.log.write_bytes(altered)
        self.fields["log_sha256"] = hashlib.sha256(altered).hexdigest()
        self.cp.write_text(json.dumps(self.fields))
        with self.assertRaisesRegex(audit.VerificationError, "signature verification"):
            self.verify()

    def test_previous_genuinely_signed_prefix_rejected_by_fresh_nonce(self):
        prefix = self.events.splitlines(keepends=True)[0]
        self.log.write_bytes(prefix)
        self.fields.update(event_count=1, log_sha256=hashlib.sha256(prefix).hexdigest(),
                           closeout_nonce=secrets.token_hex(32))
        self.sign_fixture()
        with self.assertRaisesRegex(audit.VerificationError, "nonce"):
            self.verify()

    def test_key_engagement_stream_and_domain_binding(self):
        self.openssl("genpkey", "-algorithm", "Ed25519", "-out", "other.pem")
        other = self.openssl("pkey", "-in", "other.pem", "-pubout", "-outform", "DER")[-32:].hex()
        for change in (dict(trusted_public_key=other), dict(engagement_id="other"), dict(stream_id="other")):
            with self.subTest(change=list(change)), self.assertRaises(audit.VerificationError):
                self.verify(**change)
        self.sign_fixture(domain=b"")
        with self.assertRaisesRegex(audit.VerificationError, "signature verification"):
            self.verify()

    def test_signed_count_and_schema_fail_closed(self):
        for change in (dict(event_count=2), dict(event_count=True), dict(event_count=0), dict(extra=True),
                       dict(type="intermediate"), dict(log_sha256="0" * 64)):
            with self.subTest(change=change), patch.dict(self.fields, change):
                self.sign_fixture()
                with self.assertRaises(audit.VerificationError):
                    self.verify()
        self.sign_fixture(raw=self.cp.read_bytes().replace(b'"type":', b'"type":"old","type":'))
        with self.assertRaises(audit.VerificationError):
            self.verify()

    def test_signed_but_malformed_ambiguous_or_cross_stream_records(self):
        for item in (b'{}', b'{}\n\n', b'[]\n', b'{"x":1,"x":2}\n', b'{"x":NaN}\n',
                     b'{"stream_id":"wrong"}\n', b'{"engagement_id":"wrong"}\n', b'{"x":"\xff"}\n'):
            with self.subTest(item=item):
                self.log.write_bytes(item)
                self.fields.update(event_count=len(item.splitlines()), log_sha256=hashlib.sha256(item).hexdigest())
                self.sign_fixture()
                with self.assertRaises(audit.VerificationError):
                    self.verify()

    def test_missing_anchors_nonregular_and_links_rejected(self):
        (self.root / "evidence-link").symlink_to(self.log)
        (self.root / "dir-link").symlink_to(self.root, target_is_directory=True)
        (self.root / "signature-link").symlink_to(self.sig)
        os.mkfifo(self.root / "fifo")
        for change in (dict(evidence=self.root / "evidence-link"),
                       dict(evidence=self.root / "dir-link" / self.log.name),
                       dict(evidence=self.root / "fifo"), dict(checkpoint=self.root / "missing"),
                       dict(signature=self.root / "signature-link"), dict(trusted_public_key=""),
                       dict(expected_closeout_nonce="")):
            with self.subTest(change=change), self.assertRaises((ValueError, OSError)):
                self.verify(**change)

    def test_regular_file_size_line_size_and_replacement(self):
        with patch.object(audit, "MAX_LOG", 8), self.assertRaises(audit.VerificationError):
            self.verify()
        with patch.object(audit, "MAX_LINE", 8), self.assertRaises(audit.VerificationError):
            self.verify()
        with self.assertRaisesRegex(audit.VerificationError, "changed"):
            with audit._regular_file(self.log, audit.MAX_LOG) as original:
                (self.root / "replacement").write_bytes(original.read())
                os.replace(self.root / "replacement", self.log)

    def cli(self, checkpoint=None, signature=None, *, provide_key=True):
        args = [sys.executable, "-I", "-B", str(SCRIPT), "--evidence", str(self.log),
                "--checkpoint", str(checkpoint or self.cp), "--signature", str(signature or self.sig),
                "--engagement-id", self.case, "--stream-id", self.stream,
                "--expected-closeout-nonce", self.nonce]
        if provide_key:
            args.extend(["--trusted-public-key", self.key])
        return subprocess.run(args, capture_output=True, text=True, timeout=10)

    def test_cli_agrees_with_independently_observed_final_stream(self):
        collector = self.root / "collector"
        workload = self.root / "workload"
        collector.mkdir()
        workload.mkdir()
        self.cp, self.sig = collector / "final.json", collector / "final.sig"
        self.log = workload / "audit.jsonl"
        observed = (b'{"id":1,"event":"opened"}\n', b'{"id":2,"event":"sampled"}\n',
                    b'{"id":3,"event":"closed"}\n')
        # Model two consumers of the original events. Checkpoint issuance never
        # reads the workload file to learn what the observer should have seen.
        observed_digest = hashlib.sha256()
        with self.log.open("wb") as workload_sink:
            for count, event in enumerate(observed, start=1):
                observed_digest.update(event)
                workload_sink.write(event)
                if count == 1:
                    self.fields.update(event_count=count, log_sha256=observed_digest.hexdigest(),
                                       closeout_nonce=secrets.token_hex(32))
                    self.sign_fixture(domain=b"cyberzro.audit.final.v1\0")
                    old_cp, old_sig = collector / "previous.json", collector / "previous.sig"
                    self.cp.rename(old_cp)
                    self.sig.rename(old_sig)
        self.fields.update(event_count=count, log_sha256=observed_digest.hexdigest(),
                           closeout_nonce=self.nonce)
        self.sign_fixture(domain=b"cyberzro.audit.final.v1\0")
        ok = self.cli()
        self.assertEqual(ok.returncode, 0, ok.stderr)
        receipt = json.loads(ok.stdout)
        self.assertEqual((receipt["result"], receipt["event_count"], receipt["log_sha256"]),
                         ("verified_final_evidence", len(observed), observed_digest.hexdigest()))
        self.assertEqual(receipt["closeout_nonce"], self.nonce)

        def assert_refused(proc, reason):
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout, "")
            self.assertIn(reason, proc.stderr)

        assert_refused(self.cli(provide_key=False), "--trusted-public-key")
        assert_refused(self.cli(checkpoint=collector / "missing.json"), "Verification failed")
        self.log.write_bytes(observed[0] + observed[2])
        assert_refused(self.cli(), "count or exact byte digest")
        self.log.write_bytes(observed[0])
        assert_refused(self.cli(old_cp, old_sig), "nonce")

    def test_cli_returns_nonzero_without_success_receipt_for_corrupt_signature(self):
        self.sig.write_bytes(b"x" * 64)
        proc = self.cli()
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, "")
        self.assertIn("Verification failed", proc.stderr)


if __name__ == "__main__":
    unittest.main()
