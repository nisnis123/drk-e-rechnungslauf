# Bankumsätze zuordnen und gesammelt buchen

**Ursprünglicher Entwurf für die Kasse.** Die [Anleitung zum umgesetzten Bankimport](BANKIMPORT.md) beschreibt den aktuellen Funktionsumfang und die Testfälle. Der Kassier soll denselben Kontoexport wie für die Buchhaltung verwenden können. Die App erfasst bereits erfolgte Zahlungen. Sie erteilt keine Zahlungsaufträge und ändert die Exportdatei nicht. Die Beispiele sind fiktiv.

## Ein Wochenlauf

1. **Datei prüfen.** Unter „Verein → Bankimport“ sieht die Kasse das erkannte Konto mit verdeckter IBAN, Buchungszeitraum, Format und die Anzahl gebuchter, vorgemerkter und fehlerhafter Zeilen. Unbekannte oder gemischte Konten vor dem Zuordnen klären. Konten getrennt behandeln.
2. **Zuordnen.** Nur eindeutige Treffer sind vorausgewählt. Die Kasse kann sie gemeinsam abwählen, einzelne Zuordnungen ändern oder direkt die Auswahl prüfen. Für jeden Vorschlag stehen Banktext und Beleg mit Begründung nebeneinander. Die Originaldaten bleiben sichtbar, auch wenn für die Suche Leerzeichen entfernt wurden.
3. **Auswahl prüfen.** Eingänge und Ausgänge getrennt summieren. Zahl der Bankumsätze, der betroffenen Rechnungen und der manuellen Budgetbuchungen getrennt ausweisen. Benennen, wie viele Zeilen ungebucht entfallen. Ungeklärte Fälle haben keine Pflichtfelder und blockieren den Abschluss nicht. Erst „Auswahl verbindlich buchen“ schreibt Daten.
4. **Ergebnis.** Erfolgreiche Zuordnungen mit Verweis auf Vorgang oder Journal anzeigen. Konflikte mit verständlichem Grund zur erneuten Prüfung anbieten. Ungewählte Zeilen verwerfen, keinen dauerhaften Klärungsvorrat anlegen. Ein späterer Auszug darf diese Umsätze erneut vorschlagen.

### Drei Bedienvarianten

| Ansicht | Wo der Kassier beginnt | Stärke und Grenze |
| --- | --- | --- |
| Prüfliste | Alle Umsätze wie auf dem Auszug, mit Betrag, Vorschlag und Status | Schnelle Gesamtkontrolle. Für die Begründung ist ein Klick nötig. |
| Direktvergleich | Links die zu prüfenden Umsätze, rechts der ausgewählte Umsatz mit den möglichen Zielen | Gut bei vielen Ausnahmen und ähnlichen Rechnungsnummern. Braucht mehr Breite. |
| Prüfassistent | Jeweils eine Entscheidung mit Kontext und nächstem Fall | Gut auf kleinen Bildschirmen und für Vertretungen. Weniger Überblick über die übrigen Umsätze. |

**Empfehlung** ist die Prüfliste mit dem Direktvergleich für „Zu prüfen“. Die Bestätigung der bereits ausgewählten Treffer bleibt aus jeder Ansicht erreichbar. So kostet ein ungeklärter Fall keine zusätzliche Entscheidung.

## CSV-Profil und einheitliches Datenmodell

Das untersuchte Profil hat 17 Spalten, Semikolon als Trennzeichen, in Anführungszeichen gesetzte Felder, Dezimalkomma und Datumswerte im Format `TT.MM.JJ`. Die Bytes sind mit ISO-8859-1 und Windows-1252 kompatibel. Ein CSV-Parser muss auch Trennzeichen und Zeilenumbrüche innerhalb eines Felds verstehen. Erst UTF-8 mit optionaler BOM versuchen, dann ein passendes Bankprofil. Keine stillen Ersatzzeichen. Bei zweistelligen Jahreszahlen das volle Jahr in der Vorschau zeigen und unplausible Zeiträume abfangen.

| Quellspalten | Verwendung |
| --- | --- |
| Auftragskonto | Eigenes Konto prüfen. Identifikatoren als Text mit führenden Nullen behandeln. |
| Buchungstag, Valutadatum, Info | Buchungstag als Zahlungsdatum vorschlagen. Valuta separat zeigen. Nur „Umsatz gebucht“ zulassen. Vorgemerkte Zeilen auch bei vorhandenem Buchungstag ausschließen. Unbekannter Status erfordert Klärung. |
| Betrag, Waehrung | Dezimalbetrag mit Vorzeichen aus Sicht des eigenen Kontos. Plus ist Eingang, Minus ist Ausgang. Intern Cent bzw. Decimal, keine Gleitkommazahlen. Zunächst nur EUR, Nullbeträge und unklare Vorzeichen ausnehmen. |
| Buchungstext, Verwendungszweck | Zahlungsart ableiten, vollständigen Text und separate Suchfassung verwenden. Technische Zeitstempel sind kein Rechnungsbezug. |
| Beguenstigter/Zahlungspflichtiger, Kontonummer/IBAN, BIC (SWIFT-Code) | Name kann fehlen. Eine lokale Kontonummer ist keine IBAN. Nur validierte und zur Gegenpartei gehörende Kontodaten vergleichen. |
| Kundenreferenz (End-to-End), Sammlerreferenz, Glaeubiger ID, Mandatsreferenz | Zusätzliche Indizien. Platzhalter ignorieren. Eine Mandatsreferenz kann für viele Abbuchungen gelten. |
| Lastschrift Ursprungsbetrag, Auslagenersatz Ruecklastschrift | Rückgaben und Gebühren zur Prüfung markieren. Nur der tatsächliche Kontoumsatz geht in die Summe ein. |

Jeder Adapter liefert Konto, Buchungsstatus, Buchungstag, Valuta, vorzeichenbehafteten Betrag, Währung, Gegenpartei, Zahlungsart, Zweck, Referenzen, eventuelle Rückgabekennzeichen und die Fundstelle im Auszug. CSV-Spalten nach Überschrift abbilden. Bei einem neuen Profil muss die Kasse die Zuordnung einschließlich Soll/Haben und Status einmal in einer Vorschau prüfen. Kein stilles Raten bei mehrdeutigen Zahlen, Datum oder unbekannten Statuswerten. Datei, Text und Dateiname sind fremde Daten. Größen- und Zeilenlimits setzen, XML ohne externe Entitäten verarbeiten und Banktext ausschließlich als Text darstellen.

## Wann eine Zuordnung sicher genug ist

1. **Kandidaten begrenzen.** Nur zugängliche, noch offene Belege in der richtigen Währung und Zahlungsrichtung betrachten. Eingang passt gewöhnlich zur Ausgangsrechnung, Ausgang zur freigegebenen Eingangsrechnung. Lieferantengutschriften und Rückzahlungen sind eigene Fälle. Den tatsächlich offenen Betrag nach Gutschriften, Skonto und bisherigen Zahlungen verwenden.
2. **Nummer im Text suchen.** Nummern aus dem Belegbestand vergleichen, einschließlich früherer Nummernformate und externer Lieferantennummern. Das [konfigurierbare Ausgangsformat](../backend/core/outgoing.py) ist eine Hilfe. Großschreibung, Leerraum und geläufige Trennzeichen normalisieren, führende Nullen und Nummerngrenzen erhalten. Keine Teiltreffer in längeren Nummern. Identische Fundstellen pro Umsatz zusammenfassen. Kollisionen nach Normalisierung zur Prüfung stellen.
3. **Eindeutig.** Genau eine vollständige Nummer, ein zulässiger Beleg, centgenau derselbe Restbetrag, plausible Gegenpartei und keine widersprüchlichen Hinweise. Keine zweite Zeile darf denselben Restbetrag beanspruchen. Gleicher Betrag oder ähnlicher Name allein genügt nie. Bei eigenen Ausgangsrechnungen kann die IBAN auf dem Beleg das eigene Vereinskonto sein.
4. **Zu prüfen.** Bei Zahlendreher oder einem fehlenden Zeichen nur unter den passenden Kandidaten suchen, z. B. per Damerau-Levenshtein-Distanz. Unterschiede hervorheben. Betrag, abweichenden Namen und ein belegtes Gegenkonto einzeln erläutern. Keine automatische Auswahl bei unscharfem Treffer, widersprüchlichem Konto, mehreren Kandidaten, fehlender Freigabe oder abweichendem Betrag. Manuelle Suche nach Nummer, Name und Betrag anbieten.
5. **Ohne Treffer.** Wahlweise eine Rechnung suchen, einem Budget zuordnen oder die Zeile offen lassen. Auch eine ganze Gruppe ohne Treffer darf unberührt bleiben.

| Beispiel | Entscheidung der Kasse |
| --- | --- |
| „Danke, Re. 2026-B8-12-0412 vom 02.12.“ | Vollständige Nummer erkannt. Bei erfüllten übrigen Kriterien vorauswählen. |
| „…0412 / …0412“ mit zweimal derselben vollständigen Nummer | Nur eine Rechnung vorschlagen. Keine zweite Zahlung erzeugen. |
| „…0421“ statt „…0412“ bei gleichem Betrag | Beide Schreibweisen zeigen. Die Kasse bestätigt oder sucht neu. |
| Zwei verschiedene Rechnungsnummern in einem Umsatz | Einzelbeträge anzeigen, Summengleichheit verlangen und die Aufteilung als Einheit bestätigen. Niemals den Gesamtbetrag auf beide Rechnungen buchen. |
| Mehrere Umsätze zu einer Rechnung | Nach Buchungstag ordnen, gemeinsame Summe prüfen, jede Zahlung einmal nachweisen und den Rest nach jedem Schritt neu berechnen. |
| Betrag kleiner als offen | Teilzahlung mit verbleibendem Rest anbieten, soweit der Vorgang das erlaubt. Skonto nur als explizite, zum Zahlungstag gültige Option. Kein automatischer Erlass. |
| Überzahlung, Rücklastschrift, Erstattung oder ungeklärte Sammelgutschrift | Den jeweiligen Sonderprozess anbieten oder auslassen. Keine automatische Gegenbuchung. |
| Freigabe fehlt, Beleg schon bezahlt oder Rechnung in Klärung | Grund zeigen und zum Vorgang verweisen. Den Vorgang nicht durch eine manuelle Budgetbuchung umgehen. |

### Optional ins Budget

Für eine externe Zahlung, etwa eine Spende oder eine Kontogebühr, öffnet „Budget zuordnen“ die [manuelle Buchung](BUDGETBUCHUNGEN.md). Richtung, positiver Betrag, Buchungstag, Zahlungsart, Gegenpartei, Zweck und Auszugsreferenz soweit möglich vorbelegen. Fehlende Angaben erst bei Wahl dieses Wegs verlangen. Bei Ausgaben die bestehende Freigabe bzw. Buchungsgrundlage abfragen. Die Kasse bestätigt, dass die Zahlung erfolgt ist und noch nicht erfasst wurde. Nur freigegebene, aktive, nicht archivierte Budgets des laufenden Geschäftsjahrs im gültigen Zeitraum anbieten. Bestehende Warnungen und Regeln für gesperrte Budgets beibehalten. Eine Rechnungszahlung erzeugt keine zusätzliche manuelle Buchung.

## Formate in der Reihenfolge des Nutzens

- **Zum Start** das vorliegende CSV-Profil und **ISO 20022 camt.053.001.08** für gebuchte Kontoauszüge vorsehen. Der XML-Namensraum bestimmt die unterstützte Version. Mehrere Konten und Einträge mit einzelnen Transaktionsdetails berücksichtigen. Entweder Sammeleintrag oder seine nachweislich vollständigen Einzelposten buchen. Die Summe muss stimmen. Siehe [ISO-Nachrichtendefinition V08](https://www.iso20022.org/sites/default/files/documents/messages/mdr_part_2/ISO20022_MDRPart2_BankToCustomerCashManagement_2018_2019_v1_0.pdf#page=38) und [Beispiele der Deutschen Kreditwirtschaft zu Kapitel 7](https://www.ebics.de/de/datenformate/ergaenzende-dokumente).
- **Ergänzend** weitere CSV-Profile, [camt.052](https://www.iso20022.org/standardsrepository/type/camt.052.001.08) für untertägige Meldungen und camt.054 für Belastungs- und Gutschriftsanzeigen bzw. Sammlerdetails einplanen. Nur endgültig bestätigte Umsätze übernehmen, Meldungen mit dem Auszug abgleichen und die gleiche Bewegung niemals zweimal zählen. [ISO-Übersicht der Nachrichten](https://www.iso20022.org/iso-20022-message-definitions?search=camt)
- **Bei Altbeständen** MT940 nur bei konkretem Bedarf einlesen. Seit dem 23. November 2025 gehören MT940 und MT942 laut [Deutscher Kreditwirtschaft](https://www.ebics.de/de/datenformate/format-lifecycle) nicht mehr zum DK-Standard. Zahlungsaufträge wie pain.001 und pain.008 belegen keine Ausführung. Ein Export in die Buchhaltungssoftware ist ein eigener Prozess. Der bisherige Bankexport bleibt dafür unverändert nutzbar.

## Einbau und Absicherung

- **Vorschau.** Eigene FastAPI-Routen für Vorschau und Bestätigung, mit serverseitig geprüfter Rolle `treasurer`. Budgetrechte allein erlauben keine Einsicht in den Kontoauszug. Zeitlich begrenzte, an Benutzer und Konto gebundene Vorschau. Die Bestätigung enthält Vorschaukennung, ausgewählte Zeilen, Ziel-IDs, erwartete Belegversionen und Entscheidungen. Beträge und Bankstatus serverseitig aus der geprüften Quelle übernehmen. Ungewählte Inhalte beim Abschluss oder nach Ablauf löschen. Keine Banktexte oder vollständigen Kontonummern in technischen Protokollen.
- **Wiederholungen.** Eine stabile Bankreferenz, sofern vorhanden, im Kontext des eigenen Kontos verwenden. Zusätzlich Dateiidentität und Zeilenposition für exakte Wiederholungen berücksichtigen. Bei überlappenden Dateien und Formatwechseln aus Konto, Datum, Betrag, Währung, Gegenkonto, Zweck und geeigneten Referenzen mögliche Dubletten ermitteln. Gleiche Zahlungen können legitim sein. Fehlende eindeutige Kennung bedeutet bei Kollision „prüfen“. Bestehende manuelle und frühere Rechnungszahlungen einbeziehen. Nur erfolgreiche Buchungen dauerhaft als verarbeitet kennzeichnen. Bei Storno auf das Original verweisen.
- **Verbindliche Buchung.** Die Logik aus [Zahlungsabschluss](../backend/api/workflows.py), [Teilzahlungen und Ausgleich](../backend/api/invoice_corrections.py) und [Budgetbuchung](../backend/api/budget_bookings.py) in gemeinsam verwendbare Funktionen ohne eigenen Commit lösen. Eine Schleife über die bestehenden HTTP-Endpunkte kann eine Sammelzahlung nur teilweise speichern. [Freigaben](../backend/workflows/approval_policy.py), [offenen Betrag](../backend/core/invoice_balance.py), [Skonto](../backend/core/payment_discount.py), [Buchungsjahr](../backend/core/budget_year.py), Dubletten und aktuelle Version unter Sperre erneut prüfen. Bestehende Buchungs-, Benachrichtigungs- und Auditwege erhalten. Signierte Prozesse unverändert lassen.
- **Transaktionsgrenze.** Einen Bankumsatz samt Teilbeträgen, Zielbuchungen, Importverknüpfungen und Audit atomar speichern. Umsätze mit gemeinsamem Rechnungsziel als Gruppe behandeln. Sperren in stabiler Reihenfolge setzen. Ein eindeutiger Datenbankschlüssel schützt vor konkurrierender Verarbeitung derselben identifizierten Bewegung. Eine Anfragenkennung mit identischem Inhalt liefert das gespeicherte Ergebnis zurück. Abweichender Inhalt ist ein Konflikt. Unabhängige erfolgreiche Gruppen bleiben erhalten, fehlgeschlagene werden einzeln ausgewiesen.
- **Abnahmetests.** Getrennte Summen für beide Richtungen und Statusgruppen prüfen. Eine Vormerkung muss später als gebuchter Umsatz auftauchen dürfen. Doppelte Textreferenz, Tippfehler, getrennte Nummern, Gegenkonto ohne IBAN, Namenslücke, fehlende Freigabe, gültiges und abgelaufenes Skonto, überlappende Auszüge, identische legitime Zahlungen, abgewählte Zeilen, fehlende Ausgabengrundlage, Jahreswechsel und zwei parallele Bestätigungen abdecken. Beim Fehler am zweiten Beleg einer Aufteilung darf auch der erste Beleg unverändert bleiben.
