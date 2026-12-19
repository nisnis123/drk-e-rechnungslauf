# Abnahme der Rechnungsprozesse

[Lokale Testinstanz](http://localhost:3000/administration/prozesse) · [Bedienung](PROZESSVERWALTUNG.md)

## Erweiterungen vom 19.12.2026

Auf der lokalen Testinstanz wurden Frontend, Backend und die vier Hintergrunddienste aktualisiert. Der Datenbankstand bleibt bei `0052_process_reviews`. Die Dokumentprüfsummen der signierten Fassungen 1 und 2 und des Entwurfs 3 mit Revision 2 blieben unverändert. Version 2 ist aktiv.

| Bereich | Ergebnis |
|---|---|
| Backend | 1.072 Tests bestanden. Nach der letzten Anpassung der Betragsanzeige nochmals 112 gezielte Tests bestanden. |
| Frontend | 365 Tests bestanden, einschließlich des Entfernens einer zuvor geleerten Wertgrenze. Typprüfung und ESLint der geänderten Dateien erfolgreich. |
| PostgreSQL | 32 Prüfungen in isolierten Testdatenbanken bestanden. Nach einem Speicherplatzfehler wurden 3,66 GB ungenutzter Docker-Build-Cache freigegeben, PostgreSQL neu gestartet und die Prüfungen wiederholt. |
| Browser | Verschieben von Prüfungen, feste Zahlungsposition, Auswahl per Enter, Entfernen einzelner Einträge, E-Mail an Einheiten, unabhängige Ausgangsgrenzen, automatisches Speichern und Rücknahme bei einem Versionskonflikt. |

Der Fallassistent zeigte bei einem Eingang über 1.000.000 € mit dem Testbudget Test-Bereitschaft 2026 unter Version 2 vier Schritte. Die berechnete Belastung von 1.000.004,76 € lag über der Sperrgrenze von 11.000 €. Ohne simulierte Sperre erschien die farbige Zusatzfreigabe der obersten Organisationseinheit zwischen Leitungsfreigabe und Zahlungsbestätigung. Bei 2.000, 1.280, 736, 390 und 320 Pixeln blieb die Vorschau innerhalb der Seitenbreite.

Die Browserprüfung verwendete die lokale Anmeldung und die echte serverseitige Vorschau. Schreibzugriffe auf den gemeinsamen Entwurf und die sofort wirksamen Einstellungen wurden im Browser abgefangen. Die Backend-Tests verwendeten isolierte Daten für die Ausführung, die zeitlich begrenzten Einheitenrechte, den Versandauftrag und die Zuordnung über mehrere Haushaltsjahre. Es wurde keine echte E-Mail an Vereinsmitglieder gesendet.

## Erstabnahme vom 18.12.2026

### Bereitgestellter Stand

Die Testinstanz verwendet das neue Frontend, die API und die aktualisierten Mail-, Benachrichtigungs-, Posteingangs- und Aufbewahrungsdienste. Die PostgreSQL-Migration von `0051_discount_payment_method` auf `0052_process_reviews` ergänzt die Daten für Prüfnachweise, Budgetzuordnungen und befristete Zuständigkeiten. Der Readiness-Endpunkt meldete `ready`. Die Administrationsseite antwortete mit HTTP 200.

Die signierten Versionen 1 und 2 hatten vor und nach der Installation dieselben Prüfsummen. Version 2 bleibt aktiv. Bei der Browserabnahme wurde kein gemeinsamer Entwurf angelegt und keine Fassung signiert.

### Durchgeführte Prüfungen

| Bereich | Ergebnis | Umfang |
|---|---:|---|
| Backend | 1.064 bestanden | Vollständige Testsuite mit isolierter SQLite-Datenbank, einschließlich 21 neuer Tests für Editor und Ausführung |
| Frontend | 362 bestanden | Vollständige Node-Testsuite, einschließlich neuer Tests für Änderungen, Betragsformate, Einfügepositionen und Ausführungsreihenfolge |
| PostgreSQL | 32 erfolgreiche Prüfungen | Zwei temporäre Datenbanken, Schema, Migration, konkurrierende Zugriffe, Rückabwicklung und Erstinstallation |
| Statische Prüfung | Bestanden | Nuxt-Typprüfung, ESLint der geänderten Frontend-Dateien und Git-Prüfung auf Leerraumfehler |
| Browser | Bestanden | Chromium mit lokalen Konten für Administration und Kasse, Breiten 1.440, 1.024, 736, 390 und 320 Pixel |

### Gezielte Sonderfälle

- **Grenzen und Ausnahmen.** 499,99 €, 500 €, 1.000 € und 1.000,01 €. Eigene Ausgangsgrenzen. Kasse mit Wahlamt, Verteilung, Fremdwährung und höchste gewählte Ebene. Vorläufiges oder gesperrtes Budget. Bedingte Sachprüfung ab 2.500 €.
- **Unabhängigkeit.** Alle Stellen, zwei verschiedene Personen, Ausschluss von Ersteller oder bisherigen Prüfern, einzelne Budgetanteile, abgelaufene Vertretung und fehlende Zuständigkeit. Alle vier Kombinationen aus Kontonachweis und strikter manueller Personentrennung bei alleiniger Kassenperson.
- **Nachweise.** Unvollständige Prüfliste, fehlender Kommentar, nachträglich veränderte Nachweise, Rückfrage, Antwort und Rücknahme. Wechsel der Zahlungsart mit neu erforderlicher IBAN. Interne Arbeitstage über das Wochenende. Beide Mahnstufen vor und am zulässigen Termin.
- **Bestand.** 750-€-Eingang mit identischer Schrittfolge zum unteren Bereich. Normaler und hoher Ausgang, Fremdwährung, widersprüchliche Ausnahmen. Historische Prüfung hinter einer Erinnerung mit Zahlungssperre bis zur Prüfung und ohne erzwungenen Erinnerungsversand.
- **Versionen und Rechte.** Löschen ohne Bestätigung, mit alter Revision, mit fremder Kassenberechtigung und nach erneuter Anmeldung. Schutz signierter Fassungen, neue Versionsnummer nach Löschung, Übernahme einer älteren Fassung, unveränderte historische Bankregel und Signaturprüfung bei manipulierten Inhalten.

### Reichweite und Grenzen

Die Browserprüfung nutzte die lokale Anmeldung, die vorhandenen signierten Fassungen, die Budgetauswahl und die echte serverseitige Fallvorschau. Der Browser fing Schreibanfragen des Entwurfs ab. Damit blieben die gemeinsame Testinstanz und ihre Versionszählung unverändert. Anlegen, Speichern, Löschen, erneute Anmeldung, Signatur und Ausführung wurden separat gegen die Backend-Schnittstellen mit Testdaten geprüft. Die Signaturtests simulieren die Rückmeldung des Anmeldediensts. Es wurde keine echte Kundenmail verschickt.

Die Abnahme deckt die genannten Fälle ab. Die Besetzung jeder denkbaren Kombination eigener Regeln und künftiger Rollen kann sie nicht garantieren. Der Fallassistent zeigt die aktuelle organisatorische Besetzung bei gewähltem Budget. Die persönlichen Rechnungsrechte, der konkrete Ausschluss früherer Prüfer und die tatsächliche Zustellung werden bei der Ausführung geprüft.

## Wiederholbare Tests

Die Tests sind im Quellarchiv enthalten. Die [Entwicklungsanleitung](ENTWICKLUNG.md#änderungen-prüfen) beschreibt die Einrichtung.

- Starte im Verzeichnis `backend` einer isolierten Testumgebung `python -m unittest discover -s tests`. Die Fälle zum Ablaufeditor stehen in `tests/test_process_editor.py`.
- Starte im Verzeichnis `frontend` den Befehl `npm test`. Die Tests für den Editor und die angezeigte Reihenfolge stehen in `tests/processEditor.test.mjs` und `tests/budget-workflow.test.mjs`.
- Führe bei laufender lokaler PostgreSQL-Testinstanz im Stammverzeichnis `python3 scripts/test_postgres_integrity.py` aus.
