# Erscheinungsbild und Anmeldung

Unter **Administration → System & Datenschutz → Erscheinungsbild** verwalten Admins den Vereinsnamen, die Akzentfarbe, Logos für helle und dunkle Flächen und das Hintergrundbild. Vereinsname und Bilder sind bereits vor der Anmeldung öffentlich sichtbar.

1. Trage den Organisationsnamen mit bis zu drei Zeilen ein. DRK-Branding ist anfangs ausgeschaltet. Nur berechtigte Gliederungen dürfen es aktivieren. Andere Vereine verwenden eigene Kennzeichen, auch auf dem [Briefpapier](PDF-BRIEFPAPIER.md).
2. Lade JPEG, PNG oder WebP mit den erforderlichen Rechten hoch. Bilder werden **sofort gespeichert**. Das System entfernt Metadaten, verkleinert die Dateien bei Bedarf und speichert sie als WebP in PostgreSQL.
3. Prüfe beide Vorschauen. Für die Anmeldeseite stehen **Hell**, **Dunkel** und **Wie das Gerät** zur Wahl. Übernimm Schalter, Namen und Farbe mit **Branding speichern**.
4. Übertrage das Design bei Bedarf getrennt nach [Keycloak](KEYCLOAK.md#vereinsdesign). Das exportierte Design ändert sich erst beim nächsten Austausch der Datei.

| Bild | Mindestmaße | Gespeicherte Obergrenze |
| --- | --- | --- |
| Hintergrund | 320 × 180 Pixel oder Hochformat | 2.560 Pixel längste Seite, 3.686.400 Pixel insgesamt, 1 MiB |
| Logo | 8 Pixel je Seite | 1.024 × 512 Pixel, 512 KiB, Transparenz bleibt erhalten |

Originale dürfen höchstens 32 MiB, 64 Millionen Pixel und 20.000 Pixel je Kante haben. Animationen und SVG-Uploads werden abgewiesen. **Standard wiederherstellen** entfernt den eigenen Hintergrund. Das mitgelieferte Motiv ist künstlich erzeugt. [Quellen und Rechte](../THIRD-PARTY-NOTICES.md).
