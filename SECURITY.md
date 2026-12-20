# Sécurité

## Signaler une vulnérabilité

Merci de ne pas ouvrir d'issue publique pour une faille de sécurité.
Contactez le mainteneur via les advisories privés GitHub du dépôt
(Security → Report a vulnerability). Accusé de réception sous 7 jours.

## Bonnes pratiques de déploiement

- Définissez `APP_TOKEN` (et changez les valeurs par défaut) avant toute exposition publique.
- Servez l'application derrière un reverse proxy TLS.
- Gardez `QUICK_TOKEN` secret : il donne accès au résumé par simple URL.
- Ne commitez jamais `.env`, `data/` (base SQLite, cookies) ni de clés API.
