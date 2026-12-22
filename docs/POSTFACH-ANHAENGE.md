# Mehrere Anhänge zu einer Rechnung

Der Posteingang fasst zusammengehörige Anhänge als einen Rechnungsvorgang zusammen. Sind eine XML-E-Rechnung und ein ZUGFeRD-PDF aus derselben Nachricht nachweislich dieselbe Rechnung, werden sie gemeinsam erfasst. Das ZUGFeRD-PDF ist vorausgewählt. Es entsteht nur eine Rechnung mit einer Budgetreservierung; sämtliche Originaldateien bleiben erhalten.

## Automatische Zuordnung

Für unterschiedliche Dateien werden ausschließlich vollständig validierte strukturierte Daten verwendet. Rechnungsnummer (einschließlich Groß-/Kleinschreibung), Rechnungsdatum, Währung, Bruttobetrag, Lieferantenname und Empfänger müssen übereinstimmen. Zusätzlich ist eine gemeinsame Steuerkennung oder eine vollständige übereinstimmende Lieferantenanschrift erforderlich. Widersprüchliche Zahlungs-, Referenz-, Steuer- oder Adressdaten und unterschiedliche bereits zugeordnete Budgets verhindern die Zusammenfassung. Identische Dateien werden innerhalb derselben Nachricht über ihren SHA-256-Wert erkannt. Dateinamen, Mailabsender, OCR und Vorschläge der [experimentellen lokalen KI](LOKALE-KI.md) reichen zur Feststellung nicht aus.

Die Oberfläche zeigt die gemeinsamen Rechnungsangaben und die Kriterien der Zuordnung. Bei fehlenden Nachweisen bleiben strukturierte Rechnungen eigenständige Vorgänge. Nachrichtenübergreifende fachliche Dubletten werden durch diese Funktion nicht zusammengeführt; bestehende Hinweise auf identische Dateien bleiben erhalten.

## Weitere PDFs einordnen

Sind noch Anhänge einzuordnen, öffnet sich beim Bearbeiten im Sekretariat zuerst **Vorgänge zusammenstellen**. Jede Mappe steht für einen Vorgang. Oben unter **Noch offen** stehen die Dateien ohne Zuordnung. Über das Auge kannst du die Datei prüfen.

- Ziehe ein einfaches PDF am Dateinamen oder am Griff in die gewünschte Mappe. Bei langen Listen scrollt die Ansicht am oberen und unteren Rand mit. Auf dem Touchscreen verwendest du den Griff.
- Alternativ öffnest du **Zuordnen** oder **Verschieben** und wählst unter dem Dateinamen **Anlage zu …**. Das PDF bleibt beim gewählten Rechnungsoriginal und erzeugt keine weitere Rechnung.
- Für einen **eigenen Vorgang** ziehst du das PDF auf das Feld unter den Mappen oder wählst die gleichnamige Schaltfläche. Die Datei bleibt separat im Posteingang. Verschiebst du später ihr Hauptdokument als Anlage in eine andere Mappe, folgen ihm seine Anlagen.

Gibt es genau eine vollständig geprüfte E-Rechnung, ist sie als Ziel für weitere einfache PDFs vorausgewählt. Das gilt auch, wenn zum selben Vorgang ein nachweislich inhaltsgleiches XML gehört. Bei mehreren möglichen Rechnungen, widersprüchlichen Rechnungsnummern, abweichenden Budgetzuordnungen oder offenen Regelkonflikten wählst du das Ziel selbst. Prüfe insbesondere, ob ein weiteres PDF eine eigenständige Rechnung enthält.

Auch eine E-Rechnung mit formalen Mängeln kann als eigener Vorgang Anlagen erhalten. Ist die eingebettete Rechnungs-XML vollständig und gültig und meldet die Prüfung ausschließlich nachgewiesene PDF/A-Formatfehler, wird die Rechnung ebenfalls als Ziel vorgeschlagen. So kann etwa eine Zahlungserinnerung bei der Rechnung bleiben. Die Rechnung musst du weiterhin prüfen. Strukturierte Rechnungen lassen sich nicht als einfache Anlagen ablegen. War der Prüfdienst beim Import nicht erreichbar, kannst du die betroffene Datei mit **Erneut prüfen** neu einlesen lassen.

Erst **Übernehmen** speichert die Entscheidung und öffnet die Rechnungserfassung. **Später** verwirft die Auswahl. Bis zur Zuordnung bleibt die finanzielle Erfassung auch für Budgetverantwortliche gesperrt. Eine manuell zugeordnete Anlage kann nicht als alternative Rechnungsquelle gewählt werden.

## Rechnungsquelle wechseln

Im Posteingang lassen sich nachweislich zusammengehörige Originale über Auswahlkarten wählen. Nach der Erfassung finden Sekretariat und zuständige Budgetverantwortliche die Auswahl unter **Ein Vorgang. Alle Originale.** Der Wechsel erfordert die Prüfung des alternativen Originals, eine Begründung und eine erneute serverseitige Validierung.

Rechnungsdaten, Original und Prüfbericht wechseln gemeinsam. Rechnungsnummer, Betrag, Währung und Budgetreservierung bleiben unverändert. Bereits dokumentierte Erstprüfungen bleiben im Änderungsverlauf erhalten und müssen wiederholt werden. Sobald eine Genehmigung vorliegt oder der Beleg abgeschlossen ist, ist ein Quellenwechsel gesperrt. Die Originale bleiben herunterladbar; ihre Zugriffsrechte folgen dem aktuellen Rechnungsbudget.

## E-Mails mit mehreren Vorgängen

In der Standardansicht bleiben alle Anhänge einer E-Mail beieinander, auch wenn du durch eine längere Liste blätterst. Enthält eine Nachricht mehrere Rechnungen, kannst du die Anhänge den einzelnen Vorgängen zuordnen. Dabei siehst du nur die Dateien, für die du eine Berechtigung hast.

Eingebettete Bilder wie Signaturlogos bleiben in der Originalnachricht erhalten, ohne einen eigenen Rechnungsvorgang auszulösen. Bei ausdrücklich angehängten Bildern reichen Dateiname oder Größe allein nicht aus, um sie auszusortieren.

Mit **Bearbeiten** öffnest du das Original. Anschließend prüfst du die Rechnungsdaten, die Positionen und das Budget, bevor du den Vorgang zur Freigabe erfasst. Wenn die Zuordnung noch unklar ist, kannst du die Bearbeitung zurückstellen.
