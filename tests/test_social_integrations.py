import sqlite3
import tempfile
import unittest
from pathlib import Path

import social_integrations as social


class SocialRateLimitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "social.sqlite3"
        self.now = 1_800_000_000.0

        def factory():
            con = sqlite3.connect(self.db)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA busy_timeout=5000")
            return con

        self.factory = factory
        self.manager = social.SocialRateLimitManager(factory, clock=lambda: self.now)

    def tearDown(self):
        self.tmp.cleanup()

    def test_quota_interne_est_persistant_et_partage_meta(self):
        self.manager.reserve_call("facebook", "page-123", app_limit=2, now=self.now)
        self.manager.reserve_call("instagram", "page-123", app_limit=2, now=self.now)
        with self.assertRaises(social.SocialRateLimitError):
            self.manager.reserve_call("meta", "page-123", app_limit=2, now=self.now)
        status = self.manager.status("facebook", "page-123", now=self.now)
        self.assertEqual(status["calls"], 2)

    def test_429_respecte_retry_after(self):
        result = self.manager.record_response(
            "tiktok", "advertiser-1", 429, {"Retry-After": "120"}, now=self.now
        )
        self.assertEqual(result["blocked_until"], social._iso(self.now + 120))
        with self.assertRaises(social.SocialRateLimitError) as ctx:
            self.manager.reserve_call("tiktok", "advertiser-1", now=self.now + 10)
        self.assertEqual(ctx.exception.retry_at, self.now + 120)
        self.manager.reserve_call("tiktok", "advertiser-1", now=self.now + 121)

    def test_meta_usage_eleve_declenche_pause_prudente(self):
        result = self.manager.record_response(
            "meta", "page-1", 200,
            {"X-App-Usage": '{"call_count": 96, "total_time": 40, "total_cputime": 50}'},
            now=self.now,
        )
        self.assertEqual(result["meta_usage_pct"], 96)
        self.assertEqual(result["blocked_until"], social._iso(self.now + 900))
        with self.assertRaises(social.SocialRateLimitError):
            self.manager.reserve_call("facebook", "page-1", now=self.now + 1)

    def test_file_evenements_idempotente_et_ne_stocke_pas_le_compte_brut(self):
        self.assertTrue(self.manager.enqueue("linkedin", "account-secret-42", "lead-1", {"lead": 1}, now=self.now))
        self.assertFalse(self.manager.enqueue("linkedin", "account-secret-42", "lead-1", {"lead": 1}, now=self.now))
        with self.factory() as con:
            row = con.execute("SELECT account_key,payload FROM social_sync_queue").fetchone()
        self.assertNotIn("account-secret-42", row["account_key"])
        self.assertEqual(row["payload"], '{"lead": 1}')

    def test_readiness_ne_revele_jamais_les_tokens(self):
        state = social.integration_readiness({
            "META_ACCESS_TOKEN": "super-secret",
            "META_PAGE_ID": "page-1",
            "META_APP_SECRET": "app-secret",
            "META_WEBHOOK_VERIFY_TOKEN": "verify-secret",
            "META_LEADS_APPROVED": "1",
        })
        self.assertTrue(state["facebook"]["configured"])
        self.assertNotIn("super-secret", repr(state))
        self.assertFalse(state["tiktok"]["configured"])
        refused = social.integration_readiness({"META_ACCESS_TOKEN": "x", "META_PAGE_ID": "p", "META_APP_SECRET": "s", "META_WEBHOOK_VERIFY_TOKEN": "v", "META_LEADS_APPROVED": "no"})
        self.assertFalse(refused["facebook"]["configured"])


if __name__ == "__main__":
    unittest.main()
