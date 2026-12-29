# Dubletten bei Eingangsrechnungen

Im Posteingang steht das Warnband über der betroffenen Datei. „Vergleichen“ zeigt die beiden Belege nebeneinander und öffnet auf Wunsch den früheren Vorgang in einem eigenen Tab. Die Erfassung, die sachliche Prüfung, die Freigabe und die Kasse verwenden dieselben Vergleichsregeln.

## Vorgehen

| Frühere Rechnung | Was ist zu tun? |
| --- | --- |
| Bereits bezahlt, rot | Zahlungsdatum und gezahlten Betrag abgleichen. Eine erneute Zusendung derselben Rechnung kann das Sekretariat mit Begründung zurückstellen. |
| In Bearbeitung, gelb | Klären, welcher Vorgang weiterläuft. Eine parallele Bearbeitung derselben Forderung vermeiden. |
| Abgelehnt oder zurückgezogen, blau | Ablehnungsgrund prüfen. Eine erneute oder korrigierte Einreichung begründen und regulär freigeben lassen. |
| Anderer Eingang ohne Buchung | Die Originale prüfen und eines erfassen. Der andere Eingang wird danach gegen die erfasste Rechnung geprüft. |
| Kein Zugriff auf den Vergleichsvorgang | Keine fremden Rechnungsdaten oder Links. Bei einem Eingang oder laufenden Vorgang „Klärung anfordern“ wählen. |

Rückfragen stehen im Posteingang von Sekretariat und Kasse. Sie lösen keine externe Nachricht aus. Ein zurückgestellter Eingang erzeugt keine Warnung mehr. Die Entscheidung bleibt protokolliert. Eine automatisch zugeordnete XML-Ausfertigung findest du bei den Originalen der Rechnung. Andere zurückgestellte Eingänge bleiben in „Alle Vorgänge“ erhalten. Beim Zurückstellen oder Anfordern einer Klärung werden Angaben aus dem ungespeicherten Formular nicht übernommen.

Nach einer gültigen Klärung verschwindet das Warnband. Prüfergebnis, Begründung, Person und Zeitpunkt bleiben im Verlauf der Rechnung dokumentiert. Eine Freigabe, Zahlung oder Verrechnung erfordert serverseitig einen aktuellen Prüfstand. Ändert sich beispielsweise der Zahlungsstatus des früheren Vorgangs, muss der Treffer erneut bewertet werden. Die Ablehnung eines offenen Vorgangs bleibt möglich.

## Vergleichsregeln

- Gleiche Dateiinhalte werden auch bei umbenannten Dateien erkannt. Bei ZUGFeRD wird die eingebettete XML mitgeprüft. Ein bereits bezahltes oder laufendes identisches Original und die bereits belegte Rechnungsnummer innerhalb derselben Lieferantenidentität sind für eine Zweiterfassung gesperrt.
- Lieferant und Rechnungsnummer bilden einen Treffer, auch wenn der Betrag oder die Positionen abweichen. Berücksichtigt werden Steuerkennungen, der bereinigte Lieferantenname und ergänzend die Kombination aus Lieferantenkennung und Bestellnummer. Widersprechende Steuerkennungen haben bei der Lieferantenzuordnung Vorrang vor dem Namen.
- Dieselbe Absenderdomain kann bei übereinstimmender Rechnungsnummer, Währung und Summe einen Klärungshinweis auslösen. Eine Rechnungsnummer oder Maildomain allein reicht nicht aus.
- Bei strukturierten Rechnungen werden Positionen unabhängig von ihrer Reihenfolge und unter Berücksichtigung von Wiederholungen verglichen. Der Vergleich prüft unter anderem Menge, Einheit, Preis und Steuer. Ein abweichender Positionsbestand verhindert die automatische Zusammenfassung anhand von Metadaten.
- Auch bei abweichenden Rechnungsnummern wird gegen erfasste Rechnungen mit gleichem Lieferanten, derselben Bestellung und demselben Rechnungsdatum geprüft. Mindestens zwei und mindestens zwei Drittel der Positionsbezeichnungen müssen übereinstimmen.
- Bei einfachen PDFs werden auf den ersten zwei Seiten eindeutig beschriftete Angaben aus der Textschicht als Vorschläge gelesen. Bei Scans oder fehlenden Feldern ergänzen die Bearbeitenden die Werte. Die Prüfung aktualisiert sich bei Änderungen. Fehlende Positionen gelten als unbekannt. Die Prüfung am Original bleibt erforderlich.

## Lokale Beispiele

Das lokale Demobudget „DEMO · Dublettenprüfung 2026“ enthält sieben synthetische Fälle. Das Skript `python -m app.seed_duplicate_demo` im lokalen Backend prüft vorab den lokalen Demomodus. Es ergänzt die beiden Workflow-Beispiele auch in einem vorhandenen Demobudget und lässt bearbeitete Fälle unverändert. Es setzt den signierten Standardprozess mit der Leitungsfreigabe über 1.000 EUR, den Testverein und den Dokumentendienst voraus.

| Beleg | Erwartung |
| --- | --- |
| DUB-101 | Bereits bezahlt, identische XML, gesperrte Erfassung |
| DUB-102 | Normales PDF und laufende E-Rechnung, unterschiedliche Absender derselben Domain |
| DUB-103 | Frühere Ablehnung, zwei Positionen gleich, Preis der Stifte geändert. „Korrigierte Rechnung“ auswählen und begründen. |
| 23/2027 | Anderer Lieferant und anderer Betrag, keine Warnung |
| DUB-105 | Bereits im Rechnungslauf, verlinkter früherer Vorgang, Klärung vor Freigabe erforderlich |
| DUB-106 | Leitungsfreigabe offen. Frühere Rechnung über 1.190,00 EUR abgelehnt, Position „Stifte“ korrigiert, neuer Betrag 1.071,00 EUR. |
| DUB-107 | Zahlung offen. DUB-107-A über 119,00 EUR ist bereits bezahlt. Bestellung, Lieferant, Datum und alle drei Positionen stimmen überein. |

Für DUB-106 und DUB-107 zeigt das lokale Konto `treasurer` den jeweiligen offenen Schritt. Die vorherige Budgetfreigabe ist als Simulation gekennzeichnet. „Vergleichen“ öffnet die Gegenüberstellung, ohne eine Entscheidung zu speichern.

Automatisierte Fälle liegen in `backend/tests/test_invoice_duplicates.py`, `backend/tests/test_mailbox.py`, `backend/tests/test_inbox_bundles.py`, `backend/tests/test_incoming_documents.py` und `frontend/tests/invoice-duplicates.test.mjs`.
