# Recette de validation et pilote — Prospect-Job

## Règle de sécurité
- [ ] Les routes d'acquisition `/api/autonome/dashboard` et `/api/autonome/fiche` répondent 401 sans authentification.
- [ ] Les rôles `lecture`, `recruteur` et `recrutement` reçoivent 403 sur ces routes.
- [ ] Les rôles `commercial` et `admin` peuvent accéder aux routes d'acquisition.
- [ ] Aucun message commercial réel n'est envoyé pendant la recette.
- [ ] Auto-pilot reste désactivé en environnement de recette et de pilote initial.

## Recette fonctionnelle B2C
- [ ] Une demande famille peut être déposée depuis le formulaire public.
- [ ] Le consentement au recontact est distinct du consentement WhatsApp.
- [ ] Une demande sans consentement WhatsApp ne peut pas être contactée par WhatsApp.
- [ ] Les doublons sont détectés sans fusionner des personnes différentes.
- [ ] STOP bloque les communications et annule les relances prévues.

## Recette fonctionnelle B2B
- [ ] Une fiche entreprise est créée avec source et éléments de preuve traçables.
- [ ] Les coordonnées et signaux de besoin sont vérifiables.
- [ ] Le score et la classification sont explicables.
- [ ] Les messages restent en brouillon tant qu'une validation humaine n'a pas été faite.
- [ ] Les exclusions et désinscriptions sont respectées.

## Exploitation et confidentialité
- [ ] Vérifier HTTPS, variables d'environnement et comptes/rôles réels.
- [ ] Vérifier où résident les données persistantes (SQLite ou PostgreSQL) et qu'elles survivent à un redéploiement.
- [ ] Vérifier une sauvegarde exploitable et un test de restauration.
- [ ] Vérifier les journaux, leur rétention et l'absence de données personnelles dans les logs.
- [ ] Vérifier les droits d'accès aux exports et aux fiches détaillées.
- [ ] Vérifier les mentions d'information, consentements, durée de conservation et procédure d'exercice des droits conformément aux obligations applicables au Maroc.

## Pilote terrain — conditions de départ
Ne démarrer qu'après réussite de la CI, validation des parcours réels, contrôle des rôles et preuve de persistance/sauvegarde.
- Durée initiale : 2 semaines, renouvelable après bilan.
- Périmètre : petit lot de prospects B2B vérifiés et demandes B2C entrantes uniquement.
- Aucun scraping interdit, aucune liste achetée, aucune prospection B2C froide.
- Pas d'envoi automatique : messages préparés puis envoyés manuellement après contrôle.

## Indicateurs à suivre
- Nombre de fiches créées et proportion avec source vérifiable.
- Taux de doublons et de fiches incomplètes.
- Demandes B2C entrantes qualifiées et délai de première réponse.
- Taux de réponse, rendez-vous et conversions B2B.
- Désinscriptions, plaintes, erreurs et incidents de confidentialité.
- Temps humain consacré par prospect qualifié.

## Décision GO / NO-GO
GO uniquement si les tests CI passent, les accès sont conformes, les données persistent et sont sauvegardées, et les parcours B2B/B2C sont validés sans envoi non autorisé. Tout incident d'accès, de consentement ou de perte de données entraîne un NO-GO et la suspension du pilote.
