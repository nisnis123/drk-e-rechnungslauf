# Datenhaltung mit PostgreSQL

Die Anwendung speichert Geschäftsdaten, variable Dokumentinformationen und Originaldateien gemeinsam in PostgreSQL 18. Die genaue Version ist im Dockerfile festgelegt. Die fachlichen Prüfungen und die Kontrolle der Zugriffsrechte übernimmt die Anwendung.

| Daten | Speicherung | Grund |
| --- | --- | --- |
| Rechnungsbeträge, Positionen, Budgets, Buchungsjournal | Relationale Tabellen, `NUMERIC(18,2)` | Exakte Beträge, Beziehungen und gemeinsame Transaktionen |
| Freigaben, Benutzer, Organisationsstruktur, SSO/SCIM, Versandaufträge | Relationale Tabellen mit Fremdschlüsseln und eindeutigen Schlüsseln | Berechtigungen und Zustandsänderungen müssen konsistent bleiben |
| Validierungsberichte, kanonische Dokumentdaten, Importmetadaten, Konfiguration | PostgreSQL `JSONB` | Unterschiedliche Dokumentprofile ohne Aufspaltung auf mehrere Datenbanken |
| Original-PDF, XML, MIME-Nachrichten und versandfertige Anhänge | `bytea`, SHA-256-Nachweise | Bytegenauer Erhalt; keine Konvertierung der Originale in JSON |

Die Tabellen und [JSONB-Felder](https://www.postgresql.org/docs/18/datatype-json.html) gehören zur selben Transaktion. Scheitert zum Beispiel eine Budgetbuchung, wird auch die Erfassung des zugehörigen Belegs zurückgerollt. Da JSONB die ursprüngliche Formatierung und die Reihenfolge der Schlüssel verändern kann, speichert die App Originale separat als Binärdaten. Für Geldbeträge in JSON verwendet sie Dezimalzeichenketten.

## Konsistenz und Migrationen

Die Anwendung normalisiert Zeitangaben mit Offset vor dem Speichern auf UTC und verwendet intern `timestamp without time zone`. Bei der Zuordnung von OIDC-Identitäten muss die Kennung einschließlich Großschreibung und nachgestellter Leerzeichen exakt übereinstimmen. Dafür verwendet PostgreSQL die Kollation `C`.

Die Anwendungsrolle besitzt das Schema, damit Alembic es beim Start aktualisieren kann. Sie benötigt keine Superuser-Rechte. Eine datenbankweite Advisory-Sperre verhindert, dass mehrere Instanzen gleichzeitig migrieren. Für konkurrierende Finanz- und Postfachvorgänge ergänzen Zeilensperren und Versionsprüfungen das [Isolationsniveau](https://www.postgresql.org/docs/18/transaction-iso.html) `READ COMMITTED`.

Die [PostgreSQL-Tests](DATENBANKBETRIEB.md) prüfen unter anderem parallele Buchungen und die Wiederherstellung aus einer Sicherung. Diese Eigenschaften lassen sich mit den SQLite-Tests allein nicht überprüfen.
