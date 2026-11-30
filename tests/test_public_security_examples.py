"""Regression tests for the public knowledge-base examples. Never import the examples."""
import ast
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
KB = (ROOT / "CyberZro Security Knowledge Base.md").read_text(encoding="utf-8")

def example(path):
    # Match the numbered file heading rather than code quoted inside another example.
    section = re.search(r"^## [0-9]+\. `" + re.escape(path) + r"`\s*$", KB, re.MULTILINE)
    if not section:
        raise AssertionError(f"Missing example for {path}")
    rest = KB[section.end():]
    block = re.search(r"^```[^\n]*\n(.*?)^```[ \t]*$", rest, re.MULTILINE | re.DOTALL)
    if not block:
        raise AssertionError(f"No code block for {path}")
    return block.group(1)

def function(module, name):
    return next(node for node in module.body if isinstance(node, ast.FunctionDef) and node.name == name)

class PublicSecurityExamples(unittest.TestCase):
    def test_all_three_distribution_entry_points_only_print_a_notice_and_exit(self):
        dist = "CYBERZRO_COMMAND_CENTER_DIST/08_AUTOMATED_REPO_CLONER_AND_INSTALLER/"
        for path in ("install-cyberzro-claude-codex.sh", dist + "clone-all-repos.sh",
                     dist + "deploy-to-all-harnesses.sh"):
            with self.subTest(path=path):
                lines = [line for line in example(path).splitlines() if line and not line.startswith("#")]
                self.assertEqual(len(lines), 2)
                self.assertRegex(lines[0], r"^printf '%s\\n' '[A-Za-z .-]+' >&2$")
                self.assertEqual(lines[1], "exit 78")

    def test_reviewed_image_digests_and_cell_isolation(self):
        manifest = example("infra/cyberzro-diaspora/docker-compose.warroom.yml")
        images = re.findall(r"^\s+image:\s*(.+)$", manifest, re.MULTILINE)
        self.assertEqual(len(images), 12)
        for image in images:
            self.assertRegex(image, r'^"[a-z0-9./-]+@sha256:\$\{CZ_[A-Z]+_SHA256:\?[^}]+\}"$')
        self.assertNotRegex(manifest, r'(?m)^\s+ports:')
        self.assertEqual(len(re.findall(r"^\s+internal: true\s*$", manifest, re.MULTILINE)), 4)

    def test_stdio_refuses_input_and_audit_certification(self):
        module = ast.parse(example("harnesses/scope-gatekeeper-mcp/server.py"))
        entry = function(module, "main")
        calls = [ast.unparse(node.func) for node in ast.walk(entry) if isinstance(node, ast.Call)]
        self.assertEqual(calls, ["sys.stderr.write"])
        self.assertEqual(ast.literal_eval(entry.body[-1].value), 1)
        auditor = function(module, "verify_audit_chain")
        self.assertIsInstance(auditor.body[-1], ast.Raise)
        self.assertFalse(any(isinstance(n, ast.Return) for n in ast.walk(auditor)))

    def test_training_export_refuses_untrusted_evidence(self):
        module = ast.parse(example("infra/local-llm-foundry/train_cyberzro_foundry.py"))
        export = function(module, "build_training_dataset_from_audit")
        self.assertIsInstance(export.body[-1], ast.Raise)
        self.assertEqual([ast.unparse(n.func) for n in ast.walk(export) if isinstance(n, ast.Call)], ["PermissionError"])

    def test_live_activation_and_unconfirmed_closeout(self):
        start = example("scripts/activate-client.sh")
        self.assertTrue(start.rstrip().endswith("exit 3"))
        stop = example("scripts/deactivate-client.sh")
        self.assertRegex(stop, r'if \[\[ "\$mode" == --apply \]\]; then\s+exit 4\s+fi\s+exit 0\s*$')
        self.assertNotRegex(stop, r"(?m)^\s*(?:ssh|scp|docker|tar|rm|sudo)\b")

    def test_scorecards_require_authorized_signing_material(self):
        module = ast.parse(example("infra/cyberzro-diaspora/scope_aspects.py"))
        signer = function(module, "build_purple_scorecard_card")
        self.assertIn("signing_key", [arg.arg for arg in signer.args.kwonlyargs])
        verifier = function(module, "verify_purple_scorecard_card")
        self.assertIn("authorized_purple_keys.get", [ast.unparse(n.func) for n in ast.walk(verifier) if isinstance(n, ast.Call)])
        self.assertIn("hmac.compare_digest", [ast.unparse(n.func) for n in ast.walk(verifier) if isinstance(n, ast.Call)])

    def test_no_tracked_distribution_archives(self):
        paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).split(b"\0")
        for path in paths:
            self.assertNotIn(path.rsplit(b"/", 1)[-1], {b"cyberzro-core.bundle", b"cyberzro-core.tar.gz"})

if __name__ == "__main__":
    unittest.main()
