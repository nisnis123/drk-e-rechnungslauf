# Microsoft-Benutzer und Gruppen bereitstellen

SCIM gleicht Benutzer und Gruppen aus dem aktiven [Entra-Mandanten](ANMELDUNG.md) ab. Die App verknüpft Identitäten über die unveränderliche Objekt-ID. Eine passende E-Mail-Adresse allein gewährt keinen Zugriff.

## Einrichtung

1. Öffne unter **Administration → Benutzer & Zugriff → Microsoft-Bereitstellung** die Anleitung für deine Installation. Erstelle einen benannten Schlüssel mit einer Gültigkeit von 30, 90 oder 365 Tagen. Bewahre ihn sicher auf, da er nur einmal angezeigt wird.
2. Lege in Entra für die automatische Bereitstellung eine eigene Unternehmensanwendung außerhalb des Katalogs an. Übernimm die angezeigte öffentliche HTTPS-Mandanten-URL einschließlich `/api/v1/scim/v2?aadOptscim062020=true` und trage den Schlüssel als geheimes Token ein.
3. Ordne bei Benutzern und Gruppen die Entra-Kennung `objectId` dem Feld `externalId` zu und wähle es als vorrangiges Abgleichattribut. Die weiteren Zuordnungen findest du in der Tabelle.
4. Teste die Verbindung zunächst mit wenigen Konten und Gruppen. Prüfe, wie sich Änderungen, der Entzug und die erneute Zuweisung eines Zugangs nach einem regulären Synchronisierungslauf auf die Anmeldung auswirken.
5. Vergib die [Rollen](BERECHTIGUNGEN.md) für die synchronisierten Gruppen in der App. Unter **Organisation → Zuständigkeiten → Gruppe zuweisen** kannst du eine Gruppe einer Einheit zuordnen. Diese Verbindung bleibt auch bei einer Umbenennung erhalten, weil die App die Gruppen-ID verwendet.

| Ziel | Zuordnung in Entra |
| --- | --- |
| Benutzername | `userPrincipalName` |
| Kontostatus `active` | `Not([IsSoftDeleted])` |
| Profildaten | Vorname, Nachname und E-Mail-Adresse |
| Gruppen | Anzeigename und direkte Mitglieder. Verschachtelte Gruppen werden nicht unterstützt. |

Passwörter und App-Rollen gehören nicht in die Synchronisierung.

## Betrieb

Neue Microsoft-Konten müssen vor der ersten Anmeldung bereitgestellt sein. Eine lokale Sperre gilt für alle Identitäten des Kontos und bleibt beim nächsten Abgleich bestehen. Wenn jemand eine Gruppe verlässt, prüfe auch die direkt vergebenen Rollen. Beim Löschen eines Verzeichniseintrags bleiben lokale Identitäten und Belege erhalten. Nach einem Anbieterwechsel musst du die Konten gezielt neu zuordnen.

Bis zu fünf Schlüssel können gleichzeitig aktiv sein. So kannst du vor Ablauf einen neuen Schlüssel in Entra eintragen und die Verbindung prüfen, bevor du den alten widerrufst. **Bei jeder erneuten Aktivierung des Anbieters brauchst du einen neuen Schlüssel**, auch wenn der Mandant derselbe bleibt.

Bei Fehlern helfen die Objekt-ID, der Bereitstellungsumfang, die Attributzuordnungen und die Sicherheitsereignisse bei der Eingrenzung. Gib dabei keine Tokens oder vollständigen SCIM-Anfragen weiter.

## API-Grenzen

Benutzer und Gruppen unterstützen GET, POST, PUT, PATCH und DELETE. Filter erlauben `eq`, `and`, `or` und Klammern für die unterstützten Felder. Bei veralteter Version liefert `If-Match` den Status 412. Seiten enthalten maximal 200 Einträge, bei Gruppen mit Mitgliedern 10. Grenzen sind 1 MiB pro Anfrage, 100 PATCH-Operationen und 10.000 Mitglieder pro Gruppe. Bulk, Sortierung und Enterprise-Erweiterung fehlen.

[Microsoft zur SCIM-Anbindung](https://learn.microsoft.com/en-us/entra/identity/app-provisioning/use-scim-to-provision-users-and-groups) · [SCIM-Protokoll](https://www.rfc-editor.org/rfc/rfc7644)
