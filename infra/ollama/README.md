# CPU-Laufzeit für die lokale KI (experimentell)

Diese Laufzeit basiert auf dem Quellcode von Ollama 0.40.6 mit der SHA-256-Prüfsumme `5adad63f326e5a3911d5248e923ac03def72b6ba5ba80fe1c6089cf26b9291c3`. Das zugehörige offizielle Laufzeitimage ist im Dockerfile durch seinen Manifest-Digest festgelegt. Übernommen werden ausschließlich CPU-Bibliotheken, ausführbare Dateien und Lizenzhinweise. GPU-Komponenten sind nicht enthalten.

Welche Go-Version und Modulabhängigkeiten der Build verwendet, legen das Dockerfile sowie `go.mod` und `go.sum` fest.

Beim Build laufen die ursprünglichen Tests für `api`, `envconfig`, `parser`, `template` und `server`. Die erstellte Serverdatei meldet die Version `0.40.6-drk.1`. Lizenz- und Hinweisdateien der heruntergeladenen Module, die MIT-Lizenz von Ollama, die Go-Lizenz und die aufgelösten Modulmanifeste bleiben unter `/usr/share/licenses/ollama` erhalten. Hinweise zu den Komponenten für die Modellausführung liegen weiterhin unter `/usr/lib/ollama`.

Wenn du die Laufzeit oder ihre Abhängigkeiten aktualisierst, baue das Image neu, prüfe es auf bekannte Schwachstellen und teste die Modellausführung mit synthetischen Belegen.

Die Compose-Konfiguration führt den Dienst ohne Root-Rechte, mit schreibgeschütztem Dateisystem und begrenzten Ressourcen aus. Sie veröffentlicht keine Ports auf dem Host und erlaubt keine ausgehenden Netzwerkverbindungen. Modelldateien werden schreibgeschützt eingebunden; Cloud-Funktionen sind deaktiviert. Ein separater, normalerweise gestoppter Installationsdienst lädt ein ausdrücklich ausgewähltes öffentliches Modell herunter. Dieser Dienst erhält weder Anwendungsgeheimnisse noch Rechnungsdaten.

Das Image lässt sich aus dem Projektverzeichnis mit folgendem Befehl erstellen:

```sh
docker build -t drk-invoices-local-ollama infra/ollama
```

Die Einrichtung und Bedienung beschreibt die Anleitung [Lokale KI (experimentell)](../../docs/LOKALE-KI.md).
