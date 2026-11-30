# Archive and merge recovery

The public default branch at `0a8f530e595c` contained a knowledge-base Markdown file, an installation PDF and a README. It shipped no application source tree. The knowledge base included verbatim copies of the affected scripts. This revision updates those examples and withdraws the old installation procedure. Running copies installed elsewhere are outside the scope of this review.

## Merge diagnosis

Ten open drafts edited binary files that the target branch had deleted. Eight of those drafts had no other changed file. GitHub reported zero check runs and zero legacy statuses on the original eleven open draft heads. PR #12 was already mergeable. Separate security changes to the same lifecycle and gatekeeper code needed source-level reconciliation. The original proposed changes remain attributable to their immutable Git commits in the [source delta inventory](source-deltas.json).

## Archive review

All 15 reachable tar variants passed a full gzip integrity read. Inspection found no absolute paths, directory traversal, duplicate members, links, device entries or setuid/world-writable regular files. All 14 reachable Git bundles imported into empty object databases and passed strict object checks. The nested tips lacked embedded commit signatures. Targeted credential-pattern checks produced zero matches in the inspected contents. This is a bounded static review.

The original tarball SHA-256 is `f749c3ebd2a3f20273a82c3e8d496ff02218609360c17252527b313fccf08188`. The original Git bundle SHA-256 is `229b2495b5753e20761de7d801177812d6591e9c01a078c6d130e8dc00187c06`. Across the 14 original fix commits, the tar variants contain 73 file changes across 24 distinct internal paths. PR #1 added a trust file only to the tar. PR #14 changed 13 tar paths and left the bundle at the baseline implementation.

## Security disposition

Daybreak reported 9 high and 6 medium findings against the original tar at outer commit `6db5dfde9008`. At inspection all 15 were marked in progress. The dispositions below apply to the combined public documentation revision.

| Original PR | Finding | Change in this revision |
| --- | --- | --- |
| #1 | Installer provenance | The public installer example exits immediately. The old push and install guide is retired. |
| #2 | Shared unauthenticated bus | Each cell has dedicated internal networks and state services. |
| #3 | Remote kill-scope substitution | The combined shutdown example refuses to replace remote scope based only on an operator-supplied hostname. An independent engagement-to-VM binding is required. |
| #4 | Audit corruption can block shutdown | Cooperating ledger writers serialize appends. Shutdown immediately reports unconfirmed containment and directs the operator to the trusted response console without consulting workload evidence. |
| #5 | Unenforced egress and established-flow exception | Live activation is disabled. The rules example drops IP traffic. Full bridge isolation needs trusted interface selection and independent data-plane confirmation. |
| #6 | Ambiguous URL authorization | The offline policy evaluator applies origin, effective port and path-boundary checks with exclusion precedence. |
| #7 | Caller-selected privilege | The offline evaluator rejects supplied tiers and uses least privilege. |
| #8 | Workload-writable authorization state | Scope bytes must match an independently provisioned root-controlled digest on a read-only mount. |
| #9 | Direct MCP bypass | Public live activation and the public service entry point are disabled. Historical client registrations require separate removal on installed hosts. |
| #10 | Local disclosure of engagement scope | Live activation and remote shutdown transfer are disabled in the combined example. The standalone PR contains a separately reviewable protected file-transfer fix. |
| #11 | Untrusted training input | Direct audit-to-training export is disabled. Previously derived datasets need separate review. |
| #12 | Forged scorecards | The example uses a separately provisioned HMAC key, an authorized key ID and a caller-maintained replay record. |
| #13 | Gatekeeper resource exhaustion | The public stdio entry point exits before reading input. |
| #14 | False audit authenticity | Workload-controlled hash chains cannot certify closeout. The shutdown example leaves files and volumes untouched and returns an incomplete status pending independent containment and attestation. |
| No original PR | Mutable container image tags | All twelve Compose image declarations require an explicitly supplied SHA-256 digest. There is no default digest. |

## Verification boundary

The regression checks inspect the public documentation and tree. Isolated fixtures exercised the defensive decision logic with synthetic data. No historical installer, agent workflow, VM deployment or live firewall operation ran. The public examples do not establish production isolation, signing key custody, protected log storage or emergency containment on an already installed system. The original Daybreak scan targeted the historical archive. A scan of deployed source or release artifacts is a separate piece of evidence.
