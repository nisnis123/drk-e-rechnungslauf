# Server und Netzwerk

Der [Schnellstart](SCHNELLSTART.md) beschreibt die Installation auf einem eigenen Server mit öffentlicher IPv4-Adresse. Hier findest du die Einstellungen für einen Anschluss mit wechselnder IP-Adresse, abweichende Ports und die Zertifikatsprüfung per DNS.

Der Installer kann Docker auf Debian 12 und 13 sowie Ubuntu 24.04 und 26.04 für amd64 und arm64 einrichten. Falls bereits Container-Pakete installiert sind, bleiben sie erhalten. Auf dem Server benötigen die Installationsskripte Python ab 3.11, einen lokalen Docker-Dienst mit Unix-Socket und Docker Compose ab Version 2.30. Backend, Worker und Dokumentdienst bringen Python 3.15 in ihren Images mit.

Für [automatische Updates](BETRIEB.md#automatische-updates) benötigt der Server systemd. Bei einer Neuinstallation aus einem stabilen GitHub-Release gilt auch mit `--non-interactive` die Voreinstellung „täglich um 04:00 Uhr nach Serverzeit“. Mit `--timezone Europe/Berlin` legst du die deutsche Ortszeit für den Update-Lauf fest, ohne die Systemuhr zu ändern. Wenn du selbst über den Zeitpunkt entscheiden möchtest oder kein systemd einsetzt, ergänze beim Installieren `--no-auto-update`.

## Betrieb am Vereinsanschluss mit DynDNS

Wenn der Internetanbieter eurem Anschluss regelmäßig eine neue öffentliche IP-Adresse zuweist, soll die App trotzdem unter derselben Adresse erreichbar bleiben. Dafür meldet der Router oder ein DynDNS-Client jede Änderung an den DNS-Anbieter. Dieser aktualisiert den Eintrag für eure Domain, beispielsweise `rechnungen.example.org`.

Im Vereinsnetz braucht der Server dagegen eine **gleichbleibende lokale IP-Adresse**, damit die Portweiterleitung nach einem Neustart weiter funktioniert. Am einfachsten reservierst du die Adresse im Router per DHCP und leitest die TCP-Ports 80 und 443 an diese Adresse weiter. Bei Anschlüssen mit CGNAT oder DS-Lite solltest du vorab mit dem Anbieter klären, ob eingehende IPv4-Verbindungen überhaupt möglich sind. DynDNS aktualisiert lediglich den Adresseintrag.

Ob die Weiterleitung funktioniert, prüfst du nach der Installation am besten mit einem Smartphone bei ausgeschaltetem WLAN. **Öffnet sich die Website über Mobilfunk, aber nicht im Vereinsnetz?** Manche Router leiten Anfragen aus dem eigenen Netz an die öffentliche Adresse nicht zurück ins LAN (NAT-Loopback). In diesem Fall kannst du im lokalen DNS für dieselbe Domain die interne IP-Adresse des Servers hinterlegen. Bei diesem Verfahren (Split-DNS) verwenden alle denselben Link und dasselbe Zertifikat.

## Welche Dienste erreichbar sein müssen

Nur der HTTPS-Proxy nimmt öffentliche Verbindungen entgegen. Er leitet Anfragen an die App und den Anmeldedienst weiter. Die Datenbank, der Dokumentdienst und die Hintergrundprozesse benötigen keine eigenen öffentlichen Ports. Prüfe sowohl die Firewall des Hosters als auch die [Firewallregeln von Docker](https://docs.docker.com/engine/network/packet-filtering-firewalls/).

Standardmäßig lauscht der Proxy auf IPv4. Mit `--listen-address` legst du fest, an welche Adresse er sich bindet. Ein zusätzlicher AAAA-Eintrag ist erst sinnvoll, wenn die App auch über IPv6 erreichbar ist. Andernfalls können einzelne Browser oder die Zertifikatsprüfung scheitern, obwohl der IPv4-Zugriff funktioniert.

Läuft auf dem Server bereits ein Webserver, kannst du mit `sh rechnungen.zip plan` vorab die vorgesehenen Adressen und Ports mit der bestehenden Konfiguration vergleichen. Die Vorschau prüft weder die DNS-Auflösung noch die Erreichbarkeit von außen.

## Admin-IP ändern

Der Zugriff auf die technische Keycloak-Verwaltung unter `/auth/admin/` und auf den Master-Realm ist auf freigegebene Netze beschränkt. Wenn du dich direkt per SSH aus demselben Netz verbindest, in dem du auch den Browser verwendest, kannst du die aktuelle IP-Adresse aus der SSH-Verbindung übernehmen.

```sh
sudo --preserve-env=SSH_CONNECTION /opt/drk-rechnungen/rechnungen admin-access --admin-from-ssh
```

**Der Befehl ersetzt die gesamte Freigabeliste.** Wenn du über einen Sprungserver arbeitest oder mehreren Netzen Zugang gewähren möchtest, gib die gewünschten Adressen stattdessen jeweils mit `--admin-cidr` an. Für eine einzelne IPv4-Adresse verwendest du das Suffix `/32`, für eine einzelne IPv6-Adresse `/128`. Die reguläre Anmeldung der Vereinsmitglieder bleibt von dieser Änderung unberührt.

## Ports und Zertifikate

Für die automatische Ausstellung und Erneuerung des Zertifikats muss der Proxy nachweisen, dass er die Domain kontrolliert. Beim Standardverfahren [HTTP-01](https://letsencrypt.org/docs/challenge-types/) ruft Let’s Encrypt dazu eine Prüfdatei über den öffentlichen Port 80 ab. Die Weiterleitung muss deshalb auch nach der Erstinstallation bestehen bleiben.

| Netzwerkaufbau | Zusätzliche Optionen für `sudo sh rechnungen.zip install` |
| --- | --- |
| Öffentlich und intern Port 80 | `--challenge http` (Standard) |
| Der Router leitet Port 80 dauerhaft auf Port 8080 weiter | `--http-port 8080 --http-80-forwarded --challenge http` |
| Port 80 ist gesperrt und der DNS-Anbieter bietet eine API an | `--http-port 0 --challenge dns --dns-provider cloudflare` (Anbieter anpassen) |
| HTTPS läuft intern und extern auf Port 8443 | `--https-port 8443`. Ergänze im Browser `:8443` hinter dem Domainnamen. |

Beim Verfahren **DNS-01** legt der Proxy Traefik vorübergehend einen TXT-Eintrag beim DNS-Anbieter an. Das ist unabhängig davon, wie ihr die öffentliche IP-Adresse per DynDNS aktuell haltet. Beschränke die Zugangsdaten nach Möglichkeit auf die betroffene DNS-Zone und achte darauf, dass sie auch bei der nächsten Zertifikatserneuerung noch gültig sind.

Der Installer fragt die Zugangsdaten verdeckt ab. Für eine automatisierte Einrichtung kannst du sie auch mit `--dns-env /root/dns.env` aus einer Datei übergeben. Schütze die Datei mit `chmod 600 /root/dns.env` und trage pro Zeile ein Wertepaar in der Form `NAME=WERT` ohne Anführungszeichen oder `export` ein.

| Anbieter | Erforderlich | Optional |
| --- | --- | --- |
| `duckdns` | `DUCKDNS_TOKEN` | – |
| `desec` | `DESEC_TOKEN` | – |
| `cloudflare` | `CF_DNS_API_TOKEN` | `CF_ZONE_API_TOKEN` |
| `hetzner` | `HETZNER_API_TOKEN` | – |
| `inwx` | `INWX_USERNAME`, `INWX_PASSWORD` | `INWX_SHARED_SECRET` |
| `ionos` | `IONOS_API_KEY` | – |
| `netcup` | `NETCUP_CUSTOMER_NUMBER`, `NETCUP_API_KEY`, `NETCUP_API_PASSWORD` | – |
| `route53` | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | `AWS_SESSION_TOKEN`, `AWS_REGION`, `AWS_HOSTED_ZONE_ID` |

## Automatisierte Erstinstallation

Wenn du die Einstellungen bereits kennst, kannst du den Dialog überspringen. Ersetze im Beispiel die Domain, die Kontaktadresse und die Admin-IP durch eure Werte. Mit `--accept-acme-terms` stimmst du den [Bedingungen von Let’s Encrypt](https://letsencrypt.org/repository/) zu.

```sh
sudo sh rechnungen.zip install \
  --domain rechnungen.example.org --email technik@example.org \
  --admin-cidr 203.0.113.5/32 --install-docker \
  --accept-acme-terms --non-interactive
```

Als Installationsort ist `/opt/drk-rechnungen` vorgesehen. Mit `--directory` kannst du ein anderes leeres Verzeichnis angeben. Der Pfad muss absolut sein und darf keine Leerzeichen enthalten. Falls sich das vorgesehene Docker-Netz mit einem bestehenden Netz überschneidet, kannst du mit `--subnet` ein freies privates IPv4-Netz der Größe `/24` wählen. Ein späterer Wechsel der Domain oder der Ports erfordert einen geplanten Umzug.

## Lokale KI (experimentell)

Die lokale KI ist optional. Sowohl die Erkennung von Rechnungsdaten als auch die automatische Budgetzuordnung sind **experimentell**. Für einen ersten Test mit Beispieldaten genügt das kleinste Modell. Je nach Modellgröße (2B, 4B oder 9B) liegt das Speicherlimit des zusätzlichen Containers bei 4, 6 oder 12 GiB. Berücksichtige diesen Bedarf bei der Serverplanung.

```sh
sudo /opt/drk-rechnungen/rechnungen llm-install --model qwen3.5:2b
```

Nach der Installation kannst du [das Modell testen und die gewünschten Funktionen freischalten](LOKALE-KI.md). Bis dahin bleiben die Vorschläge deaktiviert.

[Zurück zu Sicherung, Updates und Wiederanlauf](BETRIEB.md).
