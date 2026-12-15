# Keycloak verwalten

Der Installer richtet zwei getrennte Bereiche (Realms) ein. Im Realm `rechnungen` melden sich Vereinsmitglieder an. Der Realm `master` verwaltet den Anmeldedienst selbst.

## Dauerhaften Verwaltungszugang anlegen

1. Öffne aus dem [freigegebenen Netz](INSTALLATION.md#admin-ip-ändern) den Link **Geschützte Keycloak-Verwaltung** aus `ZUGANG.txt`. Melde dich mit `bootstrap-admin` und dessen Passwort an.
2. Lege im Realm `master` unter **Users → Add user** ein persönliches Konto an. Setze unter **Credentials** ein temporäres Passwort und fordere die Einrichtung von **Configure OTP** an.
3. Weise über **Role mapping → Assign role** die Realm-Rolle `admin` für die technische Verwaltung zu. Beschränke diese weitreichenden Rechte auf die zuständigen Personen. Richte MFA und einen geschützten Wiederherstellungsweg ein.
4. Prüfe in einem privaten Browserfenster Anmeldung, zweiten Faktor und Verwaltung beider Realms. Lösche erst danach das [temporäre Bootstrap-Konto](https://www.keycloak.org/server/bootstrap-admin-recovery). Bewahre die Notfallzugänge getrennt auf.

## Vereinsmitglieder einrichten

Wechsle zu `rechnungen`. Lege persönliche Benutzer mit E-Mail-Adresse und temporärem Passwort an. Weise bei Bedarf unter **Role mapping** die passenden [Clientrollen](BERECHTIGUNGEN.md) von `backend` zu. Rechte in Organisationseinheiten und Budgets werden in der App gepflegt. Teste mit einem normalen Konto auch den Entzug von Rechten.

Bei neuen Installationen verlangt die Anmeldung Passwort und Einmalcode. Die Passwortrichtlinie verlangt mindestens 15 Zeichen und schließt Benutzername und E-Mail aus. Registrierung und automatischer Passwortversand sind deaktiviert. Ein Neustart überschreibt bestehende Realms nicht. Prüfe Änderungen an `scripts/keycloak_policy.py` daher gesondert für Bestandsinstallationen.

## Vereinsdesign

Das Design der App und die Keycloak-Anmeldung sind getrennt. Exportiere unter **Erscheinungsbild → Gespeichertes Design für Keycloak herunterladen** die Datei `appearance.css`. Sie enthält öffentliche Gestaltungselemente. Prüfe [Bild- und Markenrechte](ERSCHEINUNGSBILD.md).

Wenn du Docker Compose selbst verwaltest, binde die Datei schreibgeschützt unter `/opt/keycloak/themes/drk/login/resources/css/appearance.css` ein. Sie muss für UID 1000 lesbar sein. Erstelle danach den Dienst neu. Damit spätere Änderungen am Design auch in Keycloak erscheinen, musst du die Datei erneut exportieren und ersetzen.

Bei einer Installation mit dem mitgelieferten Installer werden die Compose-Dateien während der Wartung neu erzeugt. Manuelle Anpassungen an diesen Dateien gehen dabei verloren.

## Separates Keycloak-Deployment

Dieser Abschnitt betrifft ausschließlich selbst verwaltete Installationen, die für die App, die Anmeldung und die technische Verwaltung jeweils eine eigene Domain verwenden. Beim Standardaufbau übernimmt der Installer diese Aufgaben.

```sh
mkdir -p .local
chmod 700 .local
python3 scripts/prepare_keycloak_production.py \
  --output .local/keycloak-production --realm verein \
  --app-origin https://rechnungen.example.org \
  --login-origin https://login.example.org \
  --admin-origin https://login-admin.example.org
```

Der Generator schreibt nur in einen neuen Ordner. Ersetze die Platzhalter in `keycloak.env` mit einer eigenen PostgreSQL-Datenbank und eingeschränkter Rolle. Stelle unter `tls/` die Zertifikatskette `server.crt`, den geschützten Schlüssel `server.key` und `postgres-ca.crt` bereit. Beide Hostnamen müssen abgedeckt und die Dateien für UID 1000 lesbar sein. Behalte `sslmode=verify-full` bei.

Der Proxy muss die TLS-Verbindung prüfen, die Admin-Domain auf das Verwaltungsnetz beschränken und am öffentlichen Host `/admin/`, `/realms/master/`, `/health` und `/metrics` sperren. Vertraue nur Headern des eigenen Proxys.

Starte mit `docker compose -f infra/keycloak/compose.production.yml up -d --build --wait`. Wende mit authentifizierter Admin-CLI `kcadm.sh update realms/master -f master-realm-settings.json` an. Erzwinge OTP für persönliche Master-Admins, teste die Zugänge und entferne Bootstrap-Konto und Bootstrap-Variablen. Verwende die Angaben aus `app-client.json` zur [Anmeldung](ANMELDUNG.md).
