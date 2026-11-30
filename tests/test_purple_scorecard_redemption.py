"""Exercise only the reviewed scorecard helpers in the current public document."""
from __future__ import annotations

import ast
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import hmac
import json
from pathlib import Path
import re
import secrets
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from test_public_security_examples import KB, example


SECTION = "infra/cyberzro-diaspora/scope_aspects.py"
FUNCTIONS = {"build_purple_scorecard_card", "verify_purple_scorecard_card",
             "redeem_purple_scorecard_card", "_sign_purple_scorecard"}


def reviewed_helpers():
    # Select only literal policy constants and the four named, stdlib-only functions.
    # No top-level code, imports, loader, or other archived component executes.
    tree = ast.parse(example(SECTION))
    namespace = globals().copy()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            name = node.targets[0].id
            if name.startswith("_PURPLE_") or name == "_MIN_SIGNING_KEY_BYTES":
                namespace[name] = ast.literal_eval(node.value)
    functions = [item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name in FUNCTIONS]
    if len(functions) != len(FUNCTIONS):
        raise AssertionError("A reviewed scorecard function is missing")
    exec(compile(ast.Module(body=functions, type_ignores=[]), SECTION, "exec"), namespace)
    return namespace


class PurpleScorecards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        helpers = reviewed_helpers()
        cls.sign = staticmethod(helpers["build_purple_scorecard_card"])
        cls.verify = staticmethod(helpers["verify_purple_scorecard_card"])
        cls.redeem = staticmethod(helpers["redeem_purple_scorecard_card"])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Path(tmp.name) / "operator.sqlite"
        section = KB.split("## 8. `" + SECTION + "`", 1)[1].split("\n## 9.", 1)[0]
        schema = re.search(r"^```sql\n(.*?)\n```", section, re.MULTILINE | re.DOTALL)
        with closing(sqlite3.connect(self.store)) as db:
            db.executescript(schema.group(1))
        key = secrets.token_bytes(32)
        self.context = dict(authorized_purple_keys={"fixture": key},
                            expected_engagement_id="CZ-2026-DEMO", expected_scope_sha256="a" * 64)
        self.card = self.sign(engagement_id="CZ-2026-DEMO", scope_sha256="a" * 64,
                              technique_id="fixture", outcome_tier=2, rule_id="fixture",
                              evidence_sha256="b" * 64, signer_key_id="fixture", signing_key=key)

    def accept(self, **overrides):
        return self.redeem(self.card, trusted_replay_db=self.store, **(self.context | overrides))

    def test_other_engagement_scope_key_or_modified_card_cannot_be_consumed(self):
        for change in (dict(expected_engagement_id="CZ-2026-OTHER"), dict(expected_scope_sha256="b" * 64),
                       dict(authorized_purple_keys={"fixture": secrets.token_bytes(32)})):
            with self.subTest(change=list(change)):
                self.assertFalse(self.verify(self.card, **(self.context | change)))
                self.assertFalse(self.accept(**change))
        self.assertFalse(self.redeem(self.card | {"outcome_tier": 1}, trusted_replay_db=self.store, **self.context))
        self.assertFalse(self.verify(self.card | {"card_signature_sha256": "é"}, **self.context))
        self.assertTrue(self.accept())

    def test_concurrent_and_later_consumers_share_one_acceptance(self):
        self.assertTrue(self.verify(self.card, **self.context))
        with ThreadPoolExecutor(max_workers=6) as pool:
            accepted = list(pool.map(lambda _: self.accept(), range(12)))
        self.assertEqual(sum(accepted), 1)
        self.assertFalse(self.accept())
        self.assertTrue(self.verify(self.card, **self.context))
        with closing(sqlite3.connect(self.store)) as db:
            self.assertEqual(db.execute("SELECT * FROM redeemed_purple_cards").fetchall(),
                             [(self.card["card_id"], "CZ-2026-DEMO", "a" * 64)])

    def test_missing_store_or_schema_never_creates_an_acceptance(self):
        self.store.unlink()
        with self.assertRaises(sqlite3.OperationalError):
            self.accept()
        self.assertFalse(self.store.exists())
        self.store.touch()
        with self.assertRaises(sqlite3.OperationalError):
            self.accept()
