# Homelab for Home Assistant

[Deutsch](README.de.md)

Machines and services in your home network as devices in Home Assistant. Two
parts:

- **Melder** (German for "reporter"): a small service on each Linux
  machine. It reads CPU, memory, temperature, disk space, last start and NVIDIA
  GPUs, checks the services you choose, and answers with JSON. Read-only, no
  root, no Docker.
- **Integration** (`custom_components/homelab/`): asks each Melder every
  30 seconds. Every machine becomes a device, every service a device below it.
  A dashboard builds itself from them.

## 1. Install the Melder

For Debian 12+, Raspberry Pi OS (Bookworm or later) and Ubuntu 24.04+, any
architecture. Add the package source once, updates then come with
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

Or take the single package from the
[latest release](https://github.com/Superheld/ha-homelab/releases).

That is enough to watch the machine itself. To also watch programs on it, add
them as services; the file has examples:

```bash
sudo nano /etc/homelab-melder/config.toml
```

Measure once and look at the result, then apply it:

```bash
sudo homelab-melder --once
```

```bash
sudo systemctl restart homelab-melder
```

The installation created a token for Home Assistant:

```bash
sudo cat /etc/homelab-melder/token
```

If a firewall is running, open port 9743 for Home Assistant. Remove everything
with `sudo apt purge homelab-melder`.

## 2. Install the integration

In [HACS](https://hacs.xyz): **⋮ → Custom repositories**, add
`https://github.com/Superheld/ha-homelab` as type *Integration*, download
**Homelab** and restart Home Assistant.

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Superheld&repository=ha-homelab&category=integration)

Without HACS: copy the folder `custom_components/homelab` to
`/config/custom_components/` and restart.

Then **Settings → Devices & services → Add integration → Homelab**: enter
address, port 9743 and token, once per machine.

To add the machine Home Assistant itself runs on, choose *This machine*. It
needs no Melder.

## 3. Dashboard

**Settings → Dashboards → Add dashboard → New dashboard from scratch**, open
it, pencil → ⋮ → **Raw configuration editor**, replace the content:

```yaml
strategy:
  type: custom:homelab
```

New machines and services show up after you reload the page.

If it says `Timeout waiting for strategy element`, the browser still has the page
from before the installation: reload it without the cache (Ctrl+Shift+R, on a
Mac Cmd+Shift+R). In the app, close it completely and open it again.

## Alerts on your phone

Replace `notify.mobile_app_phone` and the entity with your own:

```yaml
alias: Service down
triggers:
  - trigger: state
    entity_id: binary_sensor.my_service_running
    to: "off"
    for: "00:02:00"
actions:
  - action: notify.mobile_app_phone
    data:
      message: "{{ trigger.to_state.name }}: {{ trigger.to_state.attributes.error }}"
```

When a whole machine is gone, its services are "unavailable" and only
*Reachable* turns "off". Add a second alert for that.

## Security

The Melder answers only with the token, but the connection is **not
encrypted**: use it in your home network or over a VPN such as Tailscale.

## Removing

**Settings → Devices & services → Homelab → ⋮ → Delete** for each machine, then
remove the repository in HACS and the dashboard under *Settings → Dashboards*.

## Development

```bash
pip install -r requirements_test.txt
```

```bash
ruff check . && mypy && pytest -q && node --test
```

Change the version in two places, `manifest.json` and `melder.py` in
`custom_components/homelab/`. Once that is on `main` and all
checks pass, the CI publishes the release with the package by itself.

## License

[MIT](LICENSE)
