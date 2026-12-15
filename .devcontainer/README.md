# Development Home Assistant

The devcontainer runs a development Home Assistant (venv `/home/vscode/.local/ha-venv`)
with config dir `config/` (local state, git-ignored). Port 8123 is forwarded.

## Start / stop

```bash
.devcontainer/ha-dev.sh start    # fixture server (127.0.0.1:8131) + HA on :8123, background
.devcontainer/ha-dev.sh status
.devcontainer/ha-dev.sh stop     # stops only the PIDs it started (config/.ha-dev/*.pid)
ha                               # alias: ha-dev.sh run (foreground, for debugging)
```

Logs: `config/home-assistant.log`, `config/.ha-dev/{ha.out,fixture.log}`.
First-time dependencies (all default_config requirements plus the go2rtc binary):
`.devcontainer/ha-dev.sh deps`. postCreateCommand runs this for you.

## Which integration code is loaded

`config/custom_components/abcemergency` is a symlink created by `ha-dev.sh link`
(runs on start). It points at `$ABC_DEV_SOURCE/custom_components/abcemergency`.
By default that is the checkout containing the script. To pin a release:

```bash
git worktree add ../abc-v0.4.6 v0.4.6
ABC_DEV_SOURCE=../abc-v0.4.6 .devcontainer/ha-dev.sh start
```

## Data source: synthetic (default) vs live

- **Synthetic (default, `ABC_DEV_DATA=synthetic`):** `ha_dev_launcher.py` points every
  `ABCEmergencyClient` at `http://127.0.0.1:8131/emergency-web/api`. It also makes
  aiohttp refuse any request to `*abc.net.au`, so a mistake fails instead of fetching
  live data. Tracked integration code is not changed.
  `fixture_server.py` serves the synthetic fixture
  **`.devcontainer/fixtures/emergencySearch.json`** (5 NSW incidents: Emergency,
  Watch and Act, 2× Advice, Information), with timestamps refreshed to "now".
  To add a fixture for another endpoint, save it as `fixtures/<endpoint>.json`.
- **Live (`ABC_DEV_DATA=live`):** no redirect and no block. The integration calls the
  real ABC API.
  ```bash
  .devcontainer/ha-dev.sh stop && ABC_DEV_DATA=live .devcontainer/ha-dev.sh start
  ```

Check: `grep -c abc.net.au config/home-assistant.log` should print `0` in synthetic
mode. Note that `ABC_EMERGENCY_BASE_URL` in `.env` is **not** read by the integration.
