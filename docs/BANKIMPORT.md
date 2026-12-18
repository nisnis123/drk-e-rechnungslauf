# Bankumsätze importieren

Die Kasse öffnet im Dashboard **Kontoauszug hochladen** oder wählt **Verein → Budgets → Bankimport**. Verwende denselben Kontoauszug wie für die Buchhaltung. Die App erfasst Ein- und Ausgänge im Rechnungslauf. Sie löst keine Banküberweisung aus. Für die Buchhaltungssoftware kannst du die Originaldatei unverändert weiterverwenden.

## Auswahl vorbereiten

1. **Auszug laden.** Prüfe das angezeigte Konto und den Zeitraum. Enthält die Datei mehrere Konten, wähle eines. Für ein weiteres Konto lädst du die Datei anschließend erneut. Bei unbekannten CSV-Spalten kannst du die Felder zuweisen und optional die Spaltenpositionen im Browser speichern.
2. **Treffer prüfen.** Die App sucht vollständige Rechnungsnummern in Verwendungszweck und Referenz. Zusätzlicher Text, übliche Trennzeichen und Wiederholungen derselben Nummer sind zulässig. Eine eindeutige Aufteilung, passende Zahlungsrichtung und widerspruchsfreie Angaben führen zur Vorauswahl. Ein abweichender Name oder ein abweichendes bekanntes Konto, eine unklare Nummer oder eine mögliche Doppelbuchung erfordern eine Prüfung. Wähle einzelne Treffer über das Häkchen ab. Das Häkchen in der Kopfzeile betrifft nur buchbare Zuordnungen im sichtbaren Filter.
3. **Ausnahmen vergleichen.** Ein Klick auf die Gegenpartei oder die drei Punkte am rechten Zeilenende öffnet den Direktvergleich. Hier kannst du einen Tippfehler beurteilen, Rechnungen entfernen oder nach Nummer, Name oder Betrag suchen. Prüfe bei mehreren Raten zuerst die älteste. Der angezeigte Rest berücksichtigt vorausgehende ausgewählte Zahlungen. Bei Sammelzahlungen müssen alle Teilbeträge zusammen genau den Bankbetrag ergeben. Bei einer eindeutigen Rechnung wird ein geringerer Betrag als Teilzahlung verbucht. Entspricht der Betrag genau einem fristgerechten Skontobetrag, schlägt die App den Ausgleich mit Skonto vor. Sie verwendet den Buchungstag und berücksichtigt auch Skonto in eindeutigen Sammelzahlungen. Bei vollständiger Zahlung bleibt der Skontoabzug null. Überzahlungen prüfst du einzeln.
4. **Spenden und Gebühren zuordnen.** Tippe im Suchfeld der Zeile den Budgetnamen oder die Budgetnummer ein. Wähle einen Vorschlag aus. Die gleiche Suche gibt es im Direktvergleich. Mit „Angaben bearbeiten“ blendest du die Buchungsfelder direkt unter der Zeile ein. Mit „Angaben einklappen“ blendest du sie wieder aus. Kontrolliere die vorbelegten Angaben und ergänze fehlende Felder. Für Ausgaben ist eine bereits vorliegende Freigabe oder Buchungsgrundlage nötig. Es gelten die Regeln für [manuelle Buchungen](BUDGETBUCHUNGEN.md). Zahlungen mit eindeutig erkannter Rechnung kannst du nicht zusätzlich auf ein Budget buchen.
5. **Auswahl prüfen.** Kontrolliere die beiden Summen und die Liste der Ziele. Filter grenzen nur die Ansicht ein. Die Bestätigung umfasst alle ausgewählten Zeilen des Kontos. Bei freiwilliger Zuordnung entfallen offene und abgewählte Umsätze. Mit dem Dateiwechsel verwirfst du auch den zwischengespeicherten Entwurf.
6. **Auswahl verbindlich buchen.** Die Ergebnisse verlinken auf die Rechnungen oder das Budgetjournal. Bei einem Konflikt bleiben alle zusammenhängenden Teile einer Zahlung oder Rechnungsgruppe ungebucht. Unabhängige Buchungen können erfolgreich sein. Lies die Datei zur erneuten Prüfung wieder ein.

## Prüfliste und Zuordnungspflicht

Der linke Balken zeigt den Stand für jede Zeile.

| Farbe | Bedeutung |
| --- | --- |
| Grün | Ausgewählt und vollständig zugeordnet. |
| Gelb | Zuordnung fehlt, ist unvollständig oder muss noch geprüft werden. |
| Grau | Bereits erfasst, als Dopplung bestätigt oder vom Import ausgeschlossen. |
| Rot | Der Betrag ist vor der erforderlichen Freigabe abgeflossen. Eine gültige Zuordnung zählt trotzdem als bearbeitet. Die [Nachprüfung](#zahlung-vor-der-freigabe) bleibt bestehen. |

Standardmäßig darfst du Umsätze offen lassen. Bei aktivierter [Zuordnungspflicht](PROZESSVERWALTUNG.md#vollständige-zuordnung-beim-bankimport) zählt die gesamte Prüfliste des gewählten Kontos. Klicke unten auf die Zahl der offenen Umsätze, um auch bisher ausgeblendete Zeilen zu sehen. Sobald alle buchbaren Umsätze zugeordnet oder als Dopplung bestätigt sind, kannst du **Auswahl prüfen** wählen. Zum Buchen muss mindestens eine Zahlung ausgewählt sein.

## Standardbudget für Spenden

Unter **Budgets verwalten** öffnest du das gewünschte Budget im laufenden Geschäftsjahr. Aktiviere **Standardbudget für Spenden** und speichere. Ist bereits eines eingestellt, zeigt der Hinweis vor dem Speichern dessen Namen und B-Nummer. Es gibt genau einen Platz für den Standard. Du kannst den Haken auch wieder entfernen. Bereits gebuchte Umsätze bleiben unverändert.

Der Import prüft zuerst die Rechnungen. Bei einem gebuchten Eingang ohne passenden Beleg, Rechnungsvorschlag oder Dublettenverdacht sucht er eindeutige Begriffe im Verwendungszweck, etwa „Spende“, „Geldspende“, „Weihnachtsspende“ oder „freiwillige Zuwendung“. „Keine Spende“, „Spendenbescheinigung“ allein und gemischte Zwecke wie „Mitgliedsbeitrag und Spende“ reichen nicht. Bei fehlendem Buchungstyp wertet der Import die Zahlungsrichtung und den Verwendungszweck aus. Erkannte Lastschriften und Rückgaben sind ausgeschlossen.

Die Zeile zeigt das vorausgewählte Budget und den Hinweis **Spende erkannt**. Mit dem Suchfeld änderst du die Zuordnung für diese Zahlung. Du kannst sie auch abwählen. Die Spende wird erst mit der gesamten Auswahl als manuelle Einnahme gebucht. Wechselt während der Prüfung das Standardbudget, wird ein noch auf den alten Standard gerichteter Vorschlag beim Buchen abgewiesen. Lies dann den Auszug erneut ein.

Zum 1. Januar folgt die Zuordnung automatisch dem verknüpften Folgebudget, auch bei deaktivierter allgemeiner Jahresübernahme. Ein neues Folgebudget startet vorläufig mit 0 € Planbeträgen. Ein bereits freigegebener Nachfolger behält seine Planung. Nur für erkannte Spenden im Bankimport darf die Kasse auf das vorläufige Spendenbudget buchen. Vor dem Archivieren oder Löschen eines Standardbudgets ändere oder entferne zuerst die Zuordnung.

## Zahlung vor der Freigabe

Bei regulären Eingangsrechnungen im aktuellen Prozess erkennt die App auch Bankumsätze mit noch offenen Freigaben. Die ausgewählte Position zeigt **Nachprüfung**. Der Import erfasst den Geldfluss einmalig. Am Beleg stehen der Restbetrag und **Bezahlt** oder **Teilzahlung erfasst**. Die Aufgabe bleibt zur sachlichen Prüfung und für die weiteren vorgesehenen Freigaben offen. Veranlasse keine zweite Zahlung.

- Bei **Lastschrift** holt die zuständige Person die fehlende Prüfung im normalen Ablauf nach.
- Bei **Überweisung** und unbekannter Zahlungsart erscheint zusätzlich ein roter Hinweis ganz oben in der nächsten Info-Mail an das zuständige oberste Gremium. Fehlt eine zustellbare Adresse, bleibt die betroffene Buchungsgruppe mit einem Fehler offen. Auch bei einer erst an einem späteren Kalendertag nachgeholten Freigabe gibt es einen Hinweis. Für denselben Buchungstag lässt sich keine Reihenfolge aus dem Datum ableiten.
- Unter **Prüfung und Freigabe** erscheint der bereits bestätigte Zahlungsausgang mit Zahlungsart, Betrag und Buchungstag vor der nachgeholten Freigabe. Ist eine **Leitungsfreigabe** nötig, wird sie nach der sachlichen Prüfung als eigener aktueller Schritt angezeigt. Auch eine erforderliche Vorstandfreigabe wegen Budgetsperre bleibt erhalten.
- Nach der letzten Freigabe schließt das System vollständig ausgeglichene Rechnungen mit dem Vermerk **System · Kontoauszug**. Der ursprüngliche Buchungstag bleibt erhalten. Bei einem Konflikt mit der ausdrücklich aktivierten [Vier-Augen-Regel](PROZESSVERWALTUNG.md#zahlungsabschluss-per-kontoauszug) prüft eine weitere Person aus der Kasse nur den vorhandenen Auszug. Für Teilzahlungen bleibt der Rest offen.

## Doppelbuchungen und Rückgaben

Erfolgreich übernommene Zeilen derselben Datei und eindeutige Kontoauszugsreferenzen sind gegen erneutes Buchen gesperrt. Mögliche Doppelbuchungen tragen den Status **Dopplung**. Klicke auf den Status, um die Daten im Direktvergleich zu prüfen. Gleicher Tag und Betrag können auch bei zwei verschiedenen Zahlungen vorkommen. Prüfe deshalb zuerst das Journal.

- Ist die Zahlung schon erfasst, wähle **Dopplung bestätigen**. Die Zeile bleibt für diesen Import ausgeschlossen. Mit **Rückgängig** kannst du sie wieder öffnen.
- Ist es eine eigene Zahlung ohne Rechnung, wähle ein Budget und setze den Haken bei **Ich habe die Übereinstimmung geprüft**. Mit **Eigenständige Buchung** übernimmst du den Umsatz in die Auswahl. Gebucht wird erst beim Abschluss des Imports.
- Gehört die Zahlung zu einer Rechnung, wähle den Beleg aus, bestätige die Prüfung und klicke auf **Rechnung zuordnen**.

Unter **Dopplungen** findest du beide Entscheidungen wieder.

Vormerkungen, unbekannte Buchungsstatus, Fremdwährungen, Nullbeträge und zukünftige Buchungen sind ausgeschlossen.

### Rücklastschriften und zurückgeholte Überweisungen

1. Öffne im Filter **Rückgaben** die orange markierte Zeile. Gleiche im Direktvergleich die vorgeschlagene Zahlung mit dem Auszug ab. Fehlt die Zuordnung, suche den Beleg. Stehen Zahlung und Rückgabe im selben Auszug, muss die ursprüngliche Zahlung zur Buchung ausgewählt sein.
2. Wähle bei Raten nur die betroffene Rate und bei Sammelzahlungen alle zurückgegebenen Anteile aus. Jeder ausgewählte Anteil wird vollständig zurückgebucht. Prüfe den angezeigten offenen Betrag. **Gewährtes Skonto zurücknehmen** ist vorausgewählt. Bleibt das Skonto bestehen, öffnet sich nur der tatsächlich zurückgegebene Zahlbetrag zusätzlich zum bisherigen Rest. Bei erneuter Zahlung gilt die ursprüngliche Skontofrist.
3. Prüfe eine ausgewiesene Gebühr getrennt. Wähle für die separate Ausgabe ein Budget und ergänze die Buchungsgrundlage. Deaktiviere die Ausgabe, wenn die Gebühr bereits separat erfasst ist. Bei einer Sammelrückgabe steht die Gebühr einmal bei der ersten ausgewählten Rechnung.
4. Bestätige **Vorgang wieder öffnen**, wähle **Rückgabe übernehmen** und prüfe die Auswahl vor dem verbindlichen Buchen. Ohne Import kann ausschließlich die Kasse am Beleg über **⋯ → Wegen Rückbuchung wieder öffnen** den Buchungstag, die Zahlungsart und den Nachweis eintragen.

Die Gegenbuchung bleibt mit der ursprünglichen Zahlung im Verlauf verknüpft. Dieselbe Zahlung lässt sich nur einmal zurückgeben. Erteilte Freigaben bleiben erhalten, ausstehende Prüfungen laufen weiter. Kommt eine Überweisung an einen Lieferanten zurück, erhält die zuständige Sachbearbeitung die Aufgabe **Bankverbindung prüfen**.

#### Nach der Rückbuchung einer Ausgangsrechnung

Die Kasse und die zuständigen Budgetverantwortlichen sehen dieselbe Aufgabe **Rückgabe klären**. Ist eine Gebühr ausgewiesen, wähle **Selbst übernehmen** oder **Weiterberechnen**. Der Betrag oben zeigt die Auswirkung sofort. Ohne Gebühr kannst du direkt fortfahren. Reguläre Mahnungen pausieren bis zur Entscheidung.

- **Zahlungserinnerung** öffnet die bearbeitbare Nachricht mit den Originaldateien. Bei Weiterberechnung steht die Gebühr separat im Text und erhöht beim Bestätigen den offenen Betrag. Die ursprüngliche Rechnung bleibt unverändert. Die Erinnerung verbraucht keine Mahnstufe. Weitere Mahnungen sind frühestens sieben Tage später möglich. Einen bereits erfolgten anderweitigen Versand kannst du mit Nachweis dokumentieren.
- **Überarbeiten** übernimmt die Daten in den Rechnungseditor. Prüfe bei Weiterberechnung zusätzlich die Gebührenposition und die Steuerangaben. Erst das erfolgreiche Speichern schließt den alten Vorgang intern und startet die Freigabe und den Versand mit neuer Rechnungsnummer. Es wird keine automatische Stornorechnung verschickt. Verbliebene Zahlungen oder Korrekturen müssen vor der Neuausstellung geklärt sein.
- **Vorgang einstellen** beendet die Forderung nach Bestätigung intern. Es wird keine Gebühr weiterberechnet und keine Nachricht verschickt.
- Ist der offene Betrag inzwischen ausgeglichen, schließe die Rückbuchung direkt ohne weitere Zahlungsaufforderung ab.

Kläre Gutschriften, Erstattungen, Überzahlungen und Verrechnungen über die jeweiligen [Korrekturprozesse](PROZESSVERWALTUNG.md#korrekturen-und-stornos). Bei einer bereits auf mehrere Haushaltsjahre verteilten Zahlung ist vor der Rückgabe die Jahreszuordnung zu klären. Ist die Zuordnung unsicher, lasse die Zeile aus.

## Dateien und Datenschutz

- Maximal 4 MiB und 500 Umsätze. Der Buchungstag gilt als Zahlungsdatum. Die Valuta kann davon abweichen. Nur gebuchte Euro-Umsätze sind buchbar.
- CSV mit Kopfzeile, Semikolon, Tabulator oder Komma, UTF-8 mit oder ohne BOM oder Windows-1252. Datumsformate sind `TT.MM.JJ` (2000 bis 2099), `TT.MM.JJJJ` oder `JJJJ-MM-TT`. Der Betrag trägt ein Vorzeichen oder steht getrennt in Soll und Haben. Bei fehlendem Status oder fehlender Währung bestätigst du die Voraussetzungen ausdrücklich.
- XML mit camt.053.001.02 bis .14 und üblicher ISO-20022-Struktur. Der Import prüft die benötigten Felder und die Summen detaillierter Sammler. Er führt keine vollständige XSD-Validierung durch. Bei unvollständiger Aufschlüsselung oder widersprüchlichen Beträgen bricht die Vorschau mit einem Hinweis ab.
- Der Browser speichert den Bearbeitungsstand der Prüfliste bis zu zwei Stunden ab dem Einlesen im Sitzungsspeicher des Tabs. Dazu gehören die Vorschau mit maskierten Konten, Namen und Verwendungszwecken, Zuordnungen, der Filter und der geöffnete Vergleich. Lade nach einer Unterbrechung denselben Tab erneut. Zum Laden der App, zur Rechnungssuche und zum Buchen brauchst du eine Verbindung. Eine verbindliche Bestätigung wird nie automatisch wiederholt.
- Beim Abmelden, Verwerfen oder nach der Buchungsantwort wird der Entwurf entfernt. Nach Ablauf, bei gesperrtem Speicher oder nach Schließen des Tabs kann ein erneutes Einlesen nötig sein. Die Vorschau ist an die angemeldete Person gebunden. Die App archiviert keine hochgeladene Bankdatei. Sie speichert die ausgewählten Buchungen, Änderungen im Protokoll und Prüfsummen zur Wiedererkennung. Prüfe den Buchungstext manueller Buchungen, da er im Budgetjournal sichtbar ist.

## Testfälle im lokalen Verein

Nach der [Einrichtung](ENTWICKLUNG.md#bankimport-ausprobieren) steht **Beispiel laden** nur in der lokalen Demo zur Verfügung. Die Nummern zählen die Umsätze ohne Kopfzeile. Die verbindliche Bestätigung ändert den Testverein dauerhaft.

### CSV · Nachprüfung · 9 Umsätze

Diese zweite Datei hat eigene Belege. Probiere sie auch dann aus, wenn die erste CSV schon verbucht wurde.

| Position | Erwartetes Ergebnis oder Testschritt |
| --- | --- |
| 1 | Zwei Belege über 107,10 € und 166,60 € ergeben 273,70 €. Die Aufteilung steht grün bereit. |
| 2 | Der Abschlag von 88,00 € lässt 138,10 € offen. |
| 3 | Der Eingang von 151,61 € gleicht den Beleg mit 3,09 € Skonto aus. |
| 4 | Bei eingerichtetem Standard sind die 64,00 € bereits dem Spendenbudget zugeordnet. Wähle über das Suchfeld ein anderes Budget, dann mit „Spend“ wieder das Spendenbudget. Öffne den Vergleich einer anderen Position und lade den Tab neu. Prüfe, ob Vergleich und Budget erhalten bleiben. |
| 5 und 6 | Vollzahlung trotz Skontoangebot über 166,60 € und gekürzte Zahlung über 198,25 € mit 4,05 € Skonto. |
| 7 und 8 | Lastschrift über 136,85 € und Überweisung über 148,75 € vor Freigabe. Beide bleiben zur Nachprüfung offen. Nur die Überweisung löst den Vorstandshinweis aus. |
| 9 | Öffne **Rückgaben** und prüfe **BI-2026-454** aus Position 3. Von 154,11 € Belastung entfallen 151,61 € auf die Zahlung und 2,50 € auf die Bankgebühr. Mit Skontorücknahme sind 154,70 € offen, ohne sie 151,61 €. Wähle für die Gebühr ein Budget und gib als Grundlage „Demovertrag Kontoführung“ ein. Prüfe nach dem Buchen den Verlauf, die Mahnpause und die separate Budgetausgabe. Beim erneuten Import ist die Rückgabe gesperrt. |

### CSV · 17 Umsätze

Beim ersten Durchgang sind die Positionen 1, 3, 5, 6, 7, 9, 11, 12, 13 und 14 vorausgewählt. Position 14 ist als Nachprüfung markiert.

| CSV-Position | Erwartetes Ergebnis oder Testschritt |
| --- | --- |
| 1 und 3 | Je 119,00 € Eingang und Ausgang mit passendem Beleg. |
| 2 | Der Sportverein schreibt 325 statt 352. Prüfe die hervorgehobene Abweichung und übernimm den Vorschlag. |
| 4 | Kontrolliere bei Spendenkreis Morgenrot die Zuordnung zu „DEMO · Spenden“ für 50,00 €. Ohne Standard kannst du das Budget direkt wählen. |
| 5 | Die automatische Aufteilung von 238,00 € ergibt 142,80 € und 95,20 €. Ändere einen Cent, um die Prüfung zu testen. |
| 6 | Nach 100,00 € Teilzahlung bleiben 114,20 € offen. |
| 7 und 13 | Skonto ist für Ausgabe und Einnahme vorausgewählt. Die Abzüge betragen 1,44 € und 2,14 €. |
| 8 | Bestätige eine Überzahlung von 6,50 € oder lasse den Umsatz aus. |
| 9 | Dieselbe Nummer im Betreff zweimal ergibt nur eine Zuordnung. |
| 10 | Weise die Gebühr von 9,50 € einem Budget zu. Ergänze als Grundlage beispielsweise „Demovertrag Kontoführung“. |
| 11 und 12 | Die Raten von 60,00 € und 106,60 € gleichen die Rechnung zusammen aus. |
| 14 | Überweisung vor Freigabe. Prüfe die offene Nachprüfung am Beleg und den Hinweis an das oberste Gremium. |
| 15 | Lasse den Umsatz offen oder ergänze Gegenpartei und Buchungsgrundlage nach der Budgetwahl. |
| 16 und 17 | Die Vormerkung bleibt gesperrt. Suche bei der Rücklastschrift die ursprüngliche Zahlung oder lasse die Zeile aus. |

Die camt.053 enthält eine Spende über 72,00 €, eine Gebühr über 5,00 € und nochmals den Eingang von Position 1. Buche diesen zuerst in der CSV. Lade die CSV erneut und prüfe die Importsperre. Lade dann die XML-Datei und prüfe den Hinweis auf die Überschneidung sowie den Verweis zur bereits erfassten Zahlung.
