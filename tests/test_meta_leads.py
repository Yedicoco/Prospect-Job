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


if __name__ == "__main__":
    unittest.main()
