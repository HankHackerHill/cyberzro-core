# Archive remediation review for PR #6

#6 · URL scope boundary; starting document 6db5dfd, original fix reference 1fb12e2.
Modified only harnesses/scope-gatekeeper-mcp/server.py. Replaced raw string prefix authorization with HTTP(S) origin, effective port and path-segment checks. Positive paths retain their case. Explicit exclusions take precedence and conservatively retain case-insensitive lexical path-prefix denial. Host-wide grants apply only on the scheme's default port. Malformed configured URLs deny URL evaluation. Bare non-IP targets with URI punctuation do not fall through to wildcard DNS authorization.
Intentional compatibility limits: URL literals for IP addresses, unsupported schemes, IDNs, queries, fragments, percent escapes, credentials and ambiguous paths are denied. No network-backed resolution, redirect validation or downstream request enforcement was performed.
Isolated policy checks: three positive plain-URL cases, 14 negative targets, invalid scope entry; parsed source with ast. No archive workflow executed. The gate decides the presented identifier; enforcement at any downstream network boundary remains unverified.

The original proposal is preserved in Git at `1fb12e2666af74d8123a0387bfc1db61557b727e`. This branch carries the public documentation changes as text. The repository publishes no executable release from this branch.
