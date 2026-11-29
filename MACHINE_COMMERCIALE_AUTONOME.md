# Yallah Services — Plan de transformation en machine commerciale autonome

## Objectif opérationnel

Réduire le travail manuel en automatisant la détection, la capture volontaire, la qualification, la déduplication, la préparation des réponses, les alertes, les tâches CRM, les relances autorisées et la mesure des résultats. Le système doit rester auditable, réversible et soumis aux limites des fournisseurs.

## État constaté dans le dépôt au 29 novembre 2026

### Socle déjà présent
- Capture B2C via les formulaires du site et traitement des événements entrants WhatsApp / email selon les webhooks existants.
- Analyse FR / darija / arabe, extraction sans invention, score B2C et détection des demandes STOP.
- Recherche publique B2B, preuve de source, score professionnel et dédoublonnage.
- Cycle de recherche B2B toutes les cinq heures, avec budget journalier persistant.
- Double pipeline, tâches, conversations, consentements, blocages, journal d'audit, relances planifiées et tableau de bord.
- Email et WhatsApp Business Cloud API pour les fonctions déjà prises en charge ; digest quotidien et sauvegardes programmées.
- Auto-pilot désactivé par défaut, limité aux fiches A et aux permissions vérifiées.

### Écarts à traiter
- Les connecteurs officiels Lead Ads Meta, TikTok Leads et LinkedIn Lead Sync ne sont pas encore implémentés.
- Le module de quotas sociaux ajouté dans la PR #28 constitue le socle de mesure, backoff et file d'événements ; il ne télécharge pas encore les leads.
- Les messages privés Facebook / Instagram / TikTok / LinkedIn sont des API distinctes des Lead Forms. Ils nécessitent des autorisations, fenêtres de conversation et politiques propres ; ils ne sont pas inclus dans le connecteur de leads.
- `YALLAH_AUTO_REPLY` figure dans l'exemple d'environnement, mais le dépôt doit encore relier ce réglage à un vrai worker de réponses automatiques et à une politique par canal.
- Les alertes immédiates de niveau A, les statistiques publicitaires et l'attribution ROI par campagne/source doivent être consolidées avec des événements et dépenses réels.
- La disponibilité 24/7 dépend d'un hébergement avec processus/worker persistant. Un processus daemon dans une fonction serverless ne garantit pas une exécution continue.

## Architecture cible par étapes

### Phase 1 — Fondations de sécurité et d'observabilité
- [x] Quotas sociaux persistants, regroupement Meta, backoff 429, idempotence d'événements.
- [x] Statut d'intégration réservé à l'administrateur, sans exposition des secrets.
- [ ] Vérifier la CI et le déploiement Preview du changement.
- [ ] Ajouter un registre central des permissions, expiration des tokens, statut des webhooks et dernier succès/échec.

### Phase 2 — Capture officielle des leads sociaux
- [ ] Meta Lead Ads Facebook / Instagram : formulaires, leads, campagne, consentement et identifiant d'événement.
- [ ] TikTok Business Leads API : tâches de téléchargement / abonnements lorsque le compte et les rôles le permettent.
- [ ] LinkedIn Lead Sync : uniquement après admission au programme et autorisations dédiées.
- [ ] Webhooks signés, déduplication par identifiant fournisseur, rejeu idempotent et stockage de la preuve de consentement.
- [ ] Tests avec leads de test de chaque fournisseur avant activation.

### Phase 3 — Réception omnicanale
- [ ] Raccorder les messages entrants des comptes professionnels uniquement si les API les autorisent.
- [ ] Distinguer réponse de service à une conversation initiée par l'utilisateur et prospection/marketing ultérieur.
- [ ] Ne jamais déduire un consentement WhatsApp à partir d'un numéro public ou d'un profil social.
- [ ] Transformer commentaires et réactions en signaux non contactables, sans extraction de profil ni de coordonnées.

### Phase 4 — Réponses et relances autorisées
- [ ] Worker de réponse initiale par canal, langue et type de demande.
- [ ] Revalidation des permissions immédiatement avant chaque envoi.
- [ ] Séquence configurable J+3 / J+7 / J+14, arrêt après trois relances, réponse, STOP, plainte ou permission expirée.
- [ ] Respect des fenêtres et modèles approuvés du fournisseur.
- [ ] Coupe-circuit global et par canal, avec journal complet et simulation par défaut.

### Phase 5 — CRM et pilotage commercial
- [ ] Unifier les événements de tous les canaux et les pipelines B2C/B2B.
- [ ] Alertes immédiates niveau A, digest quotidien et tâches recommandées.
- [ ] Synchroniser les rendez-vous, propositions, missions, pertes, incidents et retours.
- [ ] ROI en MAD par source/campagne/quartier/type de besoin, calculé uniquement à partir des coûts, encaissements et temps opérateur réellement saisis.
- [ ] Détecter les sources rentables sans confondre corrélation et attribution causale.

### Phase 6 — Exploitation 24/7
- [ ] Hébergement always-on avec worker séparé ou ordonnanceur externe fiable.
- [ ] Supervision de santé, reprise après redémarrage, verrou distribué, sauvegardes et restauration testée.
- [ ] Files persistantes, tentatives bornées, backoff, dead-letter queue et alertes d'incident.
- [ ] Tests de charge, restauration, perte de token, panne fournisseur et arrêt d'urgence.

## Règles qui ne peuvent pas être désactivées par l'administrateur

1. Un plafond interne peut être réduit ou augmenté, mais jamais au-delà d'une limite officielle renvoyée par le fournisseur ni au-delà des règles du canal.
2. Un 429 déclenche une pause et un backoff ; aucune rotation de clé ou de compte pour contourner la limite.
3. Un numéro public n'est pas un opt-in WhatsApp. Les messages marketing WhatsApp exigent le consentement requis et des modèles approuvés lorsque le fournisseur les impose.
4. Une demande B2C entrante permet de traiter la demande ; elle ne vaut pas consentement illimité à toute campagne marketing sur tous les canaux.
5. Un prospect B2B trouvé publiquement n'est pas automatiquement autorisé à recevoir des relances automatiques sur tous les canaux. L'Auto-pilot doit revalider la base légale, le canal, la source, le consentement applicable et les retraits.
6. STOP, retrait, plainte, blocage, permission révoquée ou doute de conformité suspendent immédiatement les communications concernées.
7. Aucun scraping de profils, followers, commentaires, groupes ou coordonnées privées ; aucune automatisation de DM non sollicités.
8. Les tokens sont stockés dans un gestionnaire de secrets chiffré, jamais en clair dans Git, les logs, SQLite ou le navigateur.

## Dépendances externes indispensables

Les connecteurs sociaux ne peuvent pas être activés uniquement par du code. Il faut, selon le réseau : application développeur, vérification entreprise, App Review, produit API approuvé, scopes exacts, rôle administrateur sur la Page / le compte publicitaire, jeton valide et URL webhook HTTPS.

- Meta : les leads Instagram Lead Ads sont rattachés à la Page Facebook et utilisent les mécanismes Lead Ads / Graph API. L'accès aux leads nécessite notamment les permissions de récupération de leads et l'examen de l'application.
- TikTok : l'API Leads for Business prend en charge les tâches de téléchargement et les abonnements ; l'accès dépend du compte Business Center et des rôles.
- LinkedIn : Lead Sync est un programme séparé de l'accès publicitaire standard ; l'accès doit être demandé et les permissions dédiées accordées. Les anciens formulaires de Page LinkedIn ne doivent pas être supposés disponibles pour de nouvelles intégrations.

## Critères de mise en production

Aucune activation réelle tant que les tests ne prouvent pas :
- signatures webhook, authentification et RBAC ;
- consentement et retrait par canal ;
- déduplication et idempotence après répétition d'événement ;
- quotas, 429, 401/403, token expiré et backoff ;
- annulation des relances sur réponse / STOP ;
- absence d'envoi vers les candidats, les particuliers non consentants et les contacts bloqués ;
- restauration de sauvegarde et reprise des workers ;
- traçabilité source → lead → action → réponse → rendez-vous → mission → revenu.

**État de cette feuille de route :** document de pilotage. Les cases ne sont cochées qu'après preuve dans le code, tests et environnement de déploiement.
