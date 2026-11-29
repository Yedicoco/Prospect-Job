# Dossier de préparation — Meta Lead Ads App Review

Ce document prépare la demande Meta. Il ne signifie ni que l'application est approuvée, ni que les permissions sont accordées.

## 1. Cas d'utilisation à ajouter dans Meta

Dans Meta for Developers, sélectionner le cas d'utilisation **« Capturer et gérer les prospects publicitaires avec l'API Marketing »** (Marketing API Leads Capture) pour l'application **Yallah Media**.

Le tableau de bord observé le 29 novembre 2026 affiche encore « Facebook Login for Business » dans les cas d'utilisation configurés et propose « Capturer et gérer les prospects publicitaires avec l'API Marketing » dans les cas à ajouter. Vérifier que ce cas est effectivement ajouté avant de demander les permissions.

## 2. Finalité réelle à déclarer

Yallah Services utilise sa propre Page Facebook pour recevoir les demandes volontaires de familles intéressées par des prestations d'aide à domicile au Maroc. Le connecteur transfère ces demandes de formulaires Lead Ads vers le CRM privé Yallah Services afin de les qualifier et d'y répondre au sujet de la demande formulée.

L'application n'est pas conçue pour extraire des profils, collecter des abonnés, aspirer des données publiques ou contacter des personnes qui n'ont pas soumis de formulaire. Elle n'envoie aucun message Facebook, Instagram, WhatsApp ou email à partir du connecteur Lead Ads.

## 3. Permissions à examiner

Le code de cette branche récupère actuellement les champs du lead ainsi que `ad_id` et `adgroup_id`. Le périmètre documentaire à vérifier avec le cas d'utilisation Meta est donc :

- `leads_retrieval` : lire les données des formulaires Lead Ads.
- `pages_manage_ads` : accès requis par Meta pour la récupération des leads.
- `pages_manage_metadata` : abonnement de la Page au webhook `leadgen`.
- `pages_show_list` et `pages_read_engagement` : accès à la Page et aux données Page nécessaires au parcours d'intégration.
- `ads_management` : nécessaire si l'application conserve la lecture des champs liés à la publicité (`ad_id`, `adgroup_id`).

Ne demander que les permissions effectivement utilisées par la version soumise. Si les métadonnées publicitaires ne sont pas indispensables, réduire les champs demandés par le code avant de demander `ads_management`. Ne jamais déclarer une permission comme approuvée sur la seule base de sa présence dans le formulaire.

Référence officielle : https://developers.facebook.com/docs/marketing-api/guides/lead-ads/retrieving/

## 4. Texte de justification prêt à adapter (anglais)

### App purpose

"Yallah Media is an internal integration used by Yallah Services to retrieve leads submitted voluntarily through lead forms on its own Facebook Page. The integration transfers the submitted request to Yallah Services' private CRM so the team can review and respond to the specific home-assistance service request. We do not scrape profiles, collect followers, or use lead data for unrelated advertising."

### Why leads_retrieval is needed

"We request leads_retrieval to retrieve the fields that a person voluntarily submits in a Yallah Services lead form, such as their name, contact details, city and requested service. The information is used only to process that request in our private CRM. The CRM records the source and the consent fields separately. No message is sent automatically by this integration."

### Why pages_manage_ads is needed

"We request pages_manage_ads because Meta requires this permission for our application to retrieve lead data associated with the Page's lead forms. The application only retrieves leads from the Page selected and configured by the Page administrator."

### Why pages_manage_metadata is needed

"We request pages_manage_metadata to subscribe the selected Facebook Page to the leadgen webhook, so our server is notified when a new lead is submitted. The webhook validates Meta's X-Hub-Signature-256 signature before accepting an event."

### Data handling

"Lead data is sent over HTTPS to the Yallah Services server and stored in the private CRM database. Access to the CRM requires authenticated access. Access tokens and the Meta app secret are stored as server-side environment secrets and are not sent to the browser or written to source control. The integration does not send messages. A general contact consent is not treated as WhatsApp opt-in."

Adapter ces textes au formulaire Meta exact et à la politique de confidentialité publiée avant soumission.

## 5. Parcours de démonstration à enregistrer

La vidéo doit montrer un parcours réel et reproductible avec un lead de test, pas une maquette :

1. Ouvrir l'application Yallah Media dans Meta for Developers et montrer le cas d'utilisation Lead Ads configuré.
2. Montrer la Page de test autorisée et le formulaire Lead Ads de test.
3. Soumettre un lead de test via l'outil officiel Meta Lead Ads Testing Tool.
4. Montrer la notification `leadgen` reçue par l'endpoint HTTPS `/webhooks/meta`.
5. Montrer que la signature HMAC est validée et que l'identifiant du lead est placé une seule fois dans la file.
6. Montrer la récupération Graph API du lead avec un Page Access Token transmis dans l'en-tête Authorization.
7. Montrer la demande B2C créée dans le CRM avec la source `campagne_formulaire`, les champs disponibles et les consentements distincts.
8. Montrer qu'aucun message sortant n'a été créé ou envoyé.

Ne pas enregistrer ni afficher les secrets, tokens, données réelles de clients ou coordonnées de tiers. Utiliser un environnement de test et des données fictives soumises par un testeur autorisé.

## 6. Préparation technique obligatoire

- Déployer le connecteur sur un endpoint HTTPS stable avec un processus Python et un worker persistants.
- Configurer dans le coffre de secrets de l'environnement de test : `META_APP_SECRET`, `META_WEBHOOK_VERIFY_TOKEN`, `META_ACCESS_TOKEN`, `META_PAGE_ID`, `META_GRAPH_VERSION`.
- Configurer le callback Meta : `https://<hôte-de-test>/webhooks/meta`, objet `Page`, champ `leadgen`.
- Installer l'application sur la Page de test et abonner la Page à `leadgen`.
- Vérifier les droits d'accès aux leads dans Leads Access Manager.
- Utiliser un compte de démonstration distinct et temporaire sur l'environnement de test ; ne jamais fournir le mot de passe administrateur de Production au reviewer.
- Le verrou applicatif `META_LEADS_APPROVED` doit rester à `0` en Production tant que Meta n'a pas approuvé l'accès et que le test final n'a pas été validé. Un test isolé en environnement de test ne constitue pas une approbation Meta.
- Après les tests, retirer les identifiants temporaires et révoquer les tokens de test inutiles.

## 7. Ce qui reste externe au code

- Ajouter le cas d'utilisation Lead Ads dans Meta.
- Vérifier le portefeuille business associé et satisfaire les étapes de vérification demandées par Meta.
- Obtenir les permissions avancées via App Review.
- Configurer les URLs publiques légales et de suppression de données réellement accessibles.
- Fournir à Meta les identifiants temporaires de l'environnement de test et la vidéo de démonstration.

La page de vérification Meta consultée le 29 novembre 2026 indique que le portefeuille « Yallah Services » associé à l'application est « Non vérifié ». Cette étape demeure un prérequis Meta à traiter ; ce dossier ne la contourne pas.
