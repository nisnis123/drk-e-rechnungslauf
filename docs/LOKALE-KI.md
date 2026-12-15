# Lokale KI (experimentell)

**Sowohl das Auslesen von Rechnungsdaten als auch die automatische Budgetzuordnung sind experimentell.** Beide Funktionen sind bei der Installation ausgeschaltet. Wenn ihr sie ausprobieren möchtet, testet zunächst mit erfundenen Belegen, ob das Modell für eure Formulare und Budgets brauchbare Ergebnisse liefert.

## Modell einrichten

1. Wähle je nach verfügbarem Arbeitsspeicher eine Modellgröße und folge der [Installationsanleitung](INSTALLATION.md#lokale-ki-experimentell). Nur der Installationsdienst lädt das Modell herunter. Die Rechnungsdaten verarbeitet Ollama anschließend im internen Dokumentnetz.
2. Unter **Administration → System & Datenschutz → Lokale KI (experimentell)** kannst du das Modell mit Beispieldaten testen. Nach einem erfolgreichen Test hast du 24 Stunden Zeit, die gewünschten Funktionen einzeln zu aktivieren und zu speichern. Sie bleiben danach aktiv, bis du sie ausschaltest. Ein Modellwechsel erfordert einen neuen Test.
3. Vergleiche die Vorschläge immer mit dem Original und prüfe insbesondere die Zahlungsdaten und das zugeordnete Budget. Bei einem Ausfall kannst du die Rechnung wie gewohnt von Hand erfassen. Bereits gespeicherte Zuordnungen bleiben auch nach dem Abschalten erhalten.

## Erfassung und Budgetzuordnung

**Text erkennen** ermittelt Vorschläge aus einem hochgeladenen PDF. Erst die ausdrückliche Übernahme füllt leere Felder. Bereits erfasste Angaben und geprüfte XML-Kerndaten bleiben erhalten. Die Anwendung prüft vorgeschlagene IBANs gegen Originaltext, Format und Prüfsumme. Kontrolliere Kontoinhaber und Forderung unabhängig davon.

Beim [Postfachimport](POSTFACH.md#rechnungen-automatisch-einem-budget-zuordnen) haben Regeln für Bestellnummer oder Käuferreferenz Vorrang. Passen Regeln für unterschiedliche Budgets, entscheidet das Sekretariat. Nur ohne Regeltreffer kann das Modell anhand von Dokumenttext, Budgetnamen, Beschreibungen und Organisationen vorsortieren. Verwende eindeutige Beschreibungen. Bei mehr als 40 aktiven Budgets, fehlendem Textbeleg, widersprüchlichen Angaben oder zu großem Kontext übernimmt das Sekretariat. Die Zuordnung ist keine Freigabe und bucht kein Geld.

## Zuordnung korrigieren

Budgetverantwortliche, Sekretariat und Kasse können die **Zuordnung korrigieren**. Wähle vor der Erfassung im Posteingang das Zielbudget oder das Sekretariat und begründe die Änderung. Nach der Erfassung erfolgt die Änderung an der offenen Eingangsrechnung. Dabei wechselt die Reservierung und die Freigabe beginnt erneut. Bei einer Rückgabe ans Sekretariat wird die Reservierung aufgehoben. Abgeschlossene Belege bleiben ausgeschlossen.

## Entwicklung

Für die lokale Demo installierst du das Modell mit `./scripts/install_local_llm.sh`. Nach einem Neustart bindest du es mit `./scripts/local.sh --profile llm up -d` wieder ein. Die Tests `python -m app.evaluate_local_ai` und `python -m app.verify_local_iban` laufen im Backend der Demo mit aktivem KI-Profil und verwenden synthetische Daten.

Antwortschema und Eingabegrenzen stehen in `backend/core/ai_contract.py`. Modellausgaben und Belegtexte bleiben unvertrauenswürdig. Das Modell hat keinen Werkzeugzugriff. Teste Änderungen an Modell und [CPU-Laufzeit](../infra/ollama/README.md) erneut. Beachte die [Drittanbieterhinweise](../THIRD-PARTY-NOTICES.md).
