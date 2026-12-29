# Rechnungen und Dokumentprüfung

## Eingang prüfen

1. Lade das Original als PDF oder XML hoch oder öffne den Vorgang im [Posteingang](POSTFACH-ANHAENGE.md). Prüfe zusammengehörige Dateien vor der Erfassung.
2. Vergleiche Lieferant, Rechnungsnummer, Empfänger, Währung, Betrag und Zahlungsdaten mit dem Original. Die Nummer muss je Lieferant eindeutig sein. Prüfe bei Dubletten den vorhandenen Vorgang. Die Texterkennung und die [experimentelle lokale KI](LOKALE-KI.md) liefern Vorschläge, die du vor der Übernahme prüfen solltest.
3. Lies den technischen Bericht und dokumentiere die fachliche Prüfung. Ordne die betroffenen Budgets zu und starte die [Freigabe](PROZESSVERWALTUNG.md). Ordne Korrekturen und Gutschriften immer dem passenden Vorgang zu.
4. Das Original bleibt bytegleich erhalten. Änderungen an erfassten Feldern werden getrennt protokolliert. Sobald die Freigabe begonnen hat, sind direkte Änderungen gesperrt.

| Ergebnis | Bedeutung |
| --- | --- |
| `gueltig` | Das geprüfte Format erfüllt die angewendeten technischen Regeln. Beträge, sichtbares PDF und XML zusätzlich fachlich abgleichen. |
| `ungueltig` oder `nicht_unterstuetzt` | Mängel bzw. Profilgrenzen lesen. Nur bei angebotener manueller Erfassung mit dokumentierter Prüfgrundlage fortfahren. |
| `fehler` | Technisches Problem beheben und erneut prüfen. Keine ersatzweise manuelle Freigabe. |
| PDF ohne Rechnungs-XML | Angaben von Hand prüfen und bestätigen. Das PDF erhält keine E-Rechnungsbestätigung. |

Bei einer vollständig geprüften Rechnungs-XML erscheinen reine PDF/A-Mängel im Rechnungseingang als blauer Hinweis. Der technische Bericht behält den ursprünglichen Befund. Vergleiche die Angaben weiterhin mit dem sichtbaren PDF und dokumentiere die Prüfung. Mehrere widersprüchliche Rechnungs-XMLs in einer Datei sind gesperrt. MINIMUM und BASIC WL enthalten nur Teilinformationen. ZUGFeRD 1.x wird nicht unterstützt.

### Skonto und Artikelbeschreibungen

Beim Upload und im Posteingang übernimmt das Feld **Zahlbetrag** den Bruttobetrag und folgt seinen Änderungen. Ein abweichender Zahlbetrag aus der Rechnung oder eine manuelle Eingabe bleibt erhalten. Um die Automatik wieder einzuschalten, leere den Zahlbetrag und verlasse das Feld.

Bei PDF-Rechnungen ohne Rechnungs-XML öffnest du neben **Fällig am** über **+ Skonto** die Eingabe. Gib den Prozentsatz und entweder die Anzahl der Kalendertage ab Rechnungsdatum oder das feste Datum aus dem Original ein. Bei einer Änderung des Rechnungsdatums verschiebt sich nur die Frist in Tagen. Im Feld **Zahlbetrag vor Skonto** steht der noch zu zahlende Betrag vor Abzug.

Sobald die erste Stufe vollständig ist, kannst du über **Weitere Stufe** zusätzliche Konditionen mit jeweils eigener Frist eintragen. Prüfe für jede Stufe den Abzug und den reduzierten Zahlbetrag am PDF. Die Kasse kann genau eine der gültigen Stufen oder den vollen Betrag wählen. Eingeklappt siehst du bei einer Stufe den Satz und den letzten Skontotag, bei mehreren die Anzahl der Stufen. **Entfernen** löscht die jeweilige Stufe. Die App speichert die manuellen Angaben getrennt vom Original.

Bei E-Rechnungen zeigt die Vorschau strukturierte Skontoangaben aus den Zahlungsbedingungen (BT-20) direkt unter den Beträgen. Im Posteingang stehen sie unter den Positionen. Jede Skontostaffel ist eine eigene Zahlungsoption. Vergleiche die Frist ab Rechnungsdatum mit dem Original und den vereinbarten Bedingungen.

Im Rechnungseingang stehen die noch gültigen Skontostaffeln unter der regulären Fälligkeit. Ab drei Tagen vor Fristende hebt die Übersicht die verbleibende Zeit hervor. Am letzten Tag steht dort „Nur noch heute“. Maßgeblich ist der Kalendertag in Berlin. Nach Ablauf aller Staffeln bleibt die letzte Frist mit dem Hinweis „Abgelaufen“ sichtbar, solange die Rechnung offen ist.

Die App berechnet den Abzug auf den fälligen Betrag (BT-115) oder auf den ausdrücklich genannten Basisbetrag. Bis zur Zahlungsbestätigung bleiben der reguläre Zahlbetrag, die Fälligkeit und die Budgetreservierung unverändert. Bei reinem Freitext prüfe die Zahlungsbedingungen im Original.

Die Kasse prüft die Zahlung im Konto und trägt unter „Zahlung bestätigen“ das tatsächliche Bezahldatum ein. Unter „Tatsächlich gezahlt“ ist „ohne Skonto“ vorausgewählt. Wähle bei einem Abzug den passenden Zahlbetrag mit Skonto. Die Frist gilt einschließlich des letzten Tages. Maßgeblich ist das Bezahldatum, auch bei späterer Erfassung. Die Bestätigung dokumentiert die Zahlung in der App und löst keine Überweisung aus.

Bei 71,96 EUR und 2 % Skonto erfasst die App 70,52 EUR als Zahlung und gibt 1,44 EUR im Budget frei. Bei mehreren Budgets verteilt die App die Freigabe anteilig auf den Cent genau. Das Original bleibt erhalten. Unter „Korrekturen und Zahlungen“ lassen sich Abzug, Zahlung und offener Betrag prüfen. Die Buchungsübersicht berücksichtigt den Abzug bei den Ausgaben.

Die Auswahl setzt eine geprüfte PDF-Kondition oder eine strukturierte Skontozeile mit berechenbarem Betrag voraus. Bei abweichendem Rechnungsdatum, geänderter Währung, abweichendem Brutto- oder Zahlbetrag sowie bereits erfassten Teilzahlungen, Verrechnungen oder Gutschriften entfällt sie. Eine reduzierte Zahlung über „Teilzahlung erfassen“ lässt die Differenz offen.

Die Vorschau zeigt auch bei älteren Importen Skonto an, wenn die strukturierte Zeile im gespeicherten Zahlungstext enthalten ist. Artikelbeschreibungen und Artikelnummern werden beim Auslesen des Originals übernommen. Bereits gespeicherte Positionen bleiben unverändert.

## Ausgang erstellen

Trage unter **Administration → Rechnungsausstellung → Rechnungssteller** die Vereins-, Kontakt-, Steuer- und Bankdaten ein. Prüfe vor der ersten Rechnung auch das [Briefpapier](PDF-BRIEFPAPIER.md), das Nummernformat, die Steuervorgaben und das [Adressbuch](ADRESSBUCH.md).

- **XRechnung 3.0** erzeugt UBL-XML. Das zusätzliche PDF ist eine Leseansicht.
- **ZUGFeRD/Factur-X** erzeugt PDF/A-3u mit eingebetteter CII-XML im EN16931-Profil. Beide Bestandteile müssen die technische Prüfung bestehen.

Vor der Vorschau reserviert der Server die Nummer. Im Standardformat `{year}-{budget}-{month}-{seq}` steht `{seq}` für den fortlaufenden vereinsweiten Zähler. Reservierungen werden nicht erneut vergeben. Die Vorschau bucht und versendet nichts. Beim Speichern prüft die Anwendung erneut und speichert Dateien, Beträge, Prüfbericht und Vorgang gemeinsam.

Kontrolliere vor dem Versand die endgültige Darstellung und die Empfängeradresse. Für Teilgutschriften, Stornorechnungen und eigenständige Gutschriften gelten die [Korrekturabläufe](PROZESSVERWALTUNG.md).

## Anrede, Einleitung und Rechnungstexte

Hinterlege Anrede und Einleitung im Rechnungstext. Die Übertragung in der XML erfolgt als Freitext (BT-22). Prüfe Zeilenumbrüche, Seitenwechsel und Sonderzeichen in der Vorschau. Die Darstellung im Briefpapier und die strukturierten Angaben müssen zusammenpassen.

## Grenzen und technische Verarbeitung

Eine hochgeladene Datei darf höchstens 10 MiB groß sein. Für PDFs gilt eine Grenze von 50 Seiten, für XML-Dateien von 5 MiB mit höchstens 50.000 Knoten und 1.000 Positionen. Verschlüsselte oder beschädigte PDFs werden abgewiesen. DTD und externe XML-Auflösung sind gesperrt.

Der Dokumentdienst läuft im internen Docker-Netz ohne Datenbank- und Anbieterzugänge. Er begrenzt Laufzeit, Speicher und Ausgabe. Die [Werkzeugversionen und Prüfsummen](../ocr-service/validation/manifest.json) gelten für die beim Image-Build installierten Validatoren. Originalhash, Bericht, Regelstand und Zeitpunkt gehören zusammen. Bei einer geänderten Prüfung bleiben frühere Nachweise erhalten.

Für ZUGFeRD verwendet der Dienst [Mustang 2.27.0](https://github.com/ZUGFeRD/mustangproject/releases/tag/core-2.27.0) zum Zusammenführen von PDF und XML sowie zur Prüfung mit dem Regelstand ZUGFeRD 2.6 / Factur-X 1.10. Der lokale Build ersetzt AssertJ und Byte Buddy gemäß Manifest. Die im Original enthaltenen Jackson-Bibliotheken bleiben erhalten. Nach dem Update werden zwischengespeicherte Eingangsprüfungen der Vorversion bei der nächsten Verwendung neu ausgeführt. Archivierte Berichte bleiben unverändert.

Die PDF/A-Prüfung wertet den eingebetteten veraPDF-Bericht getrennt von der XML-Prüfung aus. Nur ein abgeschlossener Auftrag mit bestätigtem PDF/A-3-Profil, ausgeführten Prüfungen und übereinstimmenden Ergebnissen in den Teilberichten kann die PDF/A-Konformität bestätigen. Ein positiver Gesamtstatus der Kommandozeile allein reicht dafür nicht aus.

Für lokale PDFs baut der Dokumentdienst die Poppler-Werkzeuge `pdftotext` und `pdftoppm` aus dem Debian-Quellpaket. Die Layouttests verwenden zusätzlich `pdftohtml`. Das Laufzeitimage enthält das Paket `poppler-utils-offline` mit der Debian-Quellversion und ohne libcurl. Bei Sicherheitsupdates für Poppler den Build mit aktualisierten Paketlisten wiederholen und die folgenden Tests ausführen.

Für die Texterkennung baut der Dokumentdienst [Tesseract 5.5.6](https://github.com/tesseract-ocr/tesseract/releases/tag/5.5.6) aus dem per SHA-256 geprüften Quellarchiv. Diese Version enthält die fünf zuvor einzeln eingespielten Korrekturen. Der Build führt die zugehörigen Regressionstests und den zusätzlichen Test für `intproto_addclass` aus. Die [Testauswahl](../ocr-service/validation/tesseract_security_tests.cmake) bleibt auch bei Versionswechseln Teil des Builds.

## Reproduzierbare Prüfung

Führe die folgenden Befehle in der [lokalen Demo](ENTWICKLUNG.md) aus. Das Skript `fetch_validation_fixtures.py` lädt externe Testdateien nach `.local/`, damit sie außerhalb des Repositorys bleiben.

```sh
./scripts/local.sh build ocr backend
./scripts/local.sh run --rm --no-deps -T \
  -v "$PWD/ocr-service/tests:/app/worker_checks:ro" \
  ocr python -m unittest discover -s /app/worker_checks -v
python3 scripts/fetch_validation_fixtures.py
./scripts/local.sh run --rm --no-deps -T \
  -v "$PWD/ocr-service/validation_tests:/app/validation_checks:ro" \
  -v "$PWD/.local/validation-fixtures:/fixtures:ro" \
  -v "$PWD/backend/tests:/app/tests:ro" \
  ocr python -m unittest discover -s /app/validation_checks -v
```

Starte für den Test über die laufende Anwendung auch die aktualisierten lokalen Container. Der Test meldet das lokale Kassenkonto über Keycloak an, prüft Beispielbelege direkt über die API und über das Frontend, vergleicht den Regelstand mit dem Manifest und meldet das Konto wieder ab. Er erzeugt keine Buchung.

```sh
./scripts/local.sh up -d --build --wait
python3 scripts/smoke_einvoice.py
```
