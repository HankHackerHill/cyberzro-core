# Archive remediation review for PR #2

Each cell uses its own internal network, bus and volume in the Compose example. All twelve service declarations now require reviewed SHA-256 image digests. With any digest missing, Compose interpolation fails. No trusted digest, registry pull or deployment was supplied. The digest requirement also addresses the separate mutable-image finding.

The original proposal is preserved in Git at `5a33231f248f9fdd510550ee6088b86ba85385ff`. This branch carries the public documentation changes as text. The repository publishes no executable release from this branch.
