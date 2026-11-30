"""Tests de la prospection autonome — règles critiques : scoring, déduplication,
exclusions, garde-fous de messages, workflow de validation, Loi 09-08, digest,
planification et Auto-pilot. Aucun envoi commercial n'est jamais effectué."""
import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import prospector
import validation as v
import webapp
import yallah_messages as messages

DATE_SOURCE = (v.today() - timedelta(days=2)).isoformat()


def brut_hotel(**modifs):
    base = {
        "nom": "Hotel Test Anfa", "segment": "hotel", "ville": "Casablanca", "zone": "Anfa",
        "email": "resa@hoteltest.com", "tel": "+212 522 11 22 33",
        "source_url": "https://hoteltest.com/contact", "source_date": DATE_SOURCE,
        "source_extrait": "220 chambres, 3 restaurants — nous recrutons des commis cuisine.",
        "signaux": "annonces d'embauche sur la page carrières",
        "besoin_probable": ["CUI", "SRV"], "source_kind": "google_places",
        "consentement": "inconnu", "consentement_preuve": "",
    }
    base.update(modifs)
    return base


class ProspectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = webapp.DB
        webapp.DB = Path(self.temp.name) / "test.sqlite3"
        webapp.initialize()
        self.con = webapp.connect()

    def tearDown(self):
        self.con.close()
        webapp.DB = self.old_db
        self.temp.cleanup()

    # -- Scoring Prospect Fit Score ------------------------------------
    def test_scoring_pondérations_et_niveau_a(self):
        r = prospector.scorer(brut_hotel())
        self.assertEqual(r["detail"]["pertinence_segment"], 25)
        self.assertEqual(r["detail"]["besoin_probable"], 25)
        self.assertEqual(r["detail"]["coordonnees"], 15)  # email 8 + tel 7
        self.assertEqual(r["detail"]["localisation"], 15)
        self.assertEqual(r["detail"]["fraicheur"], 5)
        self.assertEqual(r["detail"]["potentiel"], 10)  # « 220 chambres » détecté dans la preuve
        self.assertEqual(r["total"], 25 + 25 + 15 + 15 + 10 + 5)
        self.assertEqual(r["niveau"], "A")

    def test_scoring_bassin_proche_et_whatsapp(self):
        r = prospector.scorer(brut_hotel(ville="Bouskoura", zone="", email="", tel="",
                                        whatsapp="+212661223344"))
        self.assertEqual(r["detail"]["localisation"], 10)
        self.assertEqual(r["detail"]["coordonnees"], 5)
        self.assertTrue(any("opt-in" in x for x in r["risques"]))

    def test_adresse_generique_capée_en_b(self):
        r = prospector.scorer(brut_hotel(email="contact@gmail.com"))
        self.assertTrue(any("générique" in x for x in r["risques"]))
        self.assertEqual(r["niveau"], "B")

    def test_exclusion_hors_zone(self):
        r = prospector.scorer(brut_hotel(ville="Paris"))
        self.assertEqual(r["niveau"], "Exclu")
        self.assertIn("hors zone desservie", r["motifs"])

    def test_prospect_sans_coordonnees_publiques_reste_a_enrichir(self):
        brut = brut_hotel(email="", tel="", whatsapp="")
        score = prospector.scorer(brut)
        self.assertEqual(score["niveau"], "C")
        self.assertFalse(score["motifs"])
        self.assertTrue(any("aucune coordonnée" in r for r in score["risques"]))
        finding, categorie = prospector.qualifier_finding(self.con, brut)
        self.assertIsNotNone(finding)
        self.assertEqual(categorie, "insere")
        self.assertEqual(finding["niveau"], "C")
        self.assertEqual(finding["statut"], "a_verifier")

    def test_exclusion_contact_invalide_et_source_douteuse(self):
        r = prospector.scorer(brut_hotel(email="pas-un-email", tel="", source_url=""))
        self.assertEqual(r["niveau"], "Exclu")
        self.assertIn("coordonnées invalides", r["motifs"])
        self.assertIn("source douteuse (aucune URL)", r["motifs"])

    def test_exclusion_sans_besoin_plausible(self):
        r = prospector.scorer({"nom": "X", "segment": "autre_inconnu", "ville": "Casablanca",
                               "email": "a@b.com", "source_url": "https://x.com",
                               "source_date": "2026-11-25", "signaux": ""})
        self.assertIn("pas de besoin plausible", r["motifs"])

    # -- Déduplication -------------------------------------------------
    def test_dedoublonnage_par_contact(self):
        _, cat1 = prospector.qualifier_finding(self.con, brut_hotel())
        self.assertEqual(cat1, "insere")
        _, cat2 = prospector.qualifier_finding(self.con, brut_hotel(nom="Autre nom"))
        self.assertEqual(cat2, "doublon")

    def test_dedoublonnage_avec_fiche_existante(self):
        # L'email du fixture B2B-001 existe déjà dans la base importée.
        _, cat = prospector.qualifier_finding(
            self.con, brut_hotel(nom="Idou Anfa Bis", email="reservation@hotelidouanfa.com", tel=""))
        self.assertEqual(cat, "doublon")

    def test_contact_bloque_exclu(self):
        with self.con:
            self.con.execute("INSERT OR IGNORE INTO suppressions VALUES (?, ?)",
                             (messages.cles_contact({"tel": "+212 522 11 22 33"})[0], prospector.now()))
        f, cat = prospector.qualifier_finding(self.con, brut_hotel())
        self.assertEqual(cat, "exclu")
        self.assertIn("refus", f["motif"])

    # -- Messages et garde-fous ---------------------------------------
    def test_messages_conformes_dans_3_langues(self):
        for langue in ("fr", "darija", "arabe"):
            m = prospector.rediger_message(brut_hotel(), langue, "Youssef")
            self.assertEqual(m["alertes"], [], f"alertes inattendues en {langue}")
            self.assertIn("Yallah Services", m["texte"])
            self.assertTrue("?" in m["texte"] or "؟" in m["texte"])  # question de qualification
            self.assertTrue(any(x in m["texte"].lower() for x in
                                ("stop", "ne vous relancerai pas", "ma n3awdch", "لن أتواصل معكم")))

    def test_message_prix_invente_refuse(self):
        with self.assertRaises(ValueError):
            prospector.decision(self.con, "modifier_message", {
                "finding_id": 1,
                "message": "Bonjour, nous offrons 20% de remise sur nos services !",
            })

    def test_message_valide_accepte(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel())
        r = prospector.decision(self.con, "modifier_message", {
            "finding_id": f["id"],
            "message": "Bonjour,\n\nJe suis [prenom] de Yallah Services. Avez-vous un besoin de "
                       "recrutement ? Dites-le-moi simplement : je ne vous relancerai pas.",
        })
        self.assertIn("Yallah Services", r["message"])

    # -- Workflow de validation ----------------------------------------
    def test_valider_cree_record_et_file_envoi(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel())
        r = prospector.decision(self.con, "valider", {"finding_id": f["id"]}, "test")
        self.assertEqual(r["statut"], "valide")
        row = self.con.execute("SELECT * FROM records WHERE id=?", (r["record_id"],)).fetchone()
        item = json.loads(row["payload"])
        self.assertEqual(item["source"], "liste_froide_b2b")
        self.assertEqual(item["date_consultation"], DATE_SOURCE)
        self.assertEqual(item["segment"], "hotel")
        queue = self.con.execute("SELECT * FROM send_queue WHERE finding_id=?", (f["id"],)).fetchall()
        self.assertEqual(len(queue), 1)
        self.assertEqual(queue[0]["statut"], "pret")

    def test_valider_segment_entreprise_exige_precision(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel(segment="entreprise"))
        with self.assertRaises(ValueError):
            prospector.decision(self.con, "valider", {"finding_id": f["id"]}, "test")

    def test_transitions_strictes(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel())
        prospector.decision(self.con, "valider", {"finding_id": f["id"]}, "test")
        with self.assertRaises(ValueError):
            prospector.decision(self.con, "valider", {"finding_id": f["id"]}, "test")
        with self.assertRaises(ValueError):
            prospector.decision(self.con, "verifier", {"finding_id": f["id"]}, "test")

    def test_rejeter_exige_motif(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel())
        with self.assertRaises(ValueError):
            prospector.decision(self.con, "rejeter", {"finding_id": f["id"]}, "test")
        r = prospector.decision(self.con, "rejeter", {"finding_id": f["id"], "motif": "déjà client"}, "test")
        self.assertEqual(r["statut"], "rejete")

    def test_bloquer_propage_le_refus(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel())
        prospector.decision(self.con, "bloquer", {"finding_id": f["id"], "motif": "STOP reçu"}, "test")
        self.assertTrue(self.con.execute("SELECT COUNT(*) FROM suppressions").fetchone()[0] > 0)
        # Même numéro (bloqué), autre adresse : le registre des refus l'emporte sur la nouveauté.
        _, cat = prospector.qualifier_finding(self.con, brut_hotel(email="autre@exemple.com"))
        self.assertEqual(cat, "exclu")

    def test_bloquer_possible_depuis_exclu(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel(ville="Paris"))
        r = prospector.decision(self.con, "bloquer", {"finding_id": f["id"], "motif": "ne plus jamais contacter"}, "test")
        self.assertEqual(r["statut"], "bloque")

    # -- Envoi manuel : confirmation, plafonds, consentement -------------
    def test_envoi_exige_confirmation_explicite(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel())
        prospector.decision(self.con, "valider", {"finding_id": f["id"]}, "test")
        with self.assertRaises(ValueError):
            prospector.decision(self.con, "envoyer_maintenant", {"finding_id": f["id"], "prenom": "Y"}, "test")
        r = prospector.decision(self.con, "envoyer_maintenant",
                                {"finding_id": f["id"], "prenom": "Youssef", "confirm": True}, "test")
        self.assertEqual(r["statut"], "envoye_manuel")
        self.assertTrue(r["lien_email"])
        self.assertNotIn("[prenom]", r["message"])

    def test_envoi_b2c_sans_consentement_bloque_loi_0908(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel(
            nom="Famille Test", segment="famille", besoin_probable=["MEN"], email="",
            source_kind="formulaire_entrant", source_url=""))
        prospector.decision(self.con, "valider", {"finding_id": f["id"]}, "test")
        with self.assertRaises(ValueError) as ctx:
            prospector.decision(self.con, "envoyer_maintenant",
                                {"finding_id": f["id"], "prenom": "Y", "confirm": True}, "test")
        self.assertIn("09-08", str(ctx.exception))

    def test_envoi_b2c_avec_consentement_documente(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel(
            nom="Famille Consentie", segment="famille", besoin_probable=["MEN"], email="",
            source_kind="formulaire_entrant", source_url="",
            consentement="accorde", consent_recontact=True, consent_whatsapp=True,
            consentement_preuve=json.dumps({"date": "2026-11-27", "canal": "formulaire",
                                            "formulation": "J'accepte que Yallah Services me recontacte",
                                            "version_formulaire": "2026-11-27"})))
        prospector.decision(self.con, "valider", {"finding_id": f["id"]}, "test")
        r = prospector.decision(self.con, "envoyer_maintenant",
                                {"finding_id": f["id"], "prenom": "Youssef", "confirm": True}, "test")
        self.assertEqual(r["statut"], "envoye_manuel")

    def test_quota_quotidien_respecte(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel())
        prospector.decision(self.con, "valider", {"finding_id": f["id"]}, "test")
        with patch("operations.quota_journalier", return_value={"used": 15, "max": 15, "remaining": 0}):
            with self.assertRaises(ValueError):
                prospector.decision(self.con, "envoyer_maintenant",
                                    {"finding_id": f["id"], "prenom": "Y", "confirm": True}, "test")

    # -- Cycle et digest -------------------------------------------------
    def test_run_cycle_resume_et_audit(self):
        resume = prospector.run_cycle(self.con, bruts=[brut_hotel(), brut_hotel(nom="Autre")], enrich=False)
        self.assertEqual(resume["trouves"], 2)
        self.assertEqual(resume["inseres"], 1)
        self.assertEqual(resume["doublons"], 1)
        self.assertEqual(self.con.execute(
            "SELECT COUNT(*) FROM audit_log WHERE action='prospector_cycle'").fetchone()[0], 1)

    def test_digest_comptes_top_et_confidentialite(self):
        prospector.run_cycle(self.con, bruts=[
            brut_hotel(), brut_hotel(nom="Hotel 2 Bouskoura", ville="Bouskoura", email="r@h2.com",
                                     tel="+212 522 44 55 66", source_url="https://h2.com")], enrich=False)
        d = prospector.build_digest(self.con)
        self.assertEqual(d["comptes"]["nouvelles_demandes"], 2)
        self.assertEqual(d["comptes"]["qualifies_a"], 2)
        self.assertEqual(d["comptes"]["doublons_detectes"], 0)
        self.assertIn("retraits_stop", d["comptes"])
        self.assertEqual(len(d["top"]), 2)
        texte_wa = prospector.render_whatsapp(d)
        self.assertNotIn("@", texte_wa)          # jamais d'email
        self.assertNotIn("+212", texte_wa)       # jamais de numéro
        self.assertIn("Action recommandée", texte_wa)
        texte_mail, html = prospector.render_email(d)
        self.assertIn("Demandes clients du jour", texte_mail)
        self.assertIn("Message recommandé", texte_mail)

    def test_digest_un_seul_par_jour(self):
        prospector.build_digest(self.con)
        prospector.build_digest(self.con)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM prospector_digests").fetchone()[0], 1)

    def test_envoyer_digest_sans_fournisseur_ne_dit_pas_envoye(self):
        prospector.build_digest(self.con)
        res = prospector.envoyer_digest(self.con, actor="test")
        self.assertEqual(res["livraison"], {"email": "non_configure", "whatsapp": "non_configure"})

    # -- Planification ---------------------------------------------------
    def test_scheduler_idempotent(self):
        maintenant = datetime(2026, 11, 29, 8, 0, tzinfo=v.ZONE)
        with patch.dict(os.environ, {"YALLAH_DIGEST_HOUR": "0"}):
            r1 = prospector.scheduler_tick(self.con, maintenant)
            r2 = prospector.scheduler_tick(self.con, maintenant)
        self.assertIsNotNone(r1)
        self.assertIsNone(r2)
        self.assertEqual(self.con.execute(
            "SELECT COUNT(*) FROM audit_log WHERE action='prospector_cycle'").fetchone()[0], 1)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM prospector_digests").fetchone()[0], 1)

    def test_scheduler_relance_apres_cinq_heures_pas_avant(self):
        debut = datetime(2026, 11, 29, 8, 0, tzinfo=v.ZONE)
        with patch.dict(os.environ, {"YALLAH_DIGEST_HOUR": "0", "YALLAH_RESEARCH_INTERVAL_HOURS": "5"}):
            prospector.scheduler_tick(self.con, debut)
            trop_tot = prospector.scheduler_tick(self.con, debut + timedelta(hours=4, minutes=59))
            du = prospector.scheduler_tick(self.con, debut + timedelta(hours=5))
        self.assertIsNone(trop_tot)
        self.assertIsNotNone(du)
        self.assertEqual(self.con.execute(
            "SELECT COUNT(*) FROM audit_log WHERE action='prospector_cycle'").fetchone()[0], 2)

    def test_scheduler_avant_heure_digest_lance_cycle_sans_digest(self):
        maintenant = datetime(2026, 11, 29, 7, 0, tzinfo=v.ZONE)
        with patch.dict(os.environ, {"YALLAH_DIGEST_HOUR": "23"}):
            self.assertIsNotNone(prospector.scheduler_tick(self.con, maintenant))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM prospector_digests").fetchone()[0], 0)

    # -- Auto-pilot ------------------------------------------------------
    def test_autopilot_desactive_par_defaut_et_preuve_requise(self):
        self.assertFalse(prospector.autopilot_state(self.con)["actif"])
        with self.assertRaises(ValueError):
            prospector.set_autopilot(self.con, True, "", "admin")
        s = prospector.set_autopilot(self.con, True, "Validation cadre applicable du 27/11/2026", "admin")
        self.assertTrue(s["actif"])
        s = prospector.set_autopilot(self.con, False, "", "admin")
        self.assertFalse(s["actif"])

    def test_candidats_autopilot_uniquement_A_consentes(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel())
        prospector.decision(self.con, "valider", {"finding_id": f["id"]}, "test")
        # Professionnel sans consentement documenté : écarté de l'Auto-pilot.
        self.assertEqual(prospector.candidats_autopilot(self.con), [])
        f2, _ = prospector.qualifier_finding(self.con, brut_hotel(
            nom="Famille Consentie Auto", segment="famille", besoin_probable=["MEN"], email="",
            source_kind="formulaire_entrant", source_url="", tel="+212661112233",
            signaux="Besoin urgent de ménage cette semaine",
            consentement="accorde", consent_recontact=True, consent_whatsapp=True,
            consentement_preuve=json.dumps({"date": "2026-11-27", "canal": "formulaire"})))
        prospector.decision(self.con, "valider", {"finding_id": f2["id"]}, "test")
        self.assertEqual([c["id"] for c in prospector.candidats_autopilot(self.con)], [f2["id"]])

    # -- Connecteurs ------------------------------------------------------
    def test_connecteur_web_non_configure_ne_fait_aucun_appel(self):
        def interdit(_url):
            raise AssertionError("aucun appel réseau ne doit avoir lieu")
        prospector._fetcher = interdit
        try:
            with patch.dict(os.environ, {"YALLAH_RESEARCH_ENABLED": "0"}):
                brut, info = prospector.collecter_web()
            self.assertEqual(brut, [])
            self.assertEqual(info["etat"], "desactive")
        finally:
            prospector._fetcher = None

    def test_recherche_tavily_groq_et_plafond_journalier(self):
        appels = []
        def fake_post(url, payload, api_key, timeout=25):
            appels.append((url, payload))
            if "tavily.com" in url:
                return {"results": [{
                    "title": "Hôtel Atlas Casablanca",
                    "url": "https://atlas.example.ma/contact",
                    "content": "Hôtel de 80 chambres à Casablanca avec restaurant et service d'hébergement."
                }]}
            return {"choices": [{"message": {"content": json.dumps({"items": [{
                "id": 0, "qualifie": True, "nom": "Hôtel Atlas Casablanca",
                "segment": "hotel", "ville": "Casablanca",
                "besoin_probable": ["PRP"], "signaux": "Hôtel de 80 chambres avec restaurant"
            }]})}}]}
        with patch.object(prospector, "_api_post_json", side_effect=fake_post), patch.dict(os.environ, {
            "YALLAH_RESEARCH_ENABLED": "1", "TAVILY_API_KEY": "test-tavily",
            "GROQ_API_KEY": "test-groq", "YALLAH_RESEARCH_MAX_PER_DAY": "1"
        }):
            bruts, meta = prospector.collecter_web(["hotel"], con=self.con)
            suivants, meta_suivants = prospector.collecter_web(["hotel"], con=self.con)
        self.assertEqual(len(bruts), 1)
        self.assertEqual(bruts[0]["nom"], "Hôtel Atlas Casablanca")
        self.assertEqual(bruts[0]["source_url"], "https://atlas.example.ma/contact")
        self.assertEqual(bruts[0]["email"], "")
        self.assertEqual(bruts[0]["tel"], "")
        self.assertEqual(meta["fournisseurs"], ["Tavily", "Groq"])
        self.assertEqual(meta["utilises_aujourdhui"], 1)
        self.assertEqual(suivants, [])
        self.assertEqual(meta_suivants["etat"], "plafond_journalier_atteint")
        self.assertEqual(sum("tavily.com" in a[0] for a in appels), 1)
        self.assertEqual(sum("groq.com" in a[0] for a in appels), 1)

    def test_recherche_web_fait_tourner_les_requetes(self):
        requetes = []
        def fake_post(url, payload, api_key, timeout=25):
            if "tavily.com" in url:
                requetes.append(payload["query"])
                return {"results": []}
            raise AssertionError("Groq ne doit pas être appelé sans résultat Tavily")
        with patch.object(prospector, "_api_post_json", side_effect=fake_post), patch.dict(os.environ, {
            "YALLAH_RESEARCH_ENABLED": "1", "TAVILY_API_KEY": "test-tavily",
            "GROQ_API_KEY": "test-groq", "YALLAH_RESEARCH_QUERIES_PER_CYCLE": "1"
        }):
            prospector.collecter_web(con=self.con)
            prospector.collecter_web(con=self.con)
        self.assertEqual(len(requetes), 2)
        self.assertNotEqual(requetes[0], requetes[1])

    def test_collecter_web_exclut_segments_non_pro_et_reseaux_sociaux(self):
        def fake_post(url, payload, api_key, timeout=25):
            if "tavily.com" in url:
                return {"results": [
                    {"title": "Hôtel Riad", "url": "https://riad.example.ma", "content": "Hôtel et restaurant à Casablanca"},
                    {"title": "Demande publique ménage Casablanca", "url": "https://facebook.com/public/posts/123",
                     "content": "Une famille à Casablanca recherche une femme de ménage à domicile."},
                ]}
            return {"choices": [{"message": {"content": json.dumps({"items": [
                {"id": 0, "qualifie": True, "nom": "Hôtel Riad", "segment": "hotel",
                 "ville": "Casablanca", "besoin_probable": ["PRP"], "signaux": "Hôtel et restaurant"},
                {"id": 1, "qualifie": True, "nom": "Demande publique ménage Casablanca", "segment": "famille",
                 "ville": "Casablanca", "besoin_probable": ["MEN"], "signaux": "recherche une femme de ménage"},
            ]})}}]}
        with patch.object(prospector, "_api_post_json", side_effect=fake_post), patch.dict(os.environ, {
            "YALLAH_RESEARCH_ENABLED": "1", "TAVILY_API_KEY": "test-tavily",
            "GROQ_API_KEY": "test-groq"
        }):
            bruts, meta = prospector.collecter_web(["hotel"], con=self.con)
        self.assertEqual([b["nom"] for b in bruts],
                         ["Hôtel Riad", "Demande publique ménage Casablanca"])
        self.assertEqual(bruts[1]["profil"], "particulier")
        self.assertEqual(bruts[1]["source_kind"], "reseau_social_public")
        self.assertEqual(meta["resultats_tavily"], 2)
        finding, categorie = prospector.qualifier_finding(self.con, bruts[1])
        self.assertIsNotNone(finding)
        self.assertEqual(categorie, "insere")
        self.assertEqual(finding["profil"], "particulier")
        self.assertEqual(finding["statut"], "a_verifier")
        self.assertFalse(finding["email"] or finding["tel"] or finding["whatsapp"])
        self.assertIn("prise de contact volontaire", finding["action_recommandee"])
        self.assertFalse(prospector._source_entrante_volontaire(bruts[1]))

    def test_csv_source_url_obligatoire(self):
        chemin = Path(self.temp.name) / "veille.csv"
        chemin.write_text("nom,segment,ville,source_url\nX,hotel,Casablanca,\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            prospector.collecter_csv(str(chemin))
        chemin.write_text("nom,segment,ville,source_url\nX,hotel,Casablanca,https://x.com/contact\n",
                          encoding="utf-8")
        brut = prospector.collecter_csv(str(chemin))
        self.assertEqual(len(brut), 1)
        self.assertEqual(brut[0]["source_kind"], "csv_veille")

    def test_robots_txt_respecte(self):
        pages = {"https://x.com/robots.txt": "User-agent: *\nDisallow: /prive/"}
        prospector._fetcher = lambda url: pages[url]
        try:
            self.assertFalse(prospector.robots_autorise("https://x.com/prive/annuaire"))
            self.assertTrue(prospector.robots_autorise("https://x.com/public/contact"))
        finally:
            prospector._fetcher = None

    def test_garde_fou_antissrf(self):
        self.assertFalse(prospector._url_publique_sure("http://127.0.0.1/admin"))
        self.assertFalse(prospector._url_publique_sure("http://192.168.1.1/x"))
        self.assertFalse(prospector._url_publique_sure("file:///etc/passwd"))
        self.assertFalse(prospector._url_publique_sure("https://user:pass@example.com/x"))
        self.assertTrue(prospector._url_publique_sure("https://www.example.com/contact"))

    def test_formulaire_entrant_donne_consentement_et_preuve(self):
        with self.con:
            self.con.execute("INSERT INTO intake(kind,payload,source,created) VALUES (?,?,?,?)",
                             ("demande", json.dumps({"name": "Famille Entrante", "city": "Casablanca",
                                                     "zone": "Californie", "email": "famille@example.com",
                                                     "tel": "+212661112233", "besoin": "MEN",
                                                     "consent_recontact": True, "consent_whatsapp": True,
                                                     "consent_preuve": {"date": "2026-11-27", "canal": "formulaire",
                                                                        "formulation": "J'accepte que Yallah Services me recontacte au sujet de ma demande.",
                                                                        "version_formulaire": "2026-11-27"},
                                                     "message": "Bonjour, je cherche une femme de ménage à Californie, urgent"}),
                              "site_formulaire", prospector.now()))
        brut = prospector.collecter_formulaire(self.con)[0]
        self.assertEqual(brut["consentement"], "accorde")
        self.assertTrue(brut["consent_recontact"])
        self.assertTrue(brut["consent_whatsapp"])
        preuve = json.loads(brut["consentement_preuve"])
        self.assertEqual(preuve["canal"], "formulaire")
        self.assertIn("recontacte", preuve["formulation"])
        self.assertIn("ENT-", brut["source_reference"])
        self.assertEqual(brut["profil"], "particulier")
        self.assertEqual(brut["besoin_probable"], ["MEN"])
        self.assertEqual(brut["urgence"], "urgente")

    def test_formulaire_sans_case_de_recontact_marque_inconnu(self):
        with self.con:
            self.con.execute("INSERT INTO intake(kind,payload,source,created) VALUES (?,?,?,?)",
                             ("demande", json.dumps({"name": "Sans Case", "city": "Casablanca",
                                                     "email": "x@example.com", "tel": "",
                                                     "message": "je cherche une nounou"}),
                              "site_formulaire", prospector.now()))
        brut = prospector.collecter_formulaire(self.con)[0]
        self.assertEqual(brut["consentement"], "inconnu")
        self.assertFalse(brut["consent_recontact"])




class B2CDemandesTests(unittest.TestCase):
    """Règles du Moteur de capture de demandes clients (B2C)."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = webapp.DB
        webapp.DB = Path(self.temp.name) / "test.sqlite3"
        webapp.initialize()
        self.con = webapp.connect()

    def tearDown(self):
        webapp.DB = self.old_db
        self.temp.cleanup()

    def test_detection_exemples_specification(self):
        exemples = [
            ("Je cherche une femme de ménage pour chez moi", "MEN", None),
            ("Aide-cuisinière pour un événement samedi", "CUI", None),
            ("Garder mes enfants après l'école à Maârif", "NOU", None),
            ("Aide à domicile pour ma mère âgée", "AGE", None),
            ("Besoin urgent de ménage cette semaine", "MEN", "urgente"),
            ("Kheddamat dar fl Casablanca", "MEN", None),
            ("Cherche cuisinière", "CUI", None),
        ]
        for texte, code, urgence in exemples:
            d = prospector.detecter_besoin_b2c({"message": texte, "ville": "Casablanca"})
            self.assertIn(code, d["codes"], f"{texte!r} -> {d['codes']}")
            self.assertEqual(d["prestation"], code, texte)
            if urgence:
                self.assertEqual(d["urgence"], urgence, texte)

    def test_detection_ne_devine_rien(self):
        d = prospector.detecter_besoin_b2c(
            {"message": "Bonjour, je cherche quelqu'un pour la maison", "ville": ""})
        self.assertEqual(d["budget"], "")       # budget jamais inventé
        self.assertEqual(d["frequence"], "")    # fréquence jamais inventée
        self.assertEqual(d["urgence"], "inconnue")
        self.assertIn(d["langue"], ("inconnu", "fr"))

    def test_barome_besoin_client_score(self):
        # besoin 30 + zone 20 + canal 15 + urgence 10 + compat 15 + completude 10 = 100
        r = prospector.score_besoin_client({
            "nom": "Karima", "ville": "Casablanca", "zone": "Maârif",
            "whatsapp": "+212661112233", "email": "karima@example.com",
            "message": "Besoin urgent de ménage cette semaine à Maârif",
        })
        detail = r["detail"]
        self.assertEqual(detail["besoin_exprime"], 30)
        self.assertEqual(detail["zone_service"], 20)
        self.assertEqual(detail["canal_valide"], 15)
        self.assertEqual(detail["urgence"], 10)
        self.assertEqual(detail["compatibilite"], 15)
        self.assertEqual(detail["completude"], 10)
        self.assertEqual(r["total"], 100)
        self.assertEqual(r["niveau"], "A")
        # A avec un simple email (contact valide) : WhatsApp n'est pas exigé pour la priorité.
        r = prospector.score_besoin_client({
            "nom": "Yassine", "ville": "Casablanca", "email": "y@example.com",
            "message": "Besoin urgent de ménage cette semaine"})
        self.assertEqual(r["niveau"], "A")

    def test_classes_b_c_et_exclu(self):
        # B : besoin clair mais infos manquantes (pas d'urgence, canal partiel)
        r = prospector.score_besoin_client({
            "ville": "Casablanca", "email": "b@example.com",
            "message": "je cherche quelqu'un pour la maison"})
        self.assertEqual(r["niveau"], "B")
        # C : demande vague, sans précision
        r = prospector.score_besoin_client({
            "ville": "Casablanca", "tel": "+212661112233",
            "message": "bonjour, il y a du monde à la maison"})
        self.assertEqual(r["niveau"], "C")
        # Exclu : aucun canal de contact
        r = prospector.score_besoin_client({
            "ville": "Casablanca", "message": "besoin de ménage urgent"})
        self.assertEqual(r["niveau"], "Exclu")
        self.assertIn("aucun canal de contact", " ".join(r["motifs"]))
        # Exclu : demande de retrait (STOP)
        r = prospector.score_besoin_client({
            "ville": "Casablanca", "email": "x@example.com", "message": "STOP"})
        self.assertEqual(r["niveau"], "Exclu")
        self.assertIn("demande de retrait", r["motifs"])
        # Exclu : demande non liée aux services
        r = prospector.score_besoin_client({
            "ville": "Casablanca", "email": "x@example.com", "message": "bonjour"})
        self.assertEqual(r["niveau"], "Exclu")

    def test_particulier_source_interdite_non_stocke(self):
        for source in ("google_places", "avito_listing", "presse_pro", "manuel"):
            f, raison = prospector.qualifier_finding(self.con, brut_hotel(
                nom="Famille " + source, segment="famille", source_kind=source))
            self.assertIsNone(f, source)
            self.assertEqual(raison, "source_interdite", source)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM prospect_findings").fetchone()[0], 0)

    def test_particulier_sources_autorisees_accepte(self):
        for source in ("formulaire_entrant", "whatsapp_entrant", "email_entrant", "appel_entrant"):
            f, raison = prospector.qualifier_finding(self.con, brut_hotel(
                nom="Famille " + source, segment="famille", source_kind=source,
                email="famille-" + source + "@example.com", tel="+212661112233",
                consent_recontact=True, consent_whatsapp=True))
            self.assertIsNotNone(f, source)
            self.assertEqual(f["profil"], "particulier", source)
            self.assertEqual(f["consentement"], "accorde", source)

    def test_collecter_web_conserve_demande_particulier_public(self):
        # Une demande publique B2C est conservée sans inventer de coordonnées.
        def fake_post(url, payload, api_key, timeout=25):
            if "tavily.com" in url:
                return {"results": [{"title": "Famille Exemple", "url": "https://famille.example.ma",
                                     "content": "Recherche une aide ménagère"}]}
            return {"choices": [{"message": {"content": json.dumps({"items": [
                {"id": 0, "qualifie": True, "nom": "Famille Exemple", "segment": "famille",
                 "ville": "Casablanca", "besoin_probable": ["MEN"], "signaux": "particulier"}
            ]})}}]}
        with patch.object(prospector, "_api_post_json", side_effect=fake_post), patch.dict(os.environ, {
            "YALLAH_RESEARCH_ENABLED": "1", "TAVILY_API_KEY": "test-tavily",
            "GROQ_API_KEY": "test-groq"
        }):
            bruts, _meta = prospector.collecter_web(["menage"])
        self.assertEqual(len(bruts), 1)
        self.assertEqual(bruts[0]["profil"], "particulier")
        self.assertEqual(bruts[0]["source_kind"], "annonce_publique_b2c")
        self.assertEqual(bruts[0]["source_url"], "https://famille.example.ma")
        self.assertFalse(bruts[0]["email"] or bruts[0]["tel"] or bruts[0]["whatsapp"])
        self.assertEqual(bruts[0]["consentement"], "inconnu")

    def test_collecter_csv_rejette_lignes_famille(self):
        import csv
        chemin = Path(self.temp.name) / "veille.csv"
        with open(chemin, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["nom", "segment", "ville", "source_url"])
            w.writerow(["Famille Exemple", "famille", "Casablanca", "https://exemple.ma"])
        with self.assertRaises(ValueError) as ctx:
            prospector.collecter_csv(str(chemin))
        self.assertIn("interdit", str(ctx.exception))

    def test_reponse_prise_en_charge_respecte_les_conditions(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel(
            nom="Mme Karima", segment="famille", besoin_probable=["MEN"],
            source_kind="whatsapp_entrant", source_url="",
            whatsapp="+212661112233", consent_recontact=True, consent_whatsapp=True,
            consentement_preuve=json.dumps({"date": "2026-11-27", "canal": "whatsapp"})))
        self.assertTrue(prospector.peut_repondre_automatiquement(f))
        texte = f["message"]
        self.assertIn("Merci pour votre message à Yallah Services", texte)
        questions = [m for m in ("type d'aide", "quartier", "date", "créneau") if m in texte]
        self.assertGreaterEqual(len(questions), 2)
        self.assertLessEqual(len(questions), 4)
        self.assertIsNone(re.search(r"\b(MAD|DH|dh|dirham|tarif|prix)\b", texte))
        self.assertIn("STOP", texte)
        # Les 4 conditions cumulatives : sans preuve de consentement, pas de réponse auto.
        f2, _ = prospector.qualifier_finding(self.con, brut_hotel(
            nom="Sans Preuve", segment="famille", besoin_probable=["MEN"],
            source_kind="whatsapp_entrant", source_url="", email="sp@example.com",
            whatsapp="+212661112244"))
        self.assertFalse(prospector.peut_repondre_automatiquement(f2))

    def test_candidat_jamais_prospecte(self):
        brut = {"nom": "Salma", "segment": "candidat", "ville": "Casablanca",
                "tel": "+212661112233", "source_kind": "formulaire_entrant",
                "message": "Je cherche un poste d'aide-ménagère"}
        with self.assertRaises(ValueError) as ctx:
            prospector.rediger_message(brut)
        self.assertIn("Prospection interdite", str(ctx.exception))
        f, raison = prospector.qualifier_finding(self.con, dict(brut, profil="candidat"))
        self.assertIsNotNone(f)
        prospector.decision(self.con, "valider", {"finding_id": f["id"]}, "test")
        with self.assertRaises(ValueError) as ctx2:
            prospector.decision(self.con, "envoyer_maintenant",
                                {"finding_id": f["id"], "confirm": True}, "test")
        self.assertIn("candidat", str(ctx2.exception).lower())

    def test_profils_detectes(self):
        self.assertEqual(prospector.detecter_profil({"segment": "famille", "source_kind": "formulaire_entrant"}),
                         "particulier")
        self.assertEqual(prospector.detecter_profil({"segment": "candidat", "source_kind": "formulaire_entrant"}),
                         "candidat")
        self.assertEqual(prospector.detecter_profil({"segment": "hotel", "source_kind": "google_places"}),
                         "professionnel")
        self.assertEqual(prospector.detecter_profil({"segment": "partenaire", "source_kind": "manuel"}),
                         "partenaire")

    def test_rapport_quotidien_format_whatsapp(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel(
            nom="Mme Karima", segment="famille", besoin_probable=["MEN"],
            source_kind="whatsapp_entrant", source_url="",
            whatsapp="+212661112233", consent_recontact=True, consent_whatsapp=True))
        prospector.decision(self.con, "valider", {"finding_id": f["id"]}, "test")
        d = prospector.build_digest(self.con)
        txt = prospector.render_whatsapp(d)
        self.assertIn("📋 Demandes clients du jour — Yallah Services", txt)
        self.assertIn("Mme Karima", txt)
        self.assertIn("Score", txt)
        self.assertIn("Action recommandée", txt)
        self.assertIn("1) Les appeler", txt)
        # La demande reste dans le rapport du jour même après traitement.
        prospector.decision(self.con, "envoyer_maintenant",
                            {"finding_id": f["id"], "confirm": True, "prenom": "Yallah"}, "test")
        txt2 = prospector.render_whatsapp(prospector.build_digest(self.con))
        self.assertIn("Mme Karima", txt2)

    def test_sans_optin_whatsapp_traitable_par_email_jamais_whatsapp(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel(
            nom="Mme Sans Optin", segment="famille", besoin_probable=["MEN"],
            source_kind="formulaire_entrant", source_url="", tel="+212661112233",
            consent_recontact=True,
            consentement_preuve=json.dumps({"date": "2026-11-27", "canal": "formulaire"})))
        prospector.decision(self.con, "valider",
                            {"finding_id": f["id"], "canal": "email"}, "test")
        # Canal WhatsApp refusé sans opt-in spécifique…
        with self.assertRaises(ValueError) as ctx:
            prospector.decision(self.con, "envoyer_maintenant",
                                {"finding_id": f["id"], "confirm": True,
                                 "canal": "whatsapp", "prenom": "Yallah"}, "test")
        self.assertIn("WhatsApp", str(ctx.exception))
        # …mais la demande reste traitable : email autorisé (aucune perte d'affaire).
        r = prospector.decision(self.con, "envoyer_maintenant",
                                {"finding_id": f["id"], "confirm": True,
                                 "canal": "email", "prenom": "Yallah"}, "test")
        self.assertEqual(r["statut"], "envoye_manuel")

    def test_particulier_bloque_ou_reoriente_sans_envoi(self):
        f, _ = prospector.qualifier_finding(self.con, brut_hotel(
            nom="Mme Karima", segment="famille", besoin_probable=["MEN"],
            source_kind="whatsapp_entrant", source_url="",
            whatsapp="+212661112233", consent_recontact=True, consent_whatsapp=True))
        prospector.decision(self.con, "bloquer", {"finding_id": f["id"], "motif": "plus intéressée"}, "test")
        c = prospector._charger_finding(self.con, f["id"])
        self.assertEqual(c["statut"], "bloque")
        self.assertEqual(c["motif"], "plus intéressée")
        # STOP immédiat : le contact est inscrit au registre des refus (suppression).
        nb = self.con.execute("SELECT COUNT(*) FROM suppressions").fetchone()[0]
        self.assertGreaterEqual(nb, 1)

if __name__ == "__main__":
    unittest.main()
