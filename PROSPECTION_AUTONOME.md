# Capture de demandes et prospection autonome — Yallah Services

> **Règle d'or : l'autonomie = recherche et préparation, JAMAIS l'envoi.**
> Aucun message commercial n'est envoyé sans validation humaine explicite.

---

## 1. Positionnement — FONCTIONNALITÉ 1 : moteur de capture de demandes (B2C)

Les clients prioritaires de Yallah Services sont les **particuliers et familles
marocaines** qui cherchent une aide à domicile : ménage, cuisine, garde
d'enfants, baby-sitting, aide-ménagère, personnel de maison.

L'application est un **réceptionnaire commercial intelligent** : elle détecte et
qualifie les demandes **déjà entrantes** (personnes qui cherchent une solution),
prépare la réponse de prise en charge, et livre au propriétaire **uniquement les
prospects qualifiés**. Ce n'est pas un outil de prospection à froid vers des
particuliers.

**Interdit, sans exception** : extraire des numéros ou contacts privés sur le web,
dans des groupes WhatsApp, sur les réseaux sociaux ; acheter des bases de
contacts ; deviner des numéros/WhatsApp/emails ; contacter une personne ayant
publié une annonce sans son consentement explicite (Loi 09-08, exigences
WhatsApp Business).

---

## 2. Profils de demande

| Profil | Qui | Traitement |
|---|---|---|
| **Particulier / famille** | demande d'aide à domicile | **Prospect B2C** — communications uniquement liées à sa demande ou à son consentement explicite |
| **Professionnel** | hôtel, restaurant, traiteur, entreprise, résidence, agence | Prospection B2B autorisée avec coordonnées pro **publiques** et source vérifiable |
| **Candidat** | postule ou rejoint le réseau | **Jamais de prospection commerciale** — orienté vers Recrutement |
| **Partenaire** | source de recommandation | Relation, pas de prospection ; recommandations transmises **avec l'accord explicite** de la personne recommandée |

---

## 3. Sources des demandes particuliers

### ✅ Autorisées (demande volontaire de la personne)

- formulaires « Demande de prestation » / contact sur les pages Yallah ;
- clic sur un bouton WhatsApp pré-rempli (page de renvoi) ;
- messages WhatsApp Business **reçus** ;
- emails **reçus** ;
- appels **entrants** (note écrite ou transcription) ;
- demandes volontaires via Facebook / Instagram / TikTok / Google Business Profile ;
- réponses à nos publicités ou campagnes ;
- références **avec l'accord explicite** de la personne recommandée ;
- partenaires locaux (résidences, conciergeries, agences, écoles, crèches, clubs,
  pharmacies, commerces) transmettant une demande **déjà consentie**.

### ❌ Interdites (non collectées, non stockées)

- extraction de numéros ou groupes WhatsApp ;
- extraction de contacts depuis les réseaux sociaux ;
- bases de contacts achetées ;
- recherche de données privées ;
- numéro / WhatsApp / email devinés ou déduits ;
- contacter une personne ayant publié une annonce sans consentement explicite ;
- prospection directe depuis les coordonnées d'une annonce, d'un commentaire ou d'un profil.

Le moteur applique la règle dans le code : `prospector.qualifier_finding` refuse
toute demande « particulier/candidat » dont la source n'est pas entrante
(`source_interdite`, rien n'est stocké) ; `collecter_csv` lève une erreur sur les
lignes famille/particulier ; `collecter_web` écarte ces entrées sans les stocker.

---

## 4. Données collectées (uniquement volontaires)

Prénom/nom si fournis · WhatsApp/email **uniquement s'ils sont volontaires** ·
quartier/ville · type de besoin (ménage / cuisine / garde d'enfants / aide à
domicile / autre) · fréquence (temps plein / partiel / occasionnel) et urgence
(urgent / planifié) · date souhaitée si communiquée · budget **uniquement s'il est
spontané** · langue (fr / darija / arabe) · canal préféré · consentement
recontact · consentement WhatsApp spécifique · source · horodatage · historique
des échanges.

**Jamais inventés** : budget, disponibilité, contrat, contraintes du foyer,
urgence, préférences religieuses/familiales/personnelles. L'extraction
(`detecter_besoin_b2c`) ne remplit que ce qui est écrit ; le reste reste vide ou
« inconnu ».

---

## 5. Consentement (Loi 09-08 + WhatsApp)

**Choix arrêté** — la règle « deux cases obligatoires distinctes, jamais
pré-cochées » est appliquée ainsi : les deux cases sont **obligatoirement
présentes, distinctes et jamais pré-cochées** sur chaque formulaire ; chacune
est **obligatoire pour son propre traitement** :

1. « J'accepte que Yallah Services me recontacte au sujet de ma demande. » —
   **case obligatoire à cocher** pour soumettre (demande comme candidature) :
   sans elle, impossible de répondre, la demande serait inexploitable ;
2. « J'accepte de recevoir des messages de Yallah Services sur WhatsApp. » —
   **option spécifique et facultative** (« option WhatsApp » des leviers) :
   non cochée = jamais de WhatsApp, mais la demande est traitée à l'identique
   par email ou téléphone.

*Pourquoi pas deux cases exigées pour soumettre ?* Un consentement WhatsApp
forcé ne serait ni « libre, spécifique et éclairé » (Loi 09-08), ni un opt-in
valable pour Meta, ni acceptable pour une candidature — et cela ferait perdre
des demandes. L'opt-in facultatif récolte un consentement WhatsApp solide et
défendable, sans jamais freiner la capture. La preuve distingue explicitement
« opt-in explicite » et « sans opt-in — WhatsApp non utilisé ».
- Un like, un commentaire, un appel manqué, une visite de page **ne valent pas
  consentement**.
- La **preuve de consentement** est conservée avec la demande : date, heure,
  canal, formulation affichée, IP si disponible, version du formulaire
  (`consent_preuve` dans l'intake, recopiée sur la fiche).
- Tout message comporte une option de retrait (« STOP : je ne vous recontacte
  pas ») ; un STOP est immédiat : blocage + inscription au registre des refus +
  trace horodatée.
- WhatsApp marketing : opt-in explicite + templates approuvés par Meta.

---

## 6. Besoin Client Score (0–100)

| Critère | Points |
|---|---|
| Besoin exprimé (type de prestation identifié) | 30 |
| Zone de service (Casablanca / bassins proches / quartier) | 20 |
| Canal valide (WhatsApp/mobile + email) | 15 |
| Urgence ou échéance (urgente / cette semaine / planifiée) | 10 |
| Compatibilité avec les services Yallah | 15 |
| Complétude (nom, ville, besoin, contact) | 10 |

**Classes :**
- **A — prioritaire** : besoin clair, zone desservie, contact valide, urgent ou planifié proche ;
- **B — à qualifier** : besoin partiel, informations manquantes ;
- **C — faible** : demande vague, hors zone, sans canal valide ;
- **Exclu** : spam, doublon, demande non liée, contact bloqué, demande de retrait
  (STOP), informations insuffisantes.

Chaque point est explicable (`score_detail`), aucune pénalité opaque. Le
Prospect Fit Score B2B (professionnels) reste inchangé pour la FONCTIONNALITÉ 2.

## 7. Détection de besoin (exemples traités)

« Je cherche une femme de ménage pour chez moi » → MEN · « aide-cuisinière pour
un événement » → CUI · « garder mes enfants » → NOU · « aide à domicile pour ma
mère » → AGE · « besoin urgent de ménage cette semaine » → MEN + urgence
urgente · « kheddamat dar » (darija) → MEN · « cherche cuisinière » → CUI.

La détection extrait : type de prestation, fréquence, zone, urgence, contraintes
**volontairement communiquées**, langue, canal. Elle n'invente rien (voir § 4).

## 8. Réponse de prise en charge (1er message)

Préparée automatiquement, envoyée **uniquement si les 4 conditions sont réunies** :

1. la personne a contacté Yallah Services **elle-même** ;
2. elle a fourni un numéro de téléphone ou un email ;
3. elle a **consenti à être recontactée** (preuve datée conservée) ;
4. le message répond à sa demande.

Contenu : confirmation de réception, **2 à 4 questions de qualification** maximum
(type d'aide, quartier, date, créneau), proposition de créneau de rappel —
**aucun prix, délai, garantie ou disponibilité inventé** — et option de retrait
claire (STOP). Trois langues : français, darija, arabe.

> `YALLAH_AUTO_REPLY=0` (défaut) : la réponse est **préparée** dans la file
> d'envoi, jamais partie seule. À `1`, la réponse de prise en charge (et elle
> seule) peut partir automatiquement quand les 4 conditions sont vérifiées.

---

## Recherche autonome toutes les 5 heures

Le serveur vérifie chaque minute si le prochain cycle est dû. La recherche B2B
repart au plus tôt **5 heures après le précédent**, même après un redémarrage
(horodatage conservé dans la table des paramètres). Les requêtes tournent entre
Casablanca, Rabat, Marrakech, Tanger, Agadir et Fès, et couvrent hôtels, riads,
restaurants, traiteurs, conciergeries, résidences, crèches/écoles, structures
seniors et gestion immobilière.

Le plafond YALLAH_RESEARCH_MAX_PER_DAY est un **budget journalier partagé et
persisté** (50 résultats examinés par défaut, pas 50 à chaque cycle). Le moteur
fait tourner au maximum YALLAH_RESEARCH_QUERIES_PER_CYCLE requêtes par passage.
La recherche reste inactive tant que YALLAH_RESEARCH_ENABLED=1 et
YALLAH_RESEARCH_API_URL ne sont pas configurés. Si YALLAH_RESEARCH_API_KEY est
défini, il est transmis à l'endpoint configuré comme Bearer token. Le digest
reste quotidien et indépendant de la fréquence de recherche.

Cette planification ne lance **aucun message commercial** : elle découvre,
vérifie, dédoublonne, score et prépare les fiches. Les particuliers et candidats
restent exclus de la prospection froide.

## 9. Rapport quotidien des demandes

Envoyé au propriétaire (canaux digest : email / WhatsApp / tableau de bord),
jamais aux prospects. Format WhatsApp :

```
📋 Demandes clients du jour — Yallah Services
Résumé : 5 nouvelles demandes · 2 classées A · 3 à qualifier
1. Mme Karima — Maârif — Score 92/100
Besoin : ménage
Urgence : urgente
Canal : whatsapp
Action recommandée : répondre sur WhatsApp
Lien vers la fiche : …
Actions recommandées :
1) Les appeler
2) Répondre sur WhatsApp
3) Envoyer un email
4) Programmer un rendez-vous de qualification
```

Comptes : nouvelles demandes · qualifiées A · à qualifier · doublons détectés ·
STOP/retraits · invalides rejetés · en attente · messages prêts · envoyés ·
bloqués. Le top détaille prénom/nom, quartier, besoin, urgence, score, canal,
message recommandé, source, statut. **Jamais de coordonnées complètes** dans le
rapport (pas de numéro, pas d'email).

---

## 10. Workflow et FONCTIONNALITÉ 2 (B2B, pros uniquement)

```
Demande entrante → analyse IA (besoin, quartier, urgence) → Besoin Client Score
→ réponse de prise en charge préparée → alerte propriétaire → validation humaine
→ CRM (prospect → qualifié → RDV → besoin confirmé)
```

Pour les **professionnels** uniquement, la veille proactive reste possible :
formulaires entrants, CSV de veille (coordonnées pro publiques sourcées),
API de recherche autorisée (robots.txt, ToS, plafonds). Un prospect qualifié reçoit
au maximum **1 message initial + 3 relances** (J+3 / J+7 / J+14), jamais 2
messages le même jour, plafond **15 envois/jour** (anti-spam).

---

## 11. Utilisation quotidienne

### Le matin (3 minutes)

1. Ouvrir **Prospection autonome** (`/prospector.js` dans l'app) ;
2. Lire le rapport « Demandes clients du jour » ;
3. **Valider** les demandes A (création du contact CRM + file d'envoi) ;
4. **Répondre / appeler** selon l'action recommandée — ou *Programmer* un créneau ;
5. Un STOP ou un refus ? **Bloquer** : immédiat et définitif.

### Commandes CLI

```bash
python3 manage.py prospector-run            # un cycle de capture/qualification
python3 manage.py prospector-digest         # afficher le rapport du jour
python3 manage.py prospector-import f.csv   # import CSV (PROFESSIONNELS uniquement)
python3 manage.py prospector-search "..."   # recherche web autorisée (pros)
```

### Auto-pilot (Phase 3, désactivé par défaut)

Prépare les envois en autonomie **sans jamais envoyer** : Auto-pilot OFF par
défaut, activation admin + preuve écrite, plafonds, consentement par canal,
kill switch. Tout envoi réel exige une validation UI explicite.

---

## 12. Configuration (`.env.example`)

| Variable | Rôle |
|---|---|
| `YALLAH_RESEARCH_ENABLED` / `YALLAH_RESEARCH_API_URL` / `YALLAH_RESEARCH_API_KEY` | API de recherche autorisée (pros) |\n| `YALLAH_RESEARCH_INTERVAL_HOURS` / `YALLAH_RESEARCH_QUERIES_PER_CYCLE` / `YALLAH_RESEARCH_MAX_PER_DAY` | Intervalle 5 h, rotation des requêtes et budget journalier partagé |
| `YALLAH_DIGEST_TO` / `YALLAH_DIGEST_WHATSAPP` / `YALLAH_DIGEST_AUTO` / `YALLAH_DIGEST_HOUR` | rapport quotidien propriétaire |
| `YALLAH_ENABLE_LIVE` | maître d'ouverture des envois réels (0 par défaut) |
| `YALLAH_AUTO_REPLY` | réponse automatique au 1er message B2C (0 par défaut = préparation seule) |
| `YALLAH_PUBLIC_URL` | lien vers les fiches dans le rapport |

## 13. Ce que l'outil ne fait pas (et ne fera pas)

- aucun envoi automatique de prospection ;
- aucune collecte de particuliers hors demande volontaire ;
- aucun prix, délai, garantie, disponibilité ou référence inventés ;
- aucun frais aux candidats (art. 480 du Code pénal) ;
- aucune relance après STOP ou refus ;
- aucune donnée sensible (pièce d'identité, santé) dans les formulaires.
