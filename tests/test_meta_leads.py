import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import meta_leads
import social_integrations
import webapp


class MetaLeadMappingTests(unittest.TestCase):
    def test_maps_contact_and_only_explicit_channel_consents(self):
        body = meta_leads.map_lead({
            "id": "lead-123",
            "form_id": "form-1",
            "field_data": [
                {"name": "full_name", "values": ["Amine Test"]},
                {"name": "phone_number", "values": ["+212600000000"]},
                {"name": "email", "values": ["amine@example.com"]},
                {"name": "city", "values": ["Casablanca"]},
                {"name": "service_type", "values": ["Ménage"]},
                {"name": "consent_to_contact", "values": ["yes"]},
            ],
        })
        self.assertEqual(body["nom"], "Amine Test")
        self.assertEqual(body["ville"], "Casablanca")
        self.assertTrue(body["consentement_recontact"])
        self.assertFalse(body["consentement_whatsapp"])
        self.assertEqual(body["whatsapp"], "")

    def test_whatsapp_optin_requires_separate_whatsapp_field(self):
        body = meta_leads.map_lead({
            "id": "lead-456",
            "field_data": [
                {"name": "phone_number", "values": ["+212600000001"]},
                {"name": "whatsapp_opt_in", "values": ["oui"]},
            ],
        })
        self.assertFalse(body["consentement_recontact"])
        self.assertTrue(body["consentement_whatsapp"])
        self.assertEqual(body["whatsapp"], "+212600000001")

    def test_queue_is_idempotent_and_rejects_other_page(self):
        temp = tempfile.TemporaryDirectory()
        old_db = webapp.DB
        try:
            webapp.DB = Path(temp.name) / "meta.sqlite3"
            webapp.initialize()
            meta_leads.initialize(webapp.connect)
            with patch.dict(os.environ, {"META_PAGE_ID": "page-1"}):
                with webapp.connect() as con:
                    self.assertTrue(meta_leads.enqueue_event(con, "page-1", {"leadgen_id": "lead-1", "form_id": "form-1"}))
                    self.assertFalse(meta_leads.enqueue_event(con, "page-1", {"leadgen_id": "lead-1", "form_id": "form-1"}))
                    with self.assertRaises(ValueError):
                        meta_leads.enqueue_event(con, "page-2", {"leadgen_id": "lead-2"})
        finally:
            webapp.DB = old_db
            temp.cleanup()

    def test_fetch_uses_authorization_header_not_query_string(self):
        captured = {}
        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, limit): return json.dumps({"id":"lead-1","field_data":[]}).encode()
        def opener(request, timeout):
            captured["url"] = request.full_url
            captured["authorization"] = request.get_header("Authorization")
            return Response()
        meta_leads.fetch_lead("lead-1", token="secret-token", version="v27.0", opener=opener)
        self.assertNotIn("secret-token", captured["url"])
        self.assertEqual(captured["authorization"], "Bearer secret-token")


    def test_signed_meta_leadgen_webhook_is_queued_once(self):
        import hashlib
        import hmac
        import webhooks
        event = {"object": "page", "entry": [{"id": "page-1", "changes": [
            {"field": "leadgen", "value": {"leadgen_id": "lead-webhook-1", "page_id": "page-1", "form_id": "form-1"}}
        ]}]}
        raw = json.dumps(event).encode()
        with patch.dict(os.environ, {"META_APP_SECRET": "app-secret", "META_PAGE_ID": "page-1", "META_LEADS_APPROVED": "0"}):
            signature = "sha256=" + hmac.new(b"app-secret", raw, hashlib.sha256).hexdigest()
            first = webhooks.receive("meta", raw, {"X-Hub-Signature-256": signature})
            second = webhooks.receive("meta", raw, {"X-Hub-Signature-256": signature})
        self.assertEqual(first["processed"], 1)
        self.assertEqual(second["processed"], 0)
        with webapp.connect() as con:
            row = con.execute("SELECT status FROM meta_lead_queue WHERE leadgen_id='lead-webhook-1'").fetchone()
        self.assertEqual(row["status"], "pending")

    def test_approved_lead_is_imported_to_b2c_without_outbound_send(self):
        manager = social_integrations.SocialRateLimitManager(webapp.connect)
        with patch.dict(os.environ, {
            "META_PAGE_ID": "page-1",
            "META_ACCESS_TOKEN": "test-token",
            "META_LEADS_APPROVED": "1",
            "META_GRAPH_VERSION": "v27.0",
        }):
            with webapp.connect() as con:
                meta_leads.enqueue_event(con, "page-1", {"leadgen_id": "lead-import-1", "form_id": "form-1"})
            def fake_fetcher(lead_id, *, token, version):
                self.assertEqual((lead_id, token, version), ("lead-import-1", "test-token", "v27.0"))
                return {
                    "id": lead_id,
                    "form_id": "form-1",
                    "field_data": [
                        {"name": "full_name", "values": ["Famille Test"]},
                        {"name": "phone_number", "values": ["+212600000002"]},
                        {"name": "city", "values": ["Casablanca"]},
                        {"name": "service_type", "values": ["Ménage"]},
                        {"name": "consent_to_contact", "values": ["yes"]},
                    ],
                }
            result = meta_leads.process_pending(webapp.connect, manager, fetcher=fake_fetcher)
        self.assertEqual(result["processed"], 1)
        with webapp.connect() as con:
            row = con.execute("SELECT * FROM meta_lead_queue WHERE leadgen_id='lead-import-1'").fetchone()
            demande = con.execute("SELECT * FROM demandes_clients WHERE id=?", (row["demande_id"],)).fetchone()
            sent = con.execute("SELECT COUNT(*) FROM conversations WHERE direction='sortant'").fetchone()[0]
        self.assertEqual(row["status"], "done")
        self.assertEqual(demande["source"], "campagne_formulaire")
        self.assertEqual(demande["consentement_recontact"], 1)
        self.assertEqual(demande["consentement_whatsapp"], 0)
        self.assertEqual(sent, 0)


if __name__ == "__main__":
    unittest.main()
