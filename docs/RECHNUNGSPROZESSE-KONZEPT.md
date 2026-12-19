# Rechnungsprozesse einfacher und flexibler gestalten

**Entscheidungsvorlage vom 18.12.2026** · Grundlage sind die gezeigte Oberfläche und der lokale Arbeitsstand einschließlich der laufenden Änderungen zum Bankimport. Die Beispiele verwenden Regelstand 3. Die Versionsnummer einer Signatur, etwa „Version 2“, zählt die Fassungen des Vereins. Sie verrät allein noch nichts über den Regelstand.

## Empfehlung

**Den Ablaufeditor als Einstieg wählen.** Wer „Bei hohen Eingängen soll das Sekretariat zuerst den Beleg prüfen“ umsetzen will, wählt **Eingang → über 1.000 € → Prüfung vor Budgetfreigabe**. Daneben erscheinen die Zuständigkeit und die Folgen. Der Nutzer sieht sofort, wer anschließend handelt. Die Aktion **Fall testen** zeigt, was bei 1.000,00 € und bei 1.000,01 € passiert. Erst zum Schluss folgen Vergleich und Signatur.

Heute steht vor dem eigentlichen Ablauf fast die gesamte Konfiguration. Im Screenshot ist auch nach 1.200 Pixeln Höhe noch kein Prüfschritt sichtbar. Im Entwurf führt „Zuständigkeit bearbeiten“ oft zu gesperrten Kästchen. Wer „Aktion“ umbenennt, ändert lediglich einen Text. **Die entscheidende Produktfrage ist, welche Prüfung unter welchen Bedingungen durch wen erfolgt.** Die Oberfläche sollte diese Frage direkt beantworten.

## Drei Bedienkonzepte

| Einstieg | So gelingt die Änderung | Stärke | Grenze |
|---|---|---|---|
| **Ablaufeditor** | Rechnungsfall auswählen, Schritt anklicken oder Prüfung an einer erlaubten Stelle einfügen. Details stehen neben dem Ablauf. | Gut für die tägliche Arbeit und gezielte Änderungen. Auch die Reihenfolge ist sichtbar. | Unterschiede zwischen vielen Fällen sind schwerer zu erkennen. „Auch anwenden auf …“ und Vergleich ergänzen. |
| **Regelmatrix** | Betragsgrenzen direkt über den Fällen bearbeiten, Auswirkungen in den Zeilen lesen, Ausnahmen oder eine Regel aufklappen. | Gut für Verwaltung und Kasse, die mehrere Fälle vergleichen. | Lange Sonderabläufe überladen die Tabelle. Mobil je Zeile auf eine Kurzfassung mit Details wechseln. |
| **Fallassistent** | Einen Beispielbeleg beschreiben, Entscheidung und Begründung lesen, die auslösende Regel öffnen. | Gut für seltene Nutzung, Schulung und die Frage „Warum muss hier die Leitung zustimmen?“. | Ein einzelner Fall verdeckt andere Auswirkungen. Vor der Signatur alle betroffenen Fälle vergleichen. |

Für das Produkt genügt **ein gemeinsamer Editor**. Die Matrix kann später als Übersicht und der Fallassistent als Testfunktion denselben Entwurf verwenden. So entsteht nur ein Ort zum Speichern und Signieren.

**Zum Ausprobieren** dient in allen drei Varianten eine fiktive Zusatzprüfung durch das Sekretariat bei hohen Eingängen. Im Fallassistenten unter „Regel bearbeiten → Bedingungen“ als Mindestbetrag 2.500 € eintragen. Bei 1.250 € bleibt die Leitungsfreigabe erhalten, die Zusatzprüfung entfällt. Bei 2.500 € erscheint sie wieder. Über „Aktiv“ lässt sich die bisherige Fassung daneben beurteilen. Jede Variante verwaltet eine eigene Kopie des Beispiels. Betragsbedingungen je Prüfung und die Anforderung mehrerer unabhängiger Personen sind Erweiterungsvorschläge. Die Vorschau arbeitet ohne echte Rollenabfrage und simuliert das Speichern und Signieren.

## Was lässt sich heute einstellen?

### Wirkung und Rechte

| Bereich | Heutige Möglichkeiten | Wer und wann | Sinnvolle Darstellung |
|---|---|---|---|
| Prozessfassung | Name, Änderungsnotiz, gemeinsamer Entwurf, Historie und Signaturnachweis | Admin bearbeitet. Signierte Inhalte bleiben unveränderlich. | Aktive Fassung und Entwurf in einer Kopfzeile. Name und Notiz beim Vergleich zugänglich. |
| EUR-Wertgrenzen | Information **ab** 500 €, zusätzliche Freigabe **über** 1.000 € im Standard. Beide positiv, unten kleiner als oben, maximal zwei Nachkommastellen. Für beide Richtungen gemeinsam. | Admin. Kasse nur mit gültigem aktivem Regelstand 3 und einem Entwurf, der sich ausschließlich in diesen Grenzen unterscheidet. Nach Signatur für neue Rechnungen. | Zwei Felder mit „einschließlich“ und „erst darüber“, darunter die drei resultierenden Intervalle. Ausnahmefälle direkt verlinken. |
| Erfassung im Eingang | Zusätzlich wählbar sind Lieferant, Rechnungsdatum, Fälligkeit, IBAN, Zahlbetrag und interne Notiz. Die ersten beiden sind im Standard ausgewählt. | Admin, signiert. Für alle Eingänge dieser Fassung gemeinsam. | „2 von 6 zusätzlich erforderlich“. Rechnungsnummer, Beschreibung, Brutto, Währung und Budget als feste Basis in einer Zeile. |
| Schritte | Beschreibung und Aktionstext pro Fall und Schritt. Zusatzprüfungen einfügen, verschieben und entfernen. Bis zu 20 Schritte je Pfad einschließlich Kernschritten im Dokument. | Admin, signiert. | Bei Kernschritten Funktion und Verantwortliche lesbar anzeigen. „Texte anpassen“ getrennt von „Prüfung einfügen“. |
| Zusatzprüfung | Manuelle Bestätigung. App-Rollen und Bezüge zur Rechnung wie Ersteller, Budgetverantwortung oder übergeordnetes Wahlamt. Eine passende Zuordnung reicht. Rechnungszugriff bleibt erforderlich. | Admin, signiert. Keine separate Unabhängigkeit garantiert. | „Eine dieser Zuständigkeiten genügt“ direkt am Feld. Erreichbarkeit mit der aktuellen Organisation prüfen. |
| Kontoauszug | Abschluss durch Kontonachweis auch bei Personenüberschneidung erlauben. Die übrigen Freigaben bleiben nötig. Die Einstellung beeinflusst auch die manuelle Zahlung im Sonderfall einer einzigen Kassenperson. | Admin, signiert. Maßgeblich ist die Fassung der Rechnung. | Überlieferte Einstellung, ausdrücklich aus und an unterscheiden. Vor jeder Änderung konkrete Folgen zeigen. |
| Bankimport | Alle buchbaren Umsätze des gewählten Kontos zuordnen oder offene Umsätze erlauben. Bereits erfasste, ausgeschlossene Umsätze und bestätigte Dopplungen gesondert behandeln. | Admin, signiert. **Die aktive Regel gilt für den gesamten Import**, auch bei älteren Rechnungen. | Eigenes Wirkungslabel „Gesamter Bankimport“. Beim Prüfen einer älteren Vorschau die aktuelle Regel kenntlich machen. |
| Restverzicht im Ausgang | EUR-Grenze je Rechnung, Standard 50 €, bis einschließlich durch Kasse. Bei 0 € braucht jeder positive Verzicht die Leitung. Passendes fristgerechtes Skonto hat Vorrang. | Nur Admin setzt die Grenze, signiert. Die Kasse kann ihre eigene Befugnis nicht erweitern. | Unter „Ausgang → Zahlungseingang“ mit Beispielen 50,00 € und 50,01 €. |
| Jahreswechsel | Vorläufige Übernahme ein oder aus. Geplante Budgets bleiben bestehen. Das Spendenbudget wird gesondert behandelt. | Admin und Kasse speichern **ohne Prozesssignatur**. Ausschalten kann schon heute neue Vorgänge in vorläufigen Budgets sperren. | Eigener Bereich „Jahreswechsel“, Auswirkung direkt vor dem Speichern zeigen. |
| Eigenständige Gutschriften | Deaktiviert, nur Kasse oder alle zur Erstellung Berechtigten. Zustellung vor Auszahlung, weiterer Weg im Eingang. | Admin und Kasse, **direkt nach Speichern**. | Bei den direkt wirksamen Einstellungen. Erstellrecht von der späteren Freigabe getrennt erklären. |
| Budgetampel, Zuordnungen und interne Nachrichten | Ampelstufen und Grenzwerte, Ausnahmen einzelner Budgets, aktive Verantwortliche, gewählte Gremien, Rollen und teils Versandintervalle sind an anderen Stellen pflegbar. | Je nach Verwaltungsrecht. Die Ampel kann auch offene Budgets betreffen. | Im betroffenen Schritt mit Ursache und Link zeigen. Eine zweite Bearbeitung derselben Regeln im Prozess würde zu Missverständnissen führen. |

Der Prozessbereich ist auf Admin und Kasse beschränkt. Budgetverantwortliche sollten direkt am eigenen Beleg „Warum bin ich zuständig?“ öffnen können. Dazu genügt eine Erklärung aus den freigegebenen Regeln im Rahmen ihrer Leserechte. Die Bearbeitung des Vereinsprozesses bleibt getrennt.

### Was das Formular heute verschleiert

- **Beschriftung und Funktion weichen voneinander ab.** Der Server wählt die Funktion anhand der Schrittkennung. Bei „Versand“ zeigt die Belegansicht zum Beispiel fest „Rechnung versenden“. Auch bei Lastschrift, Bankprüfung und Gutschrift erscheinen kontextabhängige Texte. Vor dem Speichern sollte eine Vorschau zeigen, wo ein eigener Text tatsächlich erscheint. Titel und Hinweise zum Bearbeiten freigeben, unmittelbar wirksame Schaltflächen eindeutig benennen.
- **Ein Textfeld erzeugt keine neue Aktion.** Beschreibungen haben 5 bis 300 Zeichen, Aktionsbeschriftungen 1 bis 50. Ein Pfadname existiert im Dokument, die Auswahl verwendet aus den Regeln erzeugte Titel. Das Umbenennen einer Prüfung in „Vorstand informieren“ würde keine gesonderte Benachrichtigung einrichten.
- **Pflicht und Wahl sind schwer erkennbar.** Der aktuelle Regelstand verlangt alle neun Pfade genau einmal. Auch die Kernelemente der Mahnfolge lassen sich nicht herausnehmen. Die Zahl der noch möglichen Zusatzprüfungen hängt damit vom gewählten Pfad ab. Laufzeitregeln können weitere Schritte ergänzen.
- **Sichtbarkeit einer Rolle reicht nicht aus.** Das Rollenverzeichnis enthält auch Administration und Organisationsrollen. Diese geben allein keinen allgemeinen Rechnungszugriff. Die Revision ist als Prüfrolle ausgeschlossen. Bei einer tatsächlich erforderlichen Leitungsnachricht kann auch eine fehlende aktive Zuordnung mit E-Mail-Adresse den Vorgang stoppen. Ein Test sollte „Aufgabe erhalten“, „darf handeln“ und „kann aktuell niemand übernehmen“ ausdrücklich unterscheiden.
- **Entwurf und Unterschrift sind gekoppelt.** Der Server sperrt veraltete Revisionen. Die Notiz gehört zum signierten Inhalt, darf technisch leer sein und lässt sich bei einer reinen Änderung durch die Kasse nicht frei ergänzen. Dafür eignet sich eine automatisch erzeugte Zusammenfassung der beiden Werte. Der Wechsel von einem alten Standard erfordert eine bewusste Übernahme zusätzlicher Prüfungen.

### Was hinter den neun Pfaden steckt

Die Zuordnung erfolgt serverseitig nach Richtung, Währung, Betrag und Sondermerkmalen. Der Betrag ist der Rechnungsbetrag, auch bei Verteilung. Ein Hinweis an die Leitung ist keine Freigabeaufgabe.

| Fall im aktuellen Standard | Normaler Ablauf | Was der Editor erkennen lassen muss |
|---|---|---|
| Eingang unter 500 € | Budgetfreigabe → Kasse | Keine betragsbedingte Leitungsaufgabe. |
| Eingang 500 € bis einschließlich 1.000 € | Budgetfreigabe → Kasse | Leitung erhält eine Information. Der Ablauf wartet nicht auf eine Zustimmung. |
| Eingang über 1.000 € | Budgetfreigabe → unabhängige Leitung → Kasse | Ein Cent über der Grenze ändert den Ablauf. |
| Eingang in Fremdwährung | Budgetfreigabe → Kasse | Keine Umrechnung in EUR für diese Entscheidung. |
| Ausgang bis einschließlich 1.000 € | Budgetverantwortung oder Kasse prüft und versendet | Ab 500 € zusätzlich Leitungsinformation beim Versand. |
| Ausgang über 1.000 € | Unabhängige Leitung → Versand | Versand ist keine zweite Leitungsentscheidung. |
| EUR-Ausgang durch Kasse erstellt | Kasse versendet direkt | Betragsunabhängig, keine normale Leitungsinformation. Die Rolle bei Erstellung zählt. |
| EUR-Ausgang aus Wahlamtsbudget | Direktversand durch Berechtigte | Betragsunabhängig. Ab 500 € Information an vorhandene übergeordnete Leitung. |
| Ausgang in Fremdwährung | Erstprüfung → Versand durch andere Person | Hat auch bei Erstellung durch die Kasse Vorrang. |

Bei Ausgängen folgt der Zahlungseingang. **Zwei Erinnerungen und ein Mahnverfahren sind mögliche Aktionen bei offenem Betrag.** In der Prozessdefinition stehen sie in fester Reihenfolge vor dem Abschluss. Die Rechnung kann regulär bereits vorher ausgeglichen werden. Eine Darstellung als durchgehend abzuarbeitende Pflichtliste vermittelt hier einen falschen Ablauf.

### Regeln, die erst am Beleg sichtbar werden

- **Verteilung aktiviert.** Die Summe bestimmt die Grenze, auch wenn am Ende nur ein Budget Anteile erhält. Die Ausnahmen Kasse und Wahlamt entfallen. Alle betroffenen Anteile benötigen die passenden Zustimmungen. Im Ausgang kommt eine Budgetprüfung dazu.
- **Eigener EUR-Eingang des höchsten gewählten Gremiums.** Ohne höhere gewählte Ebene und ohne Verteilung entfallen reguläre höhere Leitungsaufgabe und -information. Eine fehlende Person in einem ansonsten erforderlichen Gremium ist ein eigener Fehlerfall.
- **Einzige aktive Kassenperson gibt das Budget frei.** Eine andere Leitungsperson muss prüfen. Die Kontonachweisregel entscheidet mit, ob die Kassenperson danach manuell bestätigen darf. Wenn niemand übernehmen kann, muss der Test den Grund und die nötige Zuordnung nennen.
- **Rotes oder vorläufiges Budget.** Vor Zahlung kann eine zusätzliche Vorstandsentscheidung je betroffenem Anteil nötig sein. Bei vorläufig erfassten Eingängen bleibt diese auch nach späterer Budgetfreigabe relevant. Sie ist getrennt von der betragsabhängigen Leitung zu zeigen.
- **Zuständigkeit.** Eine Aufgabe geht an die zuständige besetzte Ebene. Bei Leitungsfreigaben können höhere gewählte Gremien derselben Linie unter den vorgesehenen Voraussetzungen einspringen. Aufgabenempfang und Ausführungsrecht sind zwei unterschiedliche Angaben.
- **Zahlungsart und Nachweise.** Lastschrift, Skonto, vorab gebuchte Umsätze, eigenständige Gutschriften und Rückbuchungen verändern Aktionen und Voraussetzungen. Bei Skonto ist im Eingang die Überweisung vorgegeben. Ein Kontoauszug ersetzt keine noch ausstehenden fachlichen Prüfungen.
- **Korrektur, Ablehnung, Storno und Mahnpause.** Diese Wege folgen dem jeweiligen Beleg- und Versandstatus. Manche Änderungen starten Prüfungen neu, andere erhalten sie. Die erste Erinnerung rückt drei Kalendertage vor Fälligkeit in den Vordergrund. Daraus entsteht kein automatischer Kundenversand.

## Wo heute echte Flexibilität fehlt

| Wunsch | Derzeitige Grenze | Vorschlag |
|---|---|---|
| „Bei jedem Einkauf zuerst Beleg prüfen.“ | Eingefügt wird nur hinter einem Schritt. Vor den ersten Schritt gelangt man durch Hochverschieben. Gleiche Prüfungen müssen je Pfad gepflegt werden. | **Direkt umsetzbar** mit Einfügen vor dem ersten Schritt und Mehrfachauswahl der Zielpfade. Als unabhängige Kopien mit Vorschau speichern. Dauerhaft verknüpfte Regeln brauchen ein erweitertes Modell. |
| „Ab 2.500 € im Rettungsdienst zusätzlich fachlich prüfen.“ | Neun feste Pfade. Keine neuen Schwellen, Kriterien, Teilbereiche oder Kombinationen je Zusatzprüfung. Kein getrennter Wert für Ein- und Ausgang. | **Neue Regeldefinition** mit Richtung, Währung, Bruttobetrag, Organisation oder Budget und klarem Geltungsbereich. Eine verständliche Zusammenfassung unmittelbar darunter. |
| „Zwei voneinander unabhängige Freigaben.“ | Mehrfachauswahl bedeutet ODER. Zwei nacheinander eingefügte Prüfungen garantieren keine zwei Personen. | **Neue Freigabelogik** für „eine Person“, „alle ausgewählten Stellen“ oder „mindestens zwei verschiedene Personen“. Optional Ersteller oder frühere Prüfer ausschließen. Jede Zustimmung einzeln nachweisen. |
| „Wer vertritt die Leitung?“ | Dynamische Zuständigkeit anhand der Organisation, keine individuelle Vertretung mit Zeitraum im Prozess. Anzeige aller App-Rollen einschließlich reiner Organisationsrollen. | Besetzung und erlaubte Vertretungen anzeigen. Zeitlich begrenzte Vertretung in der Organisation pflegen. Zugriff und Unabhängigkeit bei Ausführung erneut prüfen. |
| „Kasse und Wahlamt sollen bei hohen Ausgängen ebenfalls die Leitung fragen.“ | Direktversand und Vorrangregeln sind fest. Zusätzliche manuelle Prüfung kann die Funktion einer unabhängigen Leitungsfreigabe nicht garantieren. | Je Ausnahme ausschließlich klar definierte, strengere Varianten anbieten, etwa „Normalschwelle anwenden“. Änderung in Zuordnung, Versand, Benachrichtigung und Nachweis gemeinsam durchführen. |
| „Nur bei Überweisung eine IBAN verlangen.“ | Sechs Zusatzfelder sind global. Keine bedingten Pflichtfelder, eigenen Prüflisten oder Belegpflichten je Schritt. | Nach Zahlungsart und Belegart einschränkbare Felder. Für eine Prüfung optional Checkliste, Kommentar oder Nachweis vorsehen. Dieselben Regeln in Upload, Posteingang, Korrektur und API verwenden. |
| „Nach zwei Arbeitstagen erinnern, bei Ablehnung zurück an Ersteller.“ | Eine Zusatzprüfung kennt ausschließlich die manuelle Bestätigung als eigene Funktion. Keine eigenen Fristen, Eskalationsziele, Rücksprünge, Parallelzweige oder automatischen Aktionen. | Zunächst interne Erinnerung, Frist und begründete Rückfrage getrennt von endgültiger Ablehnung. Festlegen, welche Änderungen frühere Freigaben entwerten. Kein automatischer Versand oder Zahlungsabschluss durch Fristablauf. |
| „Mahnungen anders staffeln, Restbeträge nach Bereich behandeln.“ | Anzahl und Phasen der Erinnerungen, Einblendung, Pausen, Verzichtsweg und Sonderfälle sind weitgehend fest. Eine EUR-Kassengrenze. | Optional Fälligkeitsbezug und Abstände je Mahnstufe. Mahnpausen und manuelle Versandbestätigung sichtbar erhalten. Höhere Befugnisse nur über die Administration. |
| „Entwurf ausprobieren, verwerfen oder frühere Fassung erneut verwenden.“ | Ein gemeinsamer Entwurf mit Revisionsprüfung. Kein vollständiger Belegtest, kein freies Zurücksetzen auf eine historische Fassung und keine terminierte Aktivierung in der Seite. | Entwurf mit aktueller Fassung vergleichen, Konflikte feldweise auflösen, nach Rechteprüfung verwerfen oder frühere Inhalte als **neuen** Entwurf übernehmen. Signatur und Historie erhalten. |

**Fest schützen** würde ich die Integrität der signierten Fassungen, die Nachweise, die Belegrechte, die erforderliche Unabhängigkeit und die Prüfung vor Zahlung oder Versand. Die heutigen neun Fälle und die genauen Schwellen sind fachliche Produktentscheidungen. Die Prüfung trifft keine Aussage darüber, welche Vorgaben ein Verein außerhalb der Anwendung erfüllen muss.

## Drei vor einer Erweiterung zu klärende Befunde

1. **Eine Prüfung hinter einer Erinnerung kann den Zahlungseingang blockieren.** Im Test war die Ausgangsrechnung versandt, die nächste Aktion war die erste Erinnerung. Eine danach eingefügte Zusatzprüfung verhinderte bereits die Zahlungserfassung. Der Server verlangt alle Zusatzprüfungen, erreicht diese Prüfung aber erst nach der Erinnerung. Im Editor nur sichere Einfügepunkte anbieten und dieselbe Einschränkung serverseitig prüfen. Für bestehende Fassungen betroffene Vorgänge gesondert anzeigen. Keine Erinnerung allein zum Entsperren verlangen.
2. **„Aus“ hat zwei Bedeutungen.** In der Standardvorlage kann das Feld `bank_statement_closure` fehlen. Die Seite zeigt dann eine leere Checkbox. Beim Speichern als Admin ergänzt sie explizit `false`. Im Test konnte die einzige Kassenperson nach eigener Budgetfreigabe und unabhängiger Leitung bei fehlendem Feld sowie bei `true` manuell abschließen. Bei `false` verweigerte der Server das. Eine andere Kassenperson wäre nötig. Auch schon verbuchte Kontoumsätze haben eine Bestandsregel. Den bisherigen Zustand bei sachfremden Änderungen erhalten und die Umstellung bewusst bestätigen lassen. **Kontonachweis und manuelle Personentrennung künftig als getrennte Regeln modellieren.**
3. **Altübernahme anhand gleicher Schritte ist zu grob.** Beim isolierten Test des Abgleichs ergaben historische Rechte und die Schrittfolge Budget → Kasse für einen 750-€-Eingang den ersten passenden Pfad „unter 500 €“. Die reguläre Auswahl ergab den mittleren Pfad. Die Erkennung für Ausgänge prüft zudem auf den alten Schlüssel `OUTGOING_INVOICE`. Vor einer Übernahme Richtung, Betrag, Währung, belegbare Sondermerkmale und erwartete Schritte gemeinsam prüfen. Unklare Fälle einzeln ausweisen. Der Versuch prüfte die Zuordnungsfunktion mit synthetischen Daten, keine echten Bestandsvorgänge.

## So bleibt die Oberfläche übersichtlich

**Im Blick behalten** sollten Nutzer nur Version, Bearbeitungsstatus, ausgewählten Fall, Ablauf und nächste Aktion. Die signierte Version öffnet lesbar mit „Änderung vorbereiten“. Existiert ein Entwurf, erscheint „Entwurf fortsetzen“ mit Bearbeiter und Änderungszeit. Für die Kasse führt „Wertgrenzen bearbeiten“ direkt zu den zwei erlaubten Eingaben. Bei einem gemischten Entwurf erklärt ein Hinweis, wer übernehmen kann.

**Am Schritt** stehen Tätigkeit, ausführende Stelle und gegebenenfalls die Bedingung. Ein Schloss erklärt eine feste Vorgabe. Ein Briefsymbol kennzeichnet die reine Information. Ein Plus bietet nur fachlich erreichbare Positionen. Nach „Prüfung einfügen“ genügen zunächst Bezeichnung, Zuständigkeit und Position. Bedingungen, Nachweise, Vertretung und Frist erscheinen nur bei Bedarf. Bei einer Kopie auf weitere Pfade muss eindeutig sein, ob spätere Änderungen gemeinsam gelten.

**Optionale Hilfe** öffnet per Klick, Touch oder Tastatur. Ein kurzer Satz mit Beispiel genügt. Sperrgründe, Konflikte, Reichweite einer Änderung und Folgen einer Signatur bleiben ohne Interaktion sichtbar.

| Situation | Beispieltext |
|---|---|
| Information | „Die Leitung erhält eine Nachricht. Die Kasse kann direkt weiterarbeiten.“ |
| Freigabegrenze | „Bei genau 1.000 € genügt die Information. Ab 1.000,01 € muss die Leitung zustimmen.“ |
| Mehrere Rollen | „Eine berechtigte Person genügt. Für zwei Unterschriften brauchen Sie eine unabhängige zweite Prüfung.“ |
| Feste Zahlung | „Die Kasse bestätigt die Zahlung. Sie können davor eine zusätzliche Prüfung einfügen.“ |
| Fehlende Besetzung | „Für dieses Budget kann niemand unabhängig freigeben. Verantwortliche in der Organisation prüfen.“ |
| Bankimport | „Nach der Signatur gilt diese Vorgabe für alle Importe, auch bei Rechnungen aus älteren Versionen.“ |

**Vor der Signatur** zeigt der Vergleich alte und neue Werte, betroffene Fälle, unveränderte Ausnahmen, abweichende Wirkungsbereiche und konkrete Blockaden. Der aktuelle Vergleich meldet bei Schritten häufig nur pauschal, dass sich etwas geändert hat. Die zuletzt speichernde berechtigte Person bestätigt denselben Stand nach erneuter Anmeldung im Fünf-Minuten-Fenster. Jede neue Speicherung entwertet die Bestätigung. Laufende Rechnungen behalten ihre Fassung. Eine zulässige Korrektur kann innerhalb dieser Fassung den Pfad ändern.

## Umsetzung und Abnahme

1. **Zuerst die Wirkung verlässlich machen.** Die drei Befunde oben absichern. Eine gemeinsame serverseitige Vorschau aus Pfadwahl, wirksamen Schritten, Rollen und Zusatzbedingungen ableiten. Keine Mail, Buchung oder Prozessaktivierung im Test. Unbekannte Besetzung als „noch zu prüfen“ kennzeichnen.
2. **Den vorhandenen Spielraum nutzbar machen.** Aktive Fassung, Editor und direkt wirksame Einstellungen trennen. Gesperrte Listen durch Klartext ersetzen. Einfügen vor dem Start, Kopieren in mehrere Fälle, präziser Vergleich und Werteingabe für die Kasse brauchen keine neue Prozesssprache. Bei Änderungen des Regelstands vor dem Ersetzen zeigen, welche Zusatzprüfungen verloren gingen.
3. **Gezielt erweitern.** Zuerst Bedingungen, unabhängige Zusatzprüfungen und bedingte Nachweise. Später Vertretungen, Fristen und Rückfragen. Neue fachliche Eigenschaften in einem eigenen, signierten Regelstand verankern. Bestehende Signaturen weiterhin nach dem bisherigen Vertrag prüfen. Für jede Regel festlegen, ob sie den gesamten Beleg oder einzelne Anteile betrifft. Mehrere passende Zusatzprüfungen in definierter Reihenfolge anwenden und Widersprüche vor der Signatur melden.

**Abnahmebeispiele mit Standardgrenzen**

| Beispiel | Erwartung |
|---|---|
| Regulärer Eingang 499,99 / 500,00 / 1.000,00 / 1.000,01 € | Keine Nachricht / Information / Information / zusätzliche Freigabe. |
| Regulärer Eingang 1.250 €, neue Freigabegrenze 1.500 € | Vergleich zeigt den Wegfall der verpflichtenden Leitung für neue Belege. Bestehender Beleg bleibt gebunden. |
| Ausgang 2.000 €, Kasse und Wahlamt treffen zu | Kassenpfad hat Vorrang. Bei Verteilung normale Betragsprüfung und Freigabe der Anteile. |
| Ausgang 2.000 USD, durch Kasse erstellt | Zwei Personen für Erstprüfung und Versand. Keine EUR-Ausnahme. |
| Eingang 150 €, vorläufiges Budget | Zusätzliche Vorstandsentscheidung vor Zahlung trotz niedrigem Betrag. |
| Eine Kassenperson, keine zulässige zweite Person | Konkreter Konflikt mit Zuständigkeit und Abhilfe vor Aktivierung. |
| Neue Prüfung bei 1.250 €, Grenzänderung verschiebt den Fall | Vorschau nennt auch Zusatzprüfungen, die durch den Pfadwechsel entfallen oder neu hinzukommen. |
| Entwurf zwischen Anmeldung und Signatur geändert | Vergleich aktualisieren, erneut bestätigen. Keine stillschweigende Überschreibung. |

## Prüfgrundlage

Im lokalen Arbeitsstand wurden **191 Backend-Tests** mit isolierter SQLite-Datenbank sowie **67 Frontend-Tests** erfolgreich ausgeführt. Dazu kamen die drei gezielten Prüfungen mit synthetischen Daten oben. Die Tests belegen das beobachtete Verhalten, einschließlich der beschriebenen Einschränkungen. Weder produktive Stammdaten noch die tatsächliche Besetzung des Vereins wurden geprüft. Im Browser wurden die Vorschläge mit 320, 736 und 1.024 Pixeln Breite geprüft. Die Anzeige des Wechsels bei 1.000,00 € und 1.000,01 €, das Kopieren einer Prüfung, eine Bedingung ab 2.500 € und die simulierte Aktivierung wurden dabei ausprobiert.

Die Auswahl im Backend umfasste `test_processes`, `test_process_thresholds`, `test_workflow_policy_v2`, `test_workflow_policy_v3`, `test_incoming_policy`, `test_top_level_approval`, `test_budget_distribution`, `test_budget_monitoring`, `test_bank_import` und `test_invoice_corrections`. Im Frontend waren es die Testgruppen `processThresholds`, `bank-import`, `budget-distribution`, `budget-workflow`, `workflow-cancellation` und `workflow-comments`.

- [Verwaltungsseite](../frontend/pages/administration/prozesse.vue), [API und Versionswechsel](../backend/api/process_admin.py), [Rechte des Entwurfs](../backend/processes/access.py), [erneute Anmeldung](../backend/processes/reauth.py)
- [Standardpfade](../backend/processes/standard.py), [zulässige Änderungen](../backend/processes/contract.py), [Pfadwahl und Integrität](../backend/processes/store.py), [Altübernahme](../backend/processes/legacy.py)
- [Rechnungszugriff](../backend/core/access.py), [Schrittberechtigung](../backend/workflows/action_validaton_utils.py), [Ausführung](../backend/workflows/workflow_executor.py), [Bezeichnungen](../frontend/utils/workflowPresentation.ts), [Aktionsschaltflächen](../frontend/components/rechnungen/WorkflowStatus.vue)
- [Pflichtfelder](../backend/processes/fields.py), [Erfassungsprüfung](../backend/core/incoming_policy.py), [Budgetverteilung](../backend/core/budget_distribution.py), [höchste Ebene](../backend/workflows/top_level_approval.py), [Kassensonderfall](../backend/workflows/treasury_review.py)
- [Zahlungsfreigabe](../backend/workflows/approval_policy.py), [Kontonachweis](../backend/core/bank_review.py), [Zuordnungspflicht](../backend/api/bank_import.py), [Skonto und Verzicht](../backend/core/payment_discount.py), [Interne Nachrichten](../backend/core/notification_policy.py)
- [Bestehende Bedienhinweise](PROZESSVERWALTUNG.md), [Berechtigungen](BERECHTIGUNGEN.md), [Budgetampel](BUDGETAMPEL.md), [Bankimport](BANKIMPORT.md)
