# Rechnungspostfach

Pro Installation lässt sich ein Postfach für Eingang und Versand aktivieren. Der Postfachanbieter kann unabhängig vom [Anmeldedienst](ANMELDUNG.md) gewählt werden. Ohne aktives Postfach dokumentiert **Anderweitig** eine externe Übergabe und versendet keine E-Mail.

## Einrichten

1. Öffne unter **Administration → Kommunikation → Rechnungspostfach** die Anleitung für deinen Anbieter und hinterlege Absender, Transportweg und Zugangsdaten. Wähle den Importbeginn bewusst, da die App beim ersten Abruf auch ältere Nachrichten ab diesem Datum einliest.
2. Speichere den Entwurf und wähle **Verbindung testen**. Der Test prüft den Lesezugriff und gegebenenfalls die SMTP-Verbindung, ohne Nachrichten zu versenden oder Belege zu importieren.
3. Aktiviere den unveränderten Entwurf innerhalb von 30 Minuten. Prüfe anschließend mit einer erfundenen Rechnung und einem eigenen Testpostfach, ob Empfang und Versand funktionieren.

Kläre vor einem Anbieterwechsel alle [ungewissen Versandvorgänge](#ungeklärter-versand). Wartende Nachrichten lassen sich nur übernehmen, wenn die Absenderadresse gleich bleibt und du die Übernahme ausdrücklich bestätigst. Damit die App die gespeicherten Zugangsdaten nach einer Wiederherstellung wieder lesen kann, muss `CONFIG_ENCRYPTION_KEY` in der [Sicherung](BETRIEB.md#sichern) enthalten sein.

### Microsoft 365

Verwende eine eigene Entra-App mit Tenant-ID, Client-ID und Geheimnis. Die Anleitung erzeugt auf Wunsch Exchange-PowerShell-Befehle. Gib dafür die Objekt-ID der **Unternehmensanwendung** und ein separates Kontrollpostfach an.

Begrenze `Application Mail.ReadWrite` und `Application Mail.Send` per [Exchange Application RBAC](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac) auf das Rechnungspostfach. Prüfe mit `Test-ServicePrincipalAuthorization`, dass nur das vorgesehene Postfach erlaubt ist. Kontrolliere außerdem, ob mandantenweite Entra-Rechte den Zugriff erweitern, und plane den Austausch des Geheimnisses vor dessen Ablauf. Bei `GRAPH_UNSAFE_URL` prüfe, ob der Synchronisierungslink zum eingerichteten Postfach und Ordner gehört.

### IMAP und SMTP

IMAP nutzt direktes TLS, gewöhnlich Port 993. SMTP braucht STARTTLS auf 587 oder direktes TLS auf 465. Der Anbieter muss die Anmeldung per Passwort oder App-Passwort erlauben. Für Microsoft 365 ist Graph vorgesehen. Interne Server erfordern eine gezielte Freigabe über `MAIL_ALLOWED_PRIVATE_HOSTS`. Zertifikatsprüfungen bleiben aktiv. SMTP legt keine automatische Kopie in „Gesendet“ ab.

## Eingang bearbeiten

Das Sekretariat prüft unklare [Anhänge](POSTFACH-ANHAENGE.md) und ordnet sie einem oder mehreren Vorgängen zu. Nach Übernahme einer Rechnung und Abschluss aller Anhänge markiert der Eingangsworker die Nachricht als gelesen und verschiebt sie nach **Bearbeitet**.

Unter **Posteingang → Nachrichten** lassen sich unbelegte Nachrichten begründet als irrelevant, Spam oder Betrugsverdacht abschließen. Irrelevante Nachrichten bleiben im externen Postfach unverändert. Spam und Betrugsverdacht führen zur Verschiebung nach **Spam**. Die Originaldaten bleiben in der App erhalten. Kontrolliere fehlgeschlagene Postfachaktionen direkt an der Nachricht.

## Anhänge beim Versand

Die App verschickt pro Beleg standardmäßig eine Datei. Bei **ZUGFeRD** ist das die PDF-Datei mit eingebetteter XML, bei **XRechnung** die XML-Datei. Beide Dateien bleiben im Vorgang abrufbar. Welche Formate eine öffentliche Stelle annimmt, erfährst du in ihren Einreichungsvorgaben.

Prüfe vor dem Senden die Liste der Anhänge. Unter **Weitere Versandoptionen** kannst du die separate XML oder die PDF-Leseansicht für diese E-Mail hinzunehmen oder abwählen. Als Vorgabe dient die beim Erstellen übernommene [Versandpräferenz](ADRESSBUCH.md#versandpräferenz). Bei einer Zahlungserinnerung kommen bereits ausgestellte Teilgutschriften als eigene Belege hinzu.

Im Rechnungsverlauf siehst du nach der Versandbestätigung, welche Dateien übergeben wurden. Eine Wiederholung aus der Warteschlange behält die Auswahl bei. Öffnest du nach einer Fehlzustellung den Versanddialog erneut, kannst du die Anhänge neu wählen.

## Ungeklärter Versand

**Auch wenn der Server eine Nachricht angenommen hat, kann die Zustellung noch scheitern.** Bleibt ein Versand im Status `uncertain` oder `sending` stehen, prüfe zunächst beim Anbieter, was mit der Nachricht geschehen ist. Ein vorschneller zweiter Versuch kann zu einer doppelten Zustellung führen.

1. Suche als Kassier unter **Versandkontrolle** nach der Versand-ID oder der Support-Referenz. Die Suche erfasst auch abgeschlossene Vorgänge.
2. Für weitere Informationen kannst du die **Versanddiagnose** mit einer kurzen sachlichen Begründung für 15 Minuten aktivieren. Verzichte dabei auf personenbezogene Daten. Die Diagnose löst keinen Versand aus. Die Referenz entspricht dem HTTP-Header `X-Request-ID`, die Zeitangaben im Protokoll beziehen sich auf UTC.
3. Dokumentiere anhand des externen Nachweises, ob du den Versand bestätigst oder die Nachricht erneut versendest. Einen festhängenden Versand darfst du frühestens nach einer Stunde auflösen und auch dann erst, wenn der Versanddienst nachweislich angehalten wurde.

Eindeutige endgültige Zustellfehler zum letzten bestätigten Versand einer offenen Rechnung erzeugen eine Aufgabe. Bei Freitextantworten oder einer unklaren Zuordnung ist eine manuelle Prüfung erforderlich.

## Lokale Entwicklung

[Mailpit](http://localhost:8025) empfängt lokale Testnachrichten. Das ersetzt kein aktiviertes Rechnungspostfach. Mit `./scripts/local.sh exec -T backend python -m app.seed_mailbox_demo` lassen sich synthetische Anhänge anlegen. Verwende keine produktiven Postfächer in der Demo.
