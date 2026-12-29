# Mehrere Anhänge zu einer Rechnung

Der Posteingang fasst zusammengehörige Anhänge als einen Rechnungsvorgang zusammen. Sind eine XML-E-Rechnung und ein ZUGFeRD-PDF aus derselben Nachricht nachweislich dieselbe Rechnung, werden sie gemeinsam erfasst. Das ZUGFeRD-PDF ist vorausgewählt. Es entsteht nur eine Rechnung mit einer Budgetreservierung; sämtliche Originaldateien bleiben erhalten.

## Automatische Zuordnung

Für die Wahl zwischen zwei Rechnungsquellen müssen beide vollständig validiert sein. Rechnungsnummer (einschließlich Groß-/Kleinschreibung), Rechnungsdatum, Währung, Bruttobetrag, Lieferantenname und Empfänger müssen übereinstimmen. Zusätzlich ist eine gemeinsame Steuerkennung oder eine vollständige übereinstimmende Lieferantenanschrift erforderlich. Widersprüchliche Zahlungs-, Referenz-, Steuer- oder Adressdaten und unterschiedliche bereits zugeordnete Budgets verhindern die Zusammenfassung. Identische Dateien werden innerhalb derselben Nachricht über ihren SHA-256-Wert erkannt. Dateinamen, Mailabsender, OCR und Vorschläge der [experimentellen lokalen KI](LOKALE-KI.md) reichen zur Feststellung nicht aus.

Die Oberfläche zeigt die gemeinsamen Rechnungsangaben und die Kriterien der Zuordnung. Bei fehlenden Nachweisen bleiben strukturierte Rechnungen eigenständige Vorgänge. Nachrichtenübergreifende fachliche Dubletten werden durch diese Funktion nicht zusammengeführt; bestehende Hinweise auf identische Dateien bleiben erhalten.

### Zusätzliche XML-Ausfertigung

Bei einem ZUGFeRD-PDF mit technisch geprüfter Rechnungs-XML kann die separate XML derselben Nachricht auch als **Weitere XML-Ausfertigung** beim PDF bleiben. Dafür muss die vollständige CII-Rechnung übereinstimmen. Der Vergleich berücksichtigt die Profilkennungen EN 16931 und XRechnung 3.0 als gleichwertig und ignoriert Einrückungen und abschließende Leerzeichen im Text der Zahlungsbedingungen. Er verändert die Originale nicht.

Das ist auch möglich, wenn das PDF ausschließlich nachgewiesene PDF/A-Mängel aufweist oder bei der XRechnung ausschließlich die Käuferreferenz fehlt (`BR-DE-15`). Die automatische Zuordnung setzt eine eindeutige PDF-Zuordnung und widerspruchsfreie Budgets voraus. Bei abweichenden Angaben, weiteren Fehlern oder offenen Klärungen bleiben die Dateien getrennt. Eine so zugeordnete XML-Beilage ist herunterladbar und kann nicht als Rechnungsquelle gewählt werden. Die Prüfung am Original bleibt erhalten.

Beim Start prüft der Posteingangs-Worker auch frühere Nachrichten. Er ordnet passende offene oder zurückgestellte XML-Dateien einem bereits erfassten PDF zu, wenn die gespeicherten Originale den Vergleich erlauben. Die ursprüngliche Zurückstellung bleibt im Protokoll erhalten. Jede nachträgliche Verknüpfung wird als `inbox.xml_copy_linked` protokolliert. Rechnungsdaten, Freigaben und Budgetbuchungen bleiben unverändert. Ein weiterer Start erzeugt keine zweite Zuordnung.

## Weitere PDFs einordnen

Sind noch Anhänge einzuordnen, öffnet sich beim Bearbeiten im Sekretariat zuerst **Vorgänge zusammenstellen**. Jede Mappe steht für einen Vorgang. Oben unter **Noch offen** stehen die Dateien ohne Zuordnung. Über das Auge kannst du die Datei prüfen.

- Ziehe ein einfaches PDF am Dateinamen oder am Griff in die gewünschte Mappe. Bei langen Listen scrollt die Ansicht am oberen und unteren Rand mit. Auf dem Touchscreen verwendest du den Griff.
- Alternativ öffnest du **Zuordnen** oder **Verschieben** und wählst unter dem Dateinamen **Anlage zu …**. Das PDF bleibt beim gewählten Rechnungsoriginal und erzeugt keine weitere Rechnung.
- Für einen **eigenen Vorgang** ziehst du das PDF auf das Feld unter den Mappen oder wählst die gleichnamige Schaltfläche. Die Datei bleibt separat im Posteingang. Verschiebst du später ihr Hauptdokument als Anlage in eine andere Mappe, folgen ihm seine Anlagen.

Gibt es genau eine vollständig geprüfte E-Rechnung, ist sie als Ziel für weitere einfache PDFs vorausgewählt. Das gilt auch, wenn zum selben Vorgang ein nachweislich inhaltsgleiches XML gehört. Bei mehreren möglichen Rechnungen oder offenen Regelkonflikten wählst du das Ziel selbst. Auch wenn im PDF erkannte Angaben zu Rechnungsnummer, Lieferant, USt-IdNr., Bruttobetrag, Währung oder Rechnungsdatum von der E-Rechnung abweichen, bleibt die Zuordnung offen. Prüfe insbesondere, ob ein weiteres PDF eine eigenständige Rechnung enthält.

Hat das PDF bereits ein Budget, bleibt die Zuordnung bei einem anderen oder fehlenden Zielbudget offen. Beim Verschieben zeigt die Mappe, welches Budget wechselt oder entfällt. Bestätige die Änderung direkt unter der Datei. Wenn du das Ziel wechselst oder die Dateien erneut prüfen lässt, musst du die Änderung erneut bestätigen.

Auch eine E-Rechnung mit formalen Mängeln kann als eigener Vorgang Anlagen erhalten. Ist die eingebettete Rechnungs-XML vollständig und gültig und meldet die Prüfung ausschließlich nachgewiesene PDF/A-Formatfehler, wird die Rechnung ebenfalls als Ziel vorgeschlagen. So kann etwa eine Zahlungserinnerung bei der Rechnung bleiben. Die Rechnung musst du weiterhin prüfen. Strukturierte Rechnungen lassen sich nicht als einfache Anlagen ablegen. War der Prüfdienst beim Import nicht erreichbar, kannst du die betroffene Datei mit **Erneut prüfen** neu einlesen lassen.

Erst **Übernehmen** speichert die Entscheidung und öffnet die Rechnungserfassung. **Später** verwirft die Auswahl. Bis zur Zuordnung bleibt die finanzielle Erfassung auch für Budgetverantwortliche gesperrt. Eine manuell zugeordnete Anlage kann nicht als alternative Rechnungsquelle gewählt werden.

Nach einer erfolgreichen erneuten Prüfung einer E-Rechnung greifen dieselben Zuordnungsregeln wie beim Import. Manuelle Budgetentscheidungen bleiben erhalten.

Hast du eine Anlage versehentlich bestätigt, öffne unter **Belegoriginal** die Anhänge. Das Sekretariat kann mit **Anlage lösen** die Datei samt identischen Kopien als eigenen Vorgang zurücklegen. Falls das frühere Budget gespeichert und noch verfügbar ist, wird es wieder zugeordnet. Andernfalls bleibt die Budgetauswahl offen. Das ist nur bei offenen Vorgängen vor der Rechnungserfassung möglich. Während einer Dublettenklärung bleiben die Dateien zusammen.

## Rechnungsquelle wechseln

Im Posteingang lassen sich nachweislich zusammengehörige Originale über Auswahlkarten wählen. Nach der Erfassung finden Sekretariat und zuständige Budgetverantwortliche die Auswahl unter **Ein Vorgang. Alle Originale.** Der Wechsel erfordert die Prüfung des alternativen Originals, eine Begründung und eine erneute serverseitige Validierung.

Rechnungsdaten, Original und Prüfbericht wechseln gemeinsam. Rechnungsnummer, Betrag, Währung und Budgetreservierung bleiben unverändert. Bereits dokumentierte Erstprüfungen bleiben im Änderungsverlauf erhalten und müssen wiederholt werden. Sobald eine Genehmigung vorliegt oder der Beleg abgeschlossen ist, ist ein Quellenwechsel gesperrt. Die Originale bleiben herunterladbar; ihre Zugriffsrechte folgen dem aktuellen Rechnungsbudget.

## E-Mails mit mehreren Vorgängen

In der Standardansicht bleiben alle Anhänge einer E-Mail beieinander, auch wenn du durch eine längere Liste blätterst. Enthält eine Nachricht mehrere Rechnungen, kannst du die Anhänge den einzelnen Vorgängen zuordnen. Dabei siehst du nur die Dateien, für die du eine Berechtigung hast.

Eingebettete Bilder wie Signaturlogos bleiben in der Originalnachricht erhalten, ohne einen eigenen Rechnungsvorgang auszulösen. Bei ausdrücklich angehängten Bildern reichen Dateiname oder Größe allein nicht aus, um sie auszusortieren.

Mit **Bearbeiten** öffnest du das Original. Anschließend prüfst du die Rechnungsdaten, die Positionen und das Budget, bevor du den Vorgang zur Freigabe erfasst. Wenn die Zuordnung noch unklar ist, kannst du die Bearbeitung zurückstellen.
