# Mehrere Anhänge zu einer Rechnung

Der Posteingang fasst zusammengehörige Anhänge als einen Rechnungsvorgang zusammen. Sind eine XML-E-Rechnung und ein ZUGFeRD-PDF aus derselben Nachricht nachweislich dieselbe Rechnung, werden sie gemeinsam erfasst. Das ZUGFeRD-PDF ist vorausgewählt. Es entsteht nur eine Rechnung mit einer Budgetreservierung; sämtliche Originaldateien bleiben erhalten.

## Automatische Zuordnung

Für unterschiedliche Dateien werden ausschließlich vollständig validierte strukturierte Daten verwendet. Rechnungsnummer (einschließlich Groß-/Kleinschreibung), Rechnungsdatum, Währung, Bruttobetrag, Lieferantenname und Empfänger müssen übereinstimmen. Zusätzlich ist eine gemeinsame Steuerkennung oder eine vollständige übereinstimmende Lieferantenanschrift erforderlich. Widersprüchliche Zahlungs-, Referenz-, Steuer- oder Adressdaten und unterschiedliche bereits zugeordnete Budgets verhindern die Zusammenfassung. Identische Dateien werden innerhalb derselben Nachricht über ihren SHA-256-Wert erkannt. Dateinamen, Mailabsender, OCR und Vorschläge der [experimentellen lokalen KI](LOKALE-KI.md) reichen zur Feststellung nicht aus.

Die Oberfläche zeigt die gemeinsamen Rechnungsangaben und die Kriterien der Zuordnung. Bei fehlenden Nachweisen bleiben strukturierte Rechnungen eigenständige Vorgänge. Nachrichtenübergreifende fachliche Dubletten werden durch diese Funktion nicht zusammengeführt; bestehende Hinweise auf identische Dateien bleiben erhalten.

## Weitere PDFs einordnen

Vor der Erfassung muss das Sekretariat jeden ungeklärten PDF-Anhang der Nachricht ansehen und ausdrücklich zuordnen:

- **Gleicher Vorgang:** Die Datei bleibt als Beilage beim gewählten Rechnungsoriginal erhalten und erzeugt keine weitere Rechnung.
- **Eigener Vorgang:** Die Datei bleibt separat im Posteingang und wird eigenständig geprüft und erfasst.

Bei mehreren Rechnungen kann das Sekretariat den passenden Zielvorgang auswählen. Entscheidungen sind nicht vorausgefüllt. Solange eine Entscheidung fehlt, ist die finanzielle Erfassung serverseitig gesperrt – auch für Budgetverantwortliche. Fehlerhafte oder noch nicht zuverlässig geprüfte strukturierte Dokumente können nicht als einfache Beilage zusammengefasst werden. Eine manuell zugeordnete Beilage kann nicht als alternative Rechnungsquelle gewählt werden.

## Rechnungsquelle wechseln

Im Posteingang lassen sich nachweislich zusammengehörige Originale über Auswahlkarten wählen. Nach der Erfassung finden Sekretariat und zuständige Budgetverantwortliche die Auswahl unter **Ein Vorgang. Alle Originale.** Der Wechsel erfordert die Prüfung des alternativen Originals, eine Begründung und eine erneute serverseitige Validierung.

Rechnungsdaten, Original und Prüfbericht wechseln gemeinsam. Rechnungsnummer, Betrag, Währung und Budgetreservierung bleiben unverändert. Bereits dokumentierte Erstprüfungen bleiben im Änderungsverlauf erhalten und müssen wiederholt werden. Sobald eine Genehmigung vorliegt oder der Beleg abgeschlossen ist, ist ein Quellenwechsel gesperrt. Die Originale bleiben herunterladbar; ihre Zugriffsrechte folgen dem aktuellen Rechnungsbudget.

## E-Mails mit mehreren Vorgängen

In der Standardansicht bleiben alle Anhänge einer E-Mail beieinander, auch wenn du durch eine längere Liste blätterst. Enthält eine Nachricht mehrere Rechnungen, kannst du die Anhänge den einzelnen Vorgängen zuordnen. Dabei siehst du nur die Dateien, für die du eine Berechtigung hast.

Eingebettete Bilder wie Signaturlogos bleiben in der Originalnachricht erhalten, ohne einen eigenen Rechnungsvorgang auszulösen. Bei ausdrücklich angehängten Bildern reichen Dateiname oder Größe allein nicht aus, um sie auszusortieren.

Mit **Bearbeiten** öffnest du das Original. Anschließend prüfst du die Rechnungsdaten, die Positionen und das Budget, bevor du den Vorgang zur Freigabe erfasst. Wenn die Zuordnung noch unklar ist, kannst du die Bearbeitung zurückstellen.
