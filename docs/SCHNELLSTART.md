# Vom leeren Server zur ersten Anmeldung

Diese Anleitung führt dich von einem frisch eingerichteten **Ubuntu-24.04-Server mit öffentlicher IPv4-Adresse** bis zur ersten Anmeldung. Du brauchst weder Git noch Programmierkenntnisse. Falls du die App am Vereinsanschluss betreiben möchtest, bereits ein Webserver läuft oder du DynDNS verwendest, lies zuerst die [Netzwerkhinweise](INSTALLATION.md).

**Wie sollen sich eure Mitglieder anmelden?** Die Serverinstallation in den Schritten 1 bis 4 ist für beide Varianten gleich. In Schritt 5 entscheidet ihr euch für einen Anmeldedienst.

- [Microsoft 365 mit Entra ID](#5a-microsoft-365-mit-entra-id) bietet sich an, wenn eure Mitglieder bereits dienstliche Microsoft-Konten haben. Falls der Kreis- oder Landesverband diese Konten verwaltet, beziehe dessen IT frühzeitig ein. Für die Einrichtung muss jemand im zuständigen Microsoft-Verzeichnis eine Anwendung registrieren und den Zugang zuweisen können.
- [Keycloak](#5b-keycloak-auf-dem-eigenen-server) ist im Installationspaket enthalten. Damit verwaltet ihr die Konten selbst und könnt auch ohne Microsoft 365 starten.

## 1. Server und Adresse vorbereiten

1. **Server auswählen.** Für den Einstieg empfehlen wir einen Server mit vier CPU-Kernen, 8 GiB Arbeitsspeicher und mindestens 30 GiB freiem Speicherplatz. Wie viel Platz ihr darüber hinaus für Belege, Sicherungen und Updates braucht, hängt von der Zahl und Größe eurer Rechnungen ab.
2. **Domain verbinden.** Beim Domainanbieter legst du einen sogenannten A-Eintrag an, der den gewünschten Namen mit der öffentlichen IPv4-Adresse des Servers verbindet. Für `rechnungen.example.org` trägst du bei der Domain `example.org` als Namen `rechnungen` und als Ziel die Server-IP ein. Verwende in allen folgenden Schritten eure eigene Domain. Für den hier beschriebenen IPv4-Betrieb sollte kein zusätzlicher AAAA-Eintrag existieren.
3. **Zugang freigeben.** Damit die Website erreichbar ist und ein Zertifikat erhalten kann, müssen die Firewalls des Hosters und des Servers eingehende TCP-Verbindungen auf den Ports 80 und 443 zulassen. Erhalte außerdem den SSH-Zugang (meist Port 22), möglichst beschränkt auf deinen Anschluss oder euer VPN. Weitere öffentliche Ports benötigt die App nicht. Der Installer ändert die Firewallregeln des Hosters nicht.
4. **Mit dem Server verbinden.** Öffne auf deinem Computer ein Terminal oder die PowerShell. Ersetze `BENUTZER` und `SERVER-IP` durch die Zugangsdaten des Hosters. Das Benutzerkonto muss mit `sudo` Verwaltungsaufgaben ausführen dürfen.

```sh
ssh BENUTZER@SERVER-IP
```

Beim ersten Zugriff zeigt SSH den Fingerabdruck des Servers an. Bestätige die Verbindung erst, wenn er mit der Angabe des Hosters übereinstimmt. Falls du dich mit einem Passwort anmeldest, bleibt die Eingabe im Terminal unsichtbar.

## 2. Auf dem Server prüfen

Alle weiteren Befehle laufen in der **SSH-Verbindung**. Ersetze die Beispieldomain im ersten Befehl.

```sh
getent ahostsv4 rechnungen.example.org
df -h /
free -h
echo "$SSH_CONNECTION"
```

Die erste Spalte der Ausgabe von `getent` sollte die IP-Adresse deines Servers enthalten. Erscheint eine andere Adresse oder bleibt die Ausgabe leer, kontrolliere den A-Eintrag. Nach einer Änderung kann es einige Zeit dauern, bis der neue Eintrag überall verfügbar ist.

Mit `df` und `free` kannst du den freien Speicherplatz (Spalte `Avail`) und den Arbeitsspeicher mit den Empfehlungen aus Schritt 1 vergleichen. Notiere dir außerdem die **erste Adresse in der Ausgabe von `echo "$SSH_CONNECTION"`**. Wenn du dich direkt aus dem Netz verbindest, in dem du später den Browser verwendest, ist das deine Admin-IP. Der Installer richtet Keycloak in beiden Varianten ein und beschränkt dessen technische Verwaltung auf die angegebene Adresse. Auch bei einer Anmeldung über Microsoft wirst du deshalb nach der Admin-IP gefragt.

## 3. Paket herunterladen und prüfen

Kopiere den folgenden Befehlsblock vollständig in dein Terminal. Er installiert die benötigten Werkzeuge, lädt das [aktuelle GitHub-Release](https://github.com/nisnis123/drk-e-rechnungslauf/releases/latest) auf den Server und prüft das Paket. Tritt dabei ein Fehler auf, bricht der Vorgang automatisch ab.

```sh
(
  set -eu
  sudo apt-get update
  sudo apt-get install -y ca-certificates curl python3 less
  mkdir -p "$HOME/rechnungen-download"
  cd "$HOME/rechnungen-download"
  url=https://github.com/nisnis123/drk-e-rechnungslauf/releases/latest/download
  curl -fLSs --proto '=https' --proto-redir '=https' -o rechnungen.zip "$url/rechnungen.zip"
  curl -fLSs --proto '=https' --proto-redir '=https' -o rechnungen.zip.sha256 "$url/rechnungen.zip.sha256"
  sha256sum -c rechnungen.zip.sha256
  sh rechnungen.zip check
)
```

**Fahre erst fort, wenn im Terminal sowohl `rechnungen.zip: OK` als auch `Paketprüfung erfolgreich` erscheint.** Die Prüfsumme hilft, Übertragungsfehler zu erkennen. Da Paket und Prüfsumme aus derselben Quelle stammen, solltest du vorab die Adresse des GitHub-Repositories prüfen.

Falls während des Downloads eine neue Version erscheint, können Paket und Prüfsumme vorübergehend voneinander abweichen. Wiederhole in diesem Fall den gesamten Block. Bei HTTP 404 sieh auf der Release-Seite nach, ob bereits ein Release mit beiden Dateien vorliegt.

## 4. Installieren

```sh
cd "$HOME/rechnungen-download" && sudo sh rechnungen.zip install
```

Du kannst das Installationspaket direkt ausführen, ohne es vorher zu entpacken. Wenn du bei einer Frage einfach die Eingabetaste drückst, übernimmt der Installer den Vorschlag in eckigen Klammern.

| Frage | Antwort für diesen Aufbau |
| --- | --- |
| Docker installieren, falls es fehlt | `ja`. Docker startet die einzelnen Dienste. |
| DNS-Name | Deine Domain ohne `https://`, Port oder Pfad |
| E-Mail für Zertifikate | Eine erreichbare technische Kontaktadresse |
| HTTP-Port, HTTPS-Port, Zertifikatsprüfung | Nacheinander `80`, `443` und `http`. Der Anbieter prüft über Port 80, die App nutzt HTTPS. |
| IP des Admin-Geräts | Die eigene Anschluss-IP aus Schritt 2 oder das tatsächliche VPN-Netz. Bei einem SSH-Sprungserver die Adresse des Browseranschlusses verwenden. |
| Automatische Updates | Mit `ja` prüft der Server täglich um 04:00 Uhr, ob ein neues stabiles Release vorliegt, und installiert es selbstständig. Während der Installation ist die App vorübergehend nicht erreichbar. Mit `nein` entscheidest du selbst über den Zeitpunkt. |
| Zeitzone für Updates | `local` übernimmt die Uhrzeit des Servers. Läuft der Server in UTC und soll das Update um vier Uhr deutscher Ortszeit beginnen, gib `Europe/Berlin` ein. Die Umstellung zwischen Sommer- und Winterzeit erfolgt automatisch. |
| Bedingungen von Let’s Encrypt | [Bedingungen lesen](https://letsencrypt.org/repository/) und bei Zustimmung `ja` eingeben. |

Du kannst die [automatischen Updates später ändern](BETRIEB.md#automatische-updates), ohne die App neu zu installieren.

Beim ersten Start lädt der Installer die benötigten Komponenten herunter und richtet die Dienste ein. Lass das Terminal geöffnet, bis **Installation lokal betriebsbereit** erscheint. Sollte der Vorgang abbrechen, helfen dir die letzte Meldung und der angegebene Pfad zur Protokolldatei bei der [Fehlersuche](BETRIEB.md#wenn-etwas-nicht-funktioniert).

## 5. Die erste Anmeldung einrichten

```sh
sudo /opt/drk-rechnungen/rechnungen status
sudo less /opt/drk-rechnungen/ZUGANG.txt
```

Mit `status` prüfst du, ob die Dienste laufen. Der zweite Befehl öffnet die vertraulichen Zugangsdaten, die du für die folgenden Schritte benötigst. Mit `q` kehrst du zur Kommandozeile zurück. Gib weder die Datei noch Bildschirmfotos davon weiter.

Öffne im Browser die ausgegebene HTTPS-Adresse mit dem Zusatz `/einrichtung`, zum Beispiel `https://rechnungen.example.org/einrichtung`. Falls der Browser vor dem Zertifikat warnt, kläre zuerst die [Ursache](BETRIEB.md#wenn-etwas-nicht-funktioniert). Gib anschließend den **Einrichtungsschlüssel** aus `ZUGANG.txt` ein und wähle **Weiter**.

Folge jetzt entweder **5a** oder **5b**. In [Schritt 5c](#5c-anmeldung-testen-und-aktivieren) kommen beide Wege wieder zusammen.

### 5a. Microsoft 365 mit Entra ID

Wähle in der Rechnungsverwaltung **Microsoft Entra ID** und gib der Anmeldung einen Namen, etwa „Vereinsanmeldung“. Lass die Seite geöffnet und rufe in einem zweiten Tab das [Microsoft Entra Admin Center](https://entra.microsoft.com/) auf. Prüfe, ob dort das Verzeichnis ausgewählt ist, in dem eure Vereinskonten geführt werden.

1. **Anwendung registrieren.** Öffne **Entra ID → App-Registrierungen → Neue Registrierung** und vergib einen eindeutigen Namen, etwa „DRK Rechnungen – Anmeldung“. Wähle als Kontotyp ausschließlich Konten des eigenen Organisationsverzeichnisses aus. [Anleitung von Microsoft](https://learn.microsoft.com/de-de/entra/identity-platform/quickstart-register-app).
2. **Rückkehr zur App einrichten.** Wähle für den [Umleitungs-URI](https://learn.microsoft.com/de-de/entra/identity-platform/how-to-add-redirect-uri) die Plattform **Web** und kopiere die **Weiterleitungsadresse beim Anbieter** aus der Rechnungsverwaltung unverändert in das Feld. Sie endet auf `/api/v1/auth/callback`. Klicke auf **Registrieren**.
3. **Kennungen übernehmen.** Kopiere aus der **Übersicht** der Registrierung die Verzeichnis-ID in das Feld **Verzeichnis-ID (Tenant-ID)** und die Anwendungs-ID in **Anwendungs-ID (Client-ID)**. Die ebenfalls angezeigte Objekt-ID brauchst du hier nicht.
4. **Client-Geheimnis anlegen.** Erstelle unter **Zertifikate & Geheimnisse → Geheime Clientschlüssel** einen [neuen Clientschlüssel](https://learn.microsoft.com/de-de/entra/identity-platform/how-to-add-credentials). Kopiere sofort den nur einmal sichtbaren **Wert** in **Client-Geheimnis**. Die danebenstehende Geheimnis-ID ist dafür ungeeignet. Merke dir einen Termin zur Erneuerung vor dem Ablaufdatum vor.
5. **Prozessfreigaben ermöglichen.** Wähle in der App-Registrierung unter **Tokenkonfiguration → Optionalen Anspruch hinzufügen** den Tokentyp **ID** und ergänze [`auth_time`](https://learn.microsoft.com/de-de/entra/identity-platform/optional-claims). Damit kann die App später prüfen, wann sich jemand zur Bestätigung eines Rechnungsprozesses erneut angemeldet hat. Ohne diese Einstellung kann die Anmeldung gelingen und die Prozesssignatur trotzdem scheitern.
6. **Zugang begrenzen.** Öffne unter **Unternehmensanwendungen** die zugehörige Anwendung und aktiviere unter **Eigenschaften** die erforderliche Benutzerzuweisung. Weise unter **Benutzer und Gruppen** zunächst das persönliche Microsoft-Konto der Person zu, die die Rechnungsverwaltung betreuen soll. Kläre mit eurer IT, dass die Mehrfaktoranmeldung für dieses Konto greift.

Für die reine Anmeldung benötigt die App keinen Zugriff auf euer Rechnungspostfach. Die [Anbindung von Microsoft 365 für den Mailversand und -empfang](POSTFACH.md#microsoft-365) erfolgt bei Bedarf separat. Fahre nun direkt mit [Schritt 5c](#5c-anmeldung-testen-und-aktivieren) fort.

### 5b. Keycloak auf dem eigenen Server

Wähle **Keycloak** und gib einen Namen für die Anmeldeseite ein. Übernimm aus `ZUGANG.txt` den **Keycloak-Aussteller** als **Keycloak-Realm-Adresse**, die **Client-ID** (`backend`) und das **Client-Geheimnis**. Für die Testanmeldung benötigst du außerdem das Einmalpasswort von `verein-admin` und eine Authenticator-App.

### 5c. Anmeldung testen und aktivieren

1. Klicke in der Rechnungsverwaltung auf **Verbindung prüfen und vorbereiten** und anschließend auf **Testanmeldung öffnen**.
2. **Bei Microsoft** verwendest du das in Schritt 5a zugewiesene Vereinskonto. Falls der Browser bereits mit einem anderen Konto angemeldet ist, achte besonders auf die angezeigte Identität. **Bei Keycloak** meldest du dich als `verein-admin` mit dem Einmalpasswort an, vergibst ein neues Passwort und richtest den zeitabhängigen Zahlencode (TOTP) ein.
3. Gib nach der Rückkehr zur App den Einrichtungsschlüssel erneut ein. **Das angezeigte Konto erhält die ersten Administratorrechte.** Wenn der Name stimmt, wähle innerhalb von zehn Minuten **Anbieter aktivieren und fortfahren**. Melde dich anschließend regulär an. Bei einer falschen Identität oder nach Ablauf der Frist wiederholst du die Testanmeldung.

**Weitere Mitglieder aufnehmen.** Bei Microsoft weist du den Mitgliedern die Anmelde-App in Entra zu und richtest zusätzlich die [Microsoft-Bereitstellung über SCIM](SCIM.md) ein. Erst wenn das jeweilige Konto auch in der Rechnungsverwaltung bereitsteht, kann sich das Mitglied anmelden. Bei Keycloak legst du persönliche Benutzer direkt im Realm `rechnungen` an. Für beide Varianten gilt, dass die [Vereinsrollen](BERECHTIGUNGEN.md) den tatsächlichen Zugriff auf Rechnungen und Budgets bestimmen.

**Technischen Zugang absichern.** Richte für den mitinstallierten Keycloak mit dem separaten Konto `bootstrap-admin` einen [dauerhaften Verwaltungszugang](KEYCLOAK.md#dauerhaften-verwaltungszugang-anlegen) ein. Das technische Konto ist ausschließlich für die Verwaltung des Anmeldedienstes vorgesehen.

## 6. Vor dem ersten echten Beleg

- **Rollen und Zuständigkeiten.** Ordne die persönlichen Konten den passenden Organisationseinheiten zu. Für jedes Budget braucht ihr Verantwortliche und für die Freigabe mindestens zwei Personen. Wer die App administriert, benötigt für Finanzaufgaben zusätzliche [Rechte](BERECHTIGUNGEN.md).
- **Vereinsdaten und Freigaben.** Passe das [Erscheinungsbild](ERSCHEINUNGSBILD.md) an und hinterlege unter **Rechnungsausstellung → Rechnungssteller** die geprüften Vereins- und Kontodaten. Damit Rechnungen den Freigabeprozess durchlaufen können, musst du den [Standardprozess prüfen und signieren](PROZESSVERWALTUNG.md).
- **Probelauf.** Öffne die Website auch einmal über das Mobilfunknetz. Spiele anschließend mit den Beteiligten einen vollständigen Ablauf anhand einer erfundenen Rechnung durch. Für den Mailversand eignet sich ein eigenes Testpostfach.
- **Datensicherung.** Klärt im Verein, welche [Aufbewahrungsfristen und Löschsperren](AUFBEWAHRUNG.md) gelten. Legt eine [erste Sicherung](BETRIEB.md#sichern) an und prüft die Wiederherstellung auf einem getrennten System. Für regelmäßige verschlüsselte Kopien außerhalb des Servers müsst ihr selbst sorgen.

Für den Alltag weiter zu [Betrieb und Updates](BETRIEB.md).
