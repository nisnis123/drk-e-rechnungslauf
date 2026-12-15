# Weboberfläche

Die Oberfläche basiert auf Nuxt und Vue. Sie benötigt Node.js 24 ab Version 24.15 oder Node.js 26. [Entwicklungsumgebung und Tests](../docs/ENTWICKLUNG.md) beschreiben den Start mit Backend und Keycloak.

Wenn Port 3000 frei ist, kannst du im Verzeichnis `frontend/` mit `npm ci` die Abhängigkeiten installieren und mit `npm run dev` den Entwicklungsserver starten. `NUXT_API_INTERNAL_URL` bestimmt das serverseitige API-Ziel. Zugangsdaten gehören nie in die öffentliche Laufzeitkonfiguration.

Wenn du Abhängigkeiten aktualisierst, prüfe auch die Overrides in `package.json` und die [lokale Rollup-Anpassung](vendor/rollup-node-resolve/README.md). `.npmrc` und `vendor/` sind für die Installation im Docker-Build erforderlich. Die Versionsanzeige unter **Hilfe & Abläufe** übernimmt bei einem Release die Paketversion.
