<template>
  <AdminSetupGuide title="Microsoft-Anmeldung einrichten · Schritt für Schritt" subtitle="Ein Microsoft-Konto zum Anmelden, die Vereinsrechte werden in dieser App verwaltet." :initial-open="initialOpen">
    <p>Sie benötigen Zugriff auf <a href="https://entra.microsoft.com" target="_blank" rel="noopener noreferrer">Microsoft Entra ↗</a> und die Berechtigung, eine App zu registrieren. Öffnen Sie das Portal in einem zweiten Tab. Lassen Sie diese Einstellungsseite geöffnet.</p>
    <p v-if="!redirectUri.startsWith('https://')" class="guide-warning">Diese Installation verwendet derzeit eine lokale oder unverschlüsselte Adresse. Für den späteren Vereinsbetrieb muss der Betreiber zuerst die öffentliche HTTPS-Adresse der App konfigurieren. Übernehmen Sie anschließend die hier neu angezeigte Weiterleitungsadresse.</p>
    <ol class="guide-steps">
      <li><h3>Eine App für die Anmeldung registrieren</h3>
        <p>In Entra: <strong>Entra ID → App-Registrierungen → Neue Registrierung</strong>. Name: beispielsweise „DRK Rechnungen – Anmeldung“. Als Kontotyp <strong>nur Konten in diesem Organisationsverzeichnis</strong> wählen.</p>
        <p>Bei „Umleitungs-URI“ die Plattform <strong>Web</strong> auswählen und diese Adresse unverändert eintragen. Danach „Registrieren“.</p>
        <AdminCopyValue label="Umleitungs-URI / Weiterleitungsadresse" :value="redirectUri" />
        <p>Die Anmeldung wird vom App-Server verarbeitet. Deshalb keine SPA-Plattform wählen und keine impliziten Token-Flows einschalten.</p>
      </li>
      <li><h3>Die zwei Kennungen übernehmen</h3>
        <p>Auf der „Übersicht“ der neuen Registrierung stehen <strong>Verzeichnis-ID (Mandant)</strong> und <strong>Anwendungs-ID (Client)</strong>. Wählen Sie unten „Microsoft Entra ID“ und tragen Sie die Werte in „Tenant-ID“ und „Client-ID“ ein. Die „Objekt-ID“ wird hier nicht benötigt.</p>
      </li>
      <li><h3>Einen geheimen Clientschlüssel erstellen</h3>
        <p><strong>Zertifikate & Geheimnisse → Geheime Clientschlüssel → Neuer geheimer Clientschlüssel</strong>. Eine eindeutige Beschreibung und ein passendes Ablaufdatum vergeben.</p>
        <p>Den angezeigten <strong>Wert</strong> sofort in das Feld „Client-Geheimnis“ unten kopieren. Die daneben angezeigte Geheimnis-ID funktioniert dafür nicht. Einen Termin zur Erneuerung vor Ablauf vormerken; der Wert wird im Portal später nicht erneut angezeigt.</p>
      </li>
      <li><h3>Die Bestätigung für Prozessfreigaben ermöglichen</h3>
        <p>In der <strong>App-Registrierung für die Anmeldung → Tokenkonfiguration → Optionalen Anspruch hinzufügen</strong> den Tokentyp <strong>ID</strong> wählen. <strong>auth_time</strong> auswählen und hinzufügen. Bestehende Ansprüche beibehalten.</p>
        <p>Damit liefert Microsoft den Zeitpunkt der tatsächlichen Anmeldung. Dieser Nachweis ist für die erneute Bestätigung mit Passwort oder Passkey bei einer Prozessfreigabe erforderlich. Die normale Anmeldung kann auch ohne ihn funktionieren. Die Einstellung gehört zur Anmelde-App, nicht zur Postfach-App oder SCIM-Konfiguration.</p>
      </li>
      <li><h3>Den Zugang auf die Vereinsmitglieder begrenzen</h3>
        <p>Unter <strong>Unternehmensanwendungen</strong> die zur Registrierung gehörende App öffnen. Unter „Eigenschaften“ die Benutzerzuweisung erforderlich machen und unter „Benutzer und Gruppen“ zunächst Ihr Administratorkonto zuweisen. Weitere Mitglieder später gezielt hinzufügen.</p>
        <p>Mehrfaktor-Anmeldung über die Sicherheitsrichtlinien Ihres Mandanten einschalten. Für die App-Anmeldung sind keine Mail- oder Verzeichnis-Leserechte über Microsoft Graph erforderlich.</p>
      </li>
      <li><h3>In dieser App testen und aktivieren</h3>
        <p>Unten <strong>„Verbindung prüfen und vorbereiten“</strong>, danach <strong>„Testanmeldung öffnen“</strong> wählen. Melden Sie sich mit dem vorgesehenen Administratorkonto an. Nach der Rückkehr den angezeigten Benutzernamen prüfen und innerhalb von zehn Minuten <strong>„Anbieter aktivieren und fortfahren“</strong> wählen.</p>
        <p v-if="setup">Bei dieser ersten Installation müssen Sie nach der Rückkehr den Einrichtungsschlüssel nochmals eingeben. Ihr getestetes Microsoft-Konto wird der erste App-Administrator.</p>
        <p>Die Aktivierung beendet bestehende App-Sitzungen und ersetzt den bisherigen Anmeldedienst. Weitere Microsoft-Konten werden anschließend über <NuxtLink to="/administration/bereitstellung">Microsoft-Bereitstellung (SCIM)</NuxtLink> angelegt. Ihre Rollen vergeben Sie unter <NuxtLink to="/administration/gruppen">Gruppen</NuxtLink>.</p>
      </li>
    </ol>
    <details class="guide-troubleshooting"><summary>Wenn die Anmeldung noch nicht klappt</summary><dl>
      <dt>„Redirect URI mismatch“ / AADSTS50011</dt><dd>Die Web-Weiterleitungsadresse muss exakt mit der oben angezeigten Adresse übereinstimmen, einschließlich https und Pfad.</dd>
      <dt>„Invalid client secret“</dt><dd>Den Wert des Schlüssels verwenden, Ablaufdatum und zugehörige Client-ID prüfen. Bei Bedarf einen neuen Schlüssel erstellen.</dd>
      <dt>Benutzer nicht zugewiesen / Zugriff verweigert</dt><dd>Den richtigen Mandanten und die Benutzerzuweisung zur Anmelde-App prüfen. Nach der Ersteinrichtung müssen weitere Benutzer auch in der Rechnungs-App bereitgestellt sein.</dd>
      <dt>Anmeldung klappt, Prozessfreigabe scheitert</dt><dd>In der Anmelde-App den optionalen ID-Token-Anspruch <strong>auth_time</strong> ergänzen (siehe oben). Danach die Bestätigung der gespeicherten Prozessversion erneut starten. Außerdem muss die Serveruhr synchronisiert sein.</dd>
      <dt>Das Geheimnis läuft ab</dt><dd>Neuen Schlüssel erzeugen, hier einen Entwurf mit demselben Anbieter speichern, testen und aktivieren. Erst anschließend den alten Schlüssel in Entra entfernen. Nach jeder erneuten Anbieteraktivierung auch einen neuen SCIM-Schlüssel einrichten.</dd>
    </dl></details>
    <p class="guide-sources">Microsoft-Hilfe: <a href="https://learn.microsoft.com/en-us/entra/identity-platform/quickstart-register-app" target="_blank" rel="noopener noreferrer">App registrieren</a> · <a href="https://learn.microsoft.com/en-us/entra/identity-platform/how-to-add-redirect-uri" target="_blank" rel="noopener noreferrer">Weiterleitung</a> · <a href="https://learn.microsoft.com/en-us/entra/identity-platform/how-to-add-credentials" target="_blank" rel="noopener noreferrer">Clientschlüssel</a> · <a href="https://learn.microsoft.com/en-us/entra/identity-platform/optional-claims" target="_blank" rel="noopener noreferrer">Optionale Tokenansprüche (auth_time)</a>. Portalbezeichnungen können je nach Sprache leicht abweichen.</p>
  </AdminSetupGuide>
</template>
<script setup lang="ts">
defineProps<{ redirectUri: string; setup?: boolean; initialOpen?: boolean }>();
</script>
