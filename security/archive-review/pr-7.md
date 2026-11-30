# Archive remediation review for PR #7

#7 · Self-selected authorization tier; starting document 6db5dfd, original fix reference 1b90cb4.
Modified harnesses/scope-gatekeeper-mcp/server.py and harnesses/cyberzro-code/cyberzro_code_cli.py. The direct evaluator denies explicit tier strings before loading policy. The MCP adapter passes a string for any supplied tier field, including JSON null, and uses the default only for an absent field. Permission lookup uses the literal least-privilege tier. Removed the CLI tier option and eliminated forwarding of any caller-supplied tier. No privileged principal or new privileged invocation path was introduced.
Isolated policy checks: four override values denied, direct CLI argument removal and fixed policy lookup verified. Parsers validated both files. Deployment identity and a separately authenticated privileged service were not tested or added.

The original proposal is preserved in Git at `1b90cb40b5a432e33340f2b7aa0d07d4a5073cf7`. This branch carries the public documentation changes as text. The repository publishes no executable release from this branch.
