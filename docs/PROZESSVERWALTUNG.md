# Rechnungsprozesse und Freigaben

## Standardprozess aktivieren

1. Öffne als Admin **Administration → Prozesse & Freigaben → Rechnungsprozesse → Standardprozess vorbereiten**.
2. Prüfe alle angezeigten Fälle, Pflichtfelder, Wertgrenzen und [Zuständigkeiten](BERECHTIGUNGEN.md). Ergänze bei Bedarf manuelle Prüfungen. Die vorgeschriebenen Schritte und ihre Reihenfolge bleiben erhalten.
3. Speichere den gemeinsamen Entwurf mit Änderungsnotiz. Die zuletzt speichernde berechtigte Person wählt **Mit Passwort oder Passkey bestätigen** und meldet sich mit demselben Konto erneut an.
4. Prüfe nach der Rückkehr die konkrete Version und wähle innerhalb von fünf Minuten **Signieren und aktivieren**. Wenn sich der Entwurf inzwischen geändert hat oder die Zeit abgelaufen ist, musst du die Bestätigung wiederholen. Für Entra ist [auth_time](ANMELDUNG.md) erforderlich.

Da eine signierte Version unveränderlich ist, legst du für Änderungen eine neue Version an. Laufende Rechnungen behalten ihre bisherige Version. Bei zulässigen Korrekturen wird der Pfad innerhalb dieser Version neu ermittelt. Frühere Freigaben bleiben im Verlauf erhalten.

## Welche Freigaben sind nötig?

Die Standardgrenzen gelten für EUR. Ab **500 Euro einschließlich** wird die Leitung informiert, erst **über 1.000 Euro** ist eine zusätzliche Freigabe vorgesehen. Admins und bei einem bereits aktiven Prozess mit Regelversion 3 auch Kassiere können die Grenzen ändern. Die untere muss positiv und kleiner als die obere sein. Die Kasse kann ausschließlich diese beiden Wertgrenzen bearbeiten und signieren. Die Kassengrenze für den Verzicht auf Restbeträge legt die Administration separat fest.

| Rechnung | Ablauf im Standardprozess |
| --- | --- |
| EUR-Eingang | Budgetverantwortung prüft, bei Bedarf gibt die unabhängige Leitung frei, die Kasse bestätigt die Zahlung oder lehnt ab. |
| EUR-Ausgang bis zur oberen Grenze | Budgetverantwortung oder Kasse prüft und versendet. |
| EUR-Ausgang über der oberen Grenze | Unabhängige Leitung gibt frei. Budgetverantwortung, zuständige Leitung oder Kasse versendet. |
| EUR-Ausgang aus Wahlamtsbudget oder von der Kasse erstellt | Direkter Versand nach den jeweiligen Rollenregeln. Bei Wahlamtsbudgets bleibt die Information einer vorhandenen übergeordneten Leitung ab der unteren Grenze erforderlich. |
| Fremdwährung | Zwei verschiedene Personen prüfen und bestätigen die Zahlung bzw. den Versand. Die EUR-Grenzen werden nicht auf den Nominalbetrag angewendet. |

Maßgeblich ist die nächste besetzte, als gewähltes Gremium gekennzeichnete Leitung. Hinterlege aktive Verantwortliche mit E-Mail-Adresse. Eine Mitgliedschaft allein genügt nicht. Beim eigenen EUR-Eingang des obersten gewählten Gremiums entfällt die höhere Leitungsstufe ab Regelversion 2.

Bei Eingängen müssen mindestens zwei Personen beteiligt sein. Übernimmt der einzige aktive Kassier selbst die Budgetfreigabe, muss eine andere zuständige Leitungsperson vor der Zahlung freigeben. Fehlt diese Person, kläre zunächst die Zuordnung. Wenn eine Rechnung mehrere Budgets betrifft, prüfe die Zuständigkeiten und die [Budgetampel](BUDGETAMPEL.md) für jeden Anteil.

## Korrekturen und Stornos

- **Vor dem Ausgangsversand** kann ein offener Vorgang mit **Zurück zum Entwurf** neu bearbeitet werden. Die Nummer bleibt erhalten, die Freigabe beginnt erneut. Ab gespeichertem Versandauftrag ist dieser Weg gesperrt.
- **Nach dem Versand** unterscheidet **Weitere Optionen → Workflow abbrechen** den internen Abschluss vom Versand einer Stornorechnung. Ein Abbruch ruft laufende E-Mails nicht zurück und erfasst keine Rückzahlung. Prüfe Beleg, Empfänger und [Versandstatus](POSTFACH.md#ungeklärter-versand).
- **Bei einem Lieferantenstorno** prüfst du zuerst, zu welchem Original der Beleg gehört. Die automatische Zuordnung setzt ein eindeutiges, vollständiges und strukturiertes Storno voraus. Bei offenen Vorgängen wird die Reservierung aufgehoben. Wurde die Rechnung bereits bezahlt, bestätigt die Kasse zunächst den Eingang der Rückzahlung mit Datum und Nachweis. Erfasse einen unklaren Stornobeleg keinesfalls als neue Ausgabe.

## Teilgutschriften und Ausgleich

**Eingehende Teilgutschriften** erfasst du unter **Korrekturen und Rückzahlungen → Eingang**. Hinterlege das Original, den Betrag, die Prüfgrundlage und die betroffenen Budgetanteile. Soweit die Rechnung noch offen ist, verringert sich der reservierte Betrag. Bereits bezahlte Anteile werden erst nach Rückzahlung oder Verrechnung wieder verfügbar.

**Ausgehende Teilgutschriften** kannst du unter **Prüfung und Freigabe → ⋯ → Teilgutschrift erstellen** anlegen. Wähle die betreffenden Positionen und Mengen aus und kontrolliere die Vorschau. Sobald die Zustellung bestätigt ist, sinkt der offene Betrag. Prüfe vor einem späteren Vollstorno, welche Teilgutschriften es bereits gibt.

Unter **Zahlung erfassen** trägst du den tatsächlich eingegangenen Betrag ein. Bei einer Teilzahlung bleibt der Rest offen, ein bestätigter Mehrbetrag erscheint als Guthaben. Unter **Korrekturen und Rückzahlungen → Kasse** kannst du eine Rückzahlung mit Datum und Nachweis bestätigen oder das Guthaben mit einer offenen Rechnung derselben Partei in derselben Währung verrechnen. Die Überweisung selbst erfolgt außerhalb der App.

## Eigenständige Gutschrift

Die Abrechnung durch den Leistungsempfänger ist standardmäßig deaktiviert. Admin oder Kasse kann sie in den Rechnungsprozessen für Kassiere oder alle Berechtigten freischalten. Kläre die Vereinbarung mit dem Leistungserbringer vorab. Wähle anschließend unter **Rechnungsausgang → Neue Rechnung** im Drei-Punkte-Menü die Gutschrift aus. Nach der Vorschau läuft die Freigabe im **Rechnungseingang**. Die Kasse dokumentiert erst die Zustellung und danach die Auszahlung.

## Interne E-Mails und persönliche Benachrichtigungen

Der Benachrichtigungsdienst plant offene Aufgaben, der Maildienst versendet sie. Prüfe bei fehlenden Mails beide Dienste, das aktive [Postfach](POSTFACH.md), die E-Mail-Adressen, persönliche Einstellungen und die aktuelle Zuständigkeit. Interne Benachrichtigungen ersetzen keine fachliche Freigabe. Kundenversand und die spätere Bestätigung des Zahlungseingangs sind getrennte Schritte.
