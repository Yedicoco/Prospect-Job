"""Réceptionnaire commercial intelligent — capture et qualification des demandes.

Cœur de métier B2C : familles et particuliers marocains cherchant une aide à
domicile (ménage, cuisine, garde d'enfants, baby-sitting, aide à domicile…).
L'application capte les demandes ENTRANTES, les comprend, les notent, préparent
la réponse et alertent l'opérateur sur les dossiers exploitables.

RÈGLES ABSOLUES (Loi 09-08 / CNDP, règles WhatsApp, exigences Yallah) :
- Jamais de prospection froide d'un particulier : acquisition par demandes
  entrantes, contenu local et opt-ins uniquement.
- Jamais d'extraction de contacts privés (groupes WhatsApp, réseaux sociaux,
  bases achetées), jamais de coordonnée devinée, jamais de revente de données.
- Un particulier ne reçoit que des communications liées à SA demande ou à un
  consentement explicite ; case de recontact jamais précochée, preuve conservée.
- Un candidat ne reçoit JAMAIS de prospection commerciale.
- Un professionnel peut être prospecté uniquement avec des coordonnées
  professionnelles publiques, une source vérifiable et dans le respect des
  règles de consentement applicables.
- L'IA n'invente ni budget, ni disponibilité, ni contrat, ni contrainte, ni
  urgence, ni préférence : elle n'extraite que ce qui est exprimé.

Autonomie = capture, compréhension, scoring, préparation. Le premier message
de prise en charge répond à la demande de la personne (jamais une sollicitation
non sollicitée) et reste conditionné aux 4 garanties documentées plus bas.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from urllib.parse import quote_plus, urlparse
from urllib.request import Request, urlopen

import quality_engine as qe
import validation as v
import yallah_messages as messages
import yallah_sources as sources

connect = None
_fetcher = None  # injectable pour les tests ; défaut : urlopen avec garde-fous.

# ---------------------------------------------------------------------------
# Profils et sources
# ---------------------------------------------------------------------------
PROFILS = ("particulier", "professionnel", "candidat", "partenaire")

# Sources B2C : demandes entrantes consenties ET demandes publiques repérées.
# Une source publique permet la détection/qualification, jamais le contact automatique.
SOURCES_AUTORISEES_PARTICULIERS = (
    "formulaire_entrant",      # formulaire « Demande de prestation » / contact
    "whatsapp_entrant",        # clic bouton WhatsApp prérempli ou message reçu
    "email_entrant",           # email reçu sur une adresse officielle
    "appel_entrant",           # appel entrant, note ou transcription
    "reseau_social_entrant",   # FB/IG/TikTok/GBP : la personne écrit volontairement
    "publicite_entrant",       # réponse à une pub / campagne avec formulaire
    "parrainage_consenti",     # référence client, avec accord de la personne
    "partenaire_consenti",     # partenaire transmettant une demande consentie
)

# Sources publiques de veille B2C : conservées pour qualification, mais ne valent
# jamais demande entrante, consentement ou autorisation de recontact.
SOURCES_B2C_PUBLIQUES = ("reseau_social_public", "annonce_publique_b2c")

VILLE_PRINCIPALE = "casablanca"
BASSINS_PROCHES = {"bouskoura", "mohammedia", "nouaceur", "dar bouazza", "mediouna"}
VILLES_COUVERTES = BASSINS_PROCHES | {
    "casablanca", "rabat", "marrakech", "tanger", "agadir", "kenitra",
    "fes", "el jadida", "temara", "harhoura", "sale", "tetouan", "meknes",
}

SEGMENTS_PROSPECTION = (
    "hotel", "riad", "restaurant", "evenementiel", "conciergerie",
    "creche_ecole", "clinique_senior", "relocation_rh", "agence_immo",
    "commerce", "nettoyage", "construction", "porteur_projet", "entreprise",
    "famille", "partenaire",
)

PERTINENCE_SEGMENTS = {
    "hotel": 25, "riad": 25, "restaurant": 25, "evenementiel": 25,
    "conciergerie": 25, "creche_ecole": 23, "clinique_senior": 23,
    "relocation_rh": 23, "famille": 22, "commerce": 20, "agence_immo": 20,
    "nettoyage": 18, "construction": 16, "entreprise": 16,
    "porteur_projet": 14, "partenaire": 18, "autre": 10,
}

BESOINS_B2C_CODES = ("MEN", "NOU", "CUI", "CHA", "AGE", "GAR", "PON")

BESOINS_PAR_SEGMENT = {
    "hotel": ("PRP", "CUI", "SRV", "REN"),
    "riad": ("MAI", "CUI", "PRP"),
    "restaurant": ("CUI", "SRV", "PRP"),
    "evenementiel": ("REN", "SRV", "CUI"),
    "conciergerie": ("MAI", "PRP", "CUI"),
    "creche_ecole": ("NOU", "PRP", "CUI"),
    "clinique_senior": ("AGE", "MAI", "PRP"),
    "relocation_rh": ("MAI", "NOU", "PRP"),
    "agence_immo": ("MAI", "PRP", "GAR"),
    "commerce": ("PRP", "GAR", "REN"),
    "nettoyage": ("NET", "PRP"),
    "construction": ("NET", "GAR"),
    "porteur_projet": ("NET", "GAR"),
    "entreprise": ("PRP", "GAR"),
    "famille": ("MEN", "NOU", "CUI"),
    "partenaire": ("PRP",),
}

SOURCE_PAR_ORIGINE = {
    "formulaire_entrant": "site_formulaire",
    "whatsapp_entrant": "whatsapp_entrant",
    "email_entrant": "site_formulaire",
    "appel_entrant": "site_formulaire",
    "reseau_social_entrant": "fb_groupe_demande",
    "publicite_entrant": "site_formulaire",
    "parrainage_consenti": "partenaire_parrain",
    "partenaire_consenti": "partenaire_parrain",
    "google_places": "liste_froide_b2b",
    "site_officiel": "liste_froide_b2b",
    "annonce_emploi": "liste_froide_b2b",
    "reseau_social": "liste_froide_b2b",
    "reseau_social_public": "veille_sociale_publique",
    "annonce_publique_b2c": "veille_sociale_publique",
    "annuaire": "liste_froide_b2b",
    "csv_veille": "liste_froide_b2b",
    "manuel": "liste_froide_b2b",
}

SIGNALS_FORTS = re.compile(
    r"\b(recrut\w*|embauch\w*|carri[eè]res?|rejoign\w*|offre d'emploi|poste . pourvoir|"
    r"nous cherchons|urgemment|saison|ouverture|extension|nouveau \w+|staff|besoin de personnel)\b",
    re.IGNORECASE,
)
SIGNALS_MOYENS = re.compile(
    r"\b([ée]quipe|personnel|service|traiteur|[ée]v[ée]nement|mariage|s[ée]minaire|"
    r"chambres?|r[ée]sidence|famille|maison)\b",
    re.IGNORECASE,
)
TAILLE_GRANDE = re.compile(r"(\d{2,4})\s*(chambres?|employ[ée]s?|salari[ée]s?|couverts?|postes?)", re.IGNORECASE)

DOMAINES_GENERIQUES = (
    "gmail.", "yahoo.", "hotmail.", "outlook.", "live.", "aol.",
    "protonmail.", "icloud.", "msn.",
)

# ---------------------------------------------------------------------------
# Détection automatique du besoin B2C (extraction, jamais d'invention)
# ---------------------------------------------------------------------------
BESOINS_DETECTION = (
    ("MEN", re.compile(r"femme de m[ée]nage|m[ée]nage|aide[- ]m[ée]nag[eè]re|nettoyage (de )?la maison|menage|mnada|kh?eddamat( dar)?|khaddamat", re.IGNORECASE)),
    ("CUI", re.compile(r"aide[- ]cuisini[eè]re|cuisini[eè]re|cuisine|cuisiner|pr[ée]parer (les )?repas|tbakha", re.IGNORECASE)),
    ("NOU", re.compile(r"garde d.?enfants?|baby[- ]?sitter|nounou|garder mes enfants|j?aime les enfants|baby", re.IGNORECASE)),
    ("AGE", re.compile(r"aide [àa] domicile pour (ma|m[êe]re|mon p[èe]re|mes parents)|personnes? [âa]g[ée]e?s?|aide aux (seniors|a[iî]n[ée]s)|m3awna", re.IGNORECASE)),
    ("CHA", re.compile(r"chauffeur|conduire|ramener (les )?enfants|[ée]cole", re.IGNORECASE)),
    ("GAR", re.compile(r"gardien|vigile|concierge|s[ée]curit[ée]", re.IGNORECASE)),
    ("PON", re.compile(r"grand m[ée]nage|ponctuel|occasionnel|d[ée]m[ée]nagement|avant (une )?f[êe]te|ramadan|printemps", re.IGNORECASE)),
    ("MAI", re.compile(r"personnel de maison|aide (à|a) domicile|quelqu.?un pour (la )?maison|service [àa] la maison", re.IGNORECASE)),
)

FREQUENCE_PATTERNS = (
    ("ponctuelle", re.compile(r"ponctuel|occasionnel|une fois|un [ée]v[ée]nement|[ée]v[ée]nement|mariage|f[êe]te|soir[ée]e", re.IGNORECASE)),
    ("hebdomadaire", re.compile(r"hebdomadaire|chaque semaine|r[ée]guli[eè]re?|toutes les semaines", re.IGNORECASE)),
    ("temps plein", re.compile(r"temps plein|plein temps|tous les jours|quotidien|live[- ]?in", re.IGNORECASE)),
    ("temps partiel", re.compile(r"temps partiel|partiel|quelques jours|matins?|apr[eè]s[- ]midi", re.IGNORECASE)),
)

URGENCE_PATTERNS = (
    ("urgente", re.compile(r"urgent|aujourd.?hui|demain|d[eè]s que possible|le plus vite|asap", re.IGNORECASE)),
    ("cette semaine", re.compile(r"cette semaine|sous \d+ jours?|ce week[- ]?end|dans la semaine|prochain", re.IGNORECASE)),
    ("planifiée", re.compile(r"planifi|pr[ée]vu|le \d{1,2}[ /-]|d[eè]s le \d|\d{1,2} (janv|f[ée]vr|mars|avril|mai|juin|juillet|ao[uû]t|sept|oct|nov|d[ée]c)", re.IGNORECASE)),
)

LANGUE_DARIJA = re.compile(r"\b(wach|3nd|3la|bach|dyal|m3ak|m3aya|ch7al|bzzaf|wla|ila|had|daba|khedma|7aja)\b", re.IGNORECASE)
MOTIFS_SPAM = re.compile(r"\b(casino|viagra|crypto|investissement (rapide|garanti)|pr[êe]t (garanti|imm[ée]diat)|loterie|gagnez)\b", re.IGNORECASE)
RETRAIT_B2C = ("stop", "ne plus", "ne me contactez plus", "désinscription", "desinscription",
               "retirez-moi", "retirez moi", "supprimez mon", "arrêtez", "arretez",
               "إلغاء الاشتراك", "لا تتصلوا بي", "ma n3awdch")
QUARTIERS_CASA = (
    "californie", "maârif", "maarif", "anfa", "gauthier", "bourgogne", "oasis", "racine",
    "derb ghallef", "hay hassani", "ain diab", "aïn diab", "corniche", "sidi bernoussi",
    "sidi maarouf", "bouskoura", "nouaceur", "dar bouazza", "mediouna", "mohammedia",
    "ain sebaâ", "aïn sebaâ", "les princesses", "riyad", "témara", "temara",
)

# ---------------------------------------------------------------------------
# Besoin Client Score (0–100) — barème imposé
# ---------------------------------------------------------------------------
# besoin exprimé 30 · zone de service 20 · canal valide 15 · urgence 10 ·
# compatibilité services 15 · complétude 10


def now():
    return datetime.now(v.ZONE).replace(tzinfo=None).isoformat(timespec="seconds")


SCHEMA = '''
CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, applied TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS prospect_findings(
  id INTEGER PRIMARY KEY,
  dedup_key TEXT NOT NULL UNIQUE,
  nom TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'b2b',
  segment TEXT NOT NULL DEFAULT '',
  ville TEXT NOT NULL DEFAULT '',
  zone TEXT NOT NULL DEFAULT '',
  site_web TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL DEFAULT '',
  tel TEXT NOT NULL DEFAULT '',
  whatsapp TEXT NOT NULL DEFAULT '',
  source_kind TEXT NOT NULL DEFAULT '',
  source_url TEXT NOT NULL DEFAULT '',
  source_date TEXT NOT NULL DEFAULT '',
  source_extrait TEXT NOT NULL DEFAULT '',
  besoin_probable TEXT NOT NULL DEFAULT '',
  signaux TEXT NOT NULL DEFAULT '',
  consentement TEXT NOT NULL DEFAULT 'inconnu',
  consentement_preuve TEXT NOT NULL DEFAULT '',
  score REAL NOT NULL DEFAULT 0,
  score_detail TEXT NOT NULL DEFAULT '{}',
  niveau TEXT NOT NULL DEFAULT 'C',
  statut TEXT NOT NULL DEFAULT 'nouveau',
  motif TEXT NOT NULL DEFAULT '',
  message TEXT NOT NULL DEFAULT '',
  message_langue TEXT NOT NULL DEFAULT 'fr',
  risques TEXT NOT NULL DEFAULT '[]',
  record_id INTEGER,
  created TEXT NOT NULL,
  updated TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS findings_statut ON prospect_findings(statut,niveau);
CREATE INDEX IF NOT EXISTS findings_jour ON prospect_findings(created);
CREATE TABLE IF NOT EXISTS send_queue(
  id INTEGER PRIMARY KEY,
  finding_id INTEGER NOT NULL REFERENCES prospect_findings(id),
  record_id INTEGER,
  canal TEXT NOT NULL DEFAULT 'email',
  message TEXT NOT NULL DEFAULT '',
  date_prevue TEXT NOT NULL DEFAULT '',
  statut TEXT NOT NULL DEFAULT 'pret',
  consentement_preuve TEXT NOT NULL DEFAULT '',
  resultat TEXT NOT NULL DEFAULT '',
  historique TEXT NOT NULL DEFAULT '[]',
  created TEXT NOT NULL,
  updated TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS queue_statut ON send_queue(statut,date_prevue);
CREATE TABLE IF NOT EXISTS prospector_digests(
  id INTEGER PRIMARY KEY,
  jour TEXT NOT NULL UNIQUE,
  payload TEXT NOT NULL,
  email_statut TEXT NOT NULL DEFAULT 'disponible',
  whatsapp_statut TEXT NOT NULL DEFAULT 'disponible',
  created TEXT NOT NULL
);
'''

COLONNES_V5 = (
    ("profil", "TEXT NOT NULL DEFAULT 'professionnel'"),
    ("urgence", "TEXT NOT NULL DEFAULT 'inconnue'"),
    ("frequence", "TEXT NOT NULL DEFAULT ''"),
    ("date_besoin", "TEXT NOT NULL DEFAULT ''"),
    ("budget_indicatif", "TEXT NOT NULL DEFAULT ''"),
    ("langue_preferee", "TEXT NOT NULL DEFAULT 'inconnu'"),
    ("canal_prefere", "TEXT NOT NULL DEFAULT ''"),
    ("consent_recontact", "INTEGER NOT NULL DEFAULT 0"),
    ("consent_whatsapp", "INTEGER NOT NULL DEFAULT 0"),
    ("consent_preuve", "TEXT NOT NULL DEFAULT '{}'"),
    ("action_recommandee", "TEXT NOT NULL DEFAULT ''"),
)


def configure(factory):
    """Crée/migre les tables (v4 puis v5 : champs de demande et de consentement)."""
    global connect
    connect = factory
    with connect() as con:
        con.executescript(SCHEMA)
        colonnes = {r["name"] for r in con.execute("PRAGMA table_info(prospect_findings)")}
        for nom, definition in COLONNES_V5:
            if nom not in colonnes:
                con.execute(f"ALTER TABLE prospect_findings ADD COLUMN {nom} {definition}")
        con.execute("INSERT OR IGNORE INTO schema_migrations VALUES (5,?)", (now(),))
        # v6 : la table de rapports prospector (renommée prospector_digests) ne doit
        # pas entrer en collision avec daily_digests du moteur d'acquisition.
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='daily_digests'").fetchone():
            colonnes = {r["name"] for r in con.execute("PRAGMA table_info(daily_digests)")}
            if "jour" in colonnes:
                con.execute("DROP TABLE daily_digests")
        con.execute("INSERT OR IGNORE INTO schema_migrations VALUES (6,?)", (now(),))


# ---------------------------------------------------------------------------
# Connecteurs : demandes entrantes + veille des demandes B2C publiques
# ---------------------------------------------------------------------------
def _url_publique_sure(url):
    """Garde-fou anti-SSRF : URL http(s) publique, sans identifiants, port standard."""
    try:
        parts = urlparse(url)
        host = (parts.hostname or "").lower()
        if parts.scheme not in ("http", "https") or not host:
            return False
        if parts.username or parts.password:
            return False
        if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
            return False
        if re.fullmatch(r"(127\.|10\.|192\.168\.|169\.254\.|0\.|172\.(1[6-9]|2\d|3[01])\.)[\d.]+", host):
            return False
        if parts.port not in (None, 80, 443):
            return False
        return True
    except ValueError:
        return False


def _fetch(url, timeout=15, max_bytes=200_000, headers=None):
    if _fetcher is not None:
        return _fetcher(url)
    if not _url_publique_sure(url):
        raise ValueError("URL refusée (garde-fou réseau)")
    request_headers = {"User-Agent": "YallahProspector/1.0 (+contact: servicesyallah@gmail.com)"}
    request_headers.update(headers or {})
    request = Request(url, headers=request_headers)
    with urlopen(request, timeout=timeout) as response:
        return response.read(max_bytes).decode("utf-8", "replace")


def robots_autorise(url):
    """Respect de robots.txt : aucune page interdite n'est consultée."""
    try:
        parts = urlparse(url)
        robots = f"{parts.scheme}://{parts.netloc}/robots.txt"
        texte = _fetch(robots, timeout=8, max_bytes=20_000)
    except Exception:
        return True  # robots.txt absent ou inaccessible : politique documentée.
    path = parts.path or "/"
    disallow = []
    for line in texte.splitlines():
        line = line.strip()
        if line.lower().startswith("disallow:"):
            disallow.append(line.split(":", 1)[1].strip())
    return not any(d and path.startswith(d) for d in disallow)


def detecter_profil(brut):
    """Distingue particulier (client B2C), professionnel, candidat et partenaire."""
    if brut.get("profil") in PROFILS:
        return brut["profil"]
    source_kind = brut.get("source_kind", "")
    segment = brut.get("segment", "")
    signaux = f"{brut.get('signaux', '')} {brut.get('source_extrait', '')} {brut.get('message', '')}".lower()
    if segment == "candidat" or source_kind == "candidature_entrante" or re.search(r"\b(candidature|je cherche (un )?(emploi|travail|poste)|je postule)\b", signaux):
        return "candidat"
    if source_kind in ("parrainage_consenti", "partenaire_consenti") or segment == "partenaire":
        return "partenaire"
    if segment == "famille" or source_kind in SOURCES_AUTORISEES_PARTICULIERS:
        return "particulier"
    return "professionnel"


def collecter_formulaire(con):
    """Demandes entrantes : formulaire public, WhatsApp/email entrants, publicités.

    Chaque demande transporte son consentement et sa preuve (date, heure, canal,
    formulation affichée, version du formulaire). Un message entrant exprimant
    un besoin vaut demande de réponse à cette demande ; jamais plus.
    """
    brut = []
    for row in con.execute("SELECT * FROM intake WHERE kind IN ('demande','a_qualifier') AND status='nouveau'").fetchall():
        d = json.loads(row["payload"])
        texte = (d.get("message", "") or "")
        detection = detecter_besoin_b2c(texte + " " + str(d.get("besoin", "")))
        if row["kind"] == "a_qualifier" and not detection["prestation"]:
            continue  # sans besoin exprimé : reste dans la boîte « À qualifier »
        origin = str(d.get("origin", "") or row["source"] or "")
        if "whatsapp" in origin:
            src = "whatsapp_entrant"
        elif "email" in origin:
            src = "email_entrant"
        elif "gbp" in origin or "google" in origin:
            src = "reseau_social_entrant"
        elif "publicite" in origin or "ad" in origin:
            src = "publicite_entrant"
        else:
            src = "formulaire_entrant"
        consent_preuve = d.get("consent_preuve", {}) or {}
        if not consent_preuve and src != "formulaire_entrant":
            consent_preuve = {
                "date": (row["created"] or "")[:10], "heure": (row["created"] or "")[11:16],
                "canal": src, "formulation": "demande écrite de la personne à Yallah Services",
                "ip": d.get("client_ip", ""), "version_formulaire": d.get("notice_version", ""),
            }
        # Clés de consentement : canoniques FR (formulaire public) + alias EN.
        consent_recontact = bool(d.get("consentement_recontact", d.get("consent_recontact"))) or src != "formulaire_entrant"
        consent_whatsapp = bool(d.get("consentement_whatsapp", d.get("consent_whatsapp")))
        # Champs volontaires du formulaire enrichi (jamais inventés s'ils sont absents).
        TYPE_BESOIN_CODES = {"menage": "MEN", "cuisine": "CUI", "garde_enfants": "NOU",
                             "aide_domicile": "MAI"}
        urgence_map = {"immediate": "urgente", "semaine": "cette semaine",
                       "mois": "planifiée", "flexible": "planifiée"}
        frequence_map = {"ponctuel": "ponctuelle", "hebdomadaire": "hebdomadaire",
                         "temps_partiel": "temps partiel", "temps_plein": "temps plein"}
        codes = [d["besoin"]] if d.get("besoin") in BESOINS_B2C_CODES else []
        if not codes and d.get("type_besoin") in TYPE_BESOIN_CODES:
            codes = [TYPE_BESOIN_CODES[d["type_besoin"]]]
        if not codes and detection["prestation"]:
            codes = [detection["prestation"]]
        brut.append({
            "nom": d.get("name", "") or "Demande " + str(row["id"]),
            "segment": "famille", "profil": "particulier",
            "ville": d.get("city", ""), "zone": d.get("zone", "") or detection["zone"],
            "site_web": "", "email": d.get("email", ""), "tel": d.get("tel", ""),
            "whatsapp": d.get("whatsapp", "") or d.get("tel", ""),
            "source_kind": src, "source_url": "",
            "source_reference": f"ENT-{row['id']:06d}",
            "source_date": (row["created"] or "")[:10],
            "source_extrait": texte[:400],
            "besoin_probable": codes,
            "signaux": detection["resume"],
            "consentement": "accorde" if consent_recontact else "inconnu",
            "consentement_preuve": json.dumps(consent_preuve, ensure_ascii=False),
            "consent_recontact": consent_recontact,
            "consent_whatsapp": consent_whatsapp,
            "urgence": urgence_map.get(d.get("urgence", ""), detection["urgence"]),
            "frequence": frequence_map.get(d.get("frequence", ""), detection["frequence"]),
            "date_besoin": d.get("date_souhaitee", "") or detection["date_besoin"],
            "budget_indicatif": d.get("budget_indicatif", "") or detection["budget"],
            "langue_preferee": d.get("langue_preferee", "") or detection["langue"],
            "canal_prefere": d.get("canal_prefere", "") or detection["canal"],
        })
    return brut


def collecter_csv(chemin):
    """Veille CSV : réservée aux PROFESSIONNELS (coordonnées pro publiques sourcées).

    Toute ligne « famille/particulier » est refusée : la collecte de particuliers
    hors demande entrante est interdite (Loi 09-08, exigences Yallah).
    """
    import csv as _csv
    brut = []
    with open(chemin, newline="", encoding="utf-8-sig") as fichier:
        for i, ligne in enumerate(_csv.DictReader(fichier), start=2):
            segment = (ligne.get("segment") or "entreprise").strip()
            if segment in ("famille", "particulier"):
                raise ValueError(f"Ligne {i} : collecte de particuliers interdite (demandes entrantes uniquement)")
            url = (ligne.get("source_url") or "").strip()
            if not _url_publique_sure(url):
                raise ValueError(f"Ligne {i} : source_url HTTP(S) publique requise")
            brut.append({
                "nom": (ligne.get("nom") or "").strip(), "segment": segment, "profil": "professionnel",
                "ville": (ligne.get("ville") or "").strip(), "zone": (ligne.get("zone") or "").strip(),
                "site_web": (ligne.get("site") or "").strip(), "email": (ligne.get("email") or "").strip(),
                "tel": (ligne.get("tel") or "").strip(), "whatsapp": (ligne.get("whatsapp") or "").strip(),
                "source_kind": "csv_veille", "source_url": url,
                "source_date": (ligne.get("date_consultation") or v.today().isoformat()).strip(),
                "source_extrait": (ligne.get("extrait") or "").strip()[:400],
                "besoin_probable": [c for c in re.split(r"[|,;\s]+", ligne.get("besoin_probable") or "") if c],
                "signaux": (ligne.get("signaux") or "").strip(),
                "consentement": "inconnu", "consentement_preuve": "{}",
            })
    return brut


REQUETES_WEB_DEFAUT = (
    "hotel Casablanca Maroc contact recrutement",
    "riad Casablanca Maroc contact",
    "restaurant Casablanca Maroc contact recrutement",
    "traiteur Casablanca Maroc contact",
    "conciergerie Casablanca Maroc contact",
    "residence hoteliere Casablanca Maroc contact",
    "hotel Rabat Maroc contact recrutement",
    "restaurant Rabat Maroc contact",
    "traiteur Rabat Maroc contact",
    "conciergerie Rabat Maroc contact",
    "hotel Marrakech Maroc contact recrutement",
    "riad Marrakech Maroc contact",
    "restaurant Marrakech Maroc contact",
    "evenementiel Marrakech Maroc contact",
    "hotel Tanger Maroc contact recrutement",
    "restaurant Tanger Maroc contact",
    "hotel Agadir Maroc contact recrutement",
    "restaurant Agadir Maroc contact",
    "hotel Fes Maroc contact recrutement",
    "restaurant Fes Maroc contact",
    "creche ecole Casablanca Maroc contact",
    "clinique residence senior Casablanca Maroc contact",
    "agence immobiliere gestion locative Casablanca Maroc contact",
    "entreprise nettoyage Casablanca Maroc contact",
    "gestionnaire residence conciergerie Maroc contact",
    "cherche femme de menage Casablanca Maroc site:facebook.com",
    "cherche nounou garde enfants Casablanca Maroc site:facebook.com",
    "cherche aide domicile Casablanca Maroc site:facebook.com",
    "cherche cuisiniere Casablanca Maroc site:facebook.com",
    "cherche femme de menage Rabat Maroc site:facebook.com",
    "cherche nounou Rabat Maroc site:facebook.com",
    "cherche femme de menage Marrakech Maroc site:facebook.com",
    "cherche aide domicile Marrakech Maroc site:facebook.com",
    "cherche femme de menage Tanger Maroc site:facebook.com",
    "cherche aide domicile Agadir Maroc site:facebook.com",
    "cherche femme de menage Maroc site:instagram.com",
    "cherche nounou Maroc site:instagram.com",
)


def _api_post_json(url, payload, api_key, timeout=25):
    """POST JSON vers un fournisseur configuré ; ne journalise jamais les secrets."""
    if not _url_publique_sure(url):
        raise ValueError("URL API refusée (garde-fou réseau)")
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(url, data=data, method="POST", headers={
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
        "Accept": "application/json",
    })
    with urlopen(request, timeout=timeout) as response:
        raw = response.read(1_000_000).decode("utf-8", "replace")
    return json.loads(raw)


def _qualifier_lot_groq(resultats):
    """Classe les résultats Tavily sans créer de coordonnées ni de faits absents."""
    cle = os.getenv("GROQ_API_KEY", "").strip()
    if not cle:
        return {}, "GROQ_API_KEY_absente"
    elements = []
    for i, r in enumerate(resultats):
        elements.append({
            "id": i,
            "titre": str(r.get("title", ""))[:180],
            "url": str(r.get("url", ""))[:500],
            "extrait": str(r.get("content", ""))[:1200],
        })
    prompt = (
        "Tu qualifies des opportunités pour Yallah Services au Maroc, B2B ET B2C. "
        "Ne rejette PAS une publication parce qu'elle vient d'un particulier ou d'un "
        "réseau social. Identifie séparément : une famille/particulier qui exprime "
        "publiquement un besoin d'aide à domicile (segment famille), un établissement "
        "professionnel pouvant employer du personnel, un candidat qui propose ses "
        "services (segment candidat), ou un partenaire. Les demandes de familles et "
        "les candidatures sont de la matière première utile : conserve-les dans leur "
        "catégorie propre, sans les transformer en prospects B2B. Les résultats "
        "sociaux accessibles publiquement sont admissibles. N'essaie pas d'accéder "
        "aux profils privés, groupes fermés, espaces nécessitant une connexion ou "
        "contenus non autorisés. Ne récupère aucune coordonnée personnelle depuis "
        "les extraits. Aucun message ni sollicitation ne doit être envoyé sur la base "
        "de cette détection ; contact ultérieur soumis à vérification et consentement "
        "applicable. Exclure seulement spam, doublons manifestes, contenu hors Maroc "
        "et résultats sans rapport. N'invente aucun fait, ville, besoin ou contact. "
        "Les indices doivent être explicitement présents dans le titre/extrait. "
        "Réponds uniquement en JSON valide au format {\"items\":[{\"id\":0,"
        "\"qualifie\":true,\"nom\":\"...\",\"segment\":\"famille|candidat|"
        "hotel|riad|restaurant|evenementiel|conciergerie|creche_ecole|clinique_senior|"
        "relocation_rh|agence_immo|commerce|nettoyage|construction|entreprise|"
        "partenaire|autre\",\"ville\":\"...\",\"besoin_probable\":[\"MEN\"],"
        "\"signaux\":\"faits explicites\"}]}. Si une information est absente, "
        "utilise une chaîne vide et une liste vide."
    )
    payload = {
        "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
        "temperature": 0,
        "max_tokens": 1800,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(elements, ensure_ascii=False)},
        ],
    }
    response = _api_post_json(
        "https://api.groq.com/openai/v1/chat/completions",
        payload, cle, timeout=35,
    )
    content = response["choices"][0]["message"]["content"]
    parsed = json.loads(content)
    by_id = {}
    for item in parsed.get("items", []):
        try:
            idx = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        if 0 <= idx < len(resultats):
            by_id[idx] = item
    return by_id, ""


def collecter_web(requetes=None, max_resultats=25, con=None):
    """Recherche B2B via Tavily, qualification groupée via Groq, sans contact deviné.

    Les deux clés sont lues exclusivement depuis l'environnement. Tavily fournit
    les résultats et leurs URL publiques ; Groq ne fait que classer les éléments
    à partir de leurs titres/extraits. Les coordonnées ne sont jamais inventées.
    """
    if os.getenv("YALLAH_RESEARCH_ENABLED", "1") != "1":
        return [], {"connecteur": "recherche_web", "etat": "desactive"}
    tavily_key = os.getenv("TAVILY_API_KEY", "").strip()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if not tavily_key or not groq_key:
        absentes = [k for k, val in (("TAVILY_API_KEY", tavily_key), ("GROQ_API_KEY", groq_key)) if not val]
        return [], {"connecteur": "recherche_web", "etat": "non_configure",
                    "cles_absentes": absentes}

    jour = v.today().isoformat()
    plafond = max(0, int(os.getenv("YALLAH_RESEARCH_MAX_PER_DAY", "50") or 50))
    budget_key = "prospector_research_budget_" + jour
    offset_key = "prospector_research_query_offset"
    used = 0
    if con is not None:
        row = con.execute("SELECT value FROM settings WHERE key=?", (budget_key,)).fetchone()
        try:
            used = max(0, int(row["value"] if row else 0))
        except (TypeError, ValueError, KeyError):
            used = 0
    restant = max(0, plafond - used)
    if restant == 0:
        return [], {"connecteur": "recherche_web", "etat": "plafond_journalier_atteint",
                    "plafond_journalier": plafond, "utilises_aujourdhui": used}

    intervalle = max(1, int(os.getenv("YALLAH_RESEARCH_INTERVAL_HOURS", "5") or 5))
    cycles_par_jour = max(1, (24 + intervalle - 1) // intervalle)
    budget_cycle = min(restant, max(1, (plafond + cycles_par_jour - 1) // cycles_par_jour))
    if requetes is None and con is not None:
        try:
            row = con.execute("SELECT value FROM settings WHERE key=?", (offset_key,)).fetchone()
            offset = int(row["value"] if row else 0) % len(REQUETES_WEB_DEFAUT)
        except (TypeError, ValueError, KeyError):
            offset = 0
        nombre = max(1, min(len(REQUETES_WEB_DEFAUT),
                            int(os.getenv("YALLAH_RESEARCH_QUERIES_PER_CYCLE", "5") or 5)))
        requetes_actives = [REQUETES_WEB_DEFAUT[(offset + i) % len(REQUETES_WEB_DEFAUT)]
                            for i in range(nombre)]
        with con:
            con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)",
                        (offset_key, str((offset + nombre) % len(REQUETES_WEB_DEFAUT))))
    else:
        requetes_actives = list(requetes or REQUETES_WEB_DEFAUT)

    bruts, resultats_vus, erreurs = [], set(), []
    resultats_tavily = []
    limite = max(1, min(int(max_resultats), budget_cycle))
    for requete in requetes_actives:
        if len(resultats_tavily) >= limite:
            break
        try:
            payload = _api_post_json(
                "https://api.tavily.com/search",
                {
                    "api_key": tavily_key,
                    "query": requete + " Maroc",
                    "search_depth": "basic",
                    "topic": "general",
                    "max_results": min(5, limite - len(resultats_tavily)),
                    "include_answer": False,
                    "include_raw_content": False,
                },
                tavily_key,
                timeout=25,
            )
            for item in payload.get("results", []):
                url = str(item.get("url", "")).strip()
                titre = str(item.get("title", "")).strip()
                cle_resultat = url.casefold()
                if not titre or not url or cle_resultat in resultats_vus:
                    continue
                if not _url_publique_sure(url):
                    continue
                host = (urlparse(url).hostname or "").lower()
                # Les plateformes sociales ne sont pas exclues : seuls les contenus
                # réellement accessibles publiquement retournés par Tavily sont traités.
                # Aucun accès aux groupes fermés/profils privés n'est tenté.
                resultats_vus.add(cle_resultat)
                resultats_tavily.append(item)
                if len(resultats_tavily) >= limite:
                    break
        except Exception as exc:
            erreurs.append(f"Tavily {type(exc).__name__}")
    if not resultats_tavily:
        return [], {"connecteur": "recherche_web", "etat": "aucun_resultat",
                    "requetes": len(requetes_actives), "erreurs": erreurs}

    try:
        qualifs, erreur_groq = _qualifier_lot_groq(resultats_tavily)
        if erreur_groq:
            erreurs.append(erreur_groq)
    except Exception as exc:
        qualifs = {}
        erreurs.append(f"Groq {type(exc).__name__}")

    segments_autorises = set(SEGMENTS_PROSPECTION)
    for idx, r in enumerate(resultats_tavily):
        q = qualifs.get(idx) or {}
        if q.get("qualifie") is not True:
            continue
        # Le nom provient du titre Tavily (source), pas d'une invention du modèle.
        nom = str(r.get("title", "")).strip()[:180]
        segment = str(q.get("segment", "")).strip().lower()
        url = str(r.get("url", "")).strip()
        if not nom or segment not in (segments_autorises | {"candidat"}) or not url:
            continue
        extrait = str(r.get("content", "")).strip()[:400]
        host = (urlparse(url).hostname or "").lower()
        domaines_sociaux = ("facebook.com", "instagram.com", "tiktok.com", "linkedin.com",
                            "x.com", "twitter.com", "youtube.com", "t.me", "telegram.me")
        origine_sociale = any(host == d or host.endswith("." + d) for d in domaines_sociaux)
        if segment == "famille":
            profil_detecte = "particulier"
            source_detectee = "reseau_social_public" if origine_sociale else "annonce_publique_b2c"
        elif segment == "candidat":
            profil_detecte = "candidat"
            source_detectee = "reseau_social_public" if origine_sociale else "annonce_publique_b2c"
        else:
            profil_detecte = "professionnel"
            source_detectee = "reseau_social" if origine_sociale else "annuaire"
        ville_candidate = str(q.get("ville", "")).strip()
        preuve_ville = _norm_ville(nom + " " + extrait)
        ville = ville_candidate if (
            _norm_ville(ville_candidate) in {_norm_ville(x) for x in VILLES_COUVERTES}
            and _norm_ville(ville_candidate) in preuve_ville
        ) else ""
        # Aucun contact direct n'est extrait ou déduit de la page de recherche.
        bruts.append({
            "nom": nom, "segment": segment, "profil": profil_detecte,
            "ville": ville, "zone": "", "site_web": "", "email": "", "tel": "",
            "whatsapp": "", "source_kind": source_detectee, "source_url": url,
            "source_date": v.today().isoformat(), "source_extrait": extrait,
            "besoin_probable": [str(c) for c in q.get("besoin_probable", [])
                                if str(c) in {"PRP", "CUI", "SRV", "REN", "MAI", "NOU", "AGE", "NET", "GAR"}],
            "signaux": str(q.get("signaux", "")).strip()[:500],
            "consentement": "inconnu", "consentement_preuve": "{}",
        })
    if con is not None:
        examines = len(resultats_tavily)
        with con:
            con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)",
                        (budget_key, str(used + examines)))
    return bruts, {
        "connecteur": "recherche_web",
        "etat": "ok" if not erreurs else "partiel",
        "fournisseurs": ["Tavily", "Groq"],
        "resultats_tavily": len(resultats_tavily),
        "resultats_qualifies": len(bruts),
        "requetes": len(requetes_actives),
        "plafond_journalier": plafond,
        "utilises_aujourdhui": used + len(resultats_tavily),
        "erreurs": erreurs,
    }



def enrichir(brut, fetcher=None):
    """Vérifie la source publiée (robots.txt, page publique) — professionnels uniquement."""
    url = brut.get("source_url", "")
    if not url or brut.get("source_kind", "").endswith("_entrant"):
        return brut
    try:
        if not robots_autorise(url):
            brut["signaux"] = (brut.get("signaux", "") + " | robots.txt : page non consultée").strip(" |")
            return brut
        page = _fetch(url)
        brut["source_extrait"] = brut.get("source_extrait", "") or re.sub(r"\s+", " ", page)[:400]
        brut["source_date"] = v.today().isoformat()
    except Exception:
        brut["risque_source"] = "source non vérifiée (page inaccessible)"
    return brut


# ---------------------------------------------------------------------------
# Détection du besoin (extraction stricte : ce qui est exprimé, rien d'autre)
# ---------------------------------------------------------------------------
def detecter_besoin_b2c(texte):
    """Extrait prestation, fréquence, zone, urgence, budget, langue et canal.

    Chaque champ absent reste vide ou « inconnu » : aucune invention de budget,
    disponibilité, contrat, contrainte, urgence ou préférence.
    """
    if isinstance(texte, dict):
        demande = texte
        texte = f"{demande.get('signaux', '')} {demande.get('source_extrait', '')} {demande.get('message', '')}"
    texte = texte or ""
    bas = texte.lower()
    prestation, codes = "", []
    for code, pattern in BESOINS_DETECTION:
        if pattern.search(texte):
            codes.append(code)
    prestation = codes[0] if codes else ""
    frequence = ""
    for libelle, pattern in FREQUENCE_PATTERNS:
        if pattern.search(texte):
            frequence = libelle
            break
    urgence = "inconnue"
    for libelle, pattern in URGENCE_PATTERNS:
        if pattern.search(texte):
            urgence = libelle
            break
    zone = ""
    for quartier in QUARTIERS_CASA:
        if quartier in bas:
            zone = quartier.title()
            break
    if not zone:
        m = re.search(r"\bquartier\s+([\w\sàâäéèêëïîôöùûüç'-]{3,30})", bas)
        if m:
            zone = m.group(1).strip().title()
    budget = ""
    m = re.search(r"\b(\d{2,5})\s?(dh|mad|dirhams?)\b", bas)
    if m:
        budget = f"{m.group(1)} {m.group(2).upper()} (indiqué par la personne)"
    langue = "inconnu"
    if re.search(r"[\u0600-\u06FF]", texte) and not LANGUE_DARIJA.search(texte):
        langue = "arabe"
    elif LANGUE_DARIJA.search(texte):
        langue = "darija"
    canal = ""
    if re.search(r"whatsapp|whats app", bas):
        canal = "whatsapp"
    elif re.search(r"par (mail|e-?mail)|email", bas):
        canal = "email"
    elif re.search(r"appelez|rappeler|appele|appel", bas):
        canal = "telephone"
    resume = " · ".join(x for x in (
        f"prestation : {prestation}" if prestation else "",
        f"fréquence : {frequence}" if frequence else "",
        f"zone : {zone}" if zone else "",
        f"urgence : {urgence}" if urgence != "inconnue" else "",
    ) if x) or "demande générale"
    return {"prestation": prestation, "codes": codes, "frequence": frequence,
            "zone": zone, "urgence": urgence, "budget": budget,
            "langue": langue, "canal": canal, "date_besoin": "", "resume": resume}


def score_besoin_client(demande, today=None):
    """Besoin Client Score 0–100 : 30 besoin · 20 zone · 15 canal · 10 urgence ·
    15 compatibilité · 10 complétude. Explicable, sans invention."""
    today = today or v.today()
    texte = f"{demande.get('signaux', '')} {demande.get('source_extrait', '')} {demande.get('message', '')}"
    detection = demande.get("_detection") or detecter_besoin_b2c(texte)
    detail, risques, motifs = {}, [], []

    if MOTIFS_SPAM.search(texte):
        motifs.append("spam")
    bas = texte.lower()
    if any(m in bas for m in RETRAIT_B2C):
        motifs.append("demande de retrait")

    # Besoin clairement exprimé (30 clair / 18 partiel / 8 vague / 0 absent)
    codes = demande.get("besoin_probable") or detection["codes"]
    if codes or detection["prestation"]:
        besoin = 30
    elif re.search(r"\b(aide|personnel|quelqu|besoin|cherch)\w*", bas):
        besoin = 18  # besoin partiellement exprimé, à qualifier
    elif re.search(r"\b(maison|foyer|chez moi|domicile)\b", bas):
        besoin = 8
    else:
        besoin = 0
        motifs.append("besoin non exprimé")
    detail["besoin_exprime"] = besoin

    # Zone de service (20 / 10 / 0)
    ville = _norm_ville(demande.get("ville", ""))
    zone_ok = _norm_ville(demande.get("zone", "")) or _norm_ville(detection["zone"])
    if ville == VILLE_PRINCIPALE or ville in BASSINS_PROCHES or any(q in zone_ok for q in QUARTIERS_CASA):
        loc = 20
    elif ville in VILLES_COUVERTES:
        loc = 10
    else:
        loc = 0
    detail["zone_service"] = loc

    # Canal de contact valide (15 max : 8 WhatsApp/mobile + 7 email)
    valide_contact, norm = _contact_valide(demande)
    if not valide_contact:
        canal_pts = 0
        if demande.get("source_kind") not in ("reseau_social_public", "annonce_publique_b2c"):
            motifs.append("aucun canal de contact valide")
    else:
        canal_pts = min(15, (8 if (norm.whatsapp or norm.phone) else 0) + (7 if norm.email else 0))
    detail["canal_valide"] = canal_pts

    # Urgence ou échéance (10 / 7 / 5 / 0) — détectée, jamais inventée
    urgence = demande.get("urgence", "") or detection["urgence"]
    urg_pts = {"urgente": 10, "cette semaine": 7, "planifiée": 5}.get(urgence, 0)
    detail["urgence"] = urg_pts

    # Compatibilité avec les services Yallah (15 / 8 / 0)
    if codes:
        comp = 15
    elif besoin >= 8:
        comp = 8
    else:
        comp = 0
        motifs.append("demande non liée aux services")
    detail["compatibilite"] = comp

    # Qualité / complétude (10 / 7 / 4 / 2)
    remplis = sum(bool(x) for x in (demande.get("nom"), demande.get("ville") or detection["zone"],
                                    codes, valide_contact))
    comp_pts = {4: 10, 3: 7, 2: 4}.get(remplis, 2)
    detail["completude"] = comp_pts

    total = besoin + loc + canal_pts + urg_pts + comp + comp_pts
    if motifs:
        niveau = "Exclu"
    elif besoin >= 30 and loc == 20 and canal_pts > 0 and urg_pts >= 5 and total >= 75:
        niveau = "A"
    elif total >= 50 or (besoin >= 18 and loc > 0):
        niveau = "B"
    elif loc == 0 or canal_pts == 0:
        niveau = "C"
    else:
        niveau = "C"
    return {"total": float(total), "niveau": niveau, "motifs": motifs,
            "risques": risques, "detail": detail, "contact_valide": valide_contact,
            "detection": detection}


# ---------------------------------------------------------------------------
# Scoring Prospect Fit Score (professionnels uniquement)
# ---------------------------------------------------------------------------
def _norm_ville(ville):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", (ville or "").casefold()) if unicodedata.category(c) != "Mn").strip()


def _email_generique(email):
    bas = (email or "").casefold()
    return any(g in bas for g in DOMAINES_GENERIQUES)


def _contact_valide(brut):
    try:
        norm = qe.normalize_contact(brut.get("email", ""), brut.get("tel", ""), brut.get("whatsapp", ""))
        return bool(qe.contact_identity(norm)), norm
    except ValueError:
        return False, qe.NormalizedContact()


def scorer(brut, today=None):
    """Prospect Fit Score (0–100) pour les professionnels, avec ses 6 composantes."""
    today = today or v.today()
    detail, risques, motifs = {}, [], []
    segment = str(brut.get("segment", "")).strip()
    signaux = f"{brut.get('signaux', '')} {brut.get('source_extrait', '')}"

    seg = PERTINENCE_SEGMENTS.get(segment, PERTINENCE_SEGMENTS["autre"])
    detail["pertinence_segment"] = seg

    if SIGNALS_FORTS.search(signaux):
        besoin = 25
        detail["signal_besoin"] = "signal fort détecté"
    elif SIGNALS_MOYENS.search(signaux) or brut.get("besoin_probable"):
        besoin = 15
        detail["signal_besoin"] = "besoin plausible"
    elif segment in BESOINS_PAR_SEGMENT:
        besoin = 5
        detail["signal_besoin"] = "signal vague"
    else:
        besoin = 0
        detail["signal_besoin"] = "aucun besoin plausible"
        motifs.append("pas de besoin plausible")
    detail["besoin_probable"] = besoin

    valide_contact, norm = _contact_valide(brut)
    champs_contact = any(str(brut.get(k, "") or "").strip() for k in ("email", "tel", "whatsapp"))
    if not valide_contact:
        coord = 0
        if champs_contact:
            motifs.append("coordonnées invalides")
        else:
            risques.append("aucune coordonnée professionnelle publique trouvée : vérification manuelle requise")
    else:
        coord = min(20, (8 if norm.email else 0) + (7 if norm.phone else 0) + (5 if norm.whatsapp else 0))
        if norm.email and _email_generique(norm.email):
            coord = min(coord, 8)
            risques.append("adresse email générique : validation humaine requise")
        if not norm.email and not norm.phone:
            risques.append("WhatsApp seul : opt-in à confirmer avant tout contact")
    detail["coordonnees"] = coord

    ville = _norm_ville(brut.get("ville", ""))
    if ville == VILLE_PRINCIPALE:
        loc = 15
    elif ville in BASSINS_PROCHES:
        loc = 10
    elif ville in VILLES_COUVERTES:
        loc = 5
    else:
        loc = 0
        motifs.append("hors zone desservie")
    detail["localisation"] = loc

    m_taille = TAILLE_GRANDE.search(signaux)
    if m_taille:
        n = int(m_taille.group(1))
        potentiel = 10 if n >= 50 else 7 if n >= 20 else 5
    else:
        potentiel = 3
    detail["potentiel"] = potentiel

    try:
        date_src = v.day(str(brut.get("source_date", "")), "Date de source", past=True)
        age = (today - date.fromisoformat(date_src)).days
        fraicheur = 5 if age <= 7 else 3 if age <= 30 else 1 if age <= 90 else 0
        detail["fraicheur"] = fraicheur
    except ValueError:
        fraicheur = 0
        detail["fraicheur"] = fraicheur
        risques.append("date de source absente ou invalide")

    if not str(brut.get("source_url", "")).strip() and brut.get("source_kind") not in SOURCES_AUTORISEES_PARTICULIERS:
        motifs.append("source douteuse (aucune URL)")

    total = seg + besoin + coord + loc + potentiel + fraicheur
    if motifs:
        niveau = "Exclu"
    elif not valide_contact:
        # Une entreprise sourcée sans coordonnées publiées reste une piste à enrichir,
        # pas un prospect prêt à contacter ni une fiche à éliminer.
        niveau = "C"
    elif total >= 75 and coord >= 12 and besoin >= 15 and not risques:
        niveau = "A"
    elif total >= 50 or (total >= 75 and risques):
        niveau = "B"
    else:
        niveau = "C"
    return {"total": float(total), "niveau": niveau, "motifs": motifs,
            "risques": risques, "detail": detail, "contact_valide": valide_contact}


# ---------------------------------------------------------------------------
# Messages : réponse de prise en charge (B2C) et prospection encadrée (B2B)
# ---------------------------------------------------------------------------
def _libelle_services(codes, langue):
    from yallah_prospection import BESOINS_B2B
    from yallah_messages import AFFICHAGE_BESOINS_B2C
    libelles = []
    for code in codes:
        if code in BESOINS_B2C_CODES and langue in AFFICHAGE_BESOINS_B2C:
            libelles.append(AFFICHAGE_BESOINS_B2C[langue].get(code, code))
        elif code in BESOINS_B2C_CODES:
            from yallah_b2c import BESOINS
            libelles.append(BESOINS.get(code, code.lower()))
        else:
            libelles.append(BESOINS_B2B.get(code, code.lower()))
    return ", ".join(dict.fromkeys(libelles)) or "ménage, cuisine et service"


def _libelle_segment(segment, langue):
    from yallah_prospection import SEGMENTS
    if segment == "famille":
        return {"fr": "familles et particuliers", "darija": "famillat w nas",
                "arabe": "العائلات والأفراد"}.get(langue, "familles")
    return SEGMENTS.get(segment, {}).get("libelle", segment or "entreprises")


def rediger_reponse_demande(demande, langue="fr", prenom=""):
    """Premier message de prise en charge — une RÉPONSE à la demande reçue.

    Confirme la réception, pose 2 à 4 questions de qualification, propose un
    créneau de prise en charge, n'annonce aucun prix/délai/garantie/disponibilité
    et porte une option de retrait claire (STOP).
    """
    if langue not in ("fr", "darija", "arabe"):
        raise ValueError("Langue invalide")
    prenom_client = str(demande.get("nom", "")).strip() or ""
    salut = prenom_client.split()[0] if prenom_client else ""
    accueil_fr = (salut + ",") if salut else ","
    codes = demande.get("besoin_probable") or []
    besoin_txt = _libelle_services(codes, langue) if codes else ""
    if langue == "darija":
        texte = (
            f"Salam {accueil_fr}\n\n"
            "Merci l message dyalek l Yallah Services.\n"
            "Bach nwefrouk mezyan, t9der tsifet liya : chno type dyal l3awn li katbghi, "
            "f ay quartier, w 3la ay date kat7tajo bih ?\n"
            "Nqder nqtelmek 3la maw3id bach nfahmo l7aja mezyan.\n\n"
            "Ila ma bghitich tsal lik messages dyalna, jawb b STOP : ma n3awdch nkerrek."
        )
    elif langue == "arabe":
        texte = (
            f"مرحبا {accueil_fr}\n\n"
            "شكراً لرسالتكم إلى Yallah Services.\n"
            "لتوجيهكم بشكل أفضل، هل يمكنكم توضيح نوع المساعدة المطلوبة، والحي، والتاريخ الذي تحتاجونها فيه؟\n"
            "يمكننا أيضاً تحديد موعد للاتصال لفهم احتياجكم بدقة.\n\n"
            "إن لم تعدوا ترغبون في تلقي رسائلنا، الرد بكلمة STOP : لن أتواصل معكم مرة أخرى."
        )
    else:
        texte = (
            f"Bonjour {accueil_fr}\n\n"
            "Merci pour votre message à Yallah Services.\n"
            "Pour mieux vous orienter, pouvez-vous me préciser le type d'aide recherchée, "
            "le quartier et la date à laquelle vous en avez besoin ?\n"
            + (f"Votre demande concerne : {besoin_txt}.\n" if besoin_txt else "")
            + "Je peux également vous rappeler : indiquez-moi un créneau qui vous convient.\n\n"
            "Si vous ne souhaitez plus recevoir de messages de notre part, répondez STOP : "
            "je ne vous recontacte pas."
        )
    if prenom:
        texte = texte.replace(messages.PLACEHOLDER_PRENOM, prenom)
        if prenom not in texte:
            texte = texte + f"\n\n{prenom} — Yallah Services"
    return {"texte": texte, "langue": langue,
            "alertes": messages.verifier_message(texte)}


def rediger_message(brut, langue="fr", prenom=""):
    """Message de premier contact B2B (professionnels) — jamais pour un particulier.

    Court, personnalisé, avec formule de retrait. Aucun prix, délai, garantie,
    disponibilité ni référence n'est affirmé.
    """
    if langue not in ("fr", "darija", "arabe"):
        raise ValueError("Langue invalide")
    profil = detecter_profil(brut)
    if profil in ("particulier", "candidat"):
        raise ValueError("Prospection interdite : seules les demandes entrantes ouvrent un échange")
    nom = str(brut.get("nom", "")).strip() or "Madame, Monsieur"
    segment = str(brut.get("segment", "")).strip()
    codes = brut.get("besoin_probable") or BESOINS_PAR_SEGMENT.get(segment, ())
    services = _libelle_services(codes, langue)
    etab = _libelle_segment(segment, langue)
    if langue == "darija":
        texte = (
            f"Salam,\n\n"
            f"Ana {messages.PLACEHOLDER_PRENOM} mn Yallah Services, agence dyal mise en relation "
            f"dyal personnel f Casablanca.\n"
            f"Kanssahlo l2etablissements ({etab}) bach nl9iw lihom profils l khadmat : {services}.\n\n"
            f"Wach 3ndkom daba 7aja l recrutement wla renfort f lpersonnel ?\n\n"
            f"Ila had lmawdo3 ma 3ndkomch bih, goulha liya bsouhoula : ma n3awdch nkellemkom. "
            f"Zid t9dro tjawbo b STOP bach ma tasaloch likom.\n\n"
            f"Chokran,\n{messages.PLACEHOLDER_PRENOM} — Yallah Services"
        )
    elif langue == "arabe":
        texte = (
            f"مرحبا،\n\n"
            f"أنا {messages.PLACEHOLDER_PRENOM} من Yallah Services، وكالة وضع الموظفين بالدار البيضاء.\n"
            f"نساعد المؤسسات ({etab}) في إيجاد مرشحين لاحتياجاتهم في : {services}.\n\n"
            f"هل لديكم حالياً حاجة لتوظيف أو تعزيز بالموظفين؟\n\n"
            f"إن لم يكن هذا الموضوع يهمكم، أخبروني ببساطة : لن أتواصل معكم مرة أخرى. "
            f"كما يمكنكم الرد بكلمة STOP لإيقاف الرسائل.\n\n"
            f"مع التحية،\n{messages.PLACEHOLDER_PRENOM} — Yallah Services"
        )
    else:
        texte = (
            f"Bonjour,\n\n"
            f"Je suis {messages.PLACEHOLDER_PRENOM} de Yallah Services, agence de mise en relation "
            f"de personnel à Casablanca.\n"
            f"Nous aidons les {etab} à identifier des profils pour leurs besoins en {services}.\n\n"
            f"Avez-vous actuellement un besoin de recrutement ou de renfort en personnel ?\n\n"
            f"Si ce sujet ne vous concerne pas, dites-le-moi simplement : je ne vous relancerai pas. "
            f"Vous pouvez aussi répondre STOP pour ne plus recevoir de messages.\n\n"
            f"Bien à vous,\n{messages.PLACEHOLDER_PRENOM} — Yallah Services"
        )
    if prenom:
        texte = messages.presenter_signataire(texte, prenom, langue)
    return {"texte": texte, "langue": langue, "kind": "b2b",
            "alertes": messages.verifier_message(texte)}


def _source_entrante_volontaire(demande):
    """La demande provient-elle d'un canal entrant volontaire (jamais d'extraction) ?"""
    source = str(demande.get("source_kind", "") or demande.get("source", ""))
    return source in SOURCES_AUTORISEES_PARTICULIERS or source.endswith("_entrant")


def peut_repondre_automatiquement(demande):
    """Les 4 conditions CUMULATIVES de la réponse automatique au premier message.

    1. la personne a contacté Yallah Services elle-même (source entrante volontaire) ;
    2. elle a fourni un numéro de téléphone ou un email ;
    3. elle a consenti à être recontactée (preuve datée conservée) ;
    4. le message préparé répond à sa demande (besoin exprimé, pas de retrait).
    """
    if not _source_entrante_volontaire(demande):
        return False
    if not (demande.get("email") or demande.get("tel") or demande.get("whatsapp")):
        return False
    preuve = demande.get("consent_preuve") or demande.get("consentement_preuve") or {}
    if isinstance(preuve, str):
        preuve = _json_sur(preuve, {})
    if not (demande.get("consent_recontact") and preuve.get("date")):
        return False
    # La 4e condition porte sur les mots de la CLIENTE, jamais sur la réponse préparée.
    mots_client = f"{demande.get('signaux', '')} {demande.get('source_extrait', '')}"
    if not mots_client.strip():
        mots_client = str(demande.get("message", ""))
    bas = mots_client.lower()
    if any(m in bas for m in RETRAIT_B2C):
        return False
    return bool(demande.get("besoin_probable") or detecter_besoin_b2c(mots_client)["prestation"])


def action_recommandee(demande):
    """Action opérateur recommandée selon canal et urgence (jamais un envoi auto)."""
    if demande.get("source_kind") in SOURCES_B2C_PUBLIQUES:
        return "vérifier la demande publique ; attendre une prise de contact volontaire et le consentement avant tout échange"
    urgence = demande.get("urgence", "")
    canal = demande.get("canal_prefere", "") or ""
    if demande.get("profil") == "candidat":
        return "orienter vers Recrutement (jamais de prospection)"
    if urgence == "urgente" and (demande.get("tel") or demande.get("whatsapp")):
        return "appeler (urgence détectée)"
    if canal == "email" or (demande.get("email") and not demande.get("tel")):
        return "envoyer un email de prise en charge"
    if demande.get("whatsapp") or demande.get("tel"):
        return "répondre sur WhatsApp"
    return "répondre par le canal de la demande"


# ---------------------------------------------------------------------------
# Pipeline : capture → qualification → préparation (jamais d'envoi non sollicité)
# ---------------------------------------------------------------------------
def _cle_dedup(brut, norm):
    domaine = ""
    if "@" in (norm.email or ""):
        domaine = norm.email.split("@", 1)[1]
    return qe.prospect_deduplication_key(
        name=brut.get("nom", ""), city=brut.get("ville", ""), domain=domaine, contact=norm,
    )


def _touches_suppression(con, norm):
    """Vrai si une clé de contact figure au registre des refus partagé."""
    for cle in messages.cles_contact({"email": norm.email, "tel": norm.phone, "whatsapp": norm.whatsapp}):
        if con.execute("SELECT 1 FROM suppressions WHERE contact_key=?", (cle,)).fetchone():
            return True
    return False


def qualifier_finding(con, brut, today=None):
    """Qualifie une demande ou un prospect : profils, exclusions, score, préparation.

    Retourne (finding_ou_None, categorie) avec categorie dans 'insere' |
    'doublon' | 'exclu' | 'source_interdite' (particulier hors canaux autorisés :
    rien n'est stocké). Aucun envoi.
    """
    today = today or v.today()
    profil = detecter_profil(brut)

    # Sources interdites pour les particuliers : non collectées (Loi 09-08).
    if profil in ("particulier", "candidat") and brut.get("source_kind", "manuel") not in (SOURCES_AUTORISEES_PARTICULIERS + SOURCES_B2C_PUBLIQUES):
        return None, "source_interdite"

    valide_contact, norm = _contact_valide(brut)
    cle = _cle_dedup(brut, norm)

    existant = con.execute("SELECT id FROM prospect_findings WHERE dedup_key=?", (cle,)).fetchone()
    if existant:
        return None, "doublon"
    if profil != "particulier":
        for row in con.execute("SELECT id,kind,payload FROM records WHERE kind IN ('b2b','b2c')").fetchall():
            if norm.email or norm.phone or norm.whatsapp:
                if set(messages.cles_contact(json.loads(row["payload"]))) & set(messages.cles_contact({
                    "email": norm.email, "tel": norm.phone, "whatsapp": norm.whatsapp})):
                    return None, "doublon"

    if profil in ("particulier", "candidat"):
        brut["_detection"] = detecter_besoin_b2c(f"{brut.get('signaux', '')} {brut.get('source_extrait', '')}")
        evaluation = score_besoin_client(brut, today)
    else:
        evaluation = scorer(brut, today)

    statut, motif = "nouveau", ""
    if _touches_suppression(con, norm):
        statut, motif = "exclu", "contact inscrit au registre des refus"
        evaluation["motifs"].append(motif)
    elif "demande de retrait" in evaluation["motifs"]:
        statut, motif = "exclu", "demande de retrait"
        with con:
            for cle_sup in messages.cles_contact({"email": norm.email, "tel": norm.phone, "whatsapp": norm.whatsapp}):
                con.execute("INSERT OR IGNORE INTO suppressions VALUES (?,?)", (cle_sup, now()))
    elif not valide_contact and profil == "professionnel":
        # Une entreprise sourcée sans contact public reste à enrichir ; aucun envoi possible.
        statut, motif = "a_verifier", "coordonnées professionnelles publiques à rechercher"
    elif not valide_contact and profil == "particulier" and brut.get("source_kind") in ("reseau_social_public", "annonce_publique_b2c"):
        # Demande publique conservée comme opportunité B2C ; contact interdit sans démarche volontaire/accord.
        statut, motif = "a_verifier", "demande publique à vérifier ; obtenir un canal volontaire et le consentement"
    elif not valide_contact and profil != "candidat":
        statut, motif = "exclu", "coordonnées invalides"
    elif evaluation["motifs"]:
        statut, motif = "exclu", " ; ".join(evaluation["motifs"])
    elif evaluation["niveau"] == "Exclu":
        statut, motif = "exclu", "exclu par le scoring"

    # Préparation du message : réponse de prise en charge (B2C) ou prospection (B2B).
    prepa = {"texte": "", "alertes": [], "langue": "fr"}
    if statut == "nouveau":
        langue = brut.get("langue_preferee", "inconnu")
        langue = langue if langue in ("fr", "darija", "arabe") else "fr"
        if profil == "particulier":
            prepa = rediger_reponse_demande(brut, langue)
        elif profil == "professionnel":
            prepa = rediger_message(brut, langue)
        elif profil == "partenaire":
            prepa = {"texte": "", "alertes": [], "langue": "fr"}  # relation partenaire, pas de prospection

    risques = list(evaluation["risques"])
    if brut.get("risque_source"):
        risques.append(brut["risque_source"])
    if profil == "particulier":
        if not brut.get("consent_recontact"):
            risques.append("consentement de recontact à recueillir avant toute réponse (Loi 09-08)")
        if (brut.get("whatsapp") or brut.get("tel")) and not brut.get("consent_whatsapp"):
            risques.append("opt-in WhatsApp non documenté : canal WhatsApp non utilisable")

    segment = brut.get("segment", "") if brut.get("segment", "") in SEGMENTS_PROSPECTION else (
        "famille" if profil == "particulier" else "entreprise")
    detection = evaluation.get("detection", {})
    action = action_recommandee({**brut, "profil": profil, "urgence": brut.get("urgence", "") or detection.get("urgence", ""),
                                 "canal_prefere": brut.get("canal_prefere", "") or detection.get("canal", ""),
                                 "email": norm.email, "tel": brut.get("tel", ""), "whatsapp": brut.get("whatsapp", "")})
    consentement = str(brut.get("consentement") or "")
    if consentement not in ("refuse", "retrait"):
        consentement = "accorde" if brut.get("consent_recontact") else "inconnu"
    now_iso = now()
    with con:
        cur = con.execute(
            "INSERT INTO prospect_findings(dedup_key,nom,kind,segment,ville,zone,site_web,email,tel,whatsapp,"
            "source_kind,source_url,source_date,source_extrait,besoin_probable,signaux,consentement,"
            "consentement_preuve,score,score_detail,niveau,statut,motif,message,message_langue,risques,"
            "profil,urgence,frequence,date_besoin,budget_indicatif,langue_preferee,canal_prefere,"
            "consent_recontact,consent_whatsapp,action_recommandee,consent_preuve,created,updated)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (cle, brut.get("nom", ""), "b2c" if profil in ("particulier", "candidat") else "b2b",
             segment, brut.get("ville", ""), brut.get("zone", "") or detection.get("zone", ""),
             brut.get("site_web", ""), norm.email, brut.get("tel", ""),
             brut.get("whatsapp", "") or norm.whatsapp,
             brut.get("source_kind", ""), brut.get("source_url", ""),
             str(brut.get("source_date", ""))[:10], brut.get("source_extrait", ""),
             ",".join(brut.get("besoin_probable", []) or detection.get("codes", []) or []),
             brut.get("signaux", "") or detection.get("resume", ""),
             consentement,
             brut.get("consentement_preuve", ""),
             evaluation["total"], json.dumps(evaluation["detail"], ensure_ascii=False),
             evaluation["niveau"], statut, motif, prepa["texte"], prepa["langue"],
             json.dumps(risques, ensure_ascii=False), profil,
             brut.get("urgence", "") or detection.get("urgence", "inconnue"),
             brut.get("frequence", "") or detection.get("frequence", ""),
             brut.get("date_besoin", "") or detection.get("date_besoin", ""),
             brut.get("budget_indicatif", "") or detection.get("budget", ""),
             brut.get("langue_preferee", "") or detection.get("langue", "inconnu"),
             brut.get("canal_prefere", "") or detection.get("canal", ""),
             1 if brut.get("consent_recontact") else 0,
             1 if brut.get("consent_whatsapp") else 0, action,
             brut.get("consentement_preuve", "{}") or "{}", now_iso, now_iso),
        )
        finding_id = cur.lastrowid
    finding = _charger_finding(con, finding_id)
    return finding, "exclu" if statut == "exclu" else "insere"


def run_cycle(con, actor="prospector", bruts=None, enrich=True):
    """Un cycle de capture : connecteurs de demandes + prospection pro, puis qualification.

    Journalise l'audit. Aucun envoi de prospection ; la réponse de prise en
    charge n'est préparée que pour les demandes entrantes consentantes.
    """
    resume = {"trouves": 0, "inseres": 0, "doublons": 0, "exclus": 0,
              "sources_interdites": 0, "retraits_stop": 0, "niveau_a": 0,
              "connecteurs": [], "erreurs": []}
    candidats = list(bruts or [])
    if bruts is None:
        try:
            avant = len(candidats)
            candidats.extend(collecter_formulaire(con))
            resume["connecteurs"].append({"connecteur": "demandes_entrantes", "resultats": len(candidats) - avant})
        except Exception as exc:
            resume["erreurs"].append(f"demandes_entrantes : {type(exc).__name__}")
        try:
            web, info = collecter_web(con=con)
            candidats.extend(web)
            resume["connecteurs"].append(info)
        except Exception as exc:
            resume["erreurs"].append(f"recherche_web : {type(exc).__name__}")
    for brut in candidats:
        resume["trouves"] += 1
        if enrich:
            try:
                brut = enrichir(brut)
            except Exception:
                brut["risque_source"] = "source non vérifiée"
        try:
            finding, categorie = qualifier_finding(con, brut)
        except Exception as exc:
            resume["erreurs"].append(f"{brut.get('nom', '?')} : {type(exc).__name__}")
            continue
        resume[{"insere": "inseres", "doublon": "doublons", "exclu": "exclus",
                 "source_interdite": "sources_interdites"}[categorie]] += 1
        if finding:
            if finding["niveau"] == "A" and finding["statut"] == "nouveau":
                resume["niveau_a"] += 1
            if finding["motif"] == "demande de retrait":
                resume["retraits_stop"] += 1
    with con:
        con.execute("INSERT INTO audit_log(actor,action,entity,entity_id,detail,created) VALUES (?,?,?,?,?,?)",
                    (actor, "prospector_cycle", "prospector", None,
                     json.dumps(resume, ensure_ascii=False)[:2000], now()))
    return resume


# ---------------------------------------------------------------------------
# Workflow de validation humaine + file d'envoi
# ---------------------------------------------------------------------------
def _json_sur(s, defaut):
    try:
        return json.loads(s)
    except (ValueError, TypeError):
        return defaut


def _charger_finding(con, fid):
    row = con.execute("SELECT * FROM prospect_findings WHERE id=?", (int(fid),)).fetchone()
    if not row:
        raise ValueError("Fiche prospect introuvable")
    f = dict(row)
    f["score_detail"] = json.loads(f["score_detail"] or "{}")
    f["risques"] = json.loads(f["risques"] or "[]")
    f["consent_preuve"] = _json_sur(f.get("consent_preuve") or f.get("consentement_preuve") or "{}", {})
    f["file"] = [dict(r) for r in con.execute("SELECT * FROM send_queue WHERE finding_id=? ORDER BY id DESC", (f["id"],))]
    return f


def _item_record(finding, segment=None):
    """Construit la fiche CRM validée à partir d'une demande validée."""
    segment = segment or finding["segment"]
    profil = finding.get("profil", "professionnel")
    if profil == "candidat":
        raise ValueError("Un candidat n'est jamais un prospect : acheminer vers Recrutement")
    kind = "b2c" if segment == "famille" or profil == "particulier" else "b2b"
    ville = finding["ville"] or "Casablanca"
    ville_norm = _norm_ville(ville)
    phase = 1 if ville_norm in BASSINS_PROCHES | {VILLE_PRINCIPALE} else (
        2 if ville_norm in {"rabat", "marrakech", "tanger", "agadir", "kenitra", "mohammedia"} else 3)
    item = {
        "nom": finding["nom"], "ville": ville, "zone": finding["zone"] or "À préciser",
        "tel": finding["tel"], "email": finding["email"], "whatsapp": finding["whatsapp"],
        "niveau": finding["niveau"] if finding["niveau"] in ("A", "B", "C") else "B",
        "source": SOURCE_PAR_ORIGINE.get(finding["source_kind"], "liste_froide_b2b"),
        "source_url": finding["source_url"],
        "date_consultation": finding["source_date"] or v.today().isoformat(),
        "contexte": finding["source_extrait"] or finding["signaux"],
    }
    entrant = profil in ("particulier", "candidat") or finding["source_kind"] in SOURCES_AUTORISEES_PARTICULIERS
    if entrant:
        # Demande entrante volontaire : provenance traçable ENT-###### (jamais d'URL de collecte).
        ref = str(finding.get("source_reference") or "")
        item["source_type"] = "entrant"
        item["source_reference"] = ref if re.fullmatch(r"ENT-\d{6,}", ref) else f"ENT-{finding['id']:06d}"
    if finding["site_web"]:
        item["site"] = finding["site_web"]
    codes = [c for c in finding["besoin_probable"].split(",") if c]
    if kind == "b2b":
        from yallah_prospection import SEGMENTS
        if segment not in SEGMENTS:
            raise ValueError("Précisez un segment métier valide pour cette entreprise")
        item.update(segment=segment, phase=phase,
                    besoins_probables=codes or list(BESOINS_PAR_SEGMENT.get(segment, ())))
    else:
        code = codes[0] if codes and codes[0] in BESOINS_B2C_CODES else ""
        if not code:
            raise ValueError("Précisez le besoin B2C (MEN, NOU, CUI, CHA, AGE, GAR, PON)")
        item.update(besoin=code)
    if finding.get("consent_recontact"):
        item["consentement_declare"] = True
    return kind, item


def _verifier_transitions(statut, action):
    if action not in TRANSITIONS_FINDING.get(statut, set()):
        raise ValueError(f"Transition interdite : {statut} -> {action}")


STATUTS_FINDING = (
    "nouveau", "a_verifier", "valide", "programme", "envoye_manuel",
    "rejete", "bloque", "exclu",
)
TRANSITIONS_FINDING = {
    "nouveau": {"valider", "verifier", "rejeter", "bloquer", "modifier_message"},
    "a_verifier": {"valider", "rejeter", "bloquer", "modifier_message"},
    "valide": {"programmer", "envoyer_maintenant", "rejeter", "bloquer", "modifier_message"},
    "programme": {"envoyer_maintenant", "rejeter", "bloquer", "modifier_message"},
    "envoye_manuel": {"bloquer"},
    "rejete": {"verifier", "bloquer"},
    "exclu": {"verifier", "bloquer"},
    "bloque": set(),
}


def decision(con, action, payload, actor="local"):
    """Décision humaine sur une demande ou un prospect. Transitions strictes.

    Actions : valider, modifier_message, rejeter, bloquer, verifier,
    envoyer_maintenant (confirmation explicite requise), programmer.
    Pour un particulier : toute réponse exige le consentement de recontact, et
    le canal WhatsApp exige l'opt-in WhatsApp. Un candidat n'est jamais contacté.
    """
    payload = payload if isinstance(payload, dict) else {}
    fid = int(payload.get("finding_id", 0))
    finding = _charger_finding(con, fid)
    _verifier_transitions(finding["statut"], action)
    result = {"id": fid, "action": action}

    if action == "verifier":
        motif = v.text(payload.get("motif", ""), "Motif", False, 500)
        with con:
            con.execute("UPDATE prospect_findings SET statut='a_verifier',motif=?,updated=? WHERE id=?",
                        (motif, now(), fid))
        result["statut"] = "a_verifier"

    elif action == "modifier_message":
        texte = v.text(payload.get("message", ""), "Message", True, 2000)
        if finding["profil"] in ("particulier", "candidat") and any(
                m in texte.lower() for m in ("offre spéciale", "promotion", "remise")):
            raise ValueError("Prospection commerciale interdite dans une réponse à une demande")
        alertes = messages.verifier_message(texte)
        if alertes:
            raise ValueError("Message refusé par les garde-fous : " + " ; ".join(alertes))
        langue = payload.get("langue", finding["message_langue"] or "fr")
        if langue not in ("fr", "darija", "arabe"):
            raise ValueError("Langue invalide")
        with con:
            con.execute("UPDATE prospect_findings SET message=?,message_langue=?,updated=? WHERE id=?",
                        (texte, langue, now(), fid))
        result["message"] = texte

    elif action == "rejeter":
        motif = v.text(payload.get("motif", ""), "Motif de rejet", True, 500)
        with con:
            con.execute("UPDATE prospect_findings SET statut='rejete',motif=?,updated=? WHERE id=?",
                        (motif, now(), fid))
            con.execute("UPDATE send_queue SET statut='rejete',updated=? WHERE finding_id=? AND statut IN ('pret','programme')",
                        (now(), fid))
        result["statut"] = "rejete"

    elif action == "bloquer":
        motif = v.text(payload.get("motif", ""), "Motif de blocage", True, 500)
        with con:
            norm = qe.normalize_contact(finding["email"], finding["tel"], finding["whatsapp"])
            for cle in messages.cles_contact({"email": norm.email, "tel": norm.phone, "whatsapp": norm.whatsapp}):
                con.execute("INSERT OR IGNORE INTO suppressions VALUES (?,?)", (cle, now()))
            if finding["record_id"]:
                for cle in messages.cles_contact(json.loads(
                        con.execute("SELECT payload FROM records WHERE id=?", (finding["record_id"],)).fetchone()["payload"])):
                    con.execute("INSERT OR IGNORE INTO suppressions VALUES (?,?)", (cle, now()))
            con.execute("UPDATE prospect_findings SET statut='bloque',motif=?,updated=? WHERE id=?", (motif, now(), fid))
            con.execute("UPDATE send_queue SET statut='bloque',resultat=?,updated=? WHERE finding_id=?",
                        (motif, now(), fid))
        result["statut"] = "bloque"

    elif action == "valider":
        segment = v.text(payload.get("segment", ""), "Segment", False, 50) or None
        if finding["profil"] == "candidat":
            # Un candidat n'est jamais un prospect : qualifié puis orienté vers Recrutement.
            with con:
                con.execute("UPDATE prospect_findings SET statut='valide',segment=?,motif='à orienter vers Recrutement',updated=? WHERE id=?",
                            (segment or finding["segment"], now(), fid))
            result.update(statut="valide", record_id=None, canal=None,
                          action_recommandee="orienter vers Recrutement")
            return result
        kind, item = _item_record(finding, segment)
        v.record(kind, item)
        with con:
            keys = set(messages.cles_contact(item))
            rid = None
            for row in con.execute("SELECT id,kind,payload FROM records WHERE kind IN ('b2b','b2c')").fetchall():
                if keys & set(messages.cles_contact(json.loads(row["payload"]))):
                    rid = row["id"]
                    break
            if not rid:
                rid = con.execute("INSERT INTO records(kind,payload) VALUES (?,?)",
                                  (kind, json.dumps(item, ensure_ascii=False))).lastrowid
            canal = payload.get("canal") or messages.canal_recommande(item) or "email"
            if canal not in ("email", "whatsapp", "telephone"):
                raise ValueError("Canal invalide")
            con.execute("UPDATE prospect_findings SET statut='valide',record_id=?,segment=?,motif='',updated=? WHERE id=?",
                        (rid, segment or finding["segment"], now(), fid))
            message_final = payload.get("message") or finding["message"]
            con.execute(
                "INSERT INTO send_queue(finding_id,record_id,canal,message,statut,consentement_preuve,created,updated)"
                " VALUES (?,?,?,?,'pret',?,?,?)",
                (fid, rid, canal, message_final,
                 json.dumps(finding["consent_preuve"], ensure_ascii=False), now(), now()))
        result.update(statut="valide", record_id=rid, canal=canal)

    elif action == "programmer":
        jour = v.day(payload.get("date_prevue", ""), "Date prévue d'envoi")
        canal = payload.get("canal") or "email"
        if canal not in ("email", "whatsapp", "telephone"):
            raise ValueError("Canal invalide")
        with con:
            con.execute("UPDATE prospect_findings SET statut='programme',updated=? WHERE id=?", (now(), fid))
            con.execute("UPDATE send_queue SET statut='programme',canal=?,date_prevue=?,updated=? WHERE finding_id=? AND statut IN ('pret','programme')",
                        (canal, jour, now(), fid))
        result.update(statut="programme", date_prevue=jour)

    elif action == "envoyer_maintenant":
        if payload.get("confirm") is not True:
            raise ValueError("Confirmation explicite requise : aucun envoi automatique")
        if finding["profil"] == "candidat":
            raise ValueError("Un candidat ne reçoit jamais de prospection commerciale")
        if not finding["record_id"]:
            raise ValueError("Validez d'abord la demande (création du contact CRM)")
        row = con.execute("SELECT * FROM records WHERE id=?", (finding["record_id"],)).fetchone()
        item = json.loads(row["payload"])
        norm = qe.normalize_contact(item.get("email", ""), item.get("tel", ""), item.get("whatsapp", ""))
        if _touches_suppression(con, norm):
            raise ValueError("Contact inscrit au registre des refus : envoi impossible")
        canal = payload.get("canal") or (finding["file"][0]["canal"] if finding["file"] else "email")
        canal = canal if canal in ("email", "whatsapp", "telephone") else messages.canal_recommande(item) or "email"
        # Consentements : particulier = réponse à sa demande avec consentement ;
        # WhatsApp exige l'opt-in WhatsApp explicite.
        if finding["profil"] == "particulier":
            if not finding["consent_recontact"] and not finding["consent_preuve"].get("date"):
                raise ValueError("Consentement de recontact non documenté (Loi 09-08) : réponse manuelle à instruire")
            if canal == "whatsapp" and not finding["consent_whatsapp"]:
                raise ValueError("Opt-in WhatsApp non documenté : choisir un autre canal")
        import operations as _ops
        quota = _ops.quota_journalier(con)
        if quota["remaining"] <= 0:
            raise ValueError("Plafond de 15 prises de contact atteint pour aujourd'hui")
        has_perm = bool(con.execute("SELECT 1 FROM permissions WHERE record_id=? AND active=1",
                                   (finding["record_id"],)).fetchone())
        autorise, motif = sources.contact_manuel_autorise(
            row["kind"], item, has_perm, bool(set(messages.cles_contact(item)) & {
                r["contact_key"].split(":", 1)[1] for r in con.execute("SELECT contact_key FROM suppressions")}))
        if not autorise:
            raise ValueError("Envoi bloqué : " + motif)
        prenom = v.text(payload.get("prenom", ""), "Prénom signataire", False, 100)
        texte_final = (messages.presenter_signataire(finding["message"], prenom, finding["message_langue"])
                       if prenom and messages.PLACEHOLDER_PRENOM in finding["message"] else finding["message"])
        with con:
            envoi = _ops.enregistrer_envoi_manuel(
                con, finding["record_id"], canal,
                f"Prospection autonome — message validé ({finding['message_langue']})", actor)
            histo = [{"date": now(), "action": "envoi manuel", "canal": canal, "par": actor}]
            for q in finding["file"]:
                histo = json.loads(q["historique"] or "[]") + histo
            con.execute("UPDATE send_queue SET statut='envoye_manuel',resultat=?,historique=?,updated=? WHERE finding_id=? AND statut IN ('pret','programme')",
                        (f"envoi manuel {canal}", json.dumps(histo, ensure_ascii=False), now(), fid))
            con.execute("UPDATE prospect_findings SET statut='envoye_manuel',updated=? WHERE id=?", (now(), fid))
        result.update(statut="envoye_manuel", envoi=envoi, message=texte_final,
                      lien_whatsapp=messages.lien_whatsapp(item, texte_final),
                      lien_email=messages.lien_email(item, texte_final, row["kind"]))
    else:
        raise ValueError("Action de workflow inconnue")

    with con:
        con.execute("INSERT INTO audit_log(actor,action,entity,entity_id,detail,created) VALUES (?,?,?,?,?,?)",
                    (actor, "prospector_" + action, "prospect_findings", fid,
                     json.dumps({k: str(result[k]) for k in result if k != "message"}, ensure_ascii=False)[:1500], now()))
    return result


# ---------------------------------------------------------------------------
# Rapport quotidien des demandes qualifiées
# ---------------------------------------------------------------------------
def build_digest(con, jour=None):
    """Rapport « Demandes clients du jour » : chiffres, top priorités, alertes."""
    jour = jour or v.today().isoformat()
    rows = [dict(r) for r in con.execute("SELECT * FROM prospect_findings ORDER BY score DESC, id DESC LIMIT 500")]
    du_jour = [f for f in rows if f["created"][:10] == jour]
    cycles = [_json_sur(r["detail"], {}) for r in con.execute(
        "SELECT detail FROM audit_log WHERE action='prospector_cycle' AND substr(created,1,10)=?", (jour,))]
    doublons = sum(c.get("doublons", 0) for c in cycles)
    retraits = len([f for f in rows if f["motif"] == "demande de retrait" and f["updated"][:10] == jour])
    retraits += sum(c.get("retraits_stop", 0) for c in cycles)
    exclus = [f for f in du_jour if f["statut"] == "exclu"]
    en_attente = [f for f in rows if f["statut"] in ("nouveau", "a_verifier")]
    prets = [f for f in rows if f["statut"] in ("valide", "programme")]
    candidats_top = [f for f in en_attente if f["niveau"] in ("A", "B")]
    top, vus = [], set()
    for f in candidats_top[:10]:
        top.append(_ligne_digest(f))
        vus.add(f["id"])
    if len(top) < 5:
        for f in rows:
            if f["niveau"] in ("A", "B") and f["statut"] in ("valide", "programme", "envoye_manuel") and f["id"] not in vus:
                top.append(_ligne_digest(f))
                vus.add(f["id"])
                if len(top) >= 10:
                    break
    envoyes = con.execute("SELECT COUNT(*) FROM send_queue WHERE statut='envoye_manuel' AND substr(updated,1,10)=?", (jour,)).fetchone()[0]
    bloques = [f for f in rows if f["statut"] == "bloque"]
    alertes = []
    for f in rows[:200]:
        for risque in _json_sur(f["risques"], []):
            alertes.append(f"{f['nom']} : {risque}")
    if doublons:
        alertes.append(f"{doublons} doublon(s) détecté(s) sur le dernier cycle")
    digest = {
        "jour": jour,
        "comptes": {
            "nouvelles_demandes": len(du_jour),
            "qualifies_a": len([f for f in du_jour if f["niveau"] == "A"]),
            "a_qualifier": len([f for f in en_attente if f["niveau"] == "B"]),
            "doublons_detectes": doublons,
            "retraits_stop": min(retraits, len(rows) + doublons),
            "invalides_rejetes": len(exclus),
            "en_attente_validation": len(en_attente),
            "messages_prets": len(prets),
            "envoyes": envoyes,
            "bloques": len(bloques),
        },
        "top": top,
        "en_attente": [_ligne_digest(f) for f in en_attente[:15]],
        "alertes": alertes[:20],
    }
    with con:
        con.execute("INSERT INTO prospector_digests(jour,payload,created) VALUES (?,?,?) "
                    "ON CONFLICT(jour) DO UPDATE SET payload=excluded.payload,created=excluded.created",
                    (jour, json.dumps(digest, ensure_ascii=False), now()))
    return digest


def _ligne_digest(f):
    detection = detecter_besoin_b2c(f.get("signaux", "") or f.get("source_extrait", ""))
    besoin = f["besoin_probable"] or detection["prestation"]
    return {
        "id": f["id"], "nom": f["nom"], "profil": f.get("profil", "professionnel"),
        "segment": f["segment"], "ville": f["ville"], "quartier": f["zone"] or detection["zone"],
        "score": f["score"], "niveau": f["niveau"], "besoin": besoin,
        "besoin_probable": f["besoin_probable"],
        "urgence": f.get("urgence", "") or detection["urgence"],
        "frequence": f.get("frequence", ""), "date_besoin": f.get("date_besoin", ""),
        "budget_indicatif": f.get("budget_indicatif", ""),
        "canal": f.get("canal_prefere", "") or ("whatsapp" if f["whatsapp"] else "email" if f["email"] else ""),
        "email": f["email"], "tel": f["tel"], "whatsapp": f["whatsapp"],
        "source_kind": f["source_kind"], "source_url": f["source_url"],
        "source_date": f["source_date"], "source_extrait": f["source_extrait"][:200],
        "message": f["message"], "statut": f["statut"], "risques": _json_sur(f["risques"], []),
        "consentement": f["consentement"],
        "action_recommandee": f.get("action_recommandee", "") or action_recommandee(f),
    }


BESOINS_LIBELLES_B2C = {"MEN": "ménage", "CUI": "cuisine", "NOU": "garde d’enfants",
                        "CHA": "chauffeur", "AGE": "aide aux personnes âgées",
                        "GAR": "gardiennage", "PON": "nettoyage ponctuel", "MAI": "aide à domicile"}


def render_email(digest):
    """(texte, html) du rapport quotidien complet (canaux du propriétaire)."""
    c = digest["comptes"]
    lignes = [
        f"📋 Demandes clients du jour — {digest['jour']} · Yallah Services",
        "",
        f"Nouvelles demandes reçues : {c['nouvelles_demandes']}",
        f"Demandes qualifiées A : {c['qualifies_a']}",
        f"Demandes à qualifier : {c['a_qualifier']}",
        f"Doublons détectés : {c['doublons_detectes']}",
        f"Demandes STOP ou de retrait : {c['retraits_stop']}",
        f"En attente de validation : {c['en_attente_validation']} · Messages prêts : {c['messages_prets']} · Réponses envoyées : {c['envoyes']}",
        "",
        "Top demandes prioritaires :",
    ]
    for i, p in enumerate(digest["top"], 1):
        canal = p["canal"] or "—"
        lignes += [
            f"{i}. {p['nom']} — {p['quartier'] or p['ville']} — score {p['score']:.0f}/100 ({p['niveau']}) · [{p.get('profil', 'particulier')}]",
            f"   Besoin : {BESOINS_LIBELLES_B2C.get(p['besoin'], p['besoin'] or 'à qualifier')}"
            + (f" · fréquence : {p['frequence']}" if p.get("frequence") else "")
            + (f" · date souhaitée : {p['date_besoin']}" if p.get("date_besoin") else ""),
            f"   Urgence : {p['urgence'] or 'non précisée'} · Canal : {canal}",
            f"   Source : {p['source_kind']} · {p['source_date'] or 'n.d.'}",
            f"   Statut : {p['statut']} · Action recommandée : {p['action_recommandee']}",
            f"   Message recommandé :",
            "   " + p["message"].replace("\n", "\n   ") if p["message"] else "   (à préparer après validation)",
            "",
        ]
    if digest["alertes"]:
        lignes += ["Alertes :"] + [f"- {a}" for a in digest["alertes"]]
    lignes += ["", "Décisions à prendre : ouvrez « Prospection autonome » dans l'interface",
               "(Appeler / Répondre / Valider / Rejeter / Bloquer).",
               "Un particulier n'est jamais sollicité hors de sa demande ou d'un consentement explicite."]
    texte = "\n".join(lignes)
    html = "<pre style=\"font:14px/1.5 system-ui;white-space:pre-wrap\">" + (
        texte.replace("&", "&amp;").replace("<", "&lt;")) + "</pre>"
    return texte, html


def render_whatsapp(digest):
    """Résumé WhatsApp au format imposé — jamais les coordonnées complètes."""
    base = os.getenv("YALLAH_PUBLIC_URL", "").rstrip("/")
    c = digest["comptes"]
    lignes = ["📋 Demandes clients du jour — Yallah Services",
              f"Résumé : {c['nouvelles_demandes']} nouvelles demandes · "
              f"{c['qualifies_a']} classées A · {c['a_qualifier']} à qualifier"]
    for i, p in enumerate(digest["top"][:5], 1):
        lignes.append(f"{i}. {p['nom']} — {p['quartier'] or p['ville']} — Score {p['score']:.0f}/100")
        lignes.append(f"Besoin : {BESOINS_LIBELLES_B2C.get(p['besoin'], p['besoin'] or 'autre')}")
        lignes.append(f"Urgence : {p['urgence'] or 'non précisée'}")
        lignes.append(f"Canal : {p['canal'] or 'à vérifier'}")
        lignes.append(f"Action recommandée : {p['action_recommandee']}")
        lignes.append(f"Lien vers la fiche : " + (f"{base}/ (Prospection autonome)" if base else "tableau de bord web Yallah"))
    lignes.append("Actions recommandées :")
    lignes.append("1) Les appeler")
    lignes.append("2) Répondre sur WhatsApp")
    lignes.append("3) Envoyer un email")
    lignes.append("4) Programmer un rendez-vous de qualification")
    return "\n".join(lignes)


def envoyer_digest(con, jour=None, actor="admin"):
    """Livraison du rapport aux canaux du propriétaire (jamais aux prospects)."""
    jour = jour or v.today().isoformat()
    row = con.execute("SELECT * FROM prospector_digests WHERE jour=?", (jour,)).fetchone()
    digest = json.loads(row["payload"]) if row else build_digest(con, jour)
    texte, html_corps = render_email(digest)
    resume = {"email": "non_configure", "whatsapp": "non_configure"}
    live = os.getenv("YALLAH_ENABLE_LIVE", "") == "1"

    if live and os.getenv("RESEND_API_KEY") and os.getenv("YALLAH_DIGEST_TO") and os.getenv("YALLAH_FROM_EMAIL"):
        try:
            from campaigns import send_http
            send_http("https://api.resend.com/emails", os.environ["RESEND_API_KEY"], {
                "from": os.environ["YALLAH_FROM_EMAIL"], "to": [os.environ["YALLAH_DIGEST_TO"]],
                "subject": f"Yallah — demandes clients du jour ({jour})", "text": texte, "html": html_corps})
            resume["email"] = "envoye"
        except Exception:
            resume["email"] = "echec"
    if live and os.getenv("WHATSAPP_ACCESS_TOKEN") and os.getenv("WHATSAPP_PHONE_NUMBER_ID") and os.getenv("YALLAH_DIGEST_WHATSAPP"):
        try:
            from campaigns import send_http
            version = os.getenv("WHATSAPP_GRAPH_VERSION", "v23.0")
            phone = os.environ["WHATSAPP_PHONE_NUMBER_ID"]
            send_http(f"https://graph.facebook.com/{version}/{phone}/messages", os.environ["WHATSAPP_ACCESS_TOKEN"], {
                "messaging_product": "whatsapp", "to": os.environ["YALLAH_DIGEST_WHATSAPP"],
                "type": "text", "text": {"body": render_whatsapp(digest)}})
            resume["whatsapp"] = "envoye"
        except Exception:
            resume["whatsapp"] = "echec"
    with con:
        con.execute("UPDATE prospector_digests SET email_statut=?,whatsapp_statut=? WHERE jour=?",
                    (resume["email"], resume["whatsapp"], jour))
        con.execute("INSERT INTO audit_log(actor,action,entity,entity_id,detail,created) VALUES (?,?,?,?,?,?)",
                    (actor, "prospector_digest", "prospector_digests", None, json.dumps(resume), now()))
    return {"digest": digest, "livraison": resume}


# ---------------------------------------------------------------------------
# Dashboard, Auto-pilot et planification quotidienne
# ---------------------------------------------------------------------------
def autopilot_state(con):
    row = con.execute("SELECT value FROM settings WHERE key='prospector_autopilot'").fetchone()
    preuve = con.execute("SELECT value FROM settings WHERE key='prospector_autopilot_proof'").fetchone()
    return {
        "actif": bool(row and row[0] == "on"),
        "preuve": preuve[0] if preuve else "",
        "regles": [
            "Aucune prospection froide de particuliers : demandes entrantes et opt-ins uniquement",
            "Prospects professionnels niveau A avec source vérifiable uniquement",
            "15 premiers contacts/jour · 3 relances max (J+3, J+7, J+14) · jamais 2 messages le même jour",
            "STOP et retraits prioritaires : blocage immédiat et définitif",
            "Coupure en un clic (admin) · chaque envoi journalisé",
        ],
    }


def set_autopilot(con, actif, preuve="", actor="admin"):
    """Active/désactive le mode Auto-pilot (admin, preuve requise à l'activation)."""
    if actif:
        preuve = v.text(preuve, "Validation du cadre applicable", True, 500)
    with con:
        con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", ("prospector_autopilot", "on" if actif else "off"))
        con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", ("prospector_autopilot_proof", preuve))
        con.execute("INSERT INTO audit_log(actor,action,entity,entity_id,detail,created) VALUES (?,?,?,?,?,?)",
                    (actor, "prospector_autopilot_" + ("on" if actif else "off"), "settings", None, preuve[:500], now()))
    return autopilot_state(con)


def candidats_autopilot(con):
    """Aperçu des seuls envois qu'un Auto-pilot pourrait préparer (jamais envoyés ici)."""
    out = []
    for f in _findings_liste(con):
        if f["statut"] != "valide" or f["niveau"] != "A":
            continue
        if f["profil"] == "particulier":
            ok = bool(f.get("consent_recontact"))
        elif f["profil"] == "professionnel":
            ok = f["consentement"] == "accorde" and bool(f["source_url"])
        else:
            ok = False  # candidats et partenaires : jamais de prospection automatique
        if ok:
            out.append({"id": f["id"], "nom": f["nom"], "profil": f["profil"],
                        "canal": f["file"][0]["canal"] if f["file"] else "email"})
    return out


def _findings_liste(con, limite=200):
    rows = con.execute("SELECT id FROM prospect_findings ORDER BY updated DESC LIMIT ?", (limite,)).fetchall()
    return [_charger_finding(con, r["id"]) for r in rows]


def stats(con):
    jour = v.today().isoformat()
    rows = _findings_liste(con, 500)
    du_jour = [f for f in rows if f["created"][:10] == jour]
    demandes = [f for f in rows if f["profil"] in ("particulier", "candidat")]
    envoyes = con.execute("SELECT COUNT(*) FROM send_queue WHERE statut='envoye_manuel'").fetchone()[0]
    reponses, rdv = 0, 0
    for f in rows:
        if not f["record_id"]:
            continue
        reponses += con.execute(
            "SELECT COUNT(*) FROM conversations WHERE record_id=? AND direction='entrant' AND outcome IN ('reponse','besoin')",
            (f["record_id"],)).fetchone()[0]
        rdv += con.execute(
            "SELECT COUNT(*) FROM opportunities WHERE record_id=? AND stage IN ('rendez_vous','besoin_confirme','proposition','gagne')",
            (f["record_id"],)).fetchone()[0]
    sources_perf = {}
    for f in rows:
        s = sources_perf.setdefault(f["source_kind"] or "inconnue", {"total": 0, "a": 0, "reponses": 0})
        s["total"] += 1
        s["a"] += 1 if f["niveau"] == "A" else 0
    try:
        roi = sources.calculer_roi_sources(con)
    except Exception:
        roi = []
    temps_estime = len(du_jour) * 2 + sum(1 for f in du_jour if f["message"]) * 3
    return {
        "trouves_aujourdhui": len(du_jour),
        "demandes_recues": len(demandes),
        "qualifies_a": len([f for f in rows if f["niveau"] == "A" and f["statut"] in ("nouveau", "a_verifier")]),
        "en_attente_validation": len([f for f in rows if f["statut"] in ("nouveau", "a_verifier")]),
        "messages_prets": len([f for f in rows if f["statut"] in ("valide", "programme")]),
        "envoyes": envoyes, "reponses": reponses,
        "taux_reponse": round(reponses / envoyes * 100, 1) if envoyes else 0.0,
        "rdv": rdv,
        "bloques": len([f for f in rows if f["statut"] == "bloque"]),
        "doublons_evites": sum(_json_sur(r["detail"], {}).get("doublons", 0) for r in con.execute(
            "SELECT detail FROM audit_log WHERE action='prospector_cycle'")),
        "sources": sources_perf,
        "roi_sources": roi,
        "temps_economise_estime_min": temps_estime,
        "alertes_conformite": [
            f"{f['nom']} : {r}" for f in rows if f["statut"] in ("nouveau", "a_verifier")
            for r in _json_sur(f["risques"], [])][:10],
    }


def dashboard(con):
    jour = v.today().isoformat()
    row = con.execute("SELECT * FROM prospector_digests WHERE jour=?", (jour,)).fetchone()
    queue = [dict(r) for r in con.execute("SELECT * FROM send_queue ORDER BY updated DESC LIMIT 200")]
    findings = _findings_liste(con)
    for f in findings:
        f.pop("score_detail", None)
    config = {
        "recherche_web": "Tavily + Groq configurés (professionnels uniquement)" if os.getenv("TAVILY_API_KEY") and os.getenv("GROQ_API_KEY") and os.getenv("YALLAH_RESEARCH_ENABLED", "1") == "1" else "non configurée",
        "digest_email": "configuré" if os.getenv("YALLAH_DIGEST_TO") else "non configuré",
        "digest_whatsapp": "configuré" if os.getenv("YALLAH_DIGEST_WHATSAPP") else "non configuré",
        "envoi_reel": "activé" if os.getenv("YALLAH_ENABLE_LIVE") == "1" else "simulation / manuel",
        "heure_cycle": int(os.getenv("YALLAH_DIGEST_HOUR", "8") or 8),
    }
    return {
        "findings": findings,
        "send_queue": queue,
        "digest": json.loads(row["payload"]) if row else None,
        "digest_livraison": {"email": row["email_statut"], "whatsapp": row["whatsapp_statut"]} if row else {},
        "stats": stats(con),
        "autopilot": autopilot_state(con),
        "candidats_autopilot": candidats_autopilot(con),
        "config": config,
        "aujourdhui": jour,
    }


def scheduler_tick(con, maintenant=None):
    """Lance la recherche à intervalle de 5 h et construit le digest une fois par jour."""
    maintenant = maintenant or datetime.now(v.ZONE)
    if maintenant.tzinfo is None:
        maintenant = maintenant.replace(tzinfo=v.ZONE)
    jour = maintenant.date().isoformat()
    heure_digest = int(os.getenv("YALLAH_DIGEST_HOUR", "8") or 8)

    def _get(cle):
        row = con.execute("SELECT value FROM settings WHERE key=?", (cle,)).fetchone()
        return row[0] if row else ""

    # Compatibilité avec l'ancienne planification quotidienne.
    last_cycle = _get("prospector_last_cycle_at")
    if not last_cycle and _get("prospector_last_cycle") == jour:
        last_cycle = maintenant.isoformat(timespec="seconds")
        with con:
            con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)",
                        ("prospector_last_cycle_at", last_cycle))

    cycle_due = not bool(last_cycle)
    if last_cycle:
        try:
            precedent = datetime.fromisoformat(last_cycle)
            if precedent.tzinfo is None:
                precedent = precedent.replace(tzinfo=maintenant.tzinfo)
            intervalle = max(1, int(os.getenv("YALLAH_RESEARCH_INTERVAL_HOURS", "5") or 5))
            cycle_due = maintenant >= precedent + timedelta(hours=intervalle)
        except (TypeError, ValueError):
            cycle_due = True

    resume = None
    if cycle_due:
        resume = run_cycle(con, actor="scheduler")
        with con:
            con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)",
                        ("prospector_last_cycle_at", maintenant.isoformat(timespec="seconds")))
            con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", ("prospector_last_cycle", jour))

    digest_result = None
    if maintenant.hour >= heure_digest and _get("prospector_last_digest") != jour:
        digest_result = build_digest(con, jour)
        with con:
            con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", ("prospector_last_digest", jour))
        if os.getenv("YALLAH_DIGEST_AUTO", "") == "1":
            envoyer_digest(con, jour, actor="scheduler")

    if resume is not None and digest_result is not None:
        return {"cycle": resume, "digest": digest_result}
    if digest_result is not None:
        return {"digest": digest_result}
    return resume


def start_scheduler(factory, interval=60):
    """Thread daemon : vérifie chaque minute si le cycle du jour est dû."""
    def boucle():
        while True:
            time.sleep(interval)
            try:
                with factory() as con:
                    scheduler_tick(con)
            except Exception as exc:
                try:
                    with factory() as con:
                        con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)",
                                    ("prospector_last_error", f"{type(exc).__name__}: {exc}"[:300]))
                except Exception:
                    pass
    thread = threading.Thread(target=boucle, daemon=True, name="prospector-scheduler")
    thread.start()
    return thread
