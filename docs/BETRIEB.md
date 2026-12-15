# Betrieb, Sicherungen und Updates

Für Sicherungen und Updates unterbricht die App vorübergehend den Zugriff. Vereinbare deshalb ein Wartungsfenster mit den Beteiligten. Falls du bei der Installation einen anderen Pfad gewählt hast, ersetze `/opt/drk-rechnungen` in den folgenden Befehlen durch dein Installationsverzeichnis.

## Zustand prüfen

```sh
sudo /opt/drk-rechnungen/rechnungen status
df -h /opt/drk-rechnungen
sudo docker system df
```

Kontrolliere regelmäßig den aktiven Versionsstand, Containerzustand, freien Speicher und die letzte externe Sicherung. Prüfe zusätzlich von außen die HTTPS-Adresse, Anmeldung und Versandkontrolle. Der Proxy erneuert Zertifikate automatisch, solange Domain und Zertifikatsprüfung funktionieren.

## Sichern

```sh
sudo /opt/drk-rechnungen/rechnungen backup
```

Damit beide Datenbanken einen konsistenten Stand abbilden, sperrt der Installer den öffentlichen Zugriff und hält alle schreibenden Dienste an. Er sichert die PostgreSQL-Datenbanken von App und Keycloak zusammen mit `config`, `secrets`, `acme` und `ZUGANG.txt`. Anschließend spielt er beide Datenbankkopien probeweise in temporäre Datenbanken ein und startet die Dienste wieder.

Nach erfolgreicher Prüfung nennt der Installer den Sicherungsordner unter `backups/`. Kopiere diesen Ordner vollständig und verschlüsselt auf einen getrennten Speicher. Für den Wiederaufbau nach einem Serverausfall brauchst du außerdem die zugehörigen Release-Verzeichnisse mit den Installationspaketen, das Startskript und die Angaben zum Wiederanlegen der Datenbankrollen. Bewahre die Schlüssel zum Entschlüsseln getrennt auf.

**Die automatische Probe prüft die Datenbankkopien.** Ob sich damit die gesamte Installation wiederherstellen lässt, solltet ihr auf einem isolierten Testserver ohne echten Mailversand erproben. Einen geführten Neuaufbau nach einem Totalverlust gibt es bisher nicht. Legt deshalb im Verein fest, wie oft ihr sichert, wie lange ihr Kopien aufbewahrt und wer die externen Sicherungen auch im Vertretungsfall kontrolliert.

## Aktualisieren

Lies vor dem Update die Hinweise zum [aktuellen Release](https://github.com/nisnis123/drk-e-rechnungslauf/releases/latest) und kontrolliere die letzte externe Sicherung. Auf dem Server muss neben der bisherigen Version auch Platz für die neuen Images, die Datenbankkopien und deren probeweise Wiederherstellung sein.

Wenn du zunächst nur wissen möchtest, welche Version zur Verfügung steht, kannst du das Paket vorab herunterladen und prüfen lassen. Die Dienste laufen dabei weiter.

```sh
sudo /opt/drk-rechnungen/rechnungen check-update
```

Für die eigentliche Aktualisierung genügt ein Befehl.

```sh
sudo /opt/drk-rechnungen/rechnungen update
```

Das Update bezieht das neueste stabile Release aus dem GitHub-Repository, das im installierten Paket hinterlegt ist. Vor der Ausführung prüft der Installer Dateigröße, SHA-256-Prüfsummen, Paketinhalt, Quellversion und Herkunft. Ist die aktuelle Version bereits installiert, laufen die Dienste unverändert weiter. Beschädigte Pakete, Entwicklungsversionen und ältere Quellstände werden abgelehnt. Da auch die Prüfsummen von GitHub stammen, bieten sie keine unabhängige Bestätigung der Urheberschaft.

Das System baut zuerst die Images. Danach stoppt es die Dienste, erstellt eine weitere lokale Sicherung samt Probe-Wiederherstellung und startet den neuen Stand intern. Scheitert dieser Start, versucht der Installer, die bisherige Version samt Daten wiederherzustellen. Nach der Aktivierung gibt es keine automatische Rücksetzung mehr, da bereits neue Eingaben vorliegen können. Domain, Ports und Schlüssel bleiben erhalten.

Prüfe anschließend `status`, Browseranmeldung, Rechnungsansicht und Versandkontrolle. Unter **Hilfe & Abläufe** steht die Programmversion.

### Wechsel von einer älteren Installation

Falls das installierte Skript den Befehl `check-update` noch nicht kennt oder keine GitHub-Quelle hinterlegt ist, lade das neue Paket einmalig wie in [Schritt 3 des Schnellstarts](SCHNELLSTART.md#3-paket-herunterladen-und-prüfen) beschrieben herunter. Nach erfolgreicher Prüfung startest du das Update im Wartungsfenster mit folgendem Befehl.

```sh
cd "$HOME/rechnungen-download" && sudo sh rechnungen.zip update --directory /opt/drk-rechnungen
```

Dieser manuelle Befehl verwendet genau die lokale ZIP-Datei. Danach steht der kurze Update-Befehl zur Verfügung.

## Unterbrechung und Wiederherstellung

Meldet `status` eine unterbrochene Wartung, lasse `maintenance.json` und die Container unverändert. Folgender Befehl schließt den Wiederanlauf ab oder setzt die gewählte Wiederherstellung fort.

```sh
sudo /opt/drk-rechnungen/rechnungen recover
```

**Eine gezielte Wiederherstellung ersetzt die aktuellen Daten.** Das folgende Verfahren setzt eine bestehende Installation mit erhaltenen Releases und Datenbankrollen voraus. Bitte alle Benutzer, sich vorab abzumelden. Der erste Befehl listet die verfügbaren Sicherungen auf. Ersetze beim zweiten Befehl `SICHERUNGSKENNUNG` durch den Ordnernamen der gewünschten Sicherung.

```sh
sudo ls -1 /opt/drk-rechnungen/backups/
sudo /opt/drk-rechnungen/rechnungen restore --backup SICHERUNGSKENNUNG
```

Bestätige die eigene Domain erst, wenn geklärt ist, dass alle Änderungen seit der Sicherung verloren gehen dürfen. Prüfe nach dem Wiederanlauf die Anmeldung und den Datenbestand. Gleiche besonders die in der Zwischenzeit ausgeführten Zahlungen und versandten E-Mails mit den externen Nachweisen ab, damit ihr keine Vorgänge doppelt ausführt.

## Wenn etwas nicht funktioniert

| Beobachtung | Nächster Schritt |
| --- | --- |
| Erstinstallation abgebrochen | Den angegebenen Logpfad mit `sudo less` prüfen. Nach Korrektur aus dem Downloadordner `sudo sh rechnungen.zip` erneut ausführen. |
| Lokales HTTPS scheitert | DNS, falschen AAAA-Eintrag, Ports, Weiterleitung und Zertifikatsverfahren prüfen. Danach `sudo /opt/drk-rechnungen/rechnungen start`. |
| Nur aus dem Vereinsnetz nicht erreichbar | [DynDNS und Split-DNS](INSTALLATION.md) prüfen. |
| GitHub meldet 403, 404 oder 429 | Release und öffentliche Downloads im Browser prüfen. Bei API-Limit später erneut versuchen. |
| Technische Keycloak-Verwaltung gesperrt | [Admin-IP aktualisieren](INSTALLATION.md#admin-ip-ändern). |
| Keine Rechnungen oder Freigabe gesperrt | [Rollen](BERECHTIGUNGEN.md), Zuordnungen und [Prozesssignatur](PROZESSVERWALTUNG.md) prüfen. |
| Versand ungewiss | Zuerst den [externen Versandnachweis](POSTFACH.md#ungeklärter-versand) prüfen. |
| Speicher knapp | Externe Sicherung prüfen. Niemals Datenbank-Volumes mit `down -v` oder `volume prune` löschen. |

Protokolle liegen unter `/opt/drk-rechnungen/logs/` und können vertrauliche Angaben enthalten. Für Meldungen nur bereinigte Auszüge, Version und synthetische Beispiele verwenden. [Sicherheitsprobleme vertraulich melden](../SECURITY.md).
