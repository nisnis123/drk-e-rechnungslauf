# Gemeinsam an der Vereins-Rechnungsverwaltung arbeiten

Wie läuft eine Freigabe bei euch im Verein ab? An welcher Stelle braucht ein neues Vorstandsmitglied Hilfe? Solche Rückmeldungen helfen uns ebenso wie ein Fehlerbericht, eine bessere Anleitung oder ein Stück Code.

Der [DRK-Ortsverein Herrenberg e.V.](https://drk-herrenberg.de) entwickelt die Anwendung ehrenamtlich für den eigenen Bedarf. Vorschläge, die auch vor Ort weiterhelfen, greifen wir im Rahmen unserer Zeit auf. Eigene Umsetzungen sind willkommen. Ob und wann wir einen Beitrag übernehmen, hängt vom fachlichen Nutzen, der Sicherheit und dem Aufwand für die weitere Pflege ab.

## Ohne Programmierkenntnisse helfen

- **Anleitung ausprobieren.** Nenne die Seite, den Schritt und die Stelle, an der du unsicher warst. Eine Formulierung, die dir geholfen hätte, ist besonders wertvoll.
- **Alltagsproblem schildern.** Beschreibe die beteiligten Rollen und das gewünschte Ergebnis. Zum Beispiel könnte eine Vertretung wissen wollen, welche offenen Rechnungen während einer Abwesenheit fällig werden.
- **Fehler eingrenzen.** Prüfe zuerst, ob es dazu schon ein [Issue](https://github.com/nisnis123/drk-e-rechnungslauf/issues) gibt. Ergänze dort neue Beobachtungen oder eröffne einen eigenen Bericht.

**Sicherheitsprobleme bitte [vertraulich melden](SECURITY.md).** Wenn jemand unerwartet fremde Belege sehen kann, gehören auch die Schritte zum Nachstellen ausschließlich in die private Meldung.

## Was in einen Fehlerbericht gehört

Die Version findest du unter **Hilfe & Abläufe**. Gib bei Darstellungsfehlern Browser und Gerät an, bei Installationsproblemen Linux- und Docker-Version. Ein erfundenes Beispiel genügt.

> - **Titel** – Nach dem Filterwechsel bleibt die Rechnungsliste leer
> - **Umgebung** – Version aus der App, Browser und Betriebssystem
> - **Rolle** – Kasse, zwei Testbudgets
> - **Schritte** – Rechnungseingang öffnen, auf Seite 2 wechseln, „Bezahlt“ wählen.
> - **Erwartet** – Die erste Seite der bezahlten Testrechnungen erscheint.
> - **Beobachtet** – Die Liste bleibt bis zum Neuladen leer.

Verwende erfundene Namen, Belege und Adressen wie `kasse@example.org`. Prüfe bei Bildern auch Browserleiste, Benachrichtigungen und Metadaten. Echte Belege, Zugangsdaten, interne Adressen, Kontodaten und vollständige Protokolle gehören weder in Issues noch in Commits. Die Installation erzeugt vertrauliche Dateien wie `ZUGANG.txt` und `.local/access.json`.

## Eine Änderung einreichen

1. **Richtung abstimmen.** Beschreibe größere Änderungen vorab in einem Issue. Bei kleinen Korrekturen an Texten oder Links kannst du direkt einen Pull Request eröffnen.
2. **Eigenen Branch verwenden.** Erstelle bei Bedarf einen Fork. Arbeite von einem aktuellen `main` aus und verwende für öffentliche Commits eine geeignete Identität, etwa die No-Reply-Adresse von GitHub.
3. **Lokal nachstellen.** Starte die [Entwicklungsumgebung](docs/ENTWICKLUNG.md). Nutze die synthetischen Konten, um die Sicht verschiedener Rollen zu vergleichen. Bei Fehlern möglichst zuerst einen Test ergänzen, der das Problem zeigt.
4. **Gezielt ändern.** Halte zusammengehörige Änderungen in einem Pull Request. Beachte die [Architekturgrenzen](docs/ARCHITEKTUR.md). Bewahre bestehende Migrationen, signierte Prozesse und Originalbelege. Lege für Schemaänderungen eine neue Migration an.
5. **Prüfen und erklären.** Aktualisiere die betroffene Anleitung und beschreibe im Pull Request das bisherige und das neue Verhalten, die durchgeführten Tests und verbleibende Grenzen. Weise auf notwendige Schritte für bestehende Installationen hin.

## Welche Prüfungen passen?

| Änderung | Was besonders wichtig ist |
| --- | --- |
| Texte und Links | `python3 scripts/check_publication.py --release` ausführen und die beschriebenen Schritte nachvollziehen. |
| Oberfläche | Lint, Typprüfung, Tests und Build. Bei sichtbaren Änderungen auch schmale Fenster, Tastaturbedienung und Fehlermeldungen prüfen. |
| API und Berechtigungen | Backend-Tests einschließlich eines berechtigten und eines unberechtigten Zugriffs. Ein ausgeblendeter Button allein schützt keine Daten. |
| Budgets, Freigaben und Migrationen | [PostgreSQL-Tests](docs/DATENBANKBETRIEB.md) mit parallelen Änderungen und Rückfall. Prüfen, dass ein wiederholter Vorgang keine Doppelbuchung erzeugt. |
| PDF, XML und OCR | [Dokumenttests](docs/DOKUMENTVERARBEITUNG.md#reproduzierbare-prüfung) einschließlich ungültiger Eingaben und erhaltener Originale. |
| Installer und Updates | Pakettests, Erstinstallation, Update und Wiederanlauf in einer isolierten Testumgebung. |

Alle Befehle stehen in der [Entwicklungsanleitung](docs/ENTWICKLUNG.md). Gib an, welche Prüfungen du ausgelassen oder mit simulierten Anbietern durchgeführt hast. Prüfe vor dem Commit mit `git status --short` und `git diff --cached` auch die tatsächlich vorgemerkten Dateien.

## Rechte und Verantwortung

Reiche nur Beiträge ein, zu deren Lizenzierung du berechtigt bist. Mit deinem Beitrag bestätigst du, dass er unter der [Source-Available-Lizenz](LICENSE.md) übernommen und weitergegeben werden darf. Nenne Quellen und Lizenzen fremder Bestandteile und erhalte die [Urheberhinweise](THIRD-PARTY-NOTICES.md). DRK-Kennzeichen erfordern eine eigene Berechtigung.

Für eingesetzte oder weitergegebene Änderungen gelten die Veröffentlichungspflichten aus Abschnitt 3 der Lizenz. Ein offener Pull Request allein erfüllt sie nicht. Persönlicher Support ist kostenpflichtig und bedarf einer gesonderten Vereinbarung.
