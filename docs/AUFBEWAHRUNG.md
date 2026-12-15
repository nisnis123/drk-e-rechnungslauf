# Aufbewahrung und endgültige Löschung

Unter **Administration → System & Datenschutz → Aufbewahrung & Löschung** verwalten
Personen mit den Rollen **Admin** oder **Kassier** die Fristen, Löschsperren, Vorschau und Laufprotokolle.
Ist dies die einzige zugängliche Seite des Themas, führt **Administration → Aufbewahrung & Löschung** direkt dorthin.
Andere Rollen erhalten auch über direkte API-Aufrufe keinen Zugriff.

## Standard und Mindestfristen

| Datenart | Standard / Mindestwert | Umfang |
| --- | ---: | --- |
| Rechnungen | 8 Jahre | Eingangs- und Ausgangsbelege, PDF-/XML-Originale, Positionen, Workflow und inhaltliche Rechnungshistorie |
| Buchungsjournale | 10 Jahre | Budgetbuchungen, Stornos, Journaleinträge und zugehörige Buchungshistorie |
| Geschäftskorrespondenz | 6 Jahre | Abgeschlossene Eingangsnachrichten einschließlich MIME/Anhängen, versandte Ausgangsnachrichten und zugehörige inhaltliche Postfachereignisse |

Grundlagen: [§ 147 AO](https://www.gesetze-im-internet.de/ao_1977/__147.html),
[§ 257 HGB](https://www.gesetze-im-internet.de/hgb/__257.html),
[§ 14b UStG](https://www.gesetze-im-internet.de/ustg_1980/__14b.html).
Die Standardwerte bilden den allgemeinen Fall der Rechnungsverwaltung ab.
Besondere Anforderungen, etwa längere Fristen bestimmter Finanzunternehmen,
Förderbedingungen oder offene Steuerverfahren, müssen durch längere Einstellungen
und/oder Löschsperren berücksichtigt werden. Gesetzesänderungen erfordern eine
Aktualisierung der versionierten Mindestwerte im Code; es findet keine automatische
Rechtsrecherche während eines Löschlaufs statt.

Es sind nur ganze Jahre zwischen dem hinterlegten Mindestwert und 100 erlaubt.
Die Anwendung prüft alle gespeicherten Fristen vor jedem Löschlauf erneut.
Fehlende, zu kurze oder ungültige Angaben stoppen die Löschung. Auch eine
fehlerhafte Änderung direkt in der Datenbank setzt diese Prüfung nicht außer Kraft.
„Standard übernehmen“ setzt ausschließlich die drei Fristen zurück; aktive
Löschsperren und der Aktivierungszustand bleiben bestehen. Änderungen werden mit
den alten und neuen Werten protokolliert und benötigen die aktuelle Revision.

## Beginn und Abhängigkeiten

Fristen werden ab Kalenderjahresende in **Europe/Berlin** berechnet. Ein Beleg aus
2018 mit acht Jahren Aufbewahrung wird frühestens am 01.01.2027 löschbar.
Die Umsetzung verwendet konservativ den neuesten bekannten Zeitpunkt aus
Belegdatum, Erfassung, Änderung und zugehörigen Nachweisen. Ein heute importierter
alter Beleg wird deshalb nicht sofort gelöscht. Ein nicht sicher bestimmbarer
Fristbeginn blockiert die Löschung.

Offene Rechnungsprozesse (einschließlich Mahnung/Inkasso), nicht abgeschlossene
Posteingänge, offene oder ungewisse Versandvorgänge und offene Postfachaktionen
bleiben geschützt. Ein Archivkennzeichen allein macht eine offene Rechnung
nicht löschbar.

Ein Buchungsjournal wird nur als Ganzes für ein archiviertes Budget mit bekanntem
Enddatum bereinigt. Die Frist berücksichtigt Budgetzeitraum, Änderungen sowie
die letzte Buchung/Stornierung. Verknüpfte noch offene oder länger benötigte
Rechnungen verhindern die Bereinigung. Die gespeicherten Budgetsalden bleiben
unverändert. Das Budget wird dauerhaft als bereinigt gekennzeichnet und kann
nicht reaktiviert, geändert oder erneut bebucht werden.

Rechnungen werden erst entfernt, wenn alle auf sie verweisenden Journale und
Nachrichten bereinigt sind. Deshalb bleiben Rechnungen mit Journalverweisen
gegebenenfalls länger als acht Jahre erhalten. Eine E-Mail mit Rechnungsbeleg
folgt mindestens der längeren Belegfrist. Die Reihenfolge lautet Journal,
Posteingang, Postausgang, Rechnung; neu erfüllte Löschvoraussetzungen können erst im nächsten Löschpaket
oder Tageslauf wirksam werden. Die Vorschau erläutert verbleibende Hindernisse.

## Löschsperren

Sperren können den gesamten Bestand, ein Kalenderjahr, eine Rechnung, ein Budget
oder eine einzelne Eingangs-/Ausgangsnachricht betreffen. Anlass ist eine offene
Prüfung oder ein Streitfall. Begründung bzw. Aktenzeichen ist Pflicht.
Sperren gelten auch für verknüpfte Nachweise; eine Rechnungssperre schützt z. B.
ihre Originalnachricht und das Buchungsjournal. Jahressperren schützen auch
Datensätze, deren dokumentierter Zeitraum das gesperrte Jahr umfasst.

Für eine Budgetsperre kannst du auch Vorjahresbudgets und archivierte Budgets
nach Name oder B-Nummer suchen. Die Treffer zeigen Geschäftsjahr und Status.
Beim Hinweis „Buchungsjournal bereits gelöscht“ schützt die Sperre weiterhin
vorhandene, mit dem Budget verknüpfte Rechnungen und Nachrichten. In der
Vorschau für Buchungsjournale erscheinen nur Budgets mit erhaltenem Journal.

Eine Sperre endet ausschließlich durch eine begründete Aufhebung durch Admin oder
Kassier. Ersteller, Aufhebung und Begründungen werden protokolliert. Löschläufe,
Friständerungen und Sperren verwenden gemeinsame Datenbanksperren. Ein bereits laufendes
Löschpaket wird noch vollständig abgeschlossen; anschließend angelegte Sperren können bereits
gelöschte Daten nicht zurückholen. Vor Aktivierung die erforderlichen Sperren
setzen. Veraltete Verwaltungsansichten werden mit HTTP 409 zurückgewiesen.

## Betrieb

Die automatische Löschung ist anfangs pausiert. Prüfe in der Vorschau, welche Daten zur Löschung anstehen, und richte alle notwendigen Sperren ein, bevor du die Löschung in der Verwaltung aktivierst. Der Dienst `retention-worker` übernimmt anschließend die regelmäßige Verarbeitung.

Der Worker durchläuft den Bestand täglich, in Paketen von höchstens 25 Objekten
einer Datenart. Ein persistierter Cursor verhindert, dass gesperrte frühe Einträge
spätere fällige Daten dauerhaft blockieren. Ein Journal zählt als ein Objekt und
wird mit seinen Buchungen atomar bereinigt. Parallele Worker werden serialisiert.
„Nächstes Löschpaket ausführen“ zieht ein Paket vor und prüft dieselben Regeln.

Originaldateien, verknüpfte Inhaltskopien und Löschbeleg werden in einer einzigen
Datenbanktransaktion entfernt bzw. geschrieben. Bei Fehlern wird das gesamte
Paket zurückgerollt. Ein knappes Protokoll enthält Zeitpunkt, Regelrevision,
Datenart, Anzahl und technische IDs, keine gelöschten Inhalte. PostgreSQL lässt
die Löschung unveränderlicher manueller Buchungen nur innerhalb der gezielt für
das bereinigte Budget markierten Transaktion zu; normale SQL-Änderungen und
Löschungen bleiben gesperrt. Updates bleiben auch in der Löschtransaktion verboten.

Für gelöschte Posteingänge bleiben lediglich Quell-/Nachrichtenschlüssel ohne
Betreff, Absender oder Original erhalten. Diese verhindern die Wiederherstellung
derselben Nachricht durch einen wiederholten Postfachabgleich. Ein neu konfiguriertes
Quellpostfach oder veränderte externe Nachrichtenkennungen können neue Importe
darstellen; das externe Postfach braucht deshalb ebenfalls Aufbewahrungsregeln.

**Nicht erfasst:** externe Postfächer, Backups/Exportdateien, Benutzerkonten,
Adressbuch, Vorlagen, Prozessdefinitionen und allgemeine Sicherheitsereignisse.
Für Sicherungen ist ein eigener Aufbewahrungs- und Löschplan erforderlich. Nach einer Wiederherstellung können gelöschte
Daten wieder vorhanden sein; vor normaler Nutzung den wiederhergestellten
Stand mit aktuellen Fristen und Sperren abgleichen und erneut bereinigen.

## Technische Prüfung

Oberfläche und API akzeptieren für die Fristen nur ganze Zahlen innerhalb der
zulässigen Grenzen. Vor jedem Löschpaket und jeder Einzelentscheidung validiert
der Worker erneut alle gespeicherten Fristen. Fehlende oder zusätzliche Kategorien,
zu kurze Werte, Zeichenketten, Fließkommazahlen, boolesche Werte und beschädigte
Konfigurationen stoppen die Löschung.

Die [Datenbanktests](DATENBANKBETRIEB.md) prüfen die Löschregeln auch bei konkurrierenden Zugriffen und abgebrochenen Transaktionen.
