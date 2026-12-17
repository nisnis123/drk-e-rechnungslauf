# Drittbestandteile und Kennzeichen

Die Projektlizenz betrifft nur Bestandteile, deren Rechteinhaber sie unter dieser Lizenz bereitstellen. Sie ersetzt keine Lizenzen von Abhängigkeiten und erteilt keine Rechte an DRK-Kennzeichen. Rechtlich erforderliche Namen in Drittanbieter-Lizenztexten sind keine internen Projektverweise und müssen erhalten bleiben.

## Mitgelieferte Schriften und Grafiken

| Bestandteil | Herkunft und Hinweise |
| --- | --- |
| Merriweather-Schriften | SIL Open Font License 1.1, vollständiger Text und Urheberhinweise in `frontend/public/fonts/OFL.txt` |
| DejaVu Sans, Serif und Sans Mono | Unveränderte TrueType-Dateien aus den Debian-Paketen `fonts-dejavu-core` und `fonts-dejavu-extra`; Bitstream-Vera-Lizenz und DejaVu-Hinweise in `frontend/public/fonts/dejavu/LICENSE.txt`. |
| Arial (Microsoft Core Fonts) | Nicht im Quellarchiv enthalten. Der Dokumentdienst installiert beim eigenen Image-Build das per SHA-256 geprüfte Originalpaket `arial32.exe`; das vollständige Paket einschließlich EULA bleibt im Image erhalten. Der Browser verwendet lokal installiertes Arial. Bezugsquelle, Lizenz- und Weitergabehinweise stehen in [PDF-Briefpapier](docs/PDF-BRIEFPAPIER.md). |
| Tiptap-Editor | Vorhandener Lizenzhinweis in `frontend/public/licenses/editor.txt`; Abhängigkeiten in `frontend/package-lock.json` |
| DRK-Logos | `frontend/public/branding/drk-light.png` und `drk-dark.png`; Die Rechte an den DRK-Logos verbleiben ausschließlich beim DRK. Die Logos stehen nicht unter der Softwarelizenz. Ihre Nutzung setzt eine eigene Berechtigung voraus und muss den DRK-Vorgaben entsprechen. |
| Standard-Anmeldehintergrund | Synthetisch erzeugtes Motiv in `frontend/public/branding/login-default.png`; kein tatsächlicher Standort und keine echten Personen. |
| Rechnungssymbol und Anwendungssymbole | Grafiken des Projekts in `frontend/public/branding/rechnung.svg` und den zugehörigen Symboldateien; die erforderlichen Veröffentlichungsrechte liegen vor. |

## Software, Container, Modelle und Validierungsregeln

Die aufgelösten Node-Abhängigkeiten stehen in `frontend/package-lock.json`, Python-Abhängigkeiten in `backend/requirements.lock.txt` und `ocr-service/ocrmypdf/requirements.lock.txt`. Go-Abhängigkeiten für den angepassten Ollama-Build stehen in `infra/ollama/go.mod` und `go.sum`. Die Dockerfiles nennen die übrigen System- und Laufzeitbestandteile. Diese Dateien sind Inventare, keine vollständige rechtliche Bewertung aller transitiven Lizenzen.

Unter `frontend/vendor/rollup-node-resolve` liegt eine lokale Anpassung von @rollup/plugin-node-resolve 16.0.3. Sie ersetzt deepmerge beim Kopieren der festen Standardoptionen durch `structuredClone`. Herkunft, Reproduktion und Rückkehr zur unveränderten Abhängigkeit beschreibt die [Dokumentation](frontend/vendor/rollup-node-resolve/README.md); die ursprüngliche MIT-Lizenz mit Urheberhinweisen bleibt in [LICENSE](frontend/vendor/rollup-node-resolve/LICENSE) erhalten.

Die Dokumentverarbeitung verwendet unter anderem OCRmyPDF, Tesseract, Ghostscript, Poppler, pikepdf, KoSIT, Mustang und veraPDF. Die Lizenzhinweise des Debian-Quellpakets Poppler liegen im Image unter `/usr/share/doc/poppler-utils-offline/copyright`. Bezugsquellen und Versionen der Validatoren stehen in `ocr-service/validation/manifest.json`, Quellen der externen Testdateien in `ocr-service/validation/fixtures.json`. Externe Testdateien werden nicht als eigene Werke neu lizenziert. Modelle werden gesondert heruntergeladen und sind nicht Bestandteil des Quellarchivs.

Die lokale Testumgebung verwendet [Mailpit](https://github.com/axllent/mailpit) und [Caddy](https://github.com/caddyserver/caddy). Die Go-Moduldateien und Lizenzhinweise des angepassten Caddy-Builds liegen im Proxy-Image unter `/usr/share/licenses/caddy/`.

Der [Einheitenkatalog](backend/core/invoice_units_de.json) verwendet die Codes aus `Unit.gc` der [EN-16931-Codelisten, Version 18.0 vom 15.11.2026](https://ec.europa.eu/digital-building-blocks/sites/spaces/DIGITAL/pages/467108974/Registry%2Bof%2Bsupporting%2Bartefacts%2Bto%2Bimplement%2BEN16931). Die deutschen Bezeichnungen und Kategorien sind projektspezifisch. Die PDF-Kürzel verwenden, wo vorhanden, gebräuchliche Einheitenzeichen nach [UN/ECE Recommendation 20](https://unece.org/trade/documents/2021/06/uncefact-rec20); die übrigen Kurzformen gehören zum deutschen Katalog.

Diese Übersicht ergänzt die jeweiligen Lizenztexte und die erforderlichen Urheberhinweise; sie ersetzt sie nicht.
