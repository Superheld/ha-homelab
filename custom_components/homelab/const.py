"""Constants of the Homelab integration."""

from datetime import timedelta

DOMAIN = "homelab"
DEFAULT_PORT = 9743
# Set in the entry of the machine Home Assistant itself runs on.
CONF_LOCAL = "local"
SCAN_INTERVAL = timedelta(seconds=30)
