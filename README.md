<img src="frontend/public/branding/rechnung.svg" alt="" width="80" align="right">

# Vereins-Rechnungsverwaltung

**Wer prüft die Rechnung? Reicht das Budget noch? Hat die Kasse schon bezahlt?** Die Vereins-Rechnungsverwaltung bringt Belege, Zuständigkeiten und Entscheidungen an einem Ort zusammen. Alle Beteiligten sehen im Browser, was sie als Nächstes tun müssen.

[Schritt für Schritt installieren](docs/SCHNELLSTART.md) · [Aktuelles Release herunterladen](https://github.com/nisnis123/drk-e-rechnungslauf/releases/latest) · [Mitmachen](CONTRIBUTING.md)

[![Auf der Startseite stehen links drei offene Aufgaben und rechts die ausstehenden und bereits eingegangenen Zahlungen.](docs/screenshots/uebersicht.png)](docs/screenshots/uebersicht.png)

*Die Screenshots zeigen die App mit fiktiven Vereinsdaten.*

## Eine Rechnung aus dem Vereinsalltag

Für das Sommerfest hat euer Verein ein Zelt gemietet. Als die Rechnung über 357 Euro im Vereinspostfach eintrifft, ordnet **das Sekretariat** den Beleg dem Sommerfest zu. Die App reserviert den Betrag sofort im Budget. So sieht das Festteam schon vor der Überweisung, dass für weitere Einkäufe noch **418 Euro** zur Verfügung stehen.

[![Budget für das Sommerfest von insgesamt 1.500 Euro. 725 Euro sind bezahlt, 357 Euro für die Zeltmiete reserviert und 418 Euro noch verfügbar.](docs/screenshots/budget.png)](docs/screenshots/budget.png)

**Die Verantwortliche für das Fest** öffnet die Rechnung direkt auf ihrer Startseite. Sie vergleicht den Betrag mit dem Angebot und gibt die Rechnung zur Zahlung frei. Ist zusätzlich die Zustimmung des Vorstands nötig, erhält er die nächste Aufgabe.

[![Links ist der Originalbeleg für die Zeltmiete zu sehen. Rechts kann die Verantwortliche einen Kommentar ergänzen und die Rechnung freigeben oder ablehnen.](docs/screenshots/freigabe.png)](docs/screenshots/freigabe.png)

**Die Kasse** prüft die Freigaben, überweist über das gewohnte Bankkonto und hält die Zahlung in der App fest. Die App selbst löst keine Überweisung aus.

Kommt bei der nächsten Sitzung eine Rückfrage auf, finden die Berechtigten Original, Freigaben und Zahlungsstand direkt am Vorgang. Auch eine Vertretung kann nachvollziehen, was bereits erledigt wurde.

## Was euch die App abnimmt

- **Posteingang sortieren.** Holt Rechnungen aus Microsoft 365 oder einem IMAP-Postfach ab. PDF und XML derselben Rechnung lassen sich gemeinsam ablegen. Hinweise auf mögliche Doppelungen helfen bei der Prüfung.
- **Zuständigkeiten klären.** Legt fest, wer für welches Budget verantwortlich ist und wann der Vorstand mitentscheidet. Persönliche Aufgaben und Erinnerungen helfen, Fristen im Blick zu behalten.
- **Budgets im Blick behalten.** Die Budgetampel warnt vor Engpässen. Auch Einnahmen und Ausgaben ohne Rechnung, etwa Mitgliedsbeiträge oder Bankgebühren, lassen sich zuordnen.
- **Eigene Rechnungen schreiben.** Verwendet Adressbuch, Vorlagen und eigenes Briefpapier. Erstellt E-Rechnungen als XRechnung oder ZUGFeRD, dokumentiert den Versand und verfolgt offene Beträge und Teilzahlungen.
- **Lokale KI (experimentell).** Auf Wunsch liest die KI Rechnungsdaten auf eurem Server aus und schlägt passende Budgets vor. Beide Funktionen sind anfangs ausgeschaltet. Prüft die Vorschläge am Original, denn auch plausible Angaben können falsch sein.

## Was ihr für den Start braucht

Die Anwendung läuft auf eurem eigenen Linux-Server (bzw. oder eine Linux VM, z.B. von einem Anbieter wie IONOS o.ä. - da gibt es viele, das soll jetzt keine Schleichwerbung sein ;-) ). Für die tägliche Arbeit genügt ein Browser. Für die Einrichtung braucht ihr einen Domainnamen, SSH-Zugang und Verwaltungsrechte sowie ggfs. DynDNS, wenn ihr plant, die App auf einem Server in eurem Verein ohne statische IP zu betreiben. Plant zum Einstieg 4 CPU-Kerne, 8 GiB Arbeitsspeicher und mindestens 30 GiB freien Speicher ein.

Der [Schnellstart](docs/SCHNELLSTART.md) führt vom leeren Server über den geprüften Download bis zur ersten Anmeldung. Der Installer richtet die Datenbank und verschlüsselte Verbindungen ein. Für die Anmeldung könnt ihr eure [Microsoft-365-Konten über Entra ID](docs/SCHNELLSTART.md#5a-microsoft-365-mit-entra-id) nutzen oder die Konten mit dem [mitgelieferten Keycloak](docs/SCHNELLSTART.md#5b-keycloak-auf-dem-eigenen-server) selbst verwalten. Angebundene Anmelde- und Postfachdienste verarbeiten die dafür erforderlichen Daten.

Legt vor dem ersten echten Beleg fest, wer den Server betreut und die [externen Sicherungen](docs/BETRIEB.md#sichern) kontrolliert. Bei einer Neuinstallation schlägt der Installer vor, [stabile GitHub-Releases automatisch um 04:00 Uhr einzuspielen](docs/BETRIEB.md#automatische-updates). Wenn ihr eure Wartungsfenster selbst festlegt, könnt ihr die Automatik abschalten und das Update jederzeit von Hand starten.

```sh
sudo /opt/drk-rechnungen/rechnungen update
```

## Wegweiser

| Aufgabe | Anleitung |
| --- | --- |
| Server betreuen | [Sichern, aktualisieren, Probleme lösen](docs/BETRIEB.md) · [DynDNS, Ports und Zertifikate](docs/INSTALLATION.md) |
| Zugang einrichten | [Anmeldung](docs/ANMELDUNG.md) · [Keycloak](docs/KEYCLOAK.md) · [Microsoft SCIM](docs/SCIM.md) · [Rollen](docs/BERECHTIGUNGEN.md) |
| Verein einrichten | [Prozesse signieren](docs/PROZESSVERWALTUNG.md) · [Erscheinungsbild](docs/ERSCHEINUNGSBILD.md) · [Briefpapier](docs/PDF-BRIEFPAPIER.md) · [Aufbewahrung](docs/AUFBEWAHRUNG.md) |
| Rechnungen bearbeiten | [Dokumente und Formate](docs/DOKUMENTVERARBEITUNG.md) · [Postfach](docs/POSTFACH.md) · [Anhänge](docs/POSTFACH-ANHAENGE.md) · [Adressbuch](docs/ADRESSBUCH.md) · [Lokale KI (experimentell)](docs/LOKALE-KI.md) |
| Finanzen überblicken | [Dashboard](docs/DASHBOARD.md) · [Bankimport](docs/BANKIMPORT.md) · [Budgetbuchungen](docs/BUDGETBUCHUNGEN.md) · [Budgetampel](docs/BUDGETAMPEL.md) |
| Mitentwickeln | [Entwicklungsumgebung](docs/ENTWICKLUNG.md) · [Architektur](docs/ARCHITEKTUR.md) · [Releases](docs/RELEASES.md) · [Sicherheit](SECURITY.md) |

## Wer dahintersteht

Der [DRK-Ortsverein Herrenberg e.V.](https://drk-herrenberg.de) entwickelt die Anwendung ehrenamtlich für den eigenen Bedarf. Erfahrungen aus anderen Vereinen, verständlichere Anleitungen und Codebeiträge sind willkommen. [So könnt ihr mitmachen](CONTRIBUTING.md).

**Source Available** gemäß [Projektlizenz 1.0](LICENSE.md). Für DRK-Gliederungen und die in der Lizenz genannten gemeinnützigen Vereine fallen keine Lizenzgebühren an. Der eingeschränkte Nutzerkreis schließt eine Einstufung als Open Source nach der [OSI-Definition](https://opensource.org/osd) aus. Für Weiterentwicklungen gelten Veröffentlichungspflichten.

Wenn ihr die Anwendung aus einem GitHub-Release installiert habt, könnt ihr unter **Hilfe & Abläufe** direkt bei der Versionsnummer den zugehörigen Quellcode herunterladen.

DRK-Branding ist standardmäßig ausgeschaltet und steht ausschließlich anerkannten Gliederungen des Deutschen Roten Kreuzes zur Verfügung. Andere Vereine können eigene Logos etc. verwenden.

Bitte beachtet die [Drittanbieterhinweise](THIRD-PARTY-NOTICES.md); Server und externe Dienste können (bzw. werden) Kosten verursachen. Persönlicher Support zur App ist kostenpflichtig und erfordert eine gesonderte Vereinbarung.
