# Deploy of the data.gov.ro API and MCP on the Hetzner VPS `gov2-1`

The service runs `api.py` as a systemd unit behind a `cloudflared` tunnel. It serves the REST API, the MCP endpoint (`/mcp`) and the explorer pages.
Nothing here ran on the VPS yet. The owner says yes to each step, and gives the public name (`NAME` below).

| File | Use |
|---|---|
| `datagovro-api.service` | systemd unit. Install as `/etc/systemd/system/datagovro-api.service`. |
| `deploy.sh` | run on the Mac. It uploads a release and switches `current`. Not installed on the VPS. |
| `../../requirements-api.txt` | pinned Python packages. `deploy.sh` installs them in the release venv. |

## Client identity

The rate limits use the peer address as the client key. Behind `cloudflared`, the peer is always `127.0.0.1`.
The unit starts uvicorn with `--proxy-headers --forwarded-allow-ips 127.0.0.1`. Uvicorn then takes the right-most `X-Forwarded-For` entry that is not loopback.
`cloudflared` appends that entry: it is the real visitor. A visitor cannot forge it. The app does not read `X-Forwarded-For` or any other header.
Reason and tests: `tempo-ins-dump/scripts/deploy/hetzner/README.md`, section "Client identity".
Never run `api.py` with `--proxy-headers` on a port that is open to the internet.

## Limits

- MCP: 60 calls per minute for each client, 300 for all clients (`--rate-limit`, `--global-rate-limit`).
- REST: 60 requests per minute for each client on `/v1/sql` and the row endpoints.
- `/v1/sql` and the MCP tool `run_sql` run one statement at a time. A second one waits 5 s, then gets 429.
- DuckDB: `--memory-limit 700MB` for the SQL connection and `--catalog-memory-limit 512MB` for the catalog and search connection. The service: `MemoryMax=1500M`.

## First-time setup (as root on the VPS, owner present)

1. Check first, read-only: `df -h / /mnt/*`, `free -m`, `ss -tlnp`. The root disk is near 80% full.
   Put `/opt/datagovro` on the volume, as for `/opt/tempo` (bind mount). A release needs about 1 GB; two releases stay.
   Stop if less than 3 GB are free there.
2. Create the user and the folders (replace `deployer` with the SSH user that runs `deploy.sh`):
   ```
   useradd --system --home-dir /opt/datagovro --shell /usr/sbin/nologin datagovro
   mkdir -p /opt/datagovro/releases /etc/datagovro
   chown deployer: /opt/datagovro /opt/datagovro/releases
   apt install -y python3-venv rsync curl
   ```
3. Write the public name: `echo 'PUBLIC_NAME=NAME' > /etc/datagovro/api.env`, then `chmod 0644 /etc/datagovro/api.env`.
   The MCP accepts this name as `Host` and `https://NAME` as `Origin`. Any other name gets 421 or 403.
4. Install the unit: copy `datagovro-api.service` to `/etc/systemd/system/`, then `systemctl daemon-reload && systemctl enable datagovro-api`.
   Do not start it before the first deploy: there is no release yet.
5. Allow the deploy user to restart the service:
   `echo 'deployer ALL=(root) NOPASSWD: /usr/bin/systemctl restart datagovro-api' > /etc/sudoers.d/datagovro-deploy`,
   then `chmod 0440 /etc/sudoers.d/datagovro-deploy && visudo -c`.
6. Tunnel: add `NAME` to the `cloudflared` configuration with the service `http://127.0.0.1:8010`. The owner logs in to Cloudflare. No inbound port is needed.
7. Deploy (next section). Then check `curl -s http://127.0.0.1:8010/v1/health` on the VPS and `https://NAME/v1/health` from outside.
8. Measure on Linux: `cat /sys/fs/cgroup/system.slice/datagovro-api.service/memory.peak` after a few queries, with the scrapers running.
   Adjust `MemoryMax` and `--memory-limit` if the peak is above 1 GB.

## Deploy

On the Mac, in the checkout:
```
python3 tools/build-bundle.py --parsed /Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-w2 --out /Volumes/geana/NAS-devbox/gov2/data.gov.ro-bundle-a
bash deploy/hetzner/deploy.sh --dry-run --bundle <bundle dir> --catalog data/data.gov.ro/datasets.jsonl <ssh-host>    # print the steps
bash deploy/hetzner/deploy.sh --bundle <bundle dir> --catalog data/data.gov.ro/datasets.jsonl <ssh-host>              # deploy
```
`--dry-run` makes no network call. Without it, the script uploads to `/opt/datagovro/releases/<date>/` (code, `bundle/`, `datasets.jsonl`, a venv),
runs a smoke on port 8096, switches `current`, restarts the service and checks `/v1/health`. It switches back when the check fails.
It keeps the new release and the previous one. Unchanged files are hard links to the previous release.

## Rollback

```
ls -1 /opt/datagovro/releases
ln -sfn /opt/datagovro/releases/<previous> /opt/datagovro/current.new && mv -Tf /opt/datagovro/current.new /opt/datagovro/current
sudo systemctl restart datagovro-api
```

## Logs and memory

- `journalctl -u datagovro-api -f`.
- Startup takes about 2 s: the views are made on first use. The first query on a table makes its view.
- `MemoryMax` limits the service as one cgroup. `OOMScoreAdjust=-300` makes the kernel kill a scraper first when the VPS runs out of memory.
