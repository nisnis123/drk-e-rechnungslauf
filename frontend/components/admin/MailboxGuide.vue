<template>
  <AdminSetupGuide :title="kind === 'microsoft' ? 'Microsoft-Postfach einrichten · Schritt für Schritt' : 'IMAP / SMTP einrichten · Schritt für Schritt'" subtitle="Verbindung vorbereiten, Zugriff prüfen und anschließend bewusst aktivieren." :initial-open="initialOpen">
    <template v-if="kind === 'microsoft'">
      <p>Sie benötigen ein vorhandenes Exchange-Online-Postfach, beispielsweise ein freigegebenes Rechnungspostfach, sowie einen Administrator für Entra-App-Registrierungen und Exchange-Rollen. Halten Sie ein zweites vorhandenes Postfach für die Prüfung bereit. Der Postfachzugriff funktioniert auch, wenn die Vereinsanmeldung Keycloak nutzt.</p>
      <ol class="guide-steps">
        <li><h3>Eine eigene App für das Postfach registrieren</h3>
          <p>Im <a href="https://entra.microsoft.com" target="_blank" rel="noopener noreferrer">Entra-Portal ↗</a> unter <strong>Entra ID → App-Registrierungen → Neue Registrierung</strong> eine App namens „DRK Rechnungspostfach“ anlegen. Kontotyp: nur dieses Organisationsverzeichnis. Eine Weiterleitungsadresse ist hier nicht nötig.</p>
          <p>Verwenden Sie eine eigene Registrierung für dieses Postfach. Unter „Übersicht“ die Mandanten-ID und Anwendungs-ID kopieren und unten in die entsprechenden Felder eintragen.</p>
        </li>
        <li><h3>Clientschlüssel erstellen und Ablauf vormerken</h3>
          <p><strong>Zertifikate & Geheimnisse → Geheime Clientschlüssel → Neuer geheimer Clientschlüssel</strong>. Den angezeigten <strong>Wert</strong> sofort unten in „Geheimer Clientschlüssel“ eintragen. Die Geheimnis-ID ist dafür ungeeignet. Das Ablaufdatum für die rechtzeitige Erneuerung vormerken.</p>
          <p>Der Hintergrunddienst meldet sich damit selbstständig an; er benötigt kein persönliches Postfachpasswort. Schlüssel aus der SSO- oder SCIM-Einrichtung werden hier nicht verwendet.</p>
        </li>
        <li><h3>Zugriff auf genau das Rechnungspostfach beschränken</h3>
          <p>Die Freigabe erfolgt über Exchange-Anwendungsrollen. Dafür einmalig <a href="https://learn.microsoft.com/en-us/powershell/scripting/install/installing-powershell" target="_blank" rel="noopener noreferrer">PowerShell 7 installieren bzw. öffnen ↗</a>. Als Exchange-Administrator mit Berechtigung zur Rollenvergabe im Vereinsmandanten anmelden:</p>
          <AdminCopyValue label="Exchange-Modul installieren und anmelden" :value="connectCommands" multiline />
          <p>In Entra unter <strong>Unternehmensanwendungen → DRK Rechnungspostfach → Übersicht</strong> die <strong>Objekt-ID</strong> kopieren. Gemeint ist ausdrücklich die Unternehmensanwendung, nicht die Objekt-ID der App-Registrierung.</p>
          <div class="guide-fields">
            <label class="form-field">Anwendungs-ID (Client-ID) der Postfach-App<input :value="clientId" maxlength="36" spellcheck="false" autocomplete="off" @input="emit('update:clientId', ($event.target as HTMLInputElement).value)"></label>
            <label class="form-field">Rechnungspostfach<input :value="address" type="email" maxlength="254" autocomplete="off" placeholder="rechnungen@verein.example.org" @input="emit('update:address', ($event.target as HTMLInputElement).value)"></label>
            <label class="form-field">Objekt-ID aus der Unternehmensanwendung<input v-model="principalId" maxlength="36" spellcheck="false" autocomplete="off" placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"></label>
            <label class="form-field">Anderes vorhandenes Postfach zur Kontrolle<input v-model="controlAddress" type="email" maxlength="254" autocomplete="off" placeholder="anderes-postfach@verein.example.org"></label>
          </div>
          <p>Client-ID und Rechnungsadresse werden auch ins Formular unten übernommen. Die beiden zusätzlichen Hilfsangaben bleiben nur auf dieser geöffneten Seite. Das Kontrollpostfach darf kein Alias des Rechnungspostfachs sein.</p>
          <div v-if="commands.errors.length" class="guide-note" role="status"><p><strong>Für die vorbereiteten Befehle noch ergänzen:</strong></p><ul><li v-for="item in commands.errors" :key="item">{{ item }}</li></ul></div>
          <template v-else>
            <AdminCopyValue label="Einmalige Postfachfreigabe – Befehle prüfen und in PowerShell ausführen" :value="commands.setup" multiline />
            <p>Der Befehl legt ausschließlich für diese neue App einen Bereich und die Rollen zum Bearbeiten und Versenden an. Die Schreibberechtigung wird für Versandentwürfe und Anhänge benötigt. Bei einer Fehlermeldung zuerst die Ursache klären; bereits vorhandene Einstellungen werden nicht überschrieben.</p>
          </template>
          <p class="guide-warning">Unter „API-Berechtigungen“ dieser Postfach-App keine zusätzlichen mandantenweiten Mail-Anwendungsrechte in Microsoft Graph oder Exchange vergeben. Diese könnten die Postfachbeschränkung aushebeln. Bereits vorhandene solche Freigaben müssen vom Entra-Administrator geprüft und für diese eigens angelegte App entfernt werden.</p>
        </li>
        <li><h3>Erlaubtes und gesperrtes Postfach prüfen</h3>
          <AdminCopyValue v-if="commands.verify" label="Postfachbeschränkung prüfen" :value="commands.verify" multiline />
          <p v-else>Nach vollständigen Angaben im vorherigen Schritt erscheinen hier die passenden Prüfbefehle.</p>
          <p>Beim Rechnungspostfach müssen <strong>Mail.ReadWrite und Mail.Send jeweils InScope=True</strong> zeigen. Beim Kontrollpostfach müssen alle angezeigten Rechte <strong>InScope=False</strong> zeigen. Fehlende Rollen oder True beim Kontrollpostfach zuerst korrigieren. Zusätzlich die separat vergebenen API-Berechtigungen im Portal kontrollieren; dieser Test erfasst nur Exchange-Rollen.</p>
        </li>
        <li><h3>Speichern, testen und aktivieren</h3>
          <p>Unten Mandanten-ID, Client-ID, Schlüssel, Rechnungsadresse und Importbeginn vervollständigen. „Eingang abrufen“ und „Versand aktivieren“ nach Bedarf einschalten. Dann <strong>„Entwurf speichern“ → „Verbindung testen“ → „Dieses Postfach aktivieren“</strong> wählen. Die Testfreigabe gilt 30 Minuten für genau diesen gespeicherten Stand.</p>
          <p>Neue Exchange-Rechte können erst nach bis zu zwei Stunden beim tatsächlichen Postfachzugriff wirksam sein. Bei einem frühen Zugriffsfehler später erneut testen; keine zusätzlichen mandantenweiten Rechte vergeben.</p>
        </li>
      </ol>
    </template>
    <template v-else>
      <p>Sie benötigen die Serverdaten Ihres Mailanbieters und ein eigenes Rechnungspostfach. Der Anbieter muss die Anmeldung mit Passwort oder App-Passwort erlauben. Für Microsoft 365 wählen Sie oben die Microsoft-Anbindung; allgemeine IMAP-/SMTP-Anmeldung mit OAuth wird hier noch nicht unterstützt.</p>
      <ol class="guide-steps">
        <li><h3>Zugangsdaten beim Mailanbieter bereitlegen</h3><p>In der Hilfe des Anbieters die Einstellungen für Mailprogramme öffnen: IMAP- und SMTP-Server, Ports, Benutzername und Verschlüsselung. Gegebenenfalls IMAP-Zugriff freischalten und ein eigenes App-Passwort erzeugen. Die vollständige Postfachadresse ist häufig auch der Benutzername.</p></li>
        <li><h3>Eingang und Ausgang eintragen</h3><p>Die bestätigten Anbieterwerte in das Formular übernehmen. Keine geratenen Servernamen verwenden.</p>
          <div class="guide-table-wrap" tabindex="0" role="region" aria-label="Übliche Mailserver-Einstellungen"><table><thead><tr><th scope="col">Verbindung</th><th scope="col">Üblicher Wert</th><th scope="col">Bedeutung</th></tr></thead><tbody><tr><td>IMAP</td><td>Port 993 · TLS</td><td>Nachrichten abrufen; Ordner meist INBOX</td></tr><tr><td>SMTP</td><td>Port 587 · STARTTLS</td><td>Nachrichten versenden</td></tr><tr><td>SMTP alternativ</td><td>Port 465 · TLS</td><td>Nur wählen, wenn vom Anbieter angegeben</td></tr></tbody></table></div>
          <p>Für beide Verbindungen Benutzername und Passwort eintragen. Die „Postfach- und Absenderadresse“ muss vom SMTP-Konto als Absender verwendet werden dürfen.</p>
        </li>
        <li><h3>Importbeginn wählen und Entwurf testen</h3><p>„Nachrichten importieren ab“ legt fest, wie weit die App zurückblickt. „Eingang abrufen“ und „Versand aktivieren“ nach Bedarf wählen. Dann <strong>„Entwurf speichern“ → „Verbindung testen“</strong>. Der Test prüft den IMAP-Ordner und die SMTP-Anmeldung, verschickt aber keine Nachricht.</p></li>
        <li><h3>Postfach aktivieren</h3><p>Innerhalb von 30 Minuten <strong>„Dieses Postfach aktivieren“</strong> wählen. Nach Änderungen an gespeicherten Angaben erneut testen. SMTP legt nicht automatisch eine Kopie im IMAP-Ordner „Gesendet“ ab; den Versand prüfen Sie in der App und beim Empfänger.</p></li>
      </ol>
    </template>
    <p class="guide-note"><strong>Zum Abschluss den tatsächlichen Ablauf prüfen:</strong> Eine ausdrücklich als Test gekennzeichnete Rechnung an das Postfach schicken und den Eingang beim Sekretariat kontrollieren. Anschließend eine bewusst freigegebene Testrechnung an eine eigene Testadresse versenden und deren Empfang prüfen. Der Verbindungstest allein bestätigt keine Zustellung. Auch typische Anhänge und ihre Dateigrößen einbeziehen.</p>
    <details class="guide-troubleshooting"><summary>Wenn die Verbindung oder der Abruf nicht klappt</summary><dl>
      <template v-if="kind === 'microsoft'"><dt>Ungültiger Client / ungültiges Geheimnis</dt><dd>Tenant-ID, Client-ID und Schlüsselwert derselben Postfach-App verwenden. Ablaufdatum prüfen; der Geheimnis-ID-Wert funktioniert nicht als Passwort.</dd>
        <dt>403 / „Access denied“</dt><dd>Objekt-ID aus der Unternehmensanwendung, genaue Postfachadresse und beide Exchange-Rollen prüfen. Nach Änderungen die Übernahmezeit abwarten und erneut testen.</dd>
        <dt>PowerShell meldet fehlende Rechte oder vorhandene Konfiguration</dt><dd>Mit dem Exchange-Administrator die Rollenvergabe bzw. den bereits angelegten Bereich prüfen. Die Befehle sind für eine neue Postfach-App gedacht und überschreiben vorhandene Rechte nicht.</dd></template>
      <template v-else><dt>Anmeldung oder TLS-Verbindung scheitert</dt><dd>Servername, Port, Verschlüsselung, IMAP-Freischaltung und App-Passwort beim Anbieter prüfen. Zertifikatsfehler am Mailserver beheben, die Zertifikatsprüfung bleibt aktiv.</dd>
        <dt>Interner Server wird abgewiesen</dt><dd>Der Betreiber kann gezielt die benötigten internen Mailserver in der Serverkonfiguration freigeben. Öffentliche Anbieter benötigen diese Ausnahme nicht.</dd></template>
      <dt>Verbindung erfolgreich, aber keine Rechnung sichtbar</dt><dd>Aktivierung, „Eingang abrufen“, Importbeginn, bei IMAP den Ordner und den letzten erfolgreichen Abruf oben prüfen. Nicht eindeutig zugeordnete Anhänge erscheinen im Posteingang des Sekretariats.</dd>
      <dt>Geheimnis oder Passwort erneuern</dt><dd>Neuen Wert im Entwurf eintragen, speichern, testen und aktivieren; anschließend den alten Zugang beim Anbieter entfernen. Ablaufdatum selbst vormerken.</dd>
    </dl></details>
    <p v-if="kind === 'microsoft'" class="guide-sources">Microsoft-Hilfe: <a href="https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac" target="_blank" rel="noopener noreferrer">Postfachrollen und Beschränkung</a> · <a href="https://learn.microsoft.com/en-us/powershell/exchange/exchange-online-powershell-v2" target="_blank" rel="noopener noreferrer">Exchange PowerShell</a> · <a href="https://learn.microsoft.com/en-us/powershell/module/exchangepowershell/new-serviceprincipal" target="_blank" rel="noopener noreferrer">App in Exchange registrieren</a>.</p>
  </AdminSetupGuide>
</template>
<script setup lang="ts">
import { exchangeSetup } from '~/utils/exchangeSetup';
const props = withDefaults(defineProps<{ kind: 'microsoft' | 'imap_smtp'; clientId?: string; address: string; initialOpen?: boolean }>(), { clientId: '' });
const emit = defineEmits<{ 'update:clientId': [value: string]; 'update:address': [value: string] }>();
const principalId = ref('');
const controlAddress = ref('');
const commands = computed(() => exchangeSetup({ clientId: props.clientId, principalId: principalId.value, address: props.address, controlAddress: controlAddress.value }));
const connectCommands = 'Install-Module ExchangeOnlineManagement -Scope CurrentUser\nImport-Module ExchangeOnlineManagement\nConnect-ExchangeOnline';
</script>
