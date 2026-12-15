# PDF-Briefpapier für Rechnungen

Unter **Administration → Rechnungsausstellung → PDF-Briefpapier** (`/administration/briefpapier`) verwalten Admin und Kassier ein vereinsweites Briefpapier. Die vorhandenen Rechnungsvorlagen für Leistungen und Positionen bleiben davon unabhängig.

## Einrichtung

1. Ein PDF mit einer oder zwei A4-Seiten im Hochformat hochladen: Seite 1 für die erste Rechnungsseite, Seite 2 für Folgeseiten. Bei einseitigen PDFs bleibt der Hintergrund der Folgeseiten weiß. Maximal 10 MiB; verschlüsselte PDFs, interaktive Formulare, aktive Aktionen, Anhänge, Drehungen und andere Seitengrößen sind ausgeschlossen.
2. Zwischen **Erste Seite** und **Folgeseiten** wechseln. Der blaue Bereich nimmt den laufenden Rechnungsinhalt auf. Unter **Bereich auswählen → Rechnungsbereich → Schriftart im Rechnungsbereich** stehen Arial und die drei DejaVu-Familien zur Verfügung. Diese Auswahl gilt gemeinsam für Überschrift, Rechnungsangaben, Positionstabelle, Summen und weiteren Rechnungsinhalt auf der ersten Seite und allen Folgeseiten. Freie Textfelder behalten ihre eigenen Schriften. Bereiche lassen sich verschieben, am unteren rechten Griff vergrößern oder über Millimeterwerte ändern. Pfeiltasten verschieben um 1 mm, Umschalt + Pfeiltasten ändern die Größe. Ursprung: oben links. Ein Rechnungsbereich muss mindestens 120 × 120 mm groß sein; keine Fläche darf die Seite verlassen.
3. Grüne Textfelder mit Text und Platzhaltern positionieren. Verfügbar: Absenderzeile, Empfängeranschrift, Organisation, Anschrift, Kontakt, Kontoverbindung, Steuerdaten, Rechnungsnummer, Datum, Fälligkeit, aktuelle Seite und Gesamtseitenzahl. Beispiel: `Seite {{seite}} / {{seiten}}`. Unbekannte Platzhalter und Überschneidungen von Textfeldern oder dem Rechnungsbereich werden abgelehnt. Zu lange Inhalte werden nicht abgeschnitten: Bei Überlauf muss das Feld vergrößert oder die Schrift verkleinert werden.
   Textstellen lassen sich im Editor markieren und **fett**, *kursiv* oder unterstrichen setzen sowie mit **Arial**, DejaVu Sans, DejaVu Serif oder DejaVu Sans Mono und einer Größe von **6 bis 18 pt** formatieren. Auch kombinierte Schriftschnitte und unterschiedliche Größen innerhalb eines Feldes sind möglich. Ohne Auswahl gilt die Formatierung für neu eingegebenen Text. „Normal“ setzt die Auswahl auf den Feldstandard zurück; Rückgängig/Wiederholen erhält die Bearbeitungsschritte. Unter **Feldstandard** stehen Schriftart und Größe für unformatierten Text. Links-/Mittel-/Rechtsausrichtung und Zeilenabstand gelten für das gesamte Textfeld; die größte verwendete Schriftgröße bestimmt die Zeilenhöhe. Platzhalter werden an der aktuellen Textposition eingefügt. Möglichst den ganzen Platzhalter markieren; wird er über mehrere Formatierungen verteilt, gilt beim Ersetzen die Formatierung seines ersten Zeichens.
4. Aufgedruckte Beispieltexte mit orange markierten **Bereinigungsflächen** entfernen. Diese löschen nur den Hintergrund. Das vorgegebene Layout ist für DRK-Briefpapier mit Randspalte ausgelegt. Alte Namen, Kontodaten, Seitenzahlen, Datumsangaben und Beispieltexte müssen vor Aktivierung kontrolliert werden.
5. **Musterrechnung prüfen** erzeugt eine mehrseitige Probe mit fiktiven Positionen und einer fiktiven Empfängeranschrift sowie den aktuellen Rechnungsstellerdaten. Alle Seiten kontrollieren, Sichtprüfung bestätigen und **Diese Vorlage aktivieren** wählen. Es wird keine Rechnung gebucht, keine Nummer reserviert und nichts versandt.

Die Platzhalter werden im Editor definiert. Wörter im hochgeladenen PDF werden nicht automatisch ersetzt: PDF-Texte können aus einzelnen Zeichen und Schriftfragmenten bestehen. Festes Briefpapier und positionierte Datenfelder vermeiden diese Fehlerquelle.

## Darstellung und Sicherheit

Die Rechnung beginnt mit der schwarzen, fetten Betreffzeile **Rechnung [Nummer]** in 11 pt. Korrekturbelege zeigen **Stornorechnung [Nummer]**, **Teilgutschrift [Nummer]** oder **Gutschrift [Nummer]** in 16 pt, gefolgt von Nummer und Datum der Originalrechnung, soweit vorhanden. Der Gesamtbetrag ist als Storno- oder Gutschriftsbetrag beschriftet. Das gilt auf Briefpapier und im neutralen Layout.

Eine in der Rechnung oder Rechnungsvorlage hinterlegte **Anrede und Einleitung**
steht nach diesem zusätzlichen Betreff und vor der Positionstabelle im
Rechnungsbereich. Absätze bleiben erhalten; längere Texte fließen auf Folgeseiten
weiter. Dafür ist kein zusätzliches Freitextfeld auf dem Briefpapier erforderlich.
Der Inhalt wird auch als Rechnungstext in die XML übernommen; Einzelheiten stehen
unter [Dokumentverarbeitung](DOKUMENTVERARBEITUNG.md#anrede-einleitung-und-rechnungstexte).

Tabellen laufen automatisch durch die Seitenbereiche und wiederholen die Spaltenüberschrift. Die Seitentypen dürfen unterschiedliche Positionen und Höhen haben. Die Tabellenbreite entspricht dem schmaleren Bereich, damit Spalten bei Umbrüchen stabil bleiben. Lange Positionen können über Seiten laufen. Maximal 50 Seiten werden erzeugt.

Fehlen die Platzhalter für Absendername/-anschrift oder Empfängeranschrift, erscheinen diese Angaben im laufenden Rechnungstext. Pflichtangaben und Beträge stammen weiterhin vom Rechnungsgenerator. Aufgedruckte, veraltete Kontoverbindungen müssen bereinigt werden; dynamische Kontodaten stammen aus der Rechnung.

## Technische Verarbeitung

Der isolierte Dokumentdienst rastert das Briefpapier mit 200 dpi. PDF-Objekte, Links, Formulare und Metadaten werden nicht übernommen. Neue Rechnungsdaten werden als durchsuchbarer Text mit eingebetteter Schrift eingefügt. Bereinigungen entfernen die betreffenden Bildpixel **vor** dem Einbetten; der überdeckte Originaltext ist daher nicht als verborgene Ebene oder extrahierbares Bild im Rechnungs-PDF enthalten. Der Dienst besitzt keine Datenbank-/Provider-Zugangsdaten und keinen Internetzugang; bestehende Prozess-, Speicher-, Zeit- und Dateigrößenlimits gelten weiter.

Formatierungen werden als begrenzte Textabschnitte mit `bold`, `italic`, `underline`, optionalem `font_family` und `font_size` gespeichert, niemals als HTML. Schriftfamilien sind auf `arial`, `sans`, `serif`, `mono` begrenzt; Größen müssen Zahlen zwischen 6 und 18 sein. Höchstens 1.800 Zeichen und 256 Abschnitte pro Textfeld; beliebige Attribute, URLs, Schriftdateien und HTML werden nicht ausgeführt. Formatierter und unformatierter Text müssen exakt übereinstimmen. Platzhalterwerte werden vor der PDF-Ausgabe immer maskiert, auch bei enthaltenen HTML-Zeichen. Der Editor verwendet Tiptap 3.32.0 (MIT), beschränkt auf Text, Absätze, Zeilenumbrüche und diese Formatierungen. Der Dokumentdienst bettet alle vier Familien regulär, fett, kursiv und fett-kursiv ein; fehlende Zeichen oder Textüberlauf verhindern die Ausgabe.

DejaVu stammt aus den Debian-Paketen `fonts-dejavu-core` und `fonts-dejavu-extra`. Der Editor liefert dieselben DejaVu-Dateien lokal mit; die Lizenz steht unter `/fonts/dejavu/LICENSE.txt`. Es werden keine externen Webfonts geladen.

**Arial im Betrieb:** Beim Bau des Dokumentdiensts wird das originale Microsoft-Corefonts-Paket `arial32.exe` über HTTPS geladen und vor dem Entpacken gegen die fest hinterlegte SHA-256-Summe `85297a4d146e9c87ac6f74822734bdee5f4b2a722d7eaa584b7f2cbf76f478f6` geprüft. Nur die vier festen Arial-Dateien werden für die PDF-Ausgabe registriert. Originalpaket einschließlich Lizenz bleibt unter `/usr/local/share/licenses/corefonts/arial32.exe` erhalten; der Laufzeitdienst benötigt weiterhin keinen Internetzugang. Die Installation erfolgt beim eigenen Image-Build, Schriftdateien werden nicht im Quellrepository veröffentlicht. Für Weitergabe fertiger Images gelten die [Corefonts-Lizenz](https://corefonts.sourceforge.net/eula.htm) und die [ursprünglichen Distributionsbedingungen](https://corefonts.sourceforge.net/faq8.htm), insbesondere die Vorgabe, Fonts nur im unveränderten Originalpaket weiterzugeben. Images mit installierten Fonts daher für die eigene Installation bauen und nicht als allgemeines Distributionspaket veröffentlichen.

Der Browser nutzt für Arial die bereits auf dem Gerät installierte Schrift, ohne Arial-Dateien als Webfont auszuliefern. Fehlt sie dort, zeigt der Editor einen Hinweis zur Ersatzdarstellung. Die PDF-Vorschau und Rechnungsdatei enthalten stets die echte Arial-Schrift aus dem Dokumentdienst. Bestehende Vorlagen behalten ihren bisherigen Schriftstandard; Arial wird ausdrücklich im betreffenden Feld oder Textabschnitt gewählt.

Die Lizenzhinweise für den Editor und seine zusätzlich eingebundenen Abhängigkeiten werden unter `frontend/public/licenses/editor.txt` mit ausgeliefert (in der App unter `/licenses/editor.txt`).

ZUGFeRD durchläuft weiterhin die unabhängige XML- und PDF/A-Prüfung. XRechnung bleibt XML mit separater PDF-Ansicht. Die Layoutvorschau ersetzt keine Prüfung der E-Rechnungskonformität.

## Versionierung und Betrieb

- Entwurf und aktive Vorlage sind getrennt. Aktivierung erfordert eine erfolgreiche Vorschau der aktuellen Entwurfsversion. Jede Änderung hebt diesen Prüfstand auf.
- `issuer.manage` (Admin/Kassier) schützt auch die Bilder. Nach längerer Verarbeitung werden Berechtigung und Version erneut geprüft.
- PostgreSQL speichert Layout/Metadaten als JSONB und Hintergrundbilder als `bytea`, getrennt für Entwurf und aktive Vorlage. Originale Upload-PDFs werden nicht gespeichert; die Quelldatei separat aufbewahren.
- Aktivierung erhöht die Vereinskonfigurationsversion. Währenddessen erzeugte Rechnungen können nicht mit veralteter Konfiguration gespeichert werden; der Erfassende muss neu laden und erneut prüfen.
- Gespeicherte Rechnungen behalten ihre PDF-/XML-Dateien. Artefaktmetadaten enthalten Name, Version und Quellhash des Briefpapiers. Änderungen und Aktivierungen werden protokolliert.
- **Neutrales Layout verwenden** deaktiviert das Briefpapier für neue bzw. neu erzeugte Rechnungen. Der Entwurf bleibt erhalten.
- Vereinsspezifische Briefpapiervorlagen und Prüfausgaben gehören nicht in das Repository. Adressen, Namen und Bankdaten werden in der eigenen Installation hinterlegt.

Wenn du die Formatierung einer aktiven Vorlage änderst, entsteht zunächst ein Entwurf. Prüfe die Vorschau mit einer mehrseitigen Musterrechnung, bevor du die neue Version aktivierst.
