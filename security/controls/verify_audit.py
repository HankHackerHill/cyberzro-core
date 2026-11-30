#!/usr/bin/env python3
"""Verify a final JSONL evidence stream offline. Requires POSIX and /usr/bin/openssl 3.

Run with --help for arguments. Supply the raw Ed25519 public key, engagement ID,
stream ID, and current, unique 256-bit closeout nonce from the operator's trusted
case record, separately from the workload, log and checkpoint. The independent
collector must observe the stream, maintain its own digest and count, and sign
only one final checkpoint for that nonce. A signature over an arbitrary log
supplied after the fact cannot establish event origin or completeness.

Checkpoint format is one strict UTF-8 JSON object with exactly these fields:
type ("cyberzro.audit.final.v1"), engagement_id, stream_id, closeout_nonce
(64 lowercase hex digits), event_count (positive integer) and log_sha256
(64 lowercase hex digits). The detached signature is 64 binary bytes, signing
b"cyberzro.audit.final.v1\\x00" (the suffix is one NUL byte) followed by the
EXACT checkpoint file bytes. log_sha256 covers the exact JSONL bytes, including
newlines. Each event is a nonempty line containing a UTF-8 JSON object ending
in LF; a present engagement_id or stream_id must agree with the checkpoint.

The receipt identifies the exact bytes observed during verification. A path
may subsequently change. Archive the sequence read-only under the returned digest. The operator's trust store,
signing key custody, final nonce issuance/retirement and decision to close the
case remain outside this read-only tool. Re-verifying the same genuine artifact
is intentionally idempotent. No signing key is needed on the verification host.
"""
import argparse
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


TYPE = "cyberzro.audit.final.v1"
DOMAIN = TYPE.encode("ascii") + b"\0"
# SubjectPublicKeyInfo for id-Ed25519 and a 32-byte BIT STRING (RFC 8410).
ED25519_SPKI_PREFIX = bytes.fromhex("302a300506032b6570032100")
HEX256 = re.compile(r"[0-9a-f]{64}")
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
MAX_CHECKPOINT = 8192
MAX_LOG = 64 * 1024 * 1024
MAX_LINE = 256 * 1024
MAX_EVENTS = 250_000


class VerificationError(ValueError):
    """A trust input, artifact, or cryptographic verification failed."""


def _require(ok, message):
    if not ok:
        raise VerificationError(message)


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def _regular_file(path, max_size):
    path = Path(path)
    _require(bool(path.name) and ".." not in path.parts, "Invalid artifact path.")
    parts = path.parts[1:] if path.is_absolute() else path.parts
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    with ExitStack() as stack:
        parent = os.open("/" if path.is_absolute() else ".", dir_flags)
        stack.callback(os.close, parent)
        ancestors = []
        for component in parts[:-1]:
            child = os.open(component, dir_flags, dir_fd=parent)
            stack.callback(os.close, child)
            ancestors.append((parent, component, child))
            parent = child
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        fd = os.open(parts[-1], flags, dir_fd=parent)
        stack.callback(os.close, fd)
        initial = os.fstat(fd)
        _require(stat.S_ISREG(initial.st_mode) and 0 < initial.st_size <= max_size,
                 "Artifact must be a bounded, nonempty regular file.")
        file = stack.enter_context(os.fdopen(fd, "rb", closefd=False))
        yield file
        for directory, component, child in ancestors:
            listed = os.stat(component, dir_fd=directory, follow_symlinks=False)
            _require(os.path.samestat(listed, os.fstat(child)),
                     "An artifact directory changed during verification.")
        current = os.fstat(fd)
        named = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
        _require(_identity(initial) == _identity(current) == _identity(named),
                 "Artifact changed during verification.")


def _read_small(path, limit):
    with _regular_file(path, limit) as stream:
        data = stream.read(limit + 1)
        _require(0 < len(data) <= limit, "Artifact exceeds its size bound.")
        return data


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        _require(key not in obj, "Duplicate JSON property.")
        obj[key] = value
    return obj


def _invalid_constant(_):
    raise VerificationError("Invalid JSON numeric constant.")


def _json_object(data):
    try:
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object,
                         parse_constant=_invalid_constant)
    except (ValueError, RecursionError) as error:
        raise VerificationError("Invalid or ambiguous UTF-8 JSON.") from error
    _require(isinstance(obj, dict), "Expected a JSON object.")
    return obj


def _authenticate(checkpoint, signature, public_key):
    _require(len(signature) == 64, "Detached Ed25519 signature must be 64 bytes.")
    # Ed25519 requires a seekable message under openssl pkeyutl. These private,
    # temporary files contain only public verification material.
    with tempfile.TemporaryDirectory(prefix="cz-audit-verify-", dir="/tmp") as directory:
        root = Path(directory)
        (root / "key.der").write_bytes(ED25519_SPKI_PREFIX + public_key)
        (root / "message").write_bytes(DOMAIN + checkpoint)
        (root / "signature").write_bytes(signature)
        process = subprocess.run(
            ["/usr/bin/openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER",
             "-inkey", "key.der", "-rawin", "-in", "message", "-sigfile", "signature"],
            cwd=root, env={"PATH": "/usr/bin:/bin", "OPENSSL_CONF": "/dev/null", "LC_ALL": "C"},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=10, check=False,
        )
    _require(process.returncode == 0, "Final checkpoint signature verification failed.")


def verify(evidence, checkpoint, signature, *, trusted_public_key, engagement_id,
           stream_id, expected_closeout_nonce):
    """Verify all bindings and return a receipt identifying the verified evidence."""
    _require(isinstance(trusted_public_key, str) and HEX256.fullmatch(trusted_public_key),
             "Provide the independently pinned 64-hex Ed25519 public key.")
    _require(isinstance(expected_closeout_nonce, str) and HEX256.fullmatch(expected_closeout_nonce),
             "Provide the current 64-hex final nonce from the independent case record.")
    for value in (engagement_id, stream_id):
        _require(isinstance(value, str) and IDENTIFIER.fullmatch(value), "Invalid expected ID.")
    raw = _read_small(checkpoint, MAX_CHECKPOINT)
    detached = _read_small(signature, 64)
    key = bytes.fromhex(trusted_public_key)
    _authenticate(raw, detached, key)

    anchor = _json_object(raw)
    expected = {"type": TYPE, "engagement_id": engagement_id, "stream_id": stream_id,
                "closeout_nonce": expected_closeout_nonce}
    _require(set(anchor) == set(expected) | {"event_count", "log_sha256"}
             and all(anchor[k] == v for k, v in expected.items()),
             "The signed final checkpoint does not match the required case, stream or nonce.")
    count = anchor["event_count"]
    _require(type(count) is int and 0 < count <= MAX_EVENTS, "Invalid signed event count.")
    _require(isinstance(anchor["log_sha256"], str) and HEX256.fullmatch(anchor["log_sha256"]),
             "Invalid signed log digest.")

    digest = hashlib.sha256()
    processed = total = 0
    with _regular_file(evidence, MAX_LOG) as log:
        while line := log.readline(MAX_LINE + 1):
            processed += 1
            total += len(line)
            _require(total <= MAX_LOG and processed <= count and len(line) <= MAX_LINE
                     and line.endswith(b"\n"), "Invalid or incomplete JSONL stream.")
            event = _json_object(line)
            for field in ("engagement_id", "stream_id"):
                _require(field not in event or event[field] == expected[field],
                         "Event identifies a different case or stream.")
            digest.update(line)
    _require(processed == count and digest.hexdigest() == anchor["log_sha256"],
             "Evidence count or exact byte digest differs from the signed final checkpoint.")
    return {"result": "verified_final_evidence", **expected, "event_count": processed,
            "log_sha256": digest.hexdigest(), "checkpoint_sha256": hashlib.sha256(raw).hexdigest(),
            "public_key_sha256": hashlib.sha256(key).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description="Verify independently checkpointed final audit evidence.")
    for name in ("evidence", "checkpoint", "signature"):
        parser.add_argument("--" + name, required=True, help=f"Path to the {name} file.")
    parser.add_argument("--trusted-public-key", required=True, help="Independently pinned raw Ed25519 public key in lowercase hex.")
    parser.add_argument("--engagement-id", required=True, help="Engagement ID from the trusted record.")
    parser.add_argument("--stream-id", required=True, help="Stream ID from the trusted record.")
    parser.add_argument("--expected-closeout-nonce", required=True, help="Current unique 64-hex final nonce from the trusted record.")
    args = parser.parse_args()
    try:
        receipt = verify(**vars(args))
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        print(f"Verification failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
