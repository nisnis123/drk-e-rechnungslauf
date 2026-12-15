# Architektur und Änderungsgrenzen

Die Anwendung ist ein modularer Backend-Monolith mit eigener Weboberfläche und getrennten Prozessen für Hintergrundarbeit und Dokumentverarbeitung. Diese Aufteilung hält Rechnungen, Budgetbewegungen, Freigaben und Änderungsprotokolle in einer gemeinsamen Transaktion. Weitere Microservices oder eine zweite fachliche Datenbank würden ohne nachgewiesenen Bedarf den Betrieb und die Sicherstellung konsistenter Daten erschweren.

```mermaid
flowchart LR
  Browser --> Proxy[HTTPS-Proxy]
  Proxy --> Web[Nuxt-Weboberfläche]
  Proxy --> API[FastAPI]
  Proxy --> Login[Keycloak]
  API --> DB[(PostgreSQL)]
  Login --> IdentityDB[(Keycloak-Datenbank)]
  Workers[Postfach-, Versand-, Aufgaben- und Aufbewahrungsworker] --> DB
  API --> Docs[Isolierte Dokumentverarbeitung]
  Workers --> Docs
  Docs --> AI["Lokale KI (experimentell)"]
```

Im lokalen Entwicklungsbetrieb leitet der Nuxt-Server `/api/v1` zur API weiter. Im Installerbetrieb trennt der HTTPS-Proxy die Routen. Der Browser verwendet jeweils denselben öffentlichen Origin, also dieselbe Kombination aus Protokoll, Hostname und Port; API-Ziel und Provider-Geheimnisse gehören nicht in öffentlichen Frontend-Code.

## Codeaufteilung

| Pfad | Verantwortung |
| --- | --- |
| `frontend/pages`, `components` | Ansichten und wiederverwendbare Darstellung |
| `frontend/composables`, `services`, `utils` | Sitzung, API-Zugriff und reine Darstellungs-/Validierungshilfen |
| `backend/app/app.py` | `create_app()` für Middleware, Fehlerbehandlung, Healthchecks und App-Aufbau |
| `backend/app/routes.py` | Explizite Registrierung aller Fach-API-Router, unabhängig vom Startweg |
| `backend/api` | HTTP-Verträge, Eingabeprüfung und Aufruf fachlicher Abläufe |
| `backend/core` | Berechtigungen, Integrität, Buchungen, Dokumente, Anbieteradapter und Konfiguration |
| `backend/workflows` | Freigabepolitik, Prozessaktionen und transaktionale Benachrichtigungen |
| `backend/models`, `schema` | SQLAlchemy-Persistenz und API-Datenverträge |
| `backend/alembic` | Versionierte, nachvollziehbare Datenbankmigrationen |
| `backend/app/*worker.py` | Getrennte Hintergrundprozesse mit wiederholbaren Aufträgen |
| `ocr-service` | Ressourcenbegrenzte PDF/XML/OCR-Verarbeitung und Validatoren |
| `installer` | Prüfung, Konfiguration, Aufbau, Backup, Update und Wiederherstellung |
| `scripts` | Entwicklung, Integrationstests und Veröffentlichungspakete |

## Regeln für Änderungen

- Berechtigungen werden serverseitig geprüft. `core/access.py` liefert das gemeinsame Rollen- und Rechtevokabular; eine versteckte Schaltfläche ist kein Zugriffsschutz.
- Produktionsanmeldung verwendet widerrufbare serverseitige Sitzungen. Der Bearer-Testweg ist auf ausdrücklich aktivierte lokale Demos beschränkt. SCIM verwendet eigene eingeschränkte Zugänge.
- Finanzänderungen, Originaldateien, Freigaben, Journal und Audit müssen atomar bleiben. Sperren und Revisionsnummern verhindern stille Überschreibungen. Geldwerte bleiben Dezimalwerte.
- Versand wird in derselben Transaktion als Auftrag gespeichert. Externer Versand erfolgt anschließend im Worker. Ungewisse Versandversuche dürfen nicht blind wiederholt werden.
- PDF/XML/OCR und KI erhalten keine Datenbank- oder Anmeldegeheimnisse. Die Produktionsnetze begrenzen ausgehenden Verkehr; Limits für Laufzeit, Speicher und Eingaben bleiben Teil des Verarbeitungsvertrags.
- Bestehende signierte Prozessversionen sind unveränderlich. Alte Regelversionen und Migrationen bleiben nötig, solange vorhandene Rechnungen auf sie verweisen.
- Anbieterunterschiede gehören in Adapter. Keycloak-Verzeichnisabfragen bleiben für bestehende Synchronisation und Rollenempfänger erforderlich; Entra/SCIM nutzen die lokale Rollenabbildung.
- Die Texterkennung im Frontend läuft über das Eingangsformular und die geschützte API. Belegtexte dürfen nur innerhalb dieses zugriffsgeschützten Ablaufs verarbeitet werden.
- Betreiberwerte gehören in geschützte Konfiguration oder Datenbank. Keine organisationsspezifischen Namen, Hostnamen, Konten oder persönlichen Pfade im Code. Der öffentliche Herkunftshinweis und erforderliche Drittanbieter-Lizenzen bleiben davon getrennt.

## Datenbank und Tests

Listenabfragen sollen nur die angezeigten Felder laden. Originaldateien und vollständige Prüfberichte gehören in die geschützte Detailansicht. Lade zusammengehörige Daten möglichst in einer Abfrage und prüfe den Zugriff für jede Anfrage neu.

Die [Datenbankarchitektur](ARCHITEKTUR-DATENBANK.md) beschreibt das Zusammenspiel von Tabellen, JSONB und Originalbelegen. Wenn sich der Datenzugriff ändert, prüfe neben den [API-Verträgen](ENTWICKLUNG.md) auch parallele Schreibvorgänge und das Verhalten bei einem Rollback unter PostgreSQL.
