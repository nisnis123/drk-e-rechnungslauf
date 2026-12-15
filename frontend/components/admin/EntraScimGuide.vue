<template>
  <AdminSetupGuide title="Benutzer und Gruppen synchronisieren · Schritt für Schritt" subtitle="SCIM legt Konten an, aktualisiert Gruppen und entzieht ausgeschiedenen Mitgliedern den Zugang." :initial-open="initialOpen">
    <p>Sie benötigen einen Entra-Administrator für Unternehmensanwendungen und eine Microsoft-Lizenz, die die gewünschte automatische Bereitstellung unterstützt. Für Gruppen-Zuweisungen können zusätzliche Lizenzanforderungen gelten.</p>
    <p v-if="providerKind !== 'microsoft'" class="guide-note">Zuerst unter <NuxtLink to="/administration/identitaet">Anmeldung & Identität</NuxtLink> Microsoft testen und aktivieren. Erst danach können Sie hier einen SCIM-Schlüssel erzeugen. Das Microsoft-Postfach kann unabhängig davon auch mit Keycloak verwendet werden.</p>
    <p v-if="!scimUrl.startsWith('https://')" class="guide-warning">Diese lokale Adresse ist für den Microsoft-Dienst nicht erreichbar. Vor dem Verbindungstest benötigt die App eine öffentlich erreichbare HTTPS-Adresse. Der Betreiber muss diese als öffentliche App-Adresse konfigurieren; kopieren Sie dann die aktualisierte URL von dieser Seite.</p>
    <ol class="guide-steps">
      <li><h3>Eine Unternehmensanwendung für die Bereitstellung anlegen</h3>
        <p>Im <a href="https://entra.microsoft.com" target="_blank" rel="noopener noreferrer">Entra-Portal ↗</a>: <strong>Entra ID → Unternehmensanwendungen → Neue Anwendung → Eigene Anwendung erstellen</strong>. Name: „DRK Rechnungen – Bereitstellung“. Wählen Sie die Option für eine Anwendung, die <strong>nicht im Katalog</strong> enthalten ist.</p>
        <p>Diese separate Anwendung synchronisiert Konten aus demselben Mandanten wie die Anmeldung. Sie benötigt keine SAML-Anmeldung. Öffnen Sie „Bereitstellung“ und wählen Sie den Modus „Automatisch“ bzw. „Neue Konfiguration“.</p>
      </li>
      <li><h3>Mit dieser Rechnungs-App verbinden</h3>
        <p>Unten unter <a href="#scim-credentials">„Zugangsschlüssel verwalten“</a> einen Schlüssel erzeugen. Den einmalig angezeigten Wert in Entra unter den Administratoranmeldeinformationen als <strong>geheimen Token</strong> hinterlegen. Das ist ein eigener Schlüssel dieser App; der SSO-Clientschlüssel passt hier nicht.</p>
        <AdminCopyValue label="Mandanten-URL für die Bereitstellung" :value="scimUrl + '?aadOptscim062020=true'" />
        <p>Diese vollständige URL in Entra als „Mandanten-URL“ einfügen, <strong>„Verbindung testen“</strong> und speichern. Erreichbarkeit, Zertifikat und Schlüssel müssen geprüft sein, bevor Sie fortfahren.</p>
      </li>
      <li><h3>Benutzerattribute zuordnen</h3>
        <p>Unter „Zuordnungen / Mappings“ die Benutzer-Zuordnung öffnen. Verwenden Sie die folgende Zuordnung. Bei <strong>externalId</strong> „Objekte anhand dieses Attributs abgleichen“ einschalten, Priorität <strong>1</strong>; andere Abgleichattribute ausschalten. Zuordnungen „Immer“ anwenden.</p>
        <div class="guide-table-wrap" tabindex="0" role="region" aria-label="Zuordnung der Benutzerattribute"><table>
          <thead><tr><th scope="col">Quelle in Entra</th><th scope="col">Ziel in dieser App</th></tr></thead>
          <tbody><tr><td><code>objectId</code></td><td><code>externalId</code> · eindeutiger Abgleich</td></tr><tr><td><code>userPrincipalName</code></td><td><code>userName</code></td></tr><tr><td>Ausdruck <code>Not([IsSoftDeleted])</code></td><td><code>active</code> · Zugang aktiv/inaktiv</td></tr><tr><td><code>givenName</code></td><td><code>name.givenName</code></td></tr><tr><td><code>surname</code></td><td><code>name.familyName</code></td></tr><tr><td><code>mail</code></td><td><code>emails[type eq "work"].value</code></td></tr><tr><td><code>displayName</code> (optional)</td><td><code>displayName</code></td></tr></tbody>
        </table></div>
        <p>Bei <code>active</code> den Zuordnungstyp „Ausdruck“ verwenden. So wird auch der Entzug einer App-Zuweisung berücksichtigt. Die Aktion „Deaktivieren/Löschen“ aktiviert lassen. Nicht unterstützte Zuordnungen wie Passwort, Rollen, Telefonnummer, Adresse oder Abteilung entfernen. Falls <code>mail</code> leer ist, dort zuerst eine gültige Kontaktadresse im Entra-Benutzerprofil hinterlegen oder die optionale E-Mail-Zuordnung weglassen.</p>
        <p>Fehlt <code>externalId</code> in der Auswahlliste: unter „Erweiterte Optionen → Attributliste bearbeiten“ als Zeichenfolge mit exaktem Namen ergänzen und als Abgleichattribut verfügbar machen.</p>
      </li>
      <li><h3>Gruppen und Mitglieder übernehmen</h3>
        <p>Die Gruppen-Zuordnung aktivieren: <code>objectId → externalId</code> (Abgleich, Priorität 1), <code>displayName → displayName</code> und <code>members → members</code>. Andere Abgleichattribute ausschalten. Verwenden Sie Gruppen mit direkten Benutzermitgliedern; verschachtelte Gruppen werden nicht unterstützt.</p>
        <p>Unter „Benutzer und Gruppen“ zunächst nur eine Testgruppe und die benötigten Testbenutzer zuweisen. Den Umfang der Bereitstellung auf <strong>„Nur zugewiesene Benutzer und Gruppen synchronisieren“</strong> setzen. Die Benutzer bei erforderlicher Zuweisung auch der separaten Anmelde-App zuweisen.</p>
        <p class="guide-note">Bei einem Wechsel von Keycloak bestehende Benutzer <strong>vor der ersten Synchronisierung</strong> unter <NuxtLink to="/administration/benutzer">Benutzer & Rechte → Bestehende Identität zuordnen</NuxtLink> mit ihrer Microsoft-Objekt-ID verknüpfen. Gleiche E-Mail-Adressen führen nicht automatisch zur Übernahme eines vorhandenen Kontos.</p>
      </li>
      <li><h3>Probelauf, Rollen und Zugangsentzug prüfen</h3>
        <p>In Entra einen Testbenutzer „Bei Bedarf bereitstellen“, danach die regelmäßige Bereitstellung einschalten. Hier „Neu laden“ wählen und unter <NuxtLink to="/administration/gruppen">„Gruppen“</NuxtLink> die passenden Vereinsrollen vergeben. Gruppennamen allein erteilen keine Rechte.</p><p>Für Zuständigkeiten einzelner Bereiche unter <NuxtLink to="/organisationseinheit/Organisationseinheit">Organisation → Zuständigkeiten → Gruppe zuweisen</NuxtLink> die Gruppe auswählen, zum Beispiel „Bereitschaftsleitung“ für „Bereitschaft“. Mit „Verantwortlich“ erhalten ihre aktiven Mitglieder die Zuständigkeit einschließlich Untereinheiten. Globale Rollen wie Kasse oder Admin werden dafür nicht benötigt. Änderungen wirken nach dem nächsten SCIM-Abgleich automatisch.</p>
        <p>Mit dem Testkonto anmelden und die sichtbaren Bereiche kontrollieren. Danach dessen Zuweisung entfernen und im nächsten regelmäßigen Lauf prüfen, dass es deaktiviert wurde und nicht mehr zugreifen kann. Anschließend erneut zuweisen und Wiederanmeldung prüfen. Den einzigen Administrator für diesen Test nicht verwenden.</p>
      </li>
    </ol>
    <details class="guide-troubleshooting"><summary>Fehler finden und Schlüssel erneuern</summary><dl>
      <dt>Verbindung fehlgeschlagen / 401 oder 403</dt><dd>Öffentliche HTTPS-Adresse, vollständige URL, Ablaufdatum des Tokens und den aktivierten Microsoft-Anmeldedienst prüfen. Nach jeder Anbieteraktivierung ist ein neuer SCIM-Schlüssel nötig.</dd>
      <dt>400 / „Attribute … is not writable“</dt><dd>In Entra die genannte Attributzuordnung entfernen. Bei externalId muss die unveränderliche objectId stehen, keine E-Mail-Adresse.</dd>
      <dt>Keine Benutzer oder Gruppen sichtbar</dt><dd>Zuweisungen, Bereitstellungsumfang und Entra-Bereitstellungsprotokolle prüfen. Eine erfolgreiche Verbindungsprüfung allein startet noch keine Synchronisierung.</dd>
      <dt>Schlüssel läuft ab</dt><dd>Rechtzeitig einen neuen Schlüssel erzeugen, in Entra einsetzen und testen, erst danach den alten hier widerrufen. Das Ablaufdatum im eigenen Kalender vormerken; die App versendet derzeit keine Ablauferinnerung.</dd>
    </dl></details>
    <p class="guide-sources">Microsoft-Hilfe: <a href="https://learn.microsoft.com/en-us/entra/identity/app-provisioning/use-scim-to-provision-users-and-groups" target="_blank" rel="noopener noreferrer">SCIM einrichten</a> · <a href="https://learn.microsoft.com/en-us/entra/identity/app-provisioning/customize-application-attributes" target="_blank" rel="noopener noreferrer">Attributzuordnungen</a> · <a href="https://learn.microsoft.com/en-us/entra/identity/app-provisioning/application-provisioning-config-problem-scim-compatibility" target="_blank" rel="noopener noreferrer">Kompatibilität und regelmäßige Bereitstellung</a>.</p>
  </AdminSetupGuide>
</template>
<script setup lang="ts">
defineProps<{ scimUrl: string; providerKind: 'microsoft' | 'keycloak'; initialOpen?: boolean }>();
</script>
