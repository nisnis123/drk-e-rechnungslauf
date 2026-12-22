# GitHub-Releases

Der Workflow in `.github/workflows/release.yml` prüft Pull Requests und Pushes auf `main` und `master`. Nur ein erfolgreicher Lauf auf dem aktuellen Standardbranch eines öffentlichen Repos darf veröffentlichen. Ein manueller Lauf ist unter **Actions → Prüfen und Release bauen → Run workflow** möglich.

## Einmal einrichten

1. Verwende `main` oder `master` als Standardbranch. Aktiviere GitHub Actions und erlaube die im Workflow verwendeten offiziellen Actions. Ihre Versionen sind über Commit-IDs festgelegt.
2. Nur der Release-Job benötigt `contents: write` für Tags und Releases. Der Prüfjob hat Lesezugriff. Schütze den Standardbranch, Workflow-Änderungen und Release-Tags vor unbefugten Änderungen. Ein zusätzliches persönliches Token ist nicht erforderlich.
3. Aktiviere unter **Settings → Advanced Security** die vertraulichen Sicherheitsmeldungen und prüfe den [Meldeweg](../SECURITY.md). Unter **Settings → General → Releases** schützt **Enable release immutability** die Dateien und Tags künftiger Releases vor nachträglichen Änderungen.
4. Prüfe nach dem ersten Lauf das [neueste Release](https://github.com/nisnis123/drk-e-rechnungslauf/releases/latest), beide Prüfsummen und die Erstinstallation auf einem getrennten Server. Teste beim nächsten Release auch das Update.

## Was veröffentlicht wird

Vor dem Paketbau prüft der Workflow den Quellstand mit dem Veröffentlichungsskript und Gitleaks. Zusätzlich laufen die Paket-, Backend- und Frontendtests sowie Lint, Typprüfung, Build und die Sicherheitsprüfungen der Abhängigkeiten. Schlägt eine dieser Prüfungen fehl, etwa weil ein Prüfdienst nicht erreichbar ist, bleibt die Veröffentlichung gesperrt. Die auf dem Server gebauten Container-Images müssen separat geprüft werden.

Für [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) in Pillow 13.0.0 gibt es eine vorübergehende Ausnahme. Backend und Dokumentdienst benötigen Pillow für Bilder und PDF-Verarbeitung. Beim Installieren entfernen beide Images und die CI das ungenutzte Modul `PIL.ImageMath` samt nativer Erweiterung und prüfen, dass beide nicht mehr importierbar sind. Eine reine Installation aus den Lockdateien enthält diese Schutzmaßnahme nicht.

Die Paketprüfung in `scripts/audit_dependencies.py` meldet den Befund als Warnung, solange er der einzige ist und `pip-audit` keine korrigierte Version nennt. Sobald ein Fix gemeldet wird, bleibt die Freigabe bis zum Update gesperrt. Dann beide Lockdateien und die Mindestversion im Backend aktualisieren, die Ausnahme und [den Eingriff beim Imagebau](../backend/omit_imagemath.py) samt Aufrufen und zugehörigen Tests entfernen und beide Images erneut prüfen.

Der Tag `vJJJJ.MM.TT-<12 Zeichen der Commit-ID>` verweist auf den geprüften Commit. Das [GitHub-Release](https://cli.github.com/manual/gh_release_create) enthält `rechnungen.zip`, `rechnungen-source.zip`, je eine `.sha256`-Datei und `release.json` mit Version, Quellcommit, Größen und Hashes. Die von GitHub automatisch angebotenen Quellarchive sind keine Installer. Es gibt keinen Paket-Commit im Hauptbranch.

Der Installer übernimmt `GITHUB_REPOSITORY` beim Build. `rechnungen update` lädt das [neueste stabile Release](https://docs.github.com/en/rest/releases/releases#get-the-latest-release) dieser Quelle. Dafür müssen das Repository und die Release-Dateien öffentlich über HTTPS erreichbar sein. Wenn du einen Fork betreibst, passe auch die Links und Downloadbefehle in README, SECURITY und den Handbüchern an.

Unter **Hilfe & Abläufe** führt der Link bei der Versionsnummer zu `rechnungen-source.zip` des installierten Releases. Prüfe nach der Installation, ob die Versionsnummer mit dem Tag und die Prüfsumme des Downloads mit `rechnungen-source.zip.sha256` übereinstimmen. Bei Entwicklungsständen, abweichenden Versionsformaten und Paketen ohne Repository entfällt der Link. Wer eine geänderte Fassung betreibt oder weitergibt, muss den passenden Quellcode gemäß [Abschnitt 3 der Lizenz](../LICENSE.md#3-veröffentlichung-von-weiterentwicklungen) zugänglich machen.

## Lokal nachbauen

Für den lokalen Paketbau brauchst du Python ab 3.11 und einen Git-Arbeitsbaum ohne ausstehende Änderungen. Ersetze bei einem eigenen Fork den Repository-Namen durch den deines Projekts.

```sh
python3 scripts/build_release.py --repository nisnis123/drk-e-rechnungslauf
cd dist/release
sha256sum -c rechnungen.zip.sha256
sha256sum -c rechnungen-source.zip.sha256
sh rechnungen.zip check
```

Mit `--allow-dirty` erzeugst du ein Entwicklungspaket. Der automatische Update-Lauf ist bei Entwicklungspaketen auch dann gesperrt, wenn du `--repository` angibst.

Falls der Upload abbricht, prüfe vor dem nächsten Lauf, ob auf GitHub ein unvollständiger Entwurf zurückgeblieben ist. Bereits veröffentlichte Versionen sollten unverändert bleiben. Veröffentliche Korrekturen mit einem neuen Commit.
