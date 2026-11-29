# Connecteur Meta Lead Ads — mise en service contrôlée

## Ce que le code fait
- Reçoit les notifications Page Meta sur le champ webhook `leadgen`.
- Vérifie la signature HMAC Meta avant d'accepter un événement.
- Met chaque identifiant de lead dans une file SQLite persistante et idempotente.
- Un worker récupère le détail du lead avec Graph API, mappe les champs du formulaire et crée une demande B2C dans Acquisition autonome.
- Les champs de consentement sont traités séparément : un consentement général ne devient jamais un opt-in WhatsApp.
- Aucun message n'est envoyé au prospect. Le dossier et un message de réponse préparé restent soumis aux contrôles existants.

## Prérequis Meta
1. Créer / sélectionner une application dans Meta for Developers et ajouter le produit Webhooks.
2. Associer l'application à la Page Facebook qui porte les formulaires Lead Ads. Les leads des publicités Instagram sont rattachés à cette Page.
3. Configurer l'objet Webhooks `Page`, champ `leadgen`, avec l'URL HTTPS `https://VOTRE-HOTE/webhooks/meta`.
4. Utiliser `META_WEBHOOK_VERIFY_TOKEN` comme jeton de vérification du callback et `META_APP_SECRET` comme secret de signature de l'application.
5. Installer l'application sur la Page et abonner la Page au champ `leadgen`.
6. Obtenir un Page Access Token autorisé par un administrateur ayant les droits requis sur la Page et le compte publicitaire.
7. Soumettre l'application à App Review pour les permissions Lead Ads requises, notamment `leads_retrieval` et `pages_manage_ads`, puis terminer la vérification Business demandée par Meta.
8. Vérifier l'accès aux leads dans Leads Access Manager. Les permissions API ne remplacent pas les droits d'accès aux leads de la Page.

## Variables à saisir dans le coffre de secrets de l'hébergeur
- `META_APP_SECRET` : secret de l'application Meta.
- `META_WEBHOOK_VERIFY_TOKEN` : chaîne aléatoire dédiée à la vérification du callback.
- `META_ACCESS_TOKEN` : Page Access Token longue durée, jamais dans Git ni dans une conversation.
- `META_PAGE_ID` : identifiant de la Page Facebook.
- `META_GRAPH_VERSION` : version Graph API supportée par l'application.
- `META_LEADS_APPROVED=1` : à activer uniquement après approbation et test de lecture des leads.
- `SOCIAL_META_MAX_CALLS_PER_HOUR` : plafond interne prudent, inférieur ou égal aux limites du fournisseur.

## Déploiement et test
1. Déployer cette branche en Preview / environnement de test.
2. Configurer les secrets dans cet environnement uniquement.
3. Tester la vérification GET du webhook depuis le tableau de bord Meta.
4. Envoyer un lead de test via l'outil de test Lead Ads.
5. Vérifier dans la file `meta_lead_queue` que l'événement est reçu une seule fois, puis que son statut devient `done`.
6. Vérifier dans Acquisition autonome la demande créée, la source `campagne_formulaire`, les champs, le score, le consentement et l'absence de tout envoi.
7. Rejouer le même webhook : aucun doublon ne doit être créé.
8. Ne passer les secrets et l'approbation en Production qu'après ces preuves.

## Limites
- Le worker s'exécute dans le processus serveur persistant. Il ne faut pas considérer une fonction serverless éphémère comme un worker 24/7.
- Les DMs Facebook / Instagram et les statistiques publicitaires ne font pas partie de ce connecteur Lead Ads.
- Les événements restent en attente tant que `META_LEADS_APPROVED` n'est pas exactement égal à `1`.
- Après huit échecs, un événement passe en file morte (`dead`) pour examen ; aucune rotation de compte ou de jeton n'est utilisée pour contourner les limites.
