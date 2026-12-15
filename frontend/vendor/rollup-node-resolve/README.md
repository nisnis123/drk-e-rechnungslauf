# Rollup node-resolve ohne deepmerge

Basis: das offizielle npm-Paket **@rollup/plugin-node-resolve 16.0.3** aus [rollup/plugins](https://github.com/rollup/plugins/tree/master/packages/node-resolve). Paketintegrität und SHA-256-Prüfsummen sämtlicher übernommenen Dateien stehen in `upstream.json`. Upstream-Code und ursprüngliche Urheberhinweise bleiben unter der [MIT-Lizenz](LICENSE) erhalten; die lokalen Änderungen unterliegen der [Projektlizenz](../../../LICENSE.md). Die ursprüngliche Anleitung steht in `UPSTREAM-README.md`.

## Grund und Umfang

Der Sicherheitscheck meldet [GHSA-gcqx-w48m-w2h4](https://github.com/advisories/GHSA-gcqx-w48m-w2h4) für `deepmerge`. Am 28. Oktober 2026 ist dessen aktuelle npm-Version weiterhin 4.3.1 ohne veröffentlichten Fix. Das betroffene Paket kommt in unserem Abhängigkeitsbaum ausschließlich über dieses Rollup-Plugin vor.

Das Plugin verwendet `deepmerge` genau einmal: `deepFreeze(deepMerge({}, defaults))` klont die fest im Quellcode definierten Standardwerte. Diese bestehen ausschließlich aus Arrays von Zeichenketten und booleschen Werten. Die Optionseingaben des Aufrufers werden an dieser Stelle nicht verarbeitet.

Die lokale Anpassung ersetzt diesen Aufruf in beiden veröffentlichten Einstiegspunkten (CommonJS und ES Module) durch `deepFreeze(structuredClone(defaults))`. Die Imports und die Paketabhängigkeit von `deepmerge` entfallen vollständig. Der Resolver, seine Optionen und Typen bleiben unverändert. Node 24 ist bereits die Mindestversion der Anwendung und der Docker-Builds. Die Paketversion `16.0.3-native-clone.1` kennzeichnet die Anpassung ausdrücklich.

Es gibt keine Audit-Ausnahme, keine heruntergesetzte Prüfstufe und keinen versteckten oder umbenannten deepmerge-Code. Das Frontend bindet die lokale Quelle per npm-Override ein; `.npmrc` und das Dockerfile sorgen für reproduzierbare Installation mit `npm ci`.

## Reproduktion und Ablösung

1. `npm pack @rollup/plugin-node-resolve@16.0.3 --ignore-scripts` in einem temporären Verzeichnis ausführen, die Archivintegrität mit `upstream.json` vergleichen und das Archiv entpacken.
2. Im Frontend `node scripts/vendor-node-resolve.mjs /pfad/zum/entpackten/package` ausführen. Das Skript akzeptiert nur die festgehaltenen Originaldateien und erzeugt die Anpassung deterministisch.
3. `npm ci`, Lint, Typecheck, Tests, Build und `npm audit --include=dev --audit-level=low` ausführen. Die Resolver-Tests prüfen beide Einstiegspunkte, die Standardwerte, deren Unveränderbarkeit, unabhängige Optionen und echte Rollup-Bundles mit ESM-/CJS-Exports und Browser-Umleitung.

Sobald ein geeignetes Upstream-Release diese Abhängigkeit entfernt oder eine korrigierte Version verwendet, den lokalen devDependency-Eintrag und Override entfernen, das Lockfile aktualisieren und dieselben Prüfungen ausführen. Anschließend können dieses Verzeichnis, das Reproduktionsskript und der zugehörige Lint-Ausschluss entfallen.
