# Entwickeln und testen

Für die Entwicklung brauchst du Git, Python ab 3.11 und eine laufende Docker Engine mit Compose ab 2.30. Docker muss den Bridge-Modus `isolated` unterstützen. Halte die Ports 3000, 8000, 8080 und 8025 frei und führe die folgenden Befehle im Projektverzeichnis aus. Der erste Build benötigt eine Internetverbindung.

## Lokale Installation

Erzeuge zunächst die lokale Konfiguration und die zufälligen Zugangsdaten. Verwende in dieser Umgebung ausschließlich synthetische Daten.

```sh
python3 scripts/bootstrap_local.py
```

Wenn du das Projekt auf diesem Rechner bereits in einem anderen Verzeichnis eingerichtet hast, ergänze vor dem ersten Start der neuen Kopie eine Zeile wie `COMPOSE_PROJECT_NAME=verein-demo` in `.local/compose.env`. Ein eigener Projektname hält die Docker-Volumes der beiden Installationen getrennt. Da beide dieselben Ports verwenden, musst du die bisherige Umgebung vorher stoppen.

Sobald die Container bereit sind, gleicht `update_local_keycloak.py` die Anmeldeeinstellungen ab. Richte anschließend den Testverein ein und prüfe, ob die Anmeldung mit allen fünf Testkonten funktioniert.

```sh
./scripts/local.sh up -d --build --wait
python3 scripts/update_local_keycloak.py
./scripts/local.sh exec -T backend python -m app.seed_local
python3 scripts/smoke_keycloak.py
```

Öffne [die App](http://localhost:3000). Die zufälligen Passwörter stehen in `.local/access.json` unter `users → Benutzername → password`. Teste mit `admin` die Administration, mit `treasurer` Finanzfunktionen und mit `member` die Sicht eines Mitglieds. Weitere Konten sind `secretary` und `outsider`. Die [Keycloak-Verwaltung](http://localhost:8080) verwendet `local-admin` und `keycloak_admin_password`.

### Demobelege einrichten

Melde dich als `admin` an und [aktiviere den unveränderten Standardprozess](PROZESSVERWALTUNG.md#standardprozess-aktivieren). Erst nach dieser Bestätigung kann die App Rechnungen anlegen. Führe anschließend beide Befehle aus.

```sh
./scripts/local.sh exec -T backend python -m app.seed_local
./scripts/local.sh exec -T backend python -m app.seed_document_demo
```

Der erste Befehl ergänzt die drei Demorechnungen. Du kannst ihn wiederholen, ohne die Beträge doppelt zu buchen. Der zweite richtet einen fiktiven Rechnungssteller ein, sofern noch keiner hinterlegt ist. Die Belegtests verwenden ausschließlich dieses Musterprofil und die Standardeinstellungen für Ausgangsrechnungen. Ein eigener Briefkopf oder ein aktives Rechnungspostfach verhindert den Testlauf.

In der Demo gibt der einzige Kassier (`treasurer`) das Budget frei. Die zweite Freigabe übernimmt `admin` als Mitglied der gewählten Leitung. Falls du die Demo mit einer früheren Version eingerichtet hast, prüfe, ob „Lokaler Testverein“ als gewählte Einheit gekennzeichnet ist.

### Zuordnungsregeln ausprobieren

Mit aktiviertem Standardprozess und ohne aktives Rechnungspostfach erzeugt `./scripts/local.sh exec -T backend python -m app.seed_rule_demo` drei geprüfte XML-Eingangsrechnungen und zwei Regeln für die Testbudgets 2026. Die Vorgänge belegen zusammen 7,14 EUR in den Testbudgets. Der Aufruf lässt sich ohne doppelte Buchungen wiederholen. DEMO-REGEL-001 dient zum Anlegen einer Regel, DEMO-REGEL-002 zum Test einer vergebenen Käuferreferenz und DEMO-REGEL-003 zum Bearbeiten einer inaktiven Regel.

### Lokale Dienste

Die [API-Dokumentation](http://localhost:8000/api/v1/docs) und [Mailpit](http://localhost:8025) sind lokal erreichbar. Mailpit fängt Testmails auf. Mit `app.seed_budget_monitoring` und `app.seed_mailbox_demo` kannst du nach demselben Muster weitere Beispiele anlegen.

```sh
./scripts/local.sh ps
./scripts/local.sh logs --tail=100 backend frontend ocr
./scripts/local.sh stop
./scripts/local.sh start
```

Wenn du den Versanddialog ohne externes Postfach testen möchtest, ergänze `LOCAL_MAILPIT_DELIVERY=true` in `.local/compose.env` und starte das Backend mit `./scripts/local.sh up -d --wait backend` neu. Die Schaltfläche **An Mailpit senden** kennzeichnet den lokalen Testversand. Prüfe die Nachricht in [Mailpit](http://localhost:8025). Für die folgenden Tests ohne Postfach entfernst du die Zeile wieder und führst denselben Startbefehl aus.

Die Verbindungsdaten in `.local/` gehören zu den Daten in den benannten Docker-Volumes. Bewahre beides gemeinsam auf. Mit `stop` kannst du die Demo unterbrechen, während `down -v` die Volumes löscht. Die Demo ist ausschließlich für den lokalen Zugriff vorgesehen.

## Änderungen prüfen

Die Tests für **Installer und Export** laufen ohne Container. Sie benötigen OpenSSL und freie lokale Netzwerkports, um HTTPS-Verbindungen mit einem Testzertifikat aufzubauen.

```sh
python3 -m unittest discover -s scripts/tests -p 'test_*.py'
python3 scripts/check_publication.py --release
```

Baue das **Backend** nach jeder Änderung neu, damit der Container den aktuellen Code ausführt. Da die Unit-Tests mit SQLite arbeiten, solltest du Änderungen an der Datenhaltung zusätzlich mit PostgreSQL in der lokalen Demo prüfen.

```sh
./scripts/local.sh up -d --build --wait backend
./scripts/check_local.sh
python3 scripts/test_postgres_integrity.py
```

Für das **Frontend** eignen sich Node.js 24 ab Version 24.15 oder Node.js 26 mit npm. Wenn du den Entwicklungsserver direkt auf dem Rechner starten möchtest, gib zunächst mit `./scripts/local.sh stop frontend` den Port frei. Nach der Installation der Abhängigkeiten kannst du ihn mit `npm --prefix frontend run dev` starten.

```sh
npm --prefix frontend ci
npm --prefix frontend run check
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend audit --include=dev --audit-level=low
```

**Durchgängige Tests** mit lokalen Konten erzeugen Belege und Nachrichten. Der temporäre Passwort-Grant wird auch beim Verlassen des Blocks zurückgesetzt.

```sh
(
  set -eu
  trap 'python3 scripts/update_local_keycloak.py' EXIT
  python3 scripts/update_local_keycloak.py --test-password-grant
  python3 scripts/smoke_local.py
  python3 scripts/smoke_incoming.py
  python3 scripts/smoke_outgoing.py
)
```

Für die isolierte Serverprobe baust du zunächst die lokalen Images und startest anschließend `python3 scripts/tests/integration_installer.py`. Der Test benötigt freie Loopback-Ports 18080/18443. Er prüft TLS mit einer Test-CA, Anmeldung am internen Dienst, Sicherung und Rückkehr nach einer fehlgeschlagenen Migration. Er ersetzt keine Prüfung mit öffentlichem DNS oder realen Anbietern.

[Architektur](ARCHITEKTUR.md) · [Datenbanktests](DATENBANKBETRIEB.md) · [Dokumenttests](DOKUMENTVERARBEITUNG.md#reproduzierbare-prüfung) · [Beiträge](../CONTRIBUTING.md) · [Release bauen](RELEASES.md)
