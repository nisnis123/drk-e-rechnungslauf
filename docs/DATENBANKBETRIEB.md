# Datenbanktests und Migrationen

Diese Befehle gelten ausschließlich für die [lokale Entwicklung](ENTWICKLUNG.md). Auf dem Server gelten die [Betriebsbefehle](BETRIEB.md).

## PostgreSQL

Die App migriert beim Start mit Alembic unter einer Datenbanksperre. Lege für Schemaänderungen eine neue Revision in `backend/alembic/versions/` an. Prüfe sowohl eine leere Datenbank als auch ein Upgrade mit vorhandenem Testbestand. Alte Migrationen und gespeicherte Freigaben bleiben erhalten.

```sh
./scripts/local.sh up -d --build --wait postgres
./scripts/local.sh build backend
python3 scripts/test_postgres_integrity.py
python3 scripts/backup_postgres.py
```

Um die Wiederherstellung zu prüfen, ersetze `ORDNER` im folgenden Befehl durch die Kennung, die das Sicherungsskript ausgegeben hat.

```sh
python3 scripts/test_postgres_integrity.py --backup .local/backups/ORDNER/postgres.dump
```

Das Skript verwendet temporäre `drk_test_*`-Datenbanken und prüft unter anderem Schema, parallele Buchungen und Rollback. Die Sicherung enthält die lokale App-Datenbank und private Konfiguration. Das lokale Keycloak-Volume sicherst du separat, während der Dienst angehalten ist. Bewahre auch den `CONFIG_ENCRYPTION_KEY` auf.

## Bestehende MySQL-Demodaten übernehmen

Der folgende Ablauf gilt für eine vorhandene lokale MySQL-Datenbank auf Revision `0006_invoice_documents` oder `0007_postgresql`. Du brauchst dafür eine separate, geprüfte Sicherung sowie eine leere PostgreSQL-Zieldatenbank. Während der Übertragung dürfen keine weiteren Programme schreiben.

```sh
python3 scripts/bootstrap_local.py
./scripts/local.sh --profile legacy-mysql up -d --build --wait db postgres
./scripts/local.sh build backend mail-worker inbox-worker notification-worker retention-worker frontend
python3 scripts/test_postgres_transfer.py
python3 scripts/migrate_local_postgres.py
```

Prüfe Vergleichsbericht, Migrationen und Stichproben vor der weiteren Nutzung. Behalte Quellvolume und Sicherung. Ein Rückwechsel nach neuen Schreibvorgängen würde Änderungen verlieren. Kläre deshalb bei Fehlern zunächst die Ursache und ermittle den letzten konsistenten Stand. Ein Schema-Downgrade ersetzt keine geprüfte Wiederherstellung.
