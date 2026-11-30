# Emergency containment and audit verification

The public repository supplies two standalone commands for incident responders. Run containment as soon as the trusted operator identifies the affected VM. Audit acquisition and verification can proceed separately. The historical deactivation example in the knowledge base still returns an incomplete result on an apply request.

## Contain an engagement VM

Use a trusted Linux hypervisor with a persistent local QEMU/KVM domain at `qemu:///system`, system Python 3 and the distribution's `python3-libvirt` bindings. An incident commander should own the engagement-to-domain assignment. Assign each engagement ID once, never reassign it to another UUID, and serialize inventory edits, guest reconfiguration and recovery with response actions.

Install the reviewed `contain_vm.py` under a root-owned directory, for example `/usr/local/libexec/cyberzro/contain_vm.py`. The script and all parent directories must be protected against untrusted writes. Provision `/etc/cyberzro/engagement-vms.json` as a root-owned regular file with mode `0600` in a root-controlled directory. Each engagement maps to exactly one lowercase canonical UUID, obtained from the trusted hypervisor inventory. Example inventory shape:

```json
{"CZ-2026-DEMO":"e13efd93-1f71-40ac-80f9-5a50f2afad79"}
```

From the hypervisor operator console, substitute the approved engagement ID. This command immediately pauses the selected VM and attempts to take its links down.

```sh
sudo /usr/bin/python3 -I /usr/local/libexec/cyberzro/contain_vm.py CZ-2026-DEMO
```

The command requests suspension before examining device topology. It attempts to disconnect every supported emulated bridge or libvirt network NIC it can identify in the live and persistent configurations. Exit 0 with `contained-at-verification` records the observed UUID, a persistent domain in the operator-paused state, supported devices and link-down readback in both views. Save the JSON with the operator identity and UTC time in the incident record. Check independent network telemetry for continuing traffic.

Exit 1 with `incomplete` means there may be partial containment. For example, a guest with a passthrough device can be paused while that device still requires intervention. Use the independent hypervisor or network console to contain any outstanding paths. Keep the guest paused and preserve its storage. Repeat runs are supported. Recovery requires a separate authorized operator to review the pre-incident NIC inventory, restore the approved live and persistent configuration, and decide when the VM may resume. This command does not resume guests.

## Verify final audit evidence offline

Use a trusted POSIX machine with Python 3.9+ and OpenSSL 3 at `/usr/bin/openssl`. Run as an unprivileged verifier. An independent collector must observe the original stream, maintain its own event count and SHA-256 digest as events arrive, and sign exactly one final checkpoint for the current closeout nonce. Keep the signing key, witnessed stream and operator's case record outside the workload's control.

Obtain the raw Ed25519 public key, engagement ID, stream ID and unique current 256-bit nonce from the trusted case record. Obtain the log, final checkpoint and detached binary signature as evidence. Enter the key and nonce from the case record as 64 lowercase hex digits each.

```sh
/usr/bin/python3 -I security/controls/verify_audit.py \
  --evidence case/events.jsonl --checkpoint case/final.json --signature case/final.sig \
  --trusted-public-key "$PINNED_ED25519_PUBLIC_KEY_HEX" \
  --engagement-id "$ENGAGEMENT_ID" --stream-id "$STREAM_ID" \
  --expected-closeout-nonce "$CURRENT_FINAL_NONCE_HEX"
```

The checkpoint is a UTF-8 JSON object containing exactly `type` (value `cyberzro.audit.final.v1`), `engagement_id`, `stream_id`, `closeout_nonce`, `event_count` and `log_sha256`. The latter two cover the full newline-terminated JSONL stream, including its final line feed. The detached 64-byte Ed25519 signature covers the ASCII bytes of the type, one NUL byte, then the exact checkpoint file bytes. Limits are 64 MiB per stream, 250,000 events, 256 KiB per line and 8 KiB per checkpoint. Empty streams fail verification.

Exit 0 prints a JSON receipt identifying the verified case, stream, nonce, count, evidence digest, checkpoint digest and public-key digest. Preserve these artifacts in protected storage and reverify before relying on them for closeout. A missing checkpoint, invalid signature, stale nonce, changed count or different digest causes verification to fail. An unwitnessed historical log cannot acquire provenance by being signed after the fact. This tool verifies what the collector witnessed. The incident owner remains responsible for source coverage and the final closeout decision.

## Run the repository checks

From the repository root with Git and OpenSSL 3 installed:

```sh
/usr/bin/python3 -I -B -m unittest discover -s tests -p 'test_*.py' -v
```
