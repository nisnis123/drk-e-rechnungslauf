# Entwickeln und testen

Für die Entwicklung brauchst du Git, Python ab 3.11 und eine laufende Docker Engine mit Compose ab 2.30. Docker muss den Bridge-Modus `isolated` unterstützen. Halte die Ports 3000, 8000, 8080 und 8025 frei und führe die folgenden Befehle im Projektverzeichnis aus. Der erste Build benötigt eine Internetverbindung.

Backend, Worker und Dokumentdienst verwenden in ihren Images Python 3.15. Für Tests direkt auf dem Rechner verwende dieselbe Python-Version und je eine eigene virtuelle Umgebung für die beiden Lockdateien. Der Installer und die Skripte für den Paketbau funktionieren weiterhin ab Python 3.11.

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

Bei bestehenden Testumgebungen mit aktualisiertem Keycloak genügt für den Rollenabgleich `python3 scripts/update_local_keycloak.py --sync-permissions-only`. Der Befehl ordnet dem lokalen Dienstkonto `drk-user-sync` die Zielgruppe der Admin-API (`kc-admin-api`) zu und beschränkt die Rollen für den Abgleich auf `view-users`, `query-users` und `view-clients`. Der Anmeldeclient der App braucht diese Zielgruppe nicht.

Öffne [die App](http://localhost:3000). Die zufälligen Passwörter stehen in `.local/access.json` unter `users → Benutzername → password`. Teste mit `admin` die Administration, mit `treasurer` Finanzfunktionen und mit `member` die Sicht eines Mitglieds. Weitere Konten sind `secretary` und `outsider`. Die [Keycloak-Verwaltung](http://localhost:8080) verwendet `local-admin` und `keycloak_admin_password`.

### Demobelege einrichten

Melde dich als `admin` an und [aktiviere den unveränderten Standardprozess](PROZESSVERWALTUNG.md#ablauf-ansehen-und-ändern). Erst nach dieser Bestätigung kann die App Rechnungen anlegen. Führe anschließend beide Befehle aus.

```sh
./scripts/local.sh exec -T backend python -m app.seed_local
./scripts/local.sh exec -T backend python -m app.seed_document_demo
```

Der erste Befehl ergänzt die drei Demorechnungen. Du kannst ihn wiederholen, ohne die Beträge doppelt zu buchen. Der zweite richtet einen fiktiven Rechnungssteller ein, sofern noch keiner hinterlegt ist. Die Belegtests verwenden ausschließlich dieses Musterprofil und die Standardeinstellungen für Ausgangsrechnungen. Ein eigener Briefkopf oder ein aktives Rechnungspostfach verhindert den Testlauf.

In der Demo gibt der einzige Kassier (`treasurer`) das Budget frei. Die zweite Freigabe übernimmt `admin` als Mitglied der gewählten Leitung. Falls du die Demo mit einer früheren Version eingerichtet hast, prüfe, ob „Lokaler Testverein“ als gewählte Einheit gekennzeichnet ist.

### Mappen im Posteingang testen

Die [acht lokalen Mappenbeispiele](http://localhost:3000/testfaelle/mappen) verwenden denselben Dialog wie der Posteingang mit fiktiven Dateien. Die Simulation ist ausschließlich im lokalen Build mit `LOCAL_INTAKE_CASES=1` enthalten, braucht keine Anmeldung und speichert keine Zuordnungen. Die Dateivorschau zeigt dort nur Beispieldaten.

Mit `./scripts/local.sh exec -T backend python -m app.seed_attachment_demo` legst du neun Testmails zusätzlich in der lokalen Demo-Datenbank an. Der Dokumentdienst muss laufen. Der Befehl erzeugt eigene PDFs und Rechnungs-XML, verschickt keine Nachrichten und lässt vorhandene Testfälle unverändert. Melde dich als `secretary` an und öffne im [Posteingang](http://localhost:3000/posteingang) einen Anhang der gewünschten Nachricht mit **Bearbeiten**. Hier speichert **Übernehmen** die Zuordnung tatsächlich.

- **MAPPE-01** enthält eine Zahlungserinnerung und ein PDF mit gültiger Rechnungs-XML und PDF/A-Mangel. Die Anlage ist vorausgewählt, der Prüfhinweis bleibt sichtbar.
- **MAPPE-02 bis MAPPE-07** decken zwei E-Rechnungen, einfache PDFs, inhaltsgleiche Originale, eine einzelne Beilage, eine wiederholbare technische Prüfung und mehrere Beilagen ab.
- Bei [MAPPE-08](http://localhost:3000/testfaelle/mappen?fall=8) bleiben drei ZUGFeRD-Rechnungen eigenständig. Ordne Lieferschein und Auftrag der Mappe A, den Stundenzettel der Mappe B und den Leistungsnachweis der Mappe C zu. Erwartet werden drei Vorgänge mit insgesamt vier Anlagen. Ziehe eine Anlage auf das Feld für einen eigenen Vorgang und anschließend wieder in ihre Mappe zurück.
- **MAPPE-09** enthält ein ZUGFeRD-PDF mit PDF/A-Hinweis und dieselbe Rechnung als XRechnung ohne Käuferreferenz. Im Posteingang erscheint nur das PDF als Hauptbeleg. Öffne es mit **Bearbeiten**. Die XML steht direkt als Beilage bereit, ohne Zuordnungsdialog oder Dublettenwarnung.

### Bankimport ausprobieren

Nach Aktivierung des Standardprozesses und Einrichtung der Demobelege erzeugt dieser Befehl zwei Budgets und zwölf Rechnungen. Er simuliert den Versand und die nötigen Freigaben bis auf eine noch offene Freigabe. Mit dem zweiten Befehl kommen acht unabhängige Belege für die Nachprüfung hinzu. Der dritte Befehl setzt das Demo-Spendenbudget als Standard, wenn noch kein Standard vorhanden ist. Eine Wiederholung setzt keine Buchungen zurück.

```sh
./scripts/local.sh exec -T backend python -m app.seed_bank_demo
./scripts/local.sh exec -T backend python -m app.seed_bank_demo --review
./scripts/local.sh exec -T backend python -m app.seed_bank_demo --donations
```

Melde dich als `treasurer` an und öffne den [lokalen Bankimport](http://localhost:3000/budget/bankimport). Du kannst die drei Dateien herunterladen oder direkt als Beispiel laden. Die [Testanleitung](BANKIMPORT.md#testfälle-im-lokalen-verein) nennt die erwarteten Ergebnisse.

### Skonto im Rechnungseingang testen

Nach Aktivierung des Standardprozesses mit laufendem Dokumentendienst richtet dieser Befehl ein separates Jahresbudget mit synthetischen Rechnungen ein. Wiederholte Aufrufe lassen das vorhandene Demobudget unverändert.

```sh
./scripts/local.sh exec -T backend python -m app.seed_discount_demo
```

Melde dich als `treasurer` an. Die Budgetfreigabe der Zahlungsfälle ist simuliert. Prüfe vor und nach jeder Bestätigung den Restbetrag von „DEMO · Skonto“ in der Buchungsübersicht.

| Fall | Prüfung | Erwartung |
|---|---|---|
| SKONTO-01 | Innerhalb der Frist 2 % auswählen | 70,52 EUR bezahlt, 1,44 EUR wieder frei |
| SKONTO-02 | Ohne Skonto bestätigen | 119,00 EUR bezahlt, Restbudget unverändert |
| SKONTO-03 | Bezahldatum zwischen letztem Fristtag und Folgetag wechseln | 93,30 EUR nur bis einschließlich Fristtag wählbar |
| SKONTO-04 | Am Einrichtungstag die zweite Staffel wählen | 3 % abgelaufen, 2 % auf 50,00 EUR ergeben 1,00 EUR Abzug und 141,80 EUR Zahlung |
| SKONTO-05 | Im Posteingang „Bearbeiten“ öffnen | Artikelbeschreibung, Artikelnummer, Zahlungsfrist und Skontobetrag sichtbar |
| SKONTO-06 und SKONTO-07 | Kontrollzahlungen mit und ohne Skonto | 70,52 EUR und 107,10 EUR bezahlt, zusammen 1,44 EUR wieder frei |

### Manuelles Skonto bei PDF-Rechnungen testen

Im lokalen Standardprozess erzeugt `./scripts/local.sh exec -T backend python -m app.seed_pdf_discount_demo` das Jahresbudget „DEMO · PDF-Skonto“ mit fünf synthetischen Originalen ohne XML. Wiederholte Aufrufe lassen die Fälle unverändert. Die Nummern beginnen mit `PDF-SK` und dem Einrichtungsjahr. Für 02 und 03 ist die Budgetfreigabe simuliert. Die Fristen beziehen sich auf den Einrichtungstag.

| Endnummer | Prüfung | Erwartung |
|---|---|---|
| 01 | Bearbeiten, neben der Fälligkeit die Kondition öffnen und von Tagen auf Datum wechseln | 2 % von 1.250,00 EUR ergeben 25,00 EUR Abzug. Der letzte Skontotag bleibt beim Wechsel erhalten. |
| 02 | Als Kasse das Einrichtungsdatum auswählen und mit Skonto bestätigen | 70,52 EUR bezahlt und 1,44 EUR im Budget freigegeben |
| 03 | Als Kasse das Einrichtungsdatum wählen | Die Frist ist einen Tag abgelaufen. Nur der volle Betrag ist auswählbar. |
| 04 | Ohne Skonto öffnen, Skonto probeweise ergänzen und wieder entfernen | Keine Skontofrist in der Übersicht, regulärer Zahlbetrag 119,00 EUR |
| 05 | Im Posteingang „Bearbeiten“ öffnen und 2,5 % mit dem festen Datum aus dem PDF eingeben | 234,00 EUR mit Skonto, volle 240,00 EUR bis zur Zahlungsbestätigung reserviert |

Mit `./scripts/local.sh exec -T backend python -m app.seed_pdf_discount_demo --tiers` kommen drei Fälle im Budget „DEMO · Skontostufen“ hinzu. Die Originale gewähren 2,5 % innerhalb von 7 Tagen oder 1,5 % innerhalb von 14 Tagen. Für 09 und 10 ist die Budgetfreigabe simuliert.

| Endnummer | Prüfung | Erwartung |
|---|---|---|
| 08 | „2 Skontostufen“ öffnen, Bruttobetrag ändern und den Zahlbetrag überschreiben | Bei 240,00 EUR sind 234,00 EUR und 236,40 EUR möglich. Der Zahlbetrag folgt dem Bruttobetrag bis zur manuellen Änderung. Leeren und Verlassen des Feldes aktiviert die Übernahme wieder. |
| 09 | Als Kasse das Einrichtungsdatum auswählen | Beide Fristen sind offen. Neben 100,00 EUR stehen 97,50 EUR und 98,50 EUR zur Wahl. Die Abzüge sind nicht kombinierbar. |
| 10 | Übersicht prüfen und als Kasse das Einrichtungsdatum auswählen | Nur die zweite Frist ist noch offen. Die Kasse kann 98,50 EUR oder 100,00 EUR auswählen. |

### Skonto und Kulanz bei Ausgangsrechnungen testen

Mit aktivem Standardprozess und laufendem Dokumentendienst richtet der folgende Befehl im lokalen Demomodus sechs Ausgangsrechnungen in einem separaten Budget ein. Der Versand ist simuliert. Erneute Aufrufe lassen vorhandene Beispiele unverändert.

```sh
./scripts/local.sh exec -T backend python -m app.seed_receipt_demo
```

Wähle als `treasurer` im Rechnungsausgang **Zahlung erfassen**. Alle Belege beginnen mit `DEMO-AR` und dem Jahr der Einrichtung. Bei den Endnummern 01 und 04 ist der Einrichtungstag der letzte Skontotag. Bei 02 und 05 ist die Frist seit einem Tag abgelaufen. Bei 03 und 06 zunächst 116,62 EUR als Teilzahlung erfassen und anschließend den offenen Betrag von 2,38 EUR aus Kulanz erlassen. Das Budgetjournal muss für jeden der drei Wege jeweils 116,62 EUR Zahlungseingang ausweisen.

### Restverzicht ohne Skonto testen

Mit `./scripts/local.sh exec -T backend python -m app.seed_receipt_demo --waivers` entstehen sieben offene Ausgangsrechnungen zu je 119,00 EUR ohne Skonto. Die Nummern beginnen mit `DEMO-REST` und dem Jahr. Der Befehl erzeugt ein eigenes Budget und simuliert den Versand. Ein erneuter Aufruf lässt bestehende Beispiele unverändert.

| Endnummer | Test mit der Standardgrenze 50,00 EUR | Erwartung |
| --- | --- | --- |
| 01 und 05 | Als `treasurer` 69,00 EUR erfassen und 50,00 EUR erlassen | Nach Begründung und Bestätigung ist der Rest null. |
| 02 und 06 | 68,99 EUR erfassen und den Verzicht beantragen | Die Aufgabe erscheint bei der Testleitung `admin`. Erst die Freigabe gleicht die Rechnung aus. |
| 03 | 115,39 EUR erfassen, 3,61 EUR offen lassen und danach im Drei-Punkte-Menü **Restbetrag erlassen** wählen | Kein zweiter Zahlungseingang. |
| 04 | 68,99 EUR erfassen und den Verzicht beantragen | Solange der Antrag offen ist, pausieren die Mahnungen. Die Kasse kann ihn zurückziehen. |
| 07 | 60,00 EUR erfassen, den Verzicht beantragen und als Leitung ablehnen | Die Zahlung bleibt erfasst, 59,00 EUR bleiben offen. |

### Zuordnungsregeln ausprobieren

Mit aktiviertem Standardprozess und ohne aktives Rechnungspostfach erzeugt `./scripts/local.sh exec -T backend python -m app.seed_rule_demo` drei geprüfte XML-Eingangsrechnungen und zwei Regeln für die Testbudgets 2026. Die Vorgänge belegen zusammen 7,14 EUR in den Testbudgets. Der Aufruf lässt sich ohne doppelte Buchungen wiederholen. DEMO-REGEL-001 dient zum Anlegen einer Regel, DEMO-REGEL-002 zum Test einer vergebenen Käuferreferenz und DEMO-REGEL-003 zum Bearbeiten einer inaktiven Regel.

### Lokale Dienste

Die [API-Dokumentation](http://localhost:8000/api/v1/docs) und [Mailpit](http://localhost:8025) sind lokal erreichbar. Mailpit fängt Testmails auf. Mit `app.seed_budget_monitoring` und `app.seed_mailbox_demo` kannst du nach demselben Muster weitere Beispiele anlegen.

Öffne das Testpostfach über `localhost:8025` oder `127.0.0.1:8025`. Mailpit weist Anfragen mit fremden Hostnamen ab. Der SMTP-Port bleibt im internen Docker-Netz. Die Images für Mailpit und den vorgeschalteten Caddy-Proxy werden über `infra/mailpit/Dockerfile` gebaut. Beim ersten Start benötigt die Kompilierung des Proxys zusätzliche Zeit und Platz im Docker-Buildcache.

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

Die lokalen Tests verwenden den Authorization Code Flow mit PKCE. Der direkte Passwortzugriff für den Anwendungsclient bleibt deaktiviert. Der [Dokumenttest](DOKUMENTVERARBEITUNG.md#reproduzierbare-prüfung) verwendet die reguläre Anwendungssitzung und prüft auch die Abmeldung. Die weiteren API-Tests verwenden kurzlebige Zugriffstoken aus dem lokalen Anmeldeablauf.

**Durchgängige Tests** mit lokalen Konten erzeugen Belege und Nachrichten.

```sh
python3 scripts/smoke_local.py
python3 scripts/smoke_incoming.py
python3 scripts/smoke_outgoing.py
```

Für die isolierte Serverprobe baust du zunächst die lokalen Images und startest anschließend `python3 scripts/tests/integration_installer.py`. Der Test benötigt freie Loopback-Ports 18080/18443. Er prüft TLS mit einer Test-CA, Anmeldung am internen Dienst, Sicherung und Rückkehr nach einer fehlgeschlagenen Migration. Er ersetzt keine Prüfung mit öffentlichem DNS oder realen Anbietern.

Für die Release-Probe gibst du die bisherigen Images über `DRK_TEST_PREVIOUS_BACKEND_IMAGE`, `DRK_TEST_PREVIOUS_OCR_IMAGE`, `DRK_TEST_PREVIOUS_FRONTEND_IMAGE`, `DRK_TEST_PREVIOUS_POSTGRES_IMAGE`, `DRK_TEST_PREVIOUS_KEYCLOAK_IMAGE` und `DRK_TEST_PREVIOUS_PROXY_IMAGE` vor. Die Ziel-Images kannst du mit denselben Variablen ohne `PREVIOUS_` wählen. Der Ziel-Proxy stammt immer aus der Installer-Konfiguration. Fehlt ein bisheriges Image in der Konfiguration, startet der Test für diesen Dienst bereits mit dem Zielstand. Die Test-CA wird pro Stand am Zertifikatspfad des Backends eingebunden.

Mit `DRK_TEST_PREVIOUS_SCHEMA=0045_invoice_duplicates` und `DRK_TEST_SCHEMA=0046_waiver_request` prüft die Probe explizit den Wechsel zum Restverzicht. Sie legt eine synthetische Ausgangsrechnung mit Binärdaten und XML an. Nach der Migration löst sie bei gesperrtem Zugang einen Fehler aus, prüft die Rückkehr zum alten Schema samt Rechnung und führt das Update anschließend erneut aus. Die Datenbanken und Volumes des Testprojekts werden danach entfernt.

[Architektur](ARCHITEKTUR.md) · [Datenbanktests](DATENBANKBETRIEB.md) · [Dokumenttests](DOKUMENTVERARBEITUNG.md#reproduzierbare-prüfung) · [Beiträge](../CONTRIBUTING.md) · [Release bauen](RELEASES.md)
