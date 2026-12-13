"""Constants for the Kuna Light integration."""

from datetime import timedelta

DOMAIN = "kuna_light"

API_BASE = "https://server.kunasystems.com/api/v1"

CONF_SERIAL = "serial"
CONF_POLL_MINUTES = "poll_minutes"

# Kuna is cloud-only and its API is undocumented, so poll gently.
# Commands are sent immediately regardless of the poll rate.
DEFAULT_POLL_MINUTES = 15
MIN_POLL_MINUTES = 5
MAX_POLL_MINUTES = 24 * 60

# When polls fail (429, 5xx, network), the poll interval doubles each time
# up to this cap, then drops back to normal after the next good poll.
BACKOFF_CAP = timedelta(minutes=60)

# After a command, re-read the camera this many seconds later to confirm.
CONFIRM_DELAY = 5
