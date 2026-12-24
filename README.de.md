# Homelab für Home Assistant

[English](README.md)

Rechner und Dienste im Heimnetz als Geräte in Home Assistant. Zwei Teile:

- **Melder**: ein kleiner Dienst auf jedem Linux-Rechner. Er liest
  CPU, RAM, Temperatur, Speicherplatz, letzten Start und NVIDIA-GPUs, prüft
  ausgewählte Dienste und gibt alles als JSON aus. Er liest nur, läuft ohne
  root und braucht kein Docker.
- **Komponente** (`custom_components/homelab/`): fragt die Melder alle
  30 Sekunden ab. Jeder Rechner wird ein Gerät, jeder Dienst ein Gerät
  darunter. Ein Dashboard baut sich daraus von selbst.

## 1. Melder installieren

Für Debian 12+, Raspberry Pi OS (ab Bookworm) und Ubuntu 24.04+, jede
Architektur. Die Paketquelle einmal eintragen, Updates kommen dann mit
`apt upgrade`:

```bash
sudo curl -fsSLo /etc/apt/keyrings/homelab.asc https://superheld.github.io/ha-homelab/homelab.asc
```

```bash
sudo curl -fsSLo /etc/apt/sources.list.d/homelab.sources https://superheld.github.io/ha-homelab/homelab.sources
```

```bash
sudo apt update && sudo apt install homelab-melder
```

Oder das einzelne Paket vom
[Release](https://github.com/Superheld/ha-homelab/releases) nehmen.

Das reicht, um den Rechner selbst zu überwachen. Sollen auch Programme darauf
überwacht werden, als Dienste eintragen; Beispiele stehen in der Datei:

```bash
sudo nano /etc/homelab-melder/config.toml
```

Einmal messen und das Ergebnis ansehen, dann übernehmen:

```bash
sudo homelab-melder --once
```

```bash
sudo systemctl restart homelab-melder
```

Das Token für Home Assistant entsteht bei der Installation:

```bash
sudo cat /etc/homelab-melder/token
```

Läuft eine Firewall, muss Port 9743 für Home Assistant offen sein. Entfernen
mit `sudo apt purge homelab-melder`.

## 2. Komponente installieren

In [HACS](https://hacs.xyz): **⋮ → Benutzerdefinierte Repositories**,
`https://github.com/Superheld/ha-homelab` als Typ *Integration* hinzufügen,
**Homelab** herunterladen und Home Assistant neu starten.

Ohne HACS: den Ordner `custom_components/homelab` nach
`/config/custom_components/` kopieren und neu starten.

Dann **Einstellungen → Geräte & Dienste → Integration hinzufügen → Homelab**:
Adresse, Port 9743 und Token eingeben, je Rechner einmal.

Für den Rechner, auf dem Home Assistant selbst läuft, *Dieser Rechner* wählen.
Er braucht keinen Melder.

## 3. Dashboard

**Einstellungen → Dashboards → Dashboard hinzufügen → Neues Dashboard von
Grund auf**, es öffnen, Stift → ⋮ → **Raw-Konfigurationseditor**, Inhalt
ersetzen:

```yaml
strategy:
  type: custom:homelab
```

Neue Rechner und Dienste erscheinen nach dem Neuladen der Seite.

Steht dort `Timeout waiting for strategy element`, hat der Browser noch die Seite
von vor der Installation: ohne Zwischenspeicher neu laden (Strg+Umschalt+R, am
Mac Cmd+Umschalt+R). Die App ganz schließen und wieder öffnen.

## Warnung aufs Handy

`notify.mobile_app_handy` und die Entität durch die eigenen ersetzen:

```yaml
alias: Dienst ausgefallen
triggers:
  - trigger: state
    entity_id: binary_sensor.mein_dienst_lauft
    to: "off"
    for: "00:02:00"
actions:
  - action: notify.mobile_app_handy
    data:
      message: "{{ trigger.to_state.name }}: {{ trigger.to_state.attributes.error }}"
```

Ist der ganze Rechner weg, sind seine Dienste „nicht verfügbar“ und nur
*Erreichbar* geht auf „aus“. Dafür eine zweite Warnung anlegen.

## Sicherheit

Ohne Token antwortet der Melder nicht. Die Verbindung ist aber **nicht
verschlüsselt**: nur im Heimnetz oder über ein VPN wie Tailscale nutzen.

## Entwickeln

```bash
pip install -r requirements_test.txt
```

```bash
ruff check . && mypy && pytest -q && node --test
```

Version an zwei Stellen gleich ändern: `manifest.json` und
`melder.py` in `custom_components/homelab/`. Liegt das auf `main` und sind alle Prüfungen
grün, veröffentlicht die CI das Release mit dem Paket von selbst.

## Lizenz

[MIT](LICENSE)
