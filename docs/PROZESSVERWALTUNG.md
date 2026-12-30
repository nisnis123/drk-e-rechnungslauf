# Rechnungsprozesse und Freigaben

## Ablauf ansehen und ändern

Unter **Administration → Prozesse & Freigaben → Rechnungsprozesse** öffnet sich der Ablaufeditor. Die Versionsnummer zählt die Fassungen des Vereins. Der Regelstand gibt an, welche Optionen das signierte Dokument unterstützt. Bestehende Signaturen bleiben gültig. Erweiterte Optionen verwenden Regelstand 4.

1. Wähle **Änderung vorbereiten** oder bei der ersten Einrichtung **Standard vorbereiten**. Es gibt einen gemeinsamen Entwurf. Die aktive Version bleibt bis zur Signatur in Kraft.
2. Wähle Eingang oder Ausgang und einen Rechnungsfall. Ein Schloss markiert die fest vorgegebene Funktion und Zuständigkeit. Du kannst die Texte anpassen. Besondere Aktionen wie die Bestätigung einer Lastschrift haben eigene Bezeichnungen.
3. **Prüfung einfügen** setzt eine manuelle Prüfung vor den ausgewählten Schritt. Ziehe die Karte an die gewünschte Stelle oder wähle unter **Position vor** den nächsten Schritt. Die Zahlung bleibt der Abschluss. Auch die erste Stelle ist möglich. Pflichtprüfungen müssen vor der ersten optionalen Zahlungserinnerung stehen. Bei älteren signierten Abläufen wird eine noch offene Prüfung vorgezogen, ohne die signierte Position zu ändern.
4. Über **Auf weitere Fälle anwenden** erzeugst du unabhängige Kopien. Sie stehen vor dem gleichen Finanzschritt, sonst am Anfang. Prüfe für jede Kopie die Erreichbarkeit und die Bedingungen.
5. Die **Regelmatrix** zeigt alle neun Fälle. Die Administration kann eigene Ausgangsgrenzen und zusätzliche Leitungsfreigaben für hohe EUR-Ausgänge aus Wahlamtsbudgets und der Kasse festlegen. Bei Verteilung zählen immer die Gesamtsumme und die einzelnen Budgetfreigaben.
6. Im **Fallassistenten** kannst du auch ungespeicherte Eingaben testen und denselben Beleg mit der aktiven Fassung vergleichen. Der Server wählt die Schritte wie bei der Erfassung. Es entstehen keine Rechnungen, Buchungen oder Mails. Ein konkretes Budget zeigt die aktuell besetzten Stellen. Persönliche Rechte, Unabhängigkeit und tatsächliche Zustellung werden am Beleg geprüft.
7. Unter **Änderungen prüfen** siehst du den Vergleich und kannst als Admin Name und Notiz ändern. Speichere den geprüften Stand. Die zuletzt speichernde berechtigte Person wählt **Erneut anmelden** und bestätigt innerhalb von fünf Minuten **Signieren und aktivieren**. Für Entra ist [auth_time](ANMELDUNG.md) erforderlich. Eine weitere Speicherung entwertet die Bestätigung.

**Entwurf löschen** findest du unter **Änderungen prüfen** sowie bei geöffnetem Entwurf unter **Versionen**. Die Administration kann jeden gemeinsamen Entwurf löschen. Die Kasse kann eigene reine Wertgrenzenentwürfe löschen. Eine Bestätigung ist erforderlich. Bei einer zwischenzeitlichen Änderung stoppt der Server den Vorgang. Die Nummer wird nicht wieder vergeben. Unter **Versionen** kannst du frühere signierte Fassungen ab Regelstand 3 öffnen und als neuen Entwurf übernehmen, wenn kein Entwurf existiert.

Bei einem Speicherkonflikt lassen sich voneinander unabhängige Einstellungen zusammenführen. Änderungen innerhalb desselben Ablaufs werden zusammen ausgewählt, damit die Reihenfolge erhalten bleibt. Laufende Rechnungen behalten ihre Version. Zulässige Korrekturen können innerhalb der gebundenen Fassung einen anderen Pfad ergeben. Bei der Übernahme unversionierter Belege prüft die Anwendung Richtung, Betrag, Währung, belegbare Sondermerkmale, Schrittfolge und Rechte. Unklare Vorgänge bleiben unter **Versionen → Bestandsprozesse** zur manuellen Prüfung stehen.

## Zusatzprüfungen und Zuständigkeiten

- **Eine Stelle** genügt bei einer normalen Mehrfachauswahl. **Alle Stellen** erhalten jeweils einen Schritt. Dieselbe Person kann mehrere Rollen erfüllen. **Zwei verschiedene Personen** erfordert zwei unabhängige Bestätigungen. Zusätzlich lassen sich Ersteller und frühere Prüfer ausschließen. App-Rollen setzen weiterhin [Zugriff auf den Beleg](BERECHTIGUNGEN.md) voraus. Für explizit zuständige Einheiten gilt der unten beschriebene temporäre Zugriff.
- **Bedingungen** beziehen sich auf die Bruttosumme einschließlich der angegebenen Unter- und Obergrenze. In einem Fremdwährungsfall muss bei Betragsregeln die Währung feststehen. Eine der ausgewählten Organisationseinheiten oder eines der ausgewählten Budgets muss zutreffen. Mehrere passende Prüfungen werden in Reihenfolge ausgeführt. Bei **Einzeln je betroffenem Budget** ist ausschließlich die Budgetverantwortung zuständig.
- **Prüfliste und Fristen** erlaubt bis zu acht Punkte und einen verpflichtenden Kommentar. Für interne Erinnerungen und Eskalationen zählen eingetragene Arbeitstage von Montag bis Freitag. Ohne Eingabe gelten vier Kalendertage bis zur Erinnerung und drei weitere bis zur Eskalation. Die persönlichen Benachrichtigungsregeln bleiben wirksam.
- **Rückfragen** richten sich an die erstellende Person. Eine Antwort oder begründete Rücknahme lässt die Prüfung offen. Nur eine spätere ausdrückliche Bestätigung schließt sie ab.
- **Vertretungen** werden bei den Zuständigkeiten der Organisationseinheit als befristete direkte Verantwortung gepflegt. Die Zuordnung gewährt die entsprechenden Rechte einschließlich der Untereinheiten vom Start- bis zum Enddatum nach Berliner Ortszeit. Andere Zuordnungen bleiben wirksam.
- Unter **Einstellungen** legst du zusätzliche Pflichtfelder für alle Eingänge oder nach Beleg- und Zahlungsart fest. Passende Regeln addieren sich. Der eigene Tab **Weitere Rechnungseinstellungen** bündelt Jahreswechsel und eigenständige Gutschriften. Änderungen werden sofort ohne Prozesssignatur gespeichert und bestätigt. Bei Fehlern wird die letzte bestätigte Einstellung angezeigt.

### Welche Zustimmung genügt?

| Auswahl bei Kasse und Sekretariat | Beispiel |
|---|---|
| Eine der ausgewählten Stellen | Eine Person aus dem Sekretariat bestätigt. Damit ist der Schritt abgeschlossen. |
| Alle ausgewählten Stellen | Erst bestätigt die Kasse, dann das Sekretariat. Eine Person mit beiden Rollen darf beide Bestätigungen abgeben. Mit **Bisherige Prüfer ausschließen** müssen verschiedene Personen handeln. |
| Zwei verschiedene Personen | Zwei Personen aus der Kasse genügen ebenfalls. Eine einzelne Person mit beiden Rollen genügt nie. |

### Controlling bei Beträgen über 1.000 €

Für alle EUR-Eingänge wähle **Regelmatrix → Wertgrenze hinzufügen → Eingang → Über → 1.000 → Freigabe** und suche nach Controlling. Gib im Betragsfeld `1000` ohne Tausendertrennzeichen ein. Bei 1.000,00 € greift die Regel noch nicht, bei 1.000,01 € ist die zusätzliche Freigabe vor der Zahlung erforderlich. **Ab** zählt den Grenzbetrag mit. Bei Ausgängen greifen zusätzliche Regeln vor dem Versand, auch wenn sonst Direktversand erlaubt wäre. Mehrere passende Regeln gelten gemeinsam. Über die Mülltonne lässt sich eine Zusatzregel wieder entfernen.

Für einen bestimmten Rechnungsfall oder eine andere Position füge stattdessen im Ablaufeditor einen Schritt ein. Entferne die voreingestellte Budgetverantwortung, wenn ausschließlich Controlling zustimmen soll. Suche unter **Zuständigkeit** die Einheit. Enter übernimmt den ersten Treffer, die Mülltonne entfernt die gewählte Zeile. **Bedingungen** legen fest, wann der Schritt läuft. Eine dort ausgewählte Einheit bezieht sich auf das Budget der Rechnung, unabhängig davon, wer bestätigt.

- **Freigabe** gibt den aktuell verantwortlichen Personen der ausgewählten Einheit während des offenen Schritts Zugriff auf den Beleg. Die Zuordnung verleiht keine allgemeine Berechtigung für das fremde Budget. Die oberste Einheit trägt den Namen aus der Organisationsstruktur. Rechte zum Lesen oder Bearbeiten dieser Struktur sind keine Freigaberollen.
- **Nur per E-Mail informieren** benachrichtigt die Verantwortlichen beim Erreichen des Schritts. Die Nachricht enthält Belegnummer, Betrag, Währung und Hinweis. Sie erteilt keinen Belegzugriff und erfordert keine Bestätigung. Für die Zustellung müssen aktive Verantwortliche mit E-Mail-Adresse hinterlegt sein.
- Für einen **Ausgang ohne Betragsgrenzen** aktiviere eigene Ausgangsgrenzen und entferne dort Information und Freigabe. Entferne gegebenenfalls auch separate Ausgangsregeln. Inaktive Standardfälle bleiben mit ihren Schritten hinterlegt. Bei Reaktivierung werden die Bedingungen erneut geprüft.

### Jahreswechsel und Budgetampel

Eine Budgetbedingung folgt der gespeicherten Übernahmekette auch über mehrere Jahre und bei Umbenennung. Hat ein neues Budget keine Verbindung zum bisherigen Budget, gilt diese Bedingung dafür nicht. Die allgemeinen Regeln für den jeweiligen Rechnungsfall bleiben wirksam. Für alle Budgets einer Abteilung kannst du die Einheit als Bedingung auswählen. Bei einer offenen Vorjahresrechnung bleiben die aufgenommenen Budgetprüfungen erhalten, auch wenn der Abschluss im neuen Jahr die Buchung dem Nachfolgebudget zuordnet.

Im Fallassistenten berücksichtigt die Budgetampel den bisherigen Verbrauch einschließlich offener Belastungen und den neuen EUR-Betrag. Bei Verteilung teilt die Simulation die Summe centgenau gleichmäßig auf. Eine Sperre oder ein vorläufiger Haushalt erscheint als farbiger Zusatzschritt vor der Zahlung. Fremdwährungen werden für die Vorschau nicht in Euro umgerechnet. **Sperre zusätzlich simulieren** testet den Sonderfall unabhängig vom tatsächlichen Stand.

## Beispiel für eine zusätzliche Sachprüfung

Öffne **Eingang → Über 1.000 €**, wähle Budgetfreigabe und füge davor eine Prüfung ein. Wähle das Sekretariat, entferne die voreingestellte Budgetverantwortung und setze den Mindestbetrag auf 2.500 €. Teste 2.499,99 € und 2.500 €. Nur der zweite Fall enthält die Sachprüfung. Die Leitungsfreigabe bleibt in beiden Fällen bestehen.

## Vollständige Zuordnung beim Bankimport

Im aktuellen Standard kann ein Admin im Entwurf **Zuordnung jedes Umsatzes verlangen** einschalten. Speichere und signiere die neue Version. Die aktive Regel gilt beim [Bankimport](BANKIMPORT.md#prüfliste-und-zuordnungspflicht) für das gewählte Konto, unabhängig von der Prozessversion der zugeordneten Rechnungen. Bereits erfasste und ausgeschlossene Umsätze sowie ausdrücklich bestätigte Dopplungen blockieren die Prüfung nicht. Standardmäßig kann die Kasse einzelne Umsätze offen lassen.

## Manuelle Zahlungsbestätigung

Die Kasse dokumentiert eine bereits erfolgte Zahlung direkt am Beleg. Angenommen, Anna ist die einzige Kassenperson und hat das Budget für eine Rechnung über 300 € freigegeben. Ben erteilt die unabhängige Leitungsfreigabe.

- **Regel für Kontonachweise übernehmen** übernimmt die bisherige Kopplung. Ist die zusätzliche Kassenperson beim Kontonachweis ausdrücklich vorgeschrieben, braucht Anna auch manuell eine zweite Kassenperson. Sonst gilt die nachfolgend beschriebene Ausnahme.
- **Keine Bestätigung durch frühere Finanzprüfer** verlangt eine weitere Person aus der Kasse, die weder Budget- noch Leitungsfreigabe erteilt hat. Anna und Ben dürfen die Zahlung nicht bestätigen.
- **Ausnahme nach unabhängiger Leitung** erlaubt Anna die Bestätigung nach Bens Zustimmung. Solange Ben nicht zugestimmt hat, bleibt der Abschluss gesperrt. Gibt es mehrere Kassenpersonen, muss eine andere Kassenperson übernehmen.

## Zahlungsabschluss per Kontoauszug

Im aktuellen Standard kann ein Admin im Entwurf **Mit Kontonachweis zulässig** aktivieren. Damit darf die Person aus der Kasse, die die Rechnung freigegeben hat, auch den [Bankimport](BANKIMPORT.md) bestätigen. Der Verlauf zeigt das System mit dem Nachweis „Kontoauszug“ und dokumentiert, wer die Datei bestätigt hat. Wer die Überweisung bei der Bank ausgelöst hat, lässt sich daraus nicht ableiten.

**Abschluss mit Kontonachweis und manuelle Zahlungsbestätigung sind getrennt wählbar.** Der Editor erhält die bisherige Bestandsregel bei anderen Änderungen. In alten Fassungen kann eine ausdrücklich ausgeschaltete Kontonachweisregel auch eine zweite Kassenperson für die manuelle Zahlung verlangen. Beim Ändern der Kontonachweisregel im Editor bleibt die bisherige manuelle Wirkung erhalten. Eine strikte manuelle Trennung verlangt eine Person aus der Kasse, die weder Budget- noch Leitungsfreigabe erteilt hat. Offene Sachprüfungen und Finanzfreigaben bleiben in jedem Fall erforderlich.

Bei bereits vor der Freigabe verbuchten Zahlungen zeigt **Zahlungsausgang bestätigt** den Kontonachweis. Wird nach der sachlichen Prüfung eine Leitungsfreigabe erforderlich, prüft die Leitung die Rechnung in einem eigenen Schritt. Der Systemabschluss erfolgt erst nach der letzten erforderlichen Freigabe und nur bei vollständigem Ausgleich. In älteren Prozessversionen ohne den Schalter reicht dafür der bereits vorliegende Kontoauszug auch bei Personenidentität. Ist die Option ausdrücklich deaktiviert, prüft bei Personenidentität weiterhin eine zweite Person aus der Kasse den Nachweis.

## Welche Freigaben sind nötig?

Die Standardgrenzen gelten für EUR. Ab **500 Euro einschließlich** wird die Leitung informiert, erst **über 1.000 Euro** ist eine zusätzliche Freigabe vorgesehen. Admins und bei einem bereits aktiven Prozess ab Regelstand 3 auch Kassiere können die Grenzen ändern. Die untere muss positiv und kleiner als die obere sein. Die Kasse kann ausschließlich die vorhandenen EUR-Wertgrenzen bearbeiten und signieren. Die Kassengrenze für den Verzicht auf Restbeträge legt die Administration separat fest.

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

**Ausgehende Teilgutschriften** kannst du an der Originalrechnung unter **Prüfung und Freigabe → ⋯ → Teilgutschrift erstellen** anlegen. Wähle die betreffenden Positionen und Mengen aus und kontrolliere die Vorschau. Bei einer offenen Rechnung sinkt der offene Betrag mit der bestätigten Zustellung.

**Bei einer bereits bezahlten Ausgangsrechnung** legt die Kasse die Teilgutschrift an. Für eine vollständige Korrektur ohne vorherige Teilgutschrift gibt es im selben Menü **Stornorechnung erstellen**. Der Rückzahlungsvorgang erscheint im **Rechnungseingang**.

1. Über **Zur Originalrechnung** gelangst du direkt zum Ausgangsbeleg. Bis zur ersten Freigabe kann die Kasse unter **⋯ → Teilgutschrift überarbeiten** die Teilgutschrift ändern und die Vorschau erneut prüfen. Die Belegnummer bleibt erhalten.
2. Die Freigabe allein versendet keine E-Mail. Nach allen Freigaben wählen die Kasse oder die zuständigen Budgetverantwortlichen **Beleg prüfen und versenden**. Prüfe Empfänger, Anhänge und Nachricht und wähle **E-Mail senden**. Hast du den Beleg bereits anders zugestellt, wähle **Externe Zustellung dokumentieren** und hinterlege den Nachweis.
3. Sobald die Zustellung bestätigt ist, kann die Kasse die erfolgte Rückzahlung bestätigen. Die [Einnahmenminderung](BUDGETBUCHUNGEN.md#rückzahlungen-zu-ausgangsrechnungen) wird der Originalrechnung zugeordnet.

Unter **Zahlung erfassen** trägst du den tatsächlich eingegangenen Betrag ein. Bei einer Teilzahlung bleibt der Rest offen, ein bestätigter Mehrbetrag erscheint als Guthaben. Unter **Korrekturen und Rückzahlungen → Kasse** kannst du eine Rückzahlung mit Datum und Nachweis bestätigen oder das Guthaben mit einer offenen Rechnung derselben Partei in derselben Währung verrechnen. Die Überweisung selbst erfolgt außerhalb der App.

### Zahlungseingang und Erinnerungen bei Ausgangsrechnungen

Unter **Einstellungen** kannst du die erste Erinnerung relativ zur Fälligkeit und einen Mindestabstand zur zweiten in Kalendertagen festlegen. Negative Werte bei der ersten Stufe erlauben den Versand vor Fälligkeit. Leere Felder lassen die bisherigen Fristen bestehen. Der Ablauf versendet keine automatische Kundenmail.

Im Standard steht nach dem Versand **Zahlungseingang bestätigen** im Vordergrund. Drei Kalendertage vor Fälligkeit wechselt die Anzeige zu **Erste Erinnerung versenden**. Du kannst in beiden Phasen **Zahlung erfassen** oder über **Weitere Optionen** selbst eine Erinnerung versenden. Nach der ersten regulären Erinnerung wird auch **Mahnverfahren dokumentieren** sichtbar.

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

Die Abrechnung durch den Leistungsempfänger ist standardmäßig deaktiviert. Admin oder Kasse kann sie unter **Weitere Rechnungseinstellungen** für Kassiere oder alle Berechtigten freischalten. Kläre die Vereinbarung mit dem Leistungserbringer vorab. Wähle anschließend unter **Rechnungsausgang → Neue Rechnung** im Drei-Punkte-Menü die Gutschrift aus. Nach der Vorschau läuft die Freigabe im **Rechnungseingang**. Die Kasse dokumentiert erst die Zustellung und danach die Auszahlung.

## Interne E-Mails und persönliche Benachrichtigungen

Der Benachrichtigungsdienst plant offene Aufgaben, der Maildienst versendet sie. Prüfe bei fehlenden Mails beide Dienste, das aktive [Postfach](POSTFACH.md), die E-Mail-Adressen, persönliche Einstellungen und die aktuelle Zuständigkeit. Interne Benachrichtigungen ersetzen keine fachliche Freigabe. Kundenversand und die spätere Bestätigung des Zahlungseingangs sind getrennte Schritte.
