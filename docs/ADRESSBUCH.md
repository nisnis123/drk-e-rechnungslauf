# Adressbuch und Empfängerübernahme

Unter **Arbeitsplatz → Adressbuch** kannst du Empfänger suchen, anzeigen, anlegen und bearbeiten, soweit deine Berechtigungen dies erlauben. Die Suche zeigt schon während der Eingabe passende Einträge an; weitere Ergebnisse werden seitenweise nachgeladen.

Das optionale Feld **Abteilung / Adresszusatz** steht im Adressbuch und bei der Rechnungserstellung direkt unter dem Empfängernamen. Es wird im PDF auch bei eigenem Briefpapier unter dem Namen ausgegeben und in XRechnung und ZUGFeRD als zusätzliche Adresszeile (BT-51) übertragen. Die Käuferreferenz / Leitweg-ID bleibt eine separate Angabe.

## Versandpräferenz

Du kannst für jeden Kontakt ein bevorzugtes Rechnungsformat und die gewünschten E-Mail-Anhänge hinterlegen. Wenn eine Behörde ausschließlich XML annimmt, wähle **XRechnung** und **Nur XRechnung (XML)**. Für ZUGFeRD genügt in der Regel das PDF, da es die XML bereits enthält.

Die Vorgaben werden übernommen, sobald du den Kontakt für einen neuen Beleg auswählst. Das Format kannst du beim Erstellen ändern. Unter **Weitere Versandoptionen** kannst du die [Anhänge](POSTFACH.md#anhänge-beim-versand) für eine einzelne E-Mail anpassen. Änderungen im Adressbuch wirken sich auf bereits erstellte Belege nicht aus.

## Zugriff und Bearbeitung

- Personen mit den Rollen **Admin**, **Sekretariat** oder **Kassier** dürfen das Adressbuch verwalten. Die Adminrolle erhält dadurch keine zusätzlichen Rechnungsrechte.
- Mitglieder aktiver Organisationseinheiten, die als Wahlamt gekennzeichnet sind, dürfen das Adressbuch ebenfalls innerhalb ihrer Budgetzuständigkeit verwalten. Die Mitgliedschaft kann direkt oder über eine synchronisierte Gruppe zugewiesen sein.
- Wer Rechnungen erfassen darf, kann Einträge der zugänglichen Budgets lesen und für Rechnungen übernehmen. Die direkte Bearbeitung im Adressbuch bleibt den oben genannten Rollen und Zuständigkeiten vorbehalten.
- Für neue Einträge kannst du nur aktuell buchbare Budgets des laufenden Geschäftsjahres auswählen. Diese Zuordnung legt den Zugriffsbereich fest und lässt sich später nicht ändern. Vorhandene Kontakte bleiben im Rahmen deiner Berechtigungen sichtbar. Einträge archivierter Budgets können nicht bearbeitet werden.

## Empfängerdaten aus einer Rechnung übernehmen

Bei neuen oder geänderten Empfängerdaten fragt die Ausgangsrechnung im abschließenden Prüfschritt ausdrücklich mit **Ja/Nein**, ob die Daten ins Adressbuch übernommen werden sollen. Eine unveränderte Auswahl aus dem Adressbuch wird nicht erneut abgefragt. Auch Personen ohne direkte Adressbuchverwaltung dürfen diese Übernahme bei der Rechnungserfassung wählen. Identische Daten desselben Budgets werden nicht doppelt angelegt.

Änderungen im Adressbuch verändern weder gespeicherte Rechnungsdokumente noch die darin festgehaltenen Empfängerdaten. Jede Änderung wird protokolliert. Hat eine andere Person den Eintrag zwischenzeitlich geändert, musst du ihn neu laden, bevor du deine Änderung speichern kannst.

Wenn zwei Personen denselben Eintrag bearbeiten, kann nur die erste Änderung direkt gespeichert werden. Lade den Eintrag bei einem Versionskonflikt erneut und gleiche deine Änderungen mit dem aktuellen Stand ab.
