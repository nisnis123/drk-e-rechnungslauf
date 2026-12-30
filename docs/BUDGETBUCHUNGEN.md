# Einnahmen und Ausgaben ohne Rechnung erfassen

Die Kasse kann mehrere Spenden oder Gebühren gemeinsam mit Rechnungszahlungen über den [Bankimport](BANKIMPORT.md) erfassen.

Unter **Verein → Budgets → Buchungsübersicht** kannst du bereits erfolgte Zahlungen erfassen und einem Budget zuordnen, sofern sie noch nicht über eine Rechnung in der App erfasst sind. Beispiele sind Mitgliedsbeiträge des Kreisverbands, Bankgebühren oder eine Lastschrift aus einem bereits genehmigten Vertrag. Die Budgetübersicht verlinkt jede Budgetbezeichnung direkt mit ihrem Journal.

Neben **Buchungsübersicht** wählst du das Geschäftsjahr. Die Suche zeigt nur Budgets dieses Jahres, beim Öffnen standardmäßig die des laufenden Geschäftsjahres. Ein Direktlink öffnet das Jahr des verlinkten Budgets.

Wenn du ein Budget ausgewählt hast, kannst du über die Jahresauswahl zwischen dem ursprünglichen Budget und seinen Übernahmen wechseln. Das funktioniert auch nach einer Umbenennung. Fehlt eine eindeutige Zuordnung, bleibt die Auswahl leer. Buchungen vergangener Jahre kannst du nur ansehen.

## Rückzahlungen zu Ausgangsrechnungen

Bei einer bereits bezahlten Ausgangsrechnung zeigt die Buchungsübersicht die Teilgutschrift oder das Storno nach bestätigter Zustellung als **Einnahmenminderung** an der Originalrechnung. Erst wenn die Kasse die Rückzahlung bestätigt, sinken die vereinnahmten Beträge in der Budgetübersicht und der Buchungsübersicht um den zurückgezahlten Betrag. Das Ausgabenbudget bleibt unverändert. Erfasse dafür keine zusätzliche Buchung.

## Lieferantengutschriften im Budgetjournal

Eine eigenständige Gutschrift erfasst du in den **Eingangsrechnungen**.
Die Erfassung reserviert keine Ausgaben. Nach der Freigabe bestätigt die Kasse
den Zahlungseingang oder die Verrechnung mit einer offenen Rechnung derselben
Gegenpartei und Währung. Eine Verrechnung braucht einen Nachweis.

Standardmäßig zählt der bestätigte Betrag als **Einnahme**. Nur die Kasse kann
vor der ersten Buchung **Als Ausgabenminderung buchen** auswählen. Dann erhöht
der bestätigte Betrag das verfügbare Ausgabenbudget und erscheint als negative
Ausgabe im Journal. Bei Teilbeträgen bleibt die Buchungsart für den gesamten
Beleg gleich. Jede Teilbuchung zählt in ihrem Buchungsjahr. Bei mehreren
Budgets verteilt das System den Betrag centgenau auf die offenen Anteile.

## Zuständigkeiten

- Personen mit der Rolle **Kassier** dürfen in allen Budgets buchen und stornieren.
- Budgetverantwortliche dürfen dies für Budgets ihrer Organisationseinheit und ihrer untergeordneten Einheiten. Grundlage ist die Verantwortlichkeitszuordnung in der App; eine bloße Mitgliedschaft genügt nicht.
- Personen mit Budget-Lesezugriff können das Journal ihres Zuständigkeitsbereichs lesen. Sekretariat und Admin erhalten durch ihre Rolle allein kein Buchungsrecht. Eine zusätzliche Kassierrolle oder Zuständigkeit kann dieses Recht geben.

## Eine Zahlung buchen

1. Das Budget über die Autovervollständigung auswählen.
2. **Ausgabe buchen** oder **Einnahme buchen** öffnen.
3. Betrag in EUR, tatsächliches Zahlungsdatum, Zahlungsart, Gegenpartei, Verwendungszweck und Beleg- bzw. Kontoauszugsreferenz angeben. Bei Einnahmen kann auch ein Lastschrifteinzug angegeben werden.
4. Für Ausgaben zusätzlich die bestehende Freigabe oder Buchungsgrundlage dokumentieren, etwa Vertrag, Beschluss und freigebende Person. Bestätigen, dass die Zahlung erfolgt und noch nicht anderweitig in der App erfasst ist.
5. **Verbindlich buchen**. Das Journal zeigt die gespeicherte Buchung mit Nummer, Person und Erfassungszeitpunkt.

Für manuelle Buchungen ist ein freigegebenes Budget des laufenden Geschäftsjahres erforderlich. Im Bankimport gibt es eine Ausnahme für erkannte Spendeneingänge auf dem [vorläufigen Standardbudget für Spenden](BANKIMPORT.md#standardbudget-für-spenden). Vergangene Jahre können im Journal nachgelesen werden. Neue Buchungen und Stornos sind dort gesperrt.

Das Zahlungsdatum muss innerhalb des Budgetzeitraums liegen und darf nicht in der Zukunft liegen (Zeitzone Europe/Berlin). Ein archiviertes Budget muss der Kassier für neue Buchungen reaktivieren. Bereits erfolgte Ausgaben dürfen das verfügbare Budget überschreiten; die Erfassung warnt davor, und die Budgetübersicht weist die Überschreitung aus.

Die Erfassung führt keine Bankzahlung aus und erteilt keine neue Rechnungsfreigabe. Noch zu genehmigende Rechnungen gehören in den Rechnungseingang. Dessen Vier-Augen-Regel bleibt unverändert. Eine bereits in der App erfasste Rechnung darf bei ihrer Zahlung nicht zusätzlich hier gebucht werden, da sie das Budget bereits belastet bzw. als Einnahme berücksichtigt wird.

Bei gesperrten Budgets ist die bestehende Vorstandfreigabe in der Buchungsgrundlage
zu dokumentieren. Eine bereits erfolgte Zahlung muss vollständig erfasst werden
können; die Buchung hebt die Sperre nicht auf und erteilt keine neue Freigabe.
Siehe [Budgetampel](BUDGETAMPEL.md).

## Wirkung auf das Budget

Ausgaben senken das verfügbare Ausgabenbudget. Einnahmen erhöhen die separat ausgewiesenen Einnahmen und die Erfüllung des Einnahmenziels. Sie verändern das genehmigte Ausgabenlimit nicht automatisch. Dieses Limit verwaltet weiterhin der Kassier in der Budgetverwaltung.

In der Budgetübersicht werden je Bereich die Budgets des gewählten Zeitraums zusammengefasst. Einnahmen und Ausgaben haben jeweils einen eigenen Maßstab: 100 % entsprechen dem Einnahmenziel beziehungsweise dem Ausgabenbudget dieses Bereichs. Beide Planbeträge stehen direkt am jeweiligen Balken. Die Balken verschiedener Bereiche werden unabhängig voneinander dargestellt.

Bezahlte Beträge sind ausgefüllt, offene Rechnungen schraffiert. Erst wenn beide zusammen den jeweiligen Plan überschreiten, zeigt eine senkrechte Linie die ursprüngliche Plangrenze innerhalb des Balkens. Bei einem Plan von 0 EUR liegt diese Grenze am Balkenanfang. Fehlt für mindestens ein zusammengefasstes Budget das Einnahmenziel, steht dort „Nicht festgelegt“; die Beträge werden weiterhin angezeigt, aber kein prozentualer Einnahmenfortschritt berechnet.

Die Übersicht im Journal zeigt ausschließlich die zusätzlichen Buchungen abzüglich der Stornierungen, unabhängig vom Suchfilter. Die Budgetübersicht und ihre Exporte enthalten Rechnungen und zusätzliche Buchungen gemeinsam. Das Journal kann nach Art sowie Verwendungszweck, Gegenpartei, Referenz, Buchungsgrundlage und Stornogrund durchsucht werden.

## Fehler berichtigen

Buchungen werden nicht überschrieben oder gelöscht. Über **Stornieren** wird mit einer erforderlichen Begründung eine Gegenbuchung angelegt. Original und Storno bleiben miteinander verknüpft. Danach gegebenenfalls mit den richtigen Angaben bzw. im richtigen Budget neu buchen. Korrekturen sind auch für archivierte Budgets möglich.

Ein Storno gehört zum Zahlungsdatum und Budgetzeitraum des Originals; der tatsächliche Stornozeitpunkt und die ausführende Person werden gesondert aufgezeichnet. Jede Buchung kann nur einmal storniert werden. Ein Storno selbst wird nicht erneut storniert; bei Bedarf wird neu gebucht.

## Technischer Betrieb

Jede Zeile im Buchungsjournal `budget_bookings` verweist auf genau eine Buchung in `budget_entries` und erhält ein Audit-Ereignis. Budgetbetrag, Journal, Buchungssatz und Audit werden in einer Transaktion gespeichert. PostgreSQL sperrt Änderungen und Löschungen am Journal zusätzlich durch einen Trigger.

Anfragen enthalten eine einmalige Anfragenkennung. Derselbe Nutzer mit derselben Kennung und denselben Angaben erhält bei Wiederholung dieselbe Buchung; abweichende Angaben erzeugen einen Konflikt. Zeilensperren verhindern verlorene Beträge und doppelte Stornos bei gleichzeitiger Bearbeitung. Berechtigungen werden serverseitig erneut geprüft.

Geldbeträge werden mit Decimal und zwei Nachkommastellen verarbeitet. Die Erfassung ist auf EUR ausgelegt. Belege werden über eine Referenz nachvollziehbar zugeordnet; diese Funktion lädt keine zusätzlichen Belegdateien hoch und ersetzt keinen Bankimport.
