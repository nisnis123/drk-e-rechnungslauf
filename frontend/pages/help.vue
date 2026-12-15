<template>
  <div class="workspace-page help-page">
    <WorkspacePageHeader>
      <div><p class="page-eyebrow">Gut zu wissen</p><h1 class="page-title">Hilfe &amp; Abläufe</h1></div>
      <template #description><p class="page-description">So arbeiten Sie gemeinsam mit Rechnungen, Freigaben und Zuständigkeiten.</p></template>
      <template #actions>
        <div class="app-version">
          <span>Version {{ appVersion }}</span>
          <a v-if="appSourceUrl" :href="appSourceUrl" rel="noreferrer">Quellcode dieser Version herunterladen (ZIP)</a>
        </div>
      </template>
    </WorkspacePageHeader>
    <section v-for="section in sections" :key="section.title" class="surface-card help-section">
      <h2 class="section-title">{{ section.title }}</h2>
      <details v-for="item in section.items" :key="item.question">
        <summary>{{ item.question }}</summary><p>{{ item.answer }}</p>
      </details>
    </section>
  </div>
</template>
<script setup lang="ts">
definePageMeta({ middleware: ['auth'] });
const { appVersion, appSourceUrl } = useRuntimeConfig().public;
const sections = [
  { title: 'Rechnungen prüfen und freigeben', items: [
    { question: 'Wie erfasse ich eine Lieferantengutschrift?', answer: 'Öffnen Sie unter Eingangsrechnungen „Eingang erfassen“ und laden Sie den Beleg hoch. Wählen Sie „Gutschrift“. Für eine eigene Leistung lassen Sie den Rechnungsbezug frei. Korrigiert der Beleg eine bestehende Rechnung, setzen Sie den Haken für den Rechnungsbezug und ordnen die ursprüngliche Rechnung zu.' },
    { question: 'Wann wirkt sich eine Gutschrift auf das Budget aus?', answer: 'Erst die Kasse bestätigt den Zahlungseingang oder die Verrechnung. Standardmäßig zählt der bestätigte Betrag als Einnahme. Für eine Ausgabenminderung muss die Kasse den Haken vor der ersten Buchung setzen. Diese Auswahl gilt auch für weitere Teilbeträge.' },
    { question: 'Wann gilt das Vier-Augen-Prinzip?', answer: 'Im neuen Standard genügen bei Eingängen Budgetfreigabe und Zahlungsbestätigung durch verschiedene Personen. Budgetverantwortliche dürfen eigene Rechnungen freigeben. Gibt der einzige Kassier als Budgetverantwortlicher frei, muss zusätzlich eine andere Leitungsperson zustimmen. Erst danach kann er selbst zahlen; eine zweite Rolle erlaubt ihm keine eigene Leitungsfreigabe. Bei EUR-Beträgen ab der Informationsgrenze wird die übergeordnete Leitung informiert; oberhalb der Freigabegrenze ist ihre zusätzliche Freigabe erforderlich. Standardwerte sind 500 und 1.000 EUR. Admin und Kassier können diese Grenzen unter Administration → Prozesse & Freigaben → Rechnungsprozesse ändern. Ab Regelversion 3 versenden Budgetverantwortliche und zuständige Vorgesetzte EUR-Ausgänge aus Wahlamtsbudgets in jeder Höhe direkt, aus anderen Budgets bis einschließlich der Freigabegrenze; die Kasse versendet eigene EUR-Rechnungen jeder Höhe direkt. Fremdwährungen benötigen immer zwei Personen. Die Kasse erhält eine interne Versandinformation gemäß den Benachrichtigungseinstellungen. Eigene Aktionen erzeugen keine Nachricht an sich selbst. Bei versandten Ausgangsrechnungen wird erst nach Ablauf der Zahlungsfrist an die Prüfung von Zahlungseingang und Mahnung erinnert. Laufende Rechnungen behalten ihre signierte Prozessversion.' },
    { question: 'Warum kann ich den nächsten Schritt nicht ausführen?', answer: 'Die Rechnung zeigt den Grund an. Möglicherweise fehlt eine Zuständigkeit, Sie haben selbst bereits die Budgetfreigabe oder Erstprüfung bestätigt oder ein Versand ist noch nicht geklärt. Für die zweite Freigabe muss eine andere berechtigte Person die Rechnung öffnen.' },
    { question: 'Kann ich eine bereits geprüfte Rechnung ändern?', answer: 'Nach Beginn der Freigabe sind Rechnungsdaten, Positionen und Belege gesperrt. Für eine Korrektur muss der alte Vorgang nachvollziehbar beendet und ein neuer Beleg angelegt werden. So beziehen sich alle Freigaben auf dieselbe Rechnung.' },
    { question: 'Was bedeutet „Die Rechnung wurde inzwischen geändert“?', answer: 'Eine andere Person oder ein Hintergrundvorgang hat die Belegversion geändert. Laden Sie die Rechnung neu und prüfen Sie den aktuellen Stand, bevor Sie eine Aktion erneut ausführen.' },
    { question: 'Löst „als bezahlt markieren“ eine Banküberweisung aus?', answer: 'Nein. Die Aktion dokumentiert eine bereits erfolgte Zahlung. Sie setzt die notwendigen Freigaben voraus und kann nur durch die Kasse ausgeführt werden.' },
  ] },
  { title: 'Budgetplanung und Jahreswechsel', items: [
    { question: 'Wie planen wir den Haushalt gemeinsam?', answer: 'Wählen Sie in der Budgetverwaltung das Geschäftsjahr und öffnen Sie die Sammelbearbeitung. Übernehmen Sie die Vorjahreswerte oder legen Sie Budgets an. Mit Tab wechseln Sie das Feld. Mit den Pfeiltasten ↑ und ↓ bleiben Sie in derselben Spalte. In Eingabefeldern führt auch Enter zur nächsten Zeile. Die Summen oben berücksichtigen alle verbleibenden Budgets.' },
    { question: 'Wann wird die Planung wirksam?', answer: 'Änderungen bleiben zunächst in diesem Browser. „Zurücksetzen“ lädt den Serverstand. „Entwurf speichern“ sichert den gemeinsamen Entwurf für die Kasse. Erst „Speichern & freigeben“ setzt die Änderungen einschließlich Löschungen und Archivierungen um und benachrichtigt die Verantwortlichen für neue und geänderte Budgets.' },
    { question: 'Was passiert mit offenen Rechnungen am Jahreswechsel?', answer: 'Neue Rechnungen benötigen ein Budget des laufenden Jahres. Bei bereits laufenden Rechnungen darf die Kasse eine im Vorjahr erfolgte Zahlung mit ihrem tatsächlichen Datum bestätigen. Bei Zahlung im neuen Jahr erhält das entsprechende Budget die Belastung oder Einnahme. Fehlt es, wird es mit 0 € Planwert als „Aus Vorjahr“ angelegt. Bis zur Freigabe sind darauf keine neuen Vorgänge möglich.' },
    { question: 'Wie funktioniert die vorläufige Haushaltsführung?', answer: 'Admin oder Kasse können die Automatik vor dem Jahreswechsel unter Administration → Prozesse & Freigaben → Rechnungsprozesse einschalten. Eine neue Signatur ist nicht erforderlich. Vorläufige Budgets erlauben bereits Ausgangs- und Eingangsrechnungen. Jede so erfasste Eingangsrechnung braucht eine zusätzliche Vorstandsfreigabe, auch wenn der Haushalt inzwischen freigegeben wurde.' },
  ] },
  { title: 'Rechnungsprozesse und Signaturen', items: [
    { question: 'Wie ändere ich den Rechnungsprozess?', answer: 'Unter Administration → Prozesse & Freigaben → Rechnungsprozesse legen Admins einen Entwurf an. Die neun Rechnungsfälle zeigen ihre Prüfschritte als Ablauf. Beschreibungen und Rollen lassen sich bearbeiten, zusätzliche Prüfungen einfügen und verschieben. Verbindliche Freigaben, Versand und Zahlung bleiben geschützt.' },
    { question: 'Warum muss ich mich vor dem Signieren erneut anmelden?', answer: 'Die Signatur bestätigt eine konkrete gespeicherte Version durch die zuletzt bearbeitende Person. Admins können den Prozess bearbeiten, Kassiere ausschließlich seine Wertgrenzen. Dafür ist beim aktiven Anmeldedienst nochmals Passwort oder Passkey erforderlich. Eine Änderung danach macht die Bestätigung ungültig. Erst der abschließende Klick auf Signieren und aktivieren gibt den Prozess frei.' },
    { question: 'Was passiert mit bestehenden Rechnungen?', answer: 'Sie behalten ihre signierte Prozessversion. Offene Altprozesse ohne Signatur müssen zunächst durch die Administration mit einer passenden signierten Version übernommen werden. Dabei bleiben Original, Saldo und bereits dokumentierte Prüfungen erhalten. Abweichende Altprozesse werden nicht automatisch geändert.' },
  ] },
  { title: 'Lokale KI (experimentell) und Budgetzuordnung', items: [
    { question: 'Was übernimmt die lokale KI?', answer: 'Beide KI-Funktionen sind experimentell und anfangs ausgeschaltet. Die Administration kann Datenvorschläge nach der Texterkennung und eine automatische Budgetzuordnung neuer Postfachanhänge getrennt aktivieren. Bestehende genaue Zuordnungsregeln haben Vorrang. Ohne eindeutige, belegte Zuständigkeit bleibt das Dokument beim Sekretariat. Die KI ersetzt keine Prüfung, Freigabe oder Zahlung.' },
    { question: 'Wie korrigiere ich eine falsche Zuordnung?', answer: 'Budgetverantwortliche, Sekretariat und Kasse können unter „Zuordnung korrigieren“ ein anderes aktives Budget wählen oder den Vorgang ans Sekretariat zurückgeben. Eine Begründung ist erforderlich. Für bereits erfasste Eingangsrechnungen werden Reservierungen umgebucht und Freigaben neu gestartet; der bisherige Verlauf bleibt erhalten. Bezahlte und abgeschlossene Belege sind gesperrt. Eine Rückgabe ohne Budget pausiert alle Freigaben.' },
    { question: 'Warum bleibt ein Dokument ohne automatische Zuordnung?', answer: 'Möglicherweise fehlen aussagekräftige Budgetbeschreibungen, es passen mehrere Budgets oder die lokale KI ist ausgeschaltet oder ausgelastet. Auch technische Grenzen und ungültige E-Rechnungen führen zur manuellen Bearbeitung. Das Original bleibt erhalten. Gute Budgetbeschreibungen nennen konkrete Aufgaben und typische Ausgaben.' },
  ] },
  { title: 'Postausgang und Nachvollziehbarkeit', items: [
    { question: 'Wann werden Rechnungsdatum und Fälligkeit festgelegt?', answer: 'Bei der Erstellung geben Sie die Zahlungsfrist in Tagen an, normalerweise 30. Das Rechnungsdatum wird automatisch beim endgültigen Vorbereiten des Versands auf den Versandtag gesetzt; die Fälligkeit ergibt sich aus Versandtag plus Zahlungsfrist. Ein abweichendes Rechnungsdatum muss ausdrücklich bestätigt werden. Bei einem Tageswechsel vor dem Versand werden die Unterlagen erneut erstellt. Bereits versandte Rechnungen behalten ihre ursprünglichen Daten, auch in Zahlungserinnerungen.' },
    { question: 'Wie versende ich ohne angebundenes E-Mail-Konto?', answer: 'Im aktuellen Versandschritt finden Sie unter Weitere Optionen den anderweitigen Versand. Dort erzeugen und prüfen Sie die endgültigen Unterlagen und laden PDF und XML herunter. Nach der tatsächlichen Weitergabe bestätigen Sie Versandweg und Versandnotiz. Dies setzt den Prozess mit denselben Freigaberechten fort. Auch Zahlungserinnerungen können Sie als Text herunterladen und nach anderweitiger Übermittlung als versandt markieren.' },
    { question: 'Warum zeigt meine Rechnung so viele Freigabeschritte?', answer: 'Ältere signierte Abläufe enthalten separate Erstprüfung, Bestätigung und Weiterleitung. Bei mehreren Budgets kommt die Zustimmung aller betroffenen Budgets hinzu. Im aktuellen Standard folgen bei Eingängen Budgetfreigabe, gegebenenfalls Leitungsfreigabe und Zahlung durch die Kasse. Bei Ausgängen folgen auf die nötigen Freigaben Versand und Zahlungseingang. Zahlungserinnerungen und Mahnverfahren sind optionale Schritte. Unter Rechnungsprozesse können Admins den aktuellen Standard prüfen und aktivieren; vorhandene Rechnungen behalten ihren signierten Ablauf.' },
    { question: 'Wann gilt eine Nachricht als versandt?', answer: 'Nach der Freigabe wird die Nachricht zunächst zum Versand vorgemerkt. Erst wenn der Maildienst die Annahme bestätigt, wird der Versand entsprechend protokolliert. Die Annahme ist noch keine Zustellbestätigung des Empfängers.' },
    { question: 'Warum wird ein unklarer Versand nicht automatisch wiederholt?', answer: 'Bei einer unterbrochenen Verbindung kann die Nachricht bereits angenommen worden sein. Eine automatische Wiederholung könnte dieselbe Rechnung mehrfach versenden. Solche Fälle müssen anhand des Postausgangs geklärt werden.' },
    { question: 'Was passiert beim Archivieren oder Ablehnen?', answer: 'Beleg und Freigabeverlauf bleiben erhalten. Eine offene Rechnung wird durch Archivieren nicht automatisch freigegeben oder bezahlt. Das Ablehnen beendet den Vorgang nachvollziehbar.' },
  ] },
  { title: 'Meine Übersicht', items: [
    { question: 'Was erscheint unter Meine Vorgänge?', answer: 'Hier stehen die unmittelbar für Sie anstehenden Prozessschritte, nach Fälligkeit sortiert. Reiner Lesezugriff oder ein allgemeines Eingriffsrecht als übergeordnete Leitung machen eine Rechnung noch nicht zu Ihrer Aufgabe. Der Button öffnet die Rechnung; eine Freigabe oder Zahlung wird dadurch nicht ausgelöst.' },
    { question: 'Welche Zahlungseingänge sehe ich?', answer: 'Unter den Aufgaben finden Sie zur Information versandte Ausgangsrechnungen, die Sie selbst erstellt haben oder die Budgets Ihrer direkt zugeordneten Organisationseinheiten betreffen. Voraussetzung bleibt Ihr aktueller Rechnungszugriff. Bezahlte Rechnungen bleiben ab dem dokumentierten Zahlungseingang genau sieben Tage sichtbar, auch wenn sie automatisch archiviert wurden. Eine spätere Änderung verlängert diese Frist nicht.' },
    { question: 'Was zeigt der Vereinsüberblick?', answer: 'Verantwortliche Leitungspersonen sehen die offenen Vorgänge ihres Leitungsbereichs, die Kasse den gesamten finanziellen Zugriffsbereich. Ein Klick auf ein Referat öffnet dessen Vorgänge. Diese Übersicht ist von Ihren eigenen Aufgaben getrennt. Eine Ausgangsrechnung wird nicht vor Ablauf der Zahlungsfrist zur Mahnaufgabe.' },
  ] },
  { title: 'Zugriff und Organisation', items: [
    { question: 'Wie wechsle ich innerhalb eines Themas die Seite?', answer: 'Öffnen Sie zum Beispiel Verein → Budgets und wählen Sie eine Kachel. Über die Reiter wechseln Sie direkt zur nächsten Seite. Das Symbol links neben den Reitern öffnet wieder die Kacheln. Wenn Sie nur für eine Seite berechtigt sind, gelangen Sie direkt dorthin. Ihre bisherigen Lesezeichen funktionieren weiterhin.' },
    { question: 'Warum sehe ich bestimmte Menüpunkte nicht?', answer: 'Menü, Startseite und Datenzugriffe richten sich nach Ihren aktuellen Berechtigungen. Mitglieder sehen ihre zugeordneten Einheiten; Verantwortliche zusätzlich die untergeordneten Einheiten. Die Kasse und das Sekretariat haben einen vereinsweiten Rechnungszugriff.' },
    { question: 'Was unterscheidet Organisationsansicht und Bearbeitung?', answer: 'Die Rolle Organisationsleser erlaubt das Lesen der Struktur. Organisationsbearbeiter dürfen die Struktur zusätzlich pflegen. Diese Rollen erteilen für sich allein keinen Zugriff auf Rechnungen oder Budgets. Benutzerzuordnungen und Verantwortlichkeiten können nur mit der gesonderten Administrationsberechtigung vergeben werden.' },
    { question: 'Wie ändere ich meine Anmeldedaten?', answer: 'Anmeldung, Kennwort und zusätzliche Anmeldeverfahren werden beim eingerichteten Identitätsanbieter verwaltet. Wenden Sie sich bei Änderungen oder fehlenden Berechtigungen an Ihre Administration.' },
  ] },
];
</script>
<style scoped>
.app-version{display:grid;gap:3px;color:var(--muted);font-size:13px;line-height:1.6;text-align:right;overflow-wrap:anywhere}
.app-version a{color:var(--accent-text);font-weight:600;text-decoration:underline;text-underline-offset:3px}
@media(max-width:767px){.app-version{text-align:left}}
.help-section{padding:24px 28px;margin-bottom:20px}.help-section h2{margin-bottom:16px}.help-section details+details{border-top:1px solid var(--line)}.help-section summary{padding:17px 0;font-size:13px;font-weight:600;line-height:1.6}.help-section details>p{font-size:13px;line-height:1.85;color:var(--muted);margin:0 0 22px;max-width:750px}
@media(max-width:600px){.help-section{padding:20px}}
</style>
