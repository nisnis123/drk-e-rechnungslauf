# Anmeldung und Anbieterwechsel

Eine Installation verwendet genau einen aktiven OpenID-Connect-Anbieter. Bei der Ersteinrichtung erhält das erfolgreich getestete Konto die App-Administration. Weitere [Rollen](BERECHTIGUNGEN.md) werden getrennt vergeben.

## Erstes Konto

Der [Schnellstart](SCHNELLSTART.md) führt dich durch die erste Anmeldung. Solange noch kein Anbieter aktiv ist, schützt der Einrichtungsschlüssel aus `ZUGANG.txt` diesen Vorgang. Gib ihn nach der Testanmeldung erneut ein und prüfe, ob das angezeigte Konto tatsächlich die Administration übernehmen soll. Für die Aktivierung hast du zehn Minuten Zeit. Danach musst du die Testanmeldung wiederholen.

## Microsoft Entra ID

Der [Schnellstart für Microsoft 365](SCHNELLSTART.md#5a-microsoft-365-mit-entra-id) beschreibt die Registrierung, die Weiterleitungsadresse, den Clientschlüssel und die Testanmeldung. Bei einem späteren Wechsel findest du dieselben Einstellungen unter **Administration → Benutzer & Zugriff → Anmeldung & Identität**. Für die Zuordnung der Konten sind Anbieter und Objekt-ID maßgeblich. Eine übereinstimmende E-Mail-Adresse allein verbindet keine Konten.

**Bevor das Client-Geheimnis abläuft**, lege in derselben Entra-App einen weiteren Schlüssel an. Trage dessen Wert in der Rechnungsverwaltung ein und teste den Entwurf mit deinem bisherigen Administratorkonto. Aktiviere die neue Konfiguration und prüfe die Anmeldung, bevor du den alten Schlüssel entfernst. Erneuere auch den [SCIM-Schlüssel](SCIM.md#betrieb), da die Aktivierung die bisherige Bereitstellung ungültig macht. Die [Postfachanbindung](POSTFACH.md#microsoft-365) hat eigene Zugangsdaten.

**Wenn die Prozessbestätigung scheitert**, gibt das Sicherheitsereignis `process.reauthentication_failed` Hinweise auf die Ursache. Bei `stage=token_exchange` zeigt `exchange_step`, an welcher Stelle der Tokenaustausch abgebrochen ist. Über die Korrelations-ID findest du den zugehörigen Eintrag im Entra-Protokoll. Fehlt `auth_time`, prüfe die Tokenkonfiguration und die Uhrzeit des Servers, bevor du die Bestätigung wiederholst.

## Keycloak

Beim [mitgelieferten Keycloak](KEYCLOAK.md) stehen Aussteller, Client-ID und Geheimnis in `ZUGANG.txt`. Ein eigener Anbieter benötigt die vollständige HTTPS-Realm-Adresse, Standard Flow, exakte Weiterleitung, PKCE S256 und die eigene Client-ID als Audience. Clientrollen stehen unter `resource_access.<Client-ID>.roles`. Ein ausdrücklich vertrauter Realm kann beim ersten Login lokale Profile erzeugen.

Private Anbieter sind standardmäßig gesperrt. Die interne Ausnahme für Keycloak erfordert `OIDC_ALLOW_PRIVATE_KEYCLOAK=true` sowie die exakten Serverwerte `KEYCLOAK_URL`, `KEYCLOAK_PUBLIC_URL` und `KEYCLOAK_ISSUER`. Die TLS-Prüfung bleibt aktiv.

## Wechsel und Sitzungen

Teste den neuen Anbieter mit dem angemeldeten lokalen Admin. Die Aktivierung verknüpft dieses Konto mit der getesteten Identität und beendet alle App-Sitzungen. Andere Konten und Belege bleiben erhalten. Plane neue Zuordnungen und bei Microsoft neue SCIM-Schlüssel ein. Eine bereits anderweitig verknüpfte Identität lässt sich nicht übernehmen.

Die Anwendung verwaltet Sitzungen serverseitig. Standard sind 30 Minuten Inaktivität und maximal acht Stunden. Die Abmeldung beendet die App-Sitzung. Eine Sitzung beim Anmeldedienst kann fortbestehen.

## Zugang wiederherstellen

Falls der Zugang über den bisherigen Anbieter verloren gegangen ist, kannst du die Anmeldung zurücksetzen. Erstelle vorher eine [Sicherung](BETRIEB.md#sichern). Hinterlege anschließend in `secrets/backend.env` einen neuen zufälligen `SETUP_TOKEN` mit mindestens 32 Zeichen und verwahre ihn sicher. Der bisherige Einrichtungsschlüssel in `ZUGANG.txt` ist damit veraltet. Der Wert von `CONFIG_ENCRYPTION_KEY` muss unverändert bleiben, damit gespeicherte Geheimnisse lesbar bleiben.

Erstelle den Backend-Container mit der aktualisierten Umgebung neu und führe darin den folgenden Befehl aus. Ersetze die Beispieladresse durch den **exakten** Wert aus `APP_PUBLIC_URL`.

```sh
python -m app.identity_recovery --reset-login --confirm-url https://rechnungen.example.org
```

Der Vorgang beendet alle Sitzungen. Konten, Zuordnungen und Rechnungen bleiben erhalten. Richte den Anbieter anschließend über `/einrichtung` neu ein und prüfe, ob die Anmeldung wieder funktioniert.
