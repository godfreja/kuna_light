# Kuna Light for Home Assistant

A minimal custom integration that controls the bulb on a Kuna / Maximus
security light, replacing the `homebridge-kunalight` Homebridge plugin.

It uses the same three cloud API calls the plugin used:

| Call | Endpoint |
|---|---|
| Log in | `POST https://server.kunasystems.com/api/v1/account/auth/` with `{"email", "password"}` |
| Read state | `GET /api/v1/cameras/<SERIAL>/?live=1` → `bulb_on` |
| Set state | `PATCH /api/v1/cameras/<SERIAL>/?live=1` with `{"bulb_on": true/false}` |

## Install

1. Copy `custom_components/kuna_light/` into your HA config's
   `custom_components/` folder (or push this repo to GitHub and add it to HACS
   as a custom repository).
2. Restart Home Assistant.
3. Settings → Devices & services → Add integration → **Kuna Light**.
4. Enter your Kuna email, password and the light's serial number.
   One entry per light.

## Behavior

- Polls every 15 minutes by default; change it under the integration's
  **Configure** button (5 minutes to 24 hours). Commands are always sent
  immediately, whatever the poll rate.
- If a poll fails (rate limit, server error, network), the interval doubles
  each time, honoring any `Retry-After`, capped at 60 minutes
  (`BACKOFF_CAP` in `const.py`). The next good poll restores the normal rate.
- The light stays controllable while polls are failing, and shows separate
  on/off buttons since its state may be up to 15 minutes old.
- After a command, the state updates right away from Kuna's reply, then gets
  re-read 5 seconds later to confirm.
- Token expiry is handled by logging in again automatically.

## Debugging

```yaml
logger:
  logs:
    custom_components.kuna_light: debug
```

## Cutting over from Homebridge

Remove the Kuna accessory from Apple Home and stop Homebridge before or after
adding this; both can run at once without conflict. If you want the light
back in Apple Home, include `light.<name>` in your HA HomeKit Bridge.
