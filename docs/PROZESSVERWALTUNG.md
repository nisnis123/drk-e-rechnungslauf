# Rechnungsprozesse und Freigaben

## Standardprozess aktivieren

1. Öffne als Admin **Administration → Prozesse & Freigaben → Rechnungsprozesse → Standardprozess vorbereiten**.
2. Prüfe alle angezeigten Fälle, Pflichtfelder, Wertgrenzen und [Zuständigkeiten](BERECHTIGUNGEN.md). Ergänze bei Bedarf manuelle Prüfungen. Die vorgeschriebenen Schritte und ihre Reihenfolge bleiben erhalten.
3. Speichere den gemeinsamen Entwurf mit Änderungsnotiz. Die zuletzt speichernde berechtigte Person wählt **Mit Passwort oder Passkey bestätigen** und meldet sich mit demselben Konto erneut an.
4. Prüfe nach der Rückkehr die konkrete Version und wähle innerhalb von fünf Minuten **Signieren und aktivieren**. Wenn sich der Entwurf inzwischen geändert hat oder die Zeit abgelaufen ist, musst du die Bestätigung wiederholen. Für Entra ist [auth_time](ANMELDUNG.md) erforderlich.

Da eine signierte Version unveränderlich ist, legst du für Änderungen eine neue Version an. Laufende Rechnungen behalten ihre bisherige Version. Bei zulässigen Korrekturen wird der Pfad innerhalb dieser Version neu ermittelt. Frühere Freigaben bleiben im Verlauf erhalten.

## Vollständige Zuordnung beim Bankimport

Im aktuellen Standard kann ein Admin im Entwurf **Alle buchbaren Umsätze zuordnen** einschalten. Speichere und signiere die neue Version. Die aktive Regel gilt beim [Bankimport](BANKIMPORT.md#prüfliste-und-zuordnungspflicht) für das gewählte Konto, unabhängig von der Prozessversion der zugeordneten Rechnungen. Bereits erfasste und ausgeschlossene Umsätze sowie ausdrücklich bestätigte Dopplungen blockieren die Prüfung nicht. Standardmäßig kann die Kasse einzelne Umsätze offen lassen.

## Zahlungsabschluss per Kontoauszug

Im aktuellen Standard kann ein Admin im Entwurf **Abschluss durch Kontoauszug erlauben** aktivieren. Damit darf die Person aus der Kasse, die die Rechnung freigegeben hat, auch den [Bankimport](BANKIMPORT.md) bestätigen. Der Verlauf zeigt das System mit dem Nachweis „Kontoauszug“ und dokumentiert, wer die Datei bestätigt hat. Wer die Überweisung bei der Bank ausgelöst hat, lässt sich daraus nicht ableiten.

Die Ausnahme ist standardmäßig ausgeschaltet und gilt ausschließlich für eingelesene Umsätze. Wird die Option deaktiviert und die Version signiert, muss auch bei einer manuellen Zahlung eine andere Person aus der Kasse bestätigen. Das gilt selbst bei zusätzlicher Leitungsfreigabe. Bestehende signierte Prozesse behalten ihre bisherigen Regeln für manuelle Zahlungen. Offene Sachprüfungen, Budgetfreigaben und zusätzliche Freigaben bleiben bei jeder Einstellung erforderlich.

Bei bereits vor der Freigabe verbuchten Zahlungen zeigt **Zahlungsausgang bestätigt** den Kontonachweis. Wird nach der sachlichen Prüfung eine Leitungsfreigabe erforderlich, prüft die Leitung die Rechnung in einem eigenen Schritt. Der Systemabschluss erfolgt erst nach der letzten erforderlichen Freigabe und nur bei vollständigem Ausgleich. In älteren Prozessversionen ohne den Schalter reicht dafür der bereits vorliegende Kontoauszug auch bei Personenidentität. Ist die Option ausdrücklich deaktiviert, prüft bei Personenidentität weiterhin eine zweite Person aus der Kasse den Nachweis.

## Welche Freigaben sind nötig?

Die Standardgrenzen gelten für EUR. Ab **500 Euro einschließlich** wird die Leitung informiert, erst **über 1.000 Euro** ist eine zusätzliche Freigabe vorgesehen. Admins und bei einem bereits aktiven Prozess mit Regelversion 3 auch Kassiere können die Grenzen ändern. Die untere muss positiv und kleiner als die obere sein. Die Kasse kann ausschließlich diese beiden Wertgrenzen bearbeiten und signieren. Die Kassengrenze für den Verzicht auf Restbeträge legt die Administration separat fest.

| Rechnung | Ablauf im Standardprozess |
| --- | --- |
| EUR-Eingang | Budgetverantwortung prüft, bei Bedarf gibt die unabhängige Leitung frei, die Kasse bestätigt die Zahlung oder lehnt ab. |
| EUR-Ausgang bis zur oberen Grenze | Budgetverantwortung oder Kasse prüft und versendet. |
| EUR-Ausgang über der oberen Grenze | Unabhängige Leitung gibt frei. Budgetverantwortung, zuständige Leitung oder Kasse versendet. |
| EUR-Ausgang aus Wahlamtsbudget oder von der Kasse erstellt | Direkter Versand nach den jeweiligen Rollenregeln. Bei Wahlamtsbudgets bleibt die Information einer vorhandenen übergeordneten Leitung ab der unteren Grenze erforderlich. |
| Fremdwährung | Zwei verschiedene Personen prüfen und bestätigen die Zahlung bzw. den Versand. Die EUR-Grenzen werden nicht auf den Nominalbetrag angewendet. |

Die Aufgabe erhält die nächste besetzte, als gewähltes Gremium gekennzeichnete Leitung. Verantwortliche höherer gewählter Gremien derselben Organisationslinie können die [Leitungsfreigabe in Ersatzvornahme](BERECHTIGUNGEN.md#zuständigkeiten-und-freigaben) direkt am Beleg erteilen. Hinterlege aktive Verantwortliche mit E-Mail-Adresse. Eine Mitgliedschaft allein genügt nicht. Beim eigenen EUR-Eingang des obersten gewählten Gremiums entfällt die höhere Leitungsstufe ab Regelversion 2.

Bei Eingängen müssen mindestens zwei Personen beteiligt sein. Übernimmt der einzige aktive Kassier selbst die Budgetfreigabe, muss eine andere zuständige Leitungsperson vor der Zahlung freigeben. Fehlt diese Person, kläre zunächst die Zuordnung. Wenn eine Rechnung mehrere Budgets betrifft, prüfe die Zuständigkeiten und die [Budgetampel](BUDGETAMPEL.md) für jeden Anteil.

## Zahlungsart bei Eingangsrechnungen

Bei Skonto ist die Überweisung vorgegeben. Das gilt auch bei mehreren Skontostufen und bei manuell erfassten PDF-Rechnungen. Bei der Erfassung im Upload oder im Posteingang entfällt die Lastschriftoption.

Die Kasse und die für den aktuellen Schritt zuständige Person können bei offenen Rechnungen unter **Prüfung und Freigabe → ⋯ → Zahlungsart ändern** einen Erfassungsfehler korrigieren. Bereits erteilte Freigaben bleiben erhalten. Die Änderung erscheint mit Name und Zeitpunkt im Änderungsverlauf. Sie löst keine Bankzahlung aus und widerruft keinen Bankauftrag.

Bei der Umstellung korrigiert das System offene Skontorechnungen mit irrtümlich erfasster Lastschrift und protokolliert die Änderung. Bereits bezahlte, abgelehnte, archivierte oder in der Zahlungsprüfung befindliche Vorgänge bleiben unberührt. Nach der Freigabe erscheint der Zahlungsauftrag in der Aufgabenliste und in der nächsten Kassenmail um 17 Uhr. Prüfe vor der Überweisung, ob ein Einzug erfolgt oder angekündigt ist. Kläre widersprüchliche Angaben mit dem Lieferanten, um eine Doppelzahlung zu vermeiden.

## Korrekturen und Stornos

- **Bei einer Zahlungsrückgabe** öffnet die Kasse die betroffene Zahlung über den [Bankimport](BANKIMPORT.md#rücklastschriften-und-zurückgeholte-überweisungen) oder am Beleg über **⋯ → Wegen Rückbuchung wieder öffnen** wieder. Beleg, bisherige Freigaben und Zahlungsnachweis bleiben erhalten. Bei Ausgangsrechnungen können anschließend die zuständigen Budgetverantwortlichen oder die Kasse die Gebühr zuordnen und das weitere Vorgehen festlegen.
- **Vor dem Ausgangsversand** kann ein offener Vorgang mit **Zurück zum Entwurf** neu bearbeitet werden. Die Nummer bleibt erhalten, die Freigabe beginnt erneut. Ab gespeichertem Versandauftrag ist dieser Weg gesperrt.
- **Nach dem Versand** unterscheidet **Weitere Optionen → Workflow abbrechen** den internen Abschluss vom Versand einer Stornorechnung. Ein Abbruch ruft laufende E-Mails nicht zurück und erfasst keine Rückzahlung. Prüfe Beleg, Empfänger und [Versandstatus](POSTFACH.md#ungeklärter-versand).
- **Bei einem Lieferantenstorno** prüfst du zuerst, zu welchem Original der Beleg gehört. Die automatische Zuordnung setzt ein eindeutiges, vollständiges und strukturiertes Storno voraus. Bei offenen Vorgängen wird die Reservierung aufgehoben. Wurde die Rechnung bereits bezahlt, bestätigt die Kasse zunächst den Eingang der Rückzahlung mit Datum und Nachweis. Erfasse einen unklaren Stornobeleg keinesfalls als neue Ausgabe.

## Teilgutschriften und Ausgleich

**Eingehende Teilgutschriften** erfasst du unter **Korrekturen und Rückzahlungen → Eingang**. Hinterlege das Original, den Betrag, die Prüfgrundlage und die betroffenen Budgetanteile. Soweit die Rechnung noch offen ist, verringert sich der reservierte Betrag. Bereits bezahlte Anteile werden erst nach Rückzahlung oder Verrechnung wieder verfügbar.

**Ausgehende Teilgutschriften** kannst du unter **Prüfung und Freigabe → ⋯ → Teilgutschrift erstellen** anlegen. Wähle die betreffenden Positionen und Mengen aus und kontrolliere die Vorschau. Sobald die Zustellung bestätigt ist, sinkt der offene Betrag. Prüfe vor einem späteren Vollstorno, welche Teilgutschriften es bereits gibt.

Unter **Zahlung erfassen** trägst du den tatsächlich eingegangenen Betrag ein. Bei einer Teilzahlung bleibt der Rest offen, ein bestätigter Mehrbetrag erscheint als Guthaben. Unter **Korrekturen und Rückzahlungen → Kasse** kannst du eine Rückzahlung mit Datum und Nachweis bestätigen oder das Guthaben mit einer offenen Rechnung derselben Partei in derselben Währung verrechnen. Die Überweisung selbst erfolgt außerhalb der App.

### Zahlungseingang und Erinnerungen bei Ausgangsrechnungen

Nach dem Versand steht **Zahlungseingang bestätigen** im Vordergrund. Drei Kalendertage vor Fälligkeit wechselt die Anzeige zu **Erste Erinnerung versenden**. Du kannst in beiden Phasen **Zahlung erfassen** oder über **Weitere Optionen** selbst eine Erinnerung versenden. Nach der ersten regulären Erinnerung wird auch **Mahnverfahren dokumentieren** sichtbar.

Solange die zweite Erinnerung gesperrt ist, steht **Zahlungseingang bestätigen** im Vordergrund. Ein Hinweis nennt bei einer Mahnpause den ersten möglichen Versandtag. Steht die Bestätigung des ersten Versands durch den Mailserver noch aus, zeigt die Ansicht diese Bedingung an. Sobald der Versand möglich ist, wechselt die Anzeige automatisch zu **Zweite Zahlungserinnerung versenden**. Den Versand löst du weiterhin selbst über **Weitere Optionen** aus.

Ist die Rechnung am 15. Januar fällig, wechselt die Anzeige am 12. Januar. Ist am 16. Januar noch ein Betrag offen, erscheint die Aufgabe in der Kassenmail um 17 Uhr deutscher Zeit. Eine Mahnpause verschiebt die Aufgabe. Die App verschickt keine automatische Zahlungserinnerung an den Kunden.

### Skonto und Restverzicht bei Ausgangsrechnungen

Unter **Administration → Rechnungsprozesse → Verzicht auf Restbeträge** legt die Administration die Kassengrenze je EUR-Rechnung fest. Sie beträgt standardmäßig **50,00 EUR**. Dieser Wert gilt auch für bestehende Prozessversionen ohne eigenes Feld. Änderungen wirken nach der Signatur auf neue Rechnungen. Bei 0,00 EUR braucht jeder Verzicht eine Leitungsfreigabe.

Öffne als Kasse **Zahlung erfassen** und trage den tatsächlichen Zahlungseingang und das Buchungsdatum ein. Nach einer Teilzahlung findest du die passende Aktion auch direkt im Drei-Punkte-Menü bei **Prüfung und Freigabe**. Wähle **Restbetrag erlassen**, **Verzicht beantragen** oder bei fristgerechtem Abzug **Skonto gewähren**. Dabei wird keine weitere Zahlung gebucht. Die App verwendet dann das Datum des letzten erfassten Eingangs.

| Situation | Auswahl und Wirkung |
| --- | --- |
| Der Rest soll eingefordert werden | **Offen lassen** ist vorausgewählt. Nur der Zahlungseingang wird gebucht. |
| Der Abzug entspricht dem vereinbarten Skonto und die Zahlung ging spätestens am letzten Skontotag ein | **Skonto gewähren** gleicht die Rechnung unabhängig von der Kassengrenze aus. |
| Rest bis einschließlich Kassengrenze | **Restbetrag erlassen** wählen, den Verzicht begründen und in der Prüfansicht ausdrücklich bestätigen. |
| Rest über der Kassengrenze | **Verzicht beantragen** wählen, begründen und bestätigen. Die Kasse erfasst die Zahlung sofort. Der Rest bleibt bis zur Entscheidung offen. |

Beispiel für verspätetes Skonto bei 119,00 EUR und 2 % bis 30.12. Gehen am 31.12. nur 116,62 EUR ein, zählt der Verzicht auf 2,38 EUR zur Kassengrenze. Das gilt auch für abweichende Restbeträge und Rechnungen ohne Skonto.

Die zuständige Leitung sieht **Verzicht auf Restbetrag prüfen** in ihren Aufgaben. Eine Selbstfreigabe ist ausgeschlossen. Bei mehreren betroffenen Leitungen müssen alle zustimmen. Fehlt eine unabhängige Leitung, erfasse die Teilzahlung mit **Offen lassen** und kläre die Zuständigkeit vor dem Antrag. Während der Prüfung pausieren Mahnungen. Die Kasse kann den Antrag zurückziehen. Bei Ablehnung bleibt der Rest offen. Eine neue Zahlung macht den Antrag für den bisherigen Restbetrag ungültig.

Nach dem Ausgleich weist das Budget nur den tatsächlichen Zahlungseingang als Einnahme aus. Der Prozess zeigt neben dem Betrag das Buchungsdatum. Unter jedem Eintrag steht, wer die Zahlung erfasst, den Verzicht beantragt oder die Freigabe erteilt hat, jeweils mit Datum und Uhrzeit.

Die Kasse sieht die **Begründung** direkt unter **Verzicht bestätigt** oder bei einer Leitungsfreigabe unter **Verzicht beantragt**. Die zuständige Leitung sieht die Begründung bei der Prüfung des Antrags. Gib in der Begründung daher nur Angaben an, die die Leitung für ihre Entscheidung braucht. Interne Zahlungsnachweise bleiben der Kasse vorbehalten. Das gilt auch im Änderungsverlauf und bei älteren Rechnungsständen. Normale Kommentare zu Freigabeschritten sind für alle Personen mit Leserechten an der Rechnung sichtbar.

Wählt die Leitung **Ablehnen**, kann sie die Ablehnung mit oder ohne Begründung bestätigen. Ein eingetragener Text steht unter **Verzicht abgelehnt**. Die Kasse und die ablehnende Person können ihn auch nach einer weiteren Zahlung oder einem erneuten Antrag im Prozessverlauf nachlesen.

Der Restverzicht setzt eine positive Zahlung voraus und ist bei bereits berücksichtigten Gutschriften oder Verrechnungen ausgeschlossen.

## Eigenständige Gutschrift

Die Abrechnung durch den Leistungsempfänger ist standardmäßig deaktiviert. Admin oder Kasse kann sie in den Rechnungsprozessen für Kassiere oder alle Berechtigten freischalten. Kläre die Vereinbarung mit dem Leistungserbringer vorab. Wähle anschließend unter **Rechnungsausgang → Neue Rechnung** im Drei-Punkte-Menü die Gutschrift aus. Nach der Vorschau läuft die Freigabe im **Rechnungseingang**. Die Kasse dokumentiert erst die Zustellung und danach die Auszahlung.

## Interne E-Mails und persönliche Benachrichtigungen

Der Benachrichtigungsdienst plant offene Aufgaben, der Maildienst versendet sie. Prüfe bei fehlenden Mails beide Dienste, das aktive [Postfach](POSTFACH.md), die E-Mail-Adressen, persönliche Einstellungen und die aktuelle Zuständigkeit. Interne Benachrichtigungen ersetzen keine fachliche Freigabe. Kundenversand und die spätere Bestätigung des Zahlungseingangs sind getrennte Schritte.
