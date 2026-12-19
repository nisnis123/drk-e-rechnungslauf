# Rollen und Zugriff

Rollen und Zuständigkeiten bestimmen, welche Daten eine Person sehen und
welche Aufgaben sie übernehmen darf. Die Administration der Anwendung verleiht
nicht automatisch Rechte für die Rechnungsarbeit. Die folgende Übersicht zeigt
die wichtigsten Unterschiede.

| Rolle | Organisation lesen | Struktur bearbeiten | Benutzer zuordnen | Rechnungen | Budgets |
|---|---|---|---|---|---|
| Administration (`admin`) | Alle | Ja | Ja | Nur durch zusätzliche Rolle oder Zuordnung | Nur durch zusätzliche Rolle oder Zuordnung |
| Kasse (`treasurer`) | Alle | Nein | Nein | Vereinsweit, einschließlich Zahlungserfassung | Lesen und verwalten |
| Sekretariat (`secretary`) | Alle | Nein | Nein | Vereinsweit erfassen und bearbeiten | Lesen |
| Organisationsleser (`org_reader`) | Alle | Nein | Nein | Nur durch zusätzliche Rolle oder Zuordnung | Nur durch zusätzliche Rolle oder Zuordnung |
| Organisationsbearbeiter (`org_editor`) | Alle | Ja | Nein | Nur durch zusätzliche Rolle oder Zuordnung | Nur durch zusätzliche Rolle oder Zuordnung |
| Auditprüfung (`auditor`) | Nur durch zusätzliche Zuordnung | Nein | Nein | Nur Auditdaten, keine Rechnungsaktionen | Nur Auditdaten |
| Mitglied ohne zusätzliche Rolle | Zugeordnete Einheiten | Nein | Nein | In zugeordneten Einheiten | Dort lesen |

Nur die Kasse hat Zugriff auf den [Bankimport](BANKIMPORT.md) einschließlich Vorschau und Rechnungssuche im Kontoauszug. Eine Budgetverantwortung allein berechtigt nicht dazu. Nur die Kasse kann eine Zahlung nach einer Rückbuchung auch manuell wieder öffnen. Bei einer offenen Rückbuchung einer Ausgangsrechnung dürfen die zuständigen Budgetverantwortlichen und die Kasse über die Bankgebühr entscheiden, die Rechnung mit einer Zahlungserinnerung erneut senden, eine Ersatzrechnung vorbereiten oder den Vorgang einstellen.

Eine verantwortliche Zuordnung erweitert den Finanzzugriff auf Untereinheiten
und ermöglicht die für Budgetverantwortliche vorgesehenen Prüfschritte.
Eine einfache Mitgliedschaft erweitert den Zugriff nicht auf Untereinheiten.
Ist eine Einheit ohne aktive Verantwortliche, übernimmt die nächste besetzte
übergeordnete Einheit deren Aufgaben. Das gilt auch bei entzogenen SCIM-Zuordnungen
oder gesperrten Konten. Aufgabenübersicht und Aufgabenmails verwenden dieselbe
Vertretung; das zugeordnete Budget bleibt erhalten. Zusätzliche Leitungsfreigaben
gehen bei einer Vakanz an das nächste besetzte gewählte Gremium.
Archivierte Einheiten und Budgets verlieren nicht automatisch ihren geschützten
historischen Rechnungsverlauf.

Administration und Kasse dürfen mit `issuer.manage` die Vereins-, Kontakt-,
Steuer- und Kontodaten des Rechnungsstellers pflegen. Rechnungsersteller können
diese Daten für Ausgangsbelege lesen. Ein gewöhnlicher Ersteller darf die
Kontoverbindung im gespeicherten Ausgangsbeleg nicht überschreiben; die
Serverprüfung vergleicht die Quelldaten mit der aktuellen Vereinskonfiguration.

Strukturbearbeitung ist eine Vertrauensrolle: Das Umhängen von Einheiten kann
vererbte Zuständigkeiten verändern. Benutzerzuordnungen und Verantwortlichkeiten
sind deshalb eine separate Administrationsfunktion. Das Kennzeichen „gewähltes
Gremium“ beeinflusst zusätzliche Freigaben.

## Zuständigkeiten und Freigaben

Unter **Aktuelle Zuständigkeit** zeigt die Rechnung an, wer den nächsten offenen Schritt übernehmen kann. Welche Aktionen tatsächlich zur Verfügung stehen, hängt von der Zuordnung zum Budget, der [signierten Prozessversion](PROZESSVERWALTUNG.md) und den bisherigen Entscheidungen ab. So kann die Kasse eine Zahlung erst bestätigen, wenn die nötigen unabhängigen Prüfungen vorliegen.

Für eine **Leitungsfreigabe in Ersatzvornahme** öffnest du die Rechnung direkt und wählst die Leitungsfreigabe. Dazu musst du in einem übergeordneten gewählten Gremium derselben Organisationslinie als verantwortlich hinterlegt sein. Das gilt bei Eingangs- und Ausgangsrechnungen. Im Verlauf steht die Person, die tatsächlich freigegeben hat. Das Vier-Augen-Prinzip gilt auch bei der Ersatzvornahme.

Bei **Eingangsrechnungen** darfst du als zuständige Leitung auch dann freigeben, wenn du den Beleg selbst erfasst hast. Die Budgetfreigabe muss vorher vollständig dokumentiert sein. Hast du selbst das Budget oder auch nur einen Budgetanteil freigegeben, muss eine andere Person die Leitungsfreigabe übernehmen. Bei **Ausgangsrechnungen** darfst du die Leitungsfreigabe für eine selbst erstellte Rechnung nicht erteilen.

Ist beispielsweise zwischen der Budget-OE und dem Vorstand ein weiteres gewähltes Gremium zuständig, erscheinen die Aufgabe und die Aufgabenmail nur bei diesem Gremium. Der Vorstand kann bei Bedarf eingreifen. Fehlen im zuständigen Gremium aktive Verantwortliche, erhält das nächste besetzte gewählte Gremium die Aufgabe.

Die Rollen stammen je nach Anmeldedienst aus den Clientrollen in [Keycloak](KEYCLOAK.md) oder den Zuordnungen zu [SCIM-Gruppen](SCIM.md). Prüfe bei fehlenden Rechten sowohl die Rollen als auch die Mitgliedschaft in der zuständigen Organisationseinheit.

## Ausgangsvorlagen und Empfänger

Admin und Kasse verwalten vereinsweite Rechnungsvorlagen, Nummernformat,
Standard-Steuerbehandlung und Zahlungsbedingungen. Budgetverantwortliche dürfen
Vorlagen für Budgets ihrer verantworteten Einheit einschließlich Untereinheiten
anlegen, ändern und löschen (`templates.manage`). Eine gewöhnliche Mitgliedschaft
oder die Sekretariatsrolle allein erteilt dieses Vorlagenverwaltungsrecht nicht.
Die Berechtigung wird aus den tatsächlichen Zuständigkeiten berechnet; es gibt
keine zusätzliche lose Klartextrolle in der Vorlage.

Für neue Budgetvorlagen und beim Budgetwechsel stehen nur aktuell buchbare
Budgets des laufenden Geschäftsjahres zur Auswahl. Die Inhalte einer älteren
Vorlage bleiben nutzbar. Ist ihr Budget inzwischen nicht mehr buchbar, bleibt
beim Übernehmen in eine Rechnung die bisherige Budgetauswahl erhalten.

Vereinsweite Vorlagen sind für die Rechnungserfassung lesbar, Budgetvorlagen nur
im zugänglichen Budgetbereich. Ein Admin darf die Vorlagenverwaltung aufrufen,
ohne dadurch Rechnungs- oder Empfängerzugriff zu erhalten. Die Zugriffsregeln für Empfänger erläutert das
[Adressbuchhandbuch](ADRESSBUCH.md). Die Kenntnis einer Empfänger-ID allein reicht
nicht zum Lesen.

## Technische Durchsetzung

Bei einer Sperre durch die [Budgetampel](BUDGETAMPEL.md) ist eine gesonderte Entscheidung der zuständigen Vorstandsmitglieder erforderlich. Die App protokolliert diese Entscheidung unabhängig vom signierten Rechnungsprozess.

Die API prüft die Berechtigungen bei jedem Zugriff. Menü, Startseite und
Seitenzugang verwenden die Antwort von `/api/v1/users/me/access`. Das Ausblenden
einer Schaltfläche ersetzt keine serverseitige Prüfung.

## Auditprotokoll

Der eigene Menüpunkt **Verein → Auditprotokoll** ist für `admin` und die Rolle
`auditor` mit `audit.read` freigeschaltet. Diese Berechtigung erlaubt vereinsweit das
Lesen und Exportieren von Rechnungsänderungen, Buchungen und Sicherheitsereignissen.
Sie verleiht keine Freigabe-, Zahlungs-, Bearbeitungs- oder Originaldownloadrechte.
Die Rolle ist direkt oder über eine SCIM-Gruppe zuweisbar; in bestehenden Keycloak-
Realms muss die Clientrolle `auditor` bei Bedarf zusätzlich angelegt und zugewiesen werden.
Sie gehört nicht zum signierten Katalog der Rollen für Finanzfreigaben, damit bestehende
Prozesssignaturen gültig bleiben.

Filter: Bereich, Person, Aktion, Rechnungsnummer/Vorgang und Zeitraum. CSV und JSON
verwenden genau die angewendeten Filter, unabhängig von der angezeigten Seite; maximal
10.000 Ereignisse je Export. Beim CSV-Export werden Eingaben so behandelt, dass Tabellenprogramme sie nicht als Formeln ausführen sollen.
Exporte werden selbst protokolliert. Neue Ereignisse bewahren den damaligen Namen;
bei älteren Einträgen wird der heutige Profilname mit einem sichtbaren Hinweis ergänzt.
