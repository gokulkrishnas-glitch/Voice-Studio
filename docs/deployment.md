# Deploying Voice Studio for alpha testing (free)

One Docker container runs everything: the Python API **and** the built React
frontend, on the same address. (Keeping them together is deliberate: login
cookies are `SameSite=Strict` and every write is CSRF-checked against the page's
own origin, so splitting the frontend onto another host would break sign-in.)

You need a small always-on Linux server and an HTTPS front door.

| Piece | Free option | Notes |
| --- | --- | --- |
| Server | **Oracle Cloud Always Free** — Ampere A1 (ARM), up to 2 OCPU / 12 GB RAM | Any Linux box with Docker works the same way (office machine, other cloud). |
| HTTPS, option A | **Cloudflare Tunnel + Access** | No open ports; only your org's emails can even reach the login page (Access free plan: up to 50 users). Needs a domain whose DNS is on Cloudflare. |
| HTTPS, option B | **Caddy + sslip.io** | No domain needed: Caddy gets a Let's Encrypt certificate for `<your-ip>.sslip.io`. Ports 80/443 are open, so restrict sign-ups (below). |

Free-tier terms change. They were checked in November 2026: Oracle halved the
A1 allowance to 2 OCPU / 12 GB in 2026, and can **reclaim idle Always Free
instances** (under 20 % CPU, network and memory for 7 days). Many teams upgrade
the Oracle account to Pay As You Go, which still doesn't charge for Always Free
resources, to avoid reclamation. Check Oracle's current Always Free page, set a
budget alert at $1, and keep off-server backups (step 7) either way.

---

## 1. Create the server (Oracle Cloud)

1. Sign up at cloud.oracle.com. A card is needed for identity checks; Always
   Free resources are not charged. Your **home region cannot be changed later**.
2. **Compute → Instances → Create instance**
   - Image: **Canonical Ubuntu 24.04** (aarch64)
   - Shape: **Ampere → VM.Standard.A1.Flex**, 2 OCPU, 12 GB memory
   - Networking: keep "Assign a public IPv4 address"
   - SSH keys: upload your public key (or download the generated one)
   - Boot volume: 50 GB is plenty
3. If you see "Out of capacity", try another availability domain or try again later.
4. Note the instance's **public IP** and connect:

```bash
ssh ubuntu@<public-ip>
```

## 2. Install Docker on the server

```bash
curl -fsSL https://get.docker.com | sudo sh
```

```bash
sudo usermod -aG docker $USER && newgrp docker
```

Check: `docker compose version` should print v2.24 or newer.

## 3. Get the code and configure it

```bash
git clone https://github.com/gokulkrishnas-glitch/Voice-Studio.git && cd Voice-Studio
```

```bash
cp .env.example .env && mkdir -p secrets backups && sudo chown 10001:10001 backups
```

Edit `.env` (`nano .env`) and set at least:

| Setting | Value |
| --- | --- |
| `STUDIO_PUBLIC_HOSTNAME` | The address people will open, e.g. `voice.example.org` (option A) or `203-0-113-10.sslip.io` (option B: your IP with dashes) |
| `STUDIO_SECURE_COOKIE` | `1` (the site is HTTPS) |
| `STUDIO_SIGNUP_DOMAINS` | Your org's email domain(s), e.g. `example.org`. Only these can create accounts. |
| `MAIL_STUDIO_URL` | `https://` + your public hostname (links in emails) |
| `OPENAI_API_KEY` | For AI review (optional) |
| `VOICE_ENABLE_GENERATION`, `VOICE_CREDENTIALS_FILE` | `1` and `/run/secrets/chatterbox_voice_api.txt`, then copy the credential file into `./secrets/` (optional) |

`STUDIO_HOST`, `STUDIO_PORT`, `STUDIO_DATA_DIR` and `STUDIO_ALLOWED_HOSTS` are
set by `docker-compose.yml`; you don't need to change them.

## 4A. HTTPS with Cloudflare Tunnel + Access (recommended)

Needs a domain added to your Cloudflare account (free plan). A domain used
only for internal tools is fine.

1. Cloudflare dashboard → **Zero Trust → Networks → Tunnels → Create a tunnel**
   → *Cloudflared* → name it `voice-studio`. Copy the **token** from the
   install command shown (the long string after `--token`) into `.env` as
   `CLOUDFLARE_TUNNEL_TOKEN`.
2. In the tunnel, add a **public hostname**: subdomain `voice`, your domain,
   service type **HTTP**, URL **`studio:8765`**.
3. **Zero Trust → Access → Applications → Add an application → Self-hosted**:
   domain `voice.<your-domain>`, add a policy **Allow → Emails ending in
   `@<your-org-domain>`**. Keep the default *One-time PIN* login.
4. Start:

```bash
docker compose --profile tunnel up -d --build
```

No inbound ports are opened on the server; the tunnel connects outwards.

## 4B. HTTPS with Caddy (no domain)

1. Oracle console → your instance's **VCN → Security List → Add ingress rules**:
   source `0.0.0.0/0`, TCP, destination ports `80` and `443`.
2. Oracle's Ubuntu images also block these in the server firewall. Open them:

```bash
sudo iptables -I INPUT 6 -p tcp -m multiport --dports 80,443 -m state --state NEW -j ACCEPT && sudo netfilter-persistent save
```

3. Set `STUDIO_PUBLIC_HOSTNAME=<ip-with-dashes>.sslip.io` and
   `STUDIO_SIGNUP_DOMAINS` in `.env`, then start:

```bash
docker compose --profile caddy up -d --build
```

Caddy fetches the certificate on first request (allow up to a minute).

## 5. Check it

```bash
docker compose ps
```

`studio` should be **healthy**. Open `https://<your hostname>`, create the first
account and save its recovery code. Problems → `docker compose logs -f studio`.

To reach the app from your laptop without the public URL (admin/debug):

```bash
ssh -L 8765:127.0.0.1:8765 ubuntu@<public-ip>
```

then open http://127.0.0.1:8765.

## 6. Update to the latest code

```bash
git pull && docker compose --profile tunnel up -d --build
```

(Use `--profile caddy` if you chose 4B.) Data lives in the `studio-data`
Docker volume and survives rebuilds.

## 7. Backups

Make one now (safe while the app is running):

```bash
docker compose exec -T studio python scripts/backup.py
```

Archives land in `./backups/` (the newest 14 are kept). Run it nightly with
`crontab -e`:

```
0 3 * * * cd $HOME/Voice-Studio && docker compose exec -T studio python scripts/backup.py >> backups/cron.log 2>&1
```

Copy backups off the server regularly, from your laptop:

```bash
scp 'ubuntu@<public-ip>:Voice-Studio/backups/*.tar.gz' ./voice-studio-backups/
```

**Restore** (into an empty volume, server stopped):

```bash
docker compose down && docker volume rm voice-studio_studio-data
```

```bash
docker compose run --rm --no-deps --entrypoint sh studio -c 'tar xzf /backups/<archive>.tar.gz -C /data'
```

Then start again with step 4's command. The volume name prefix is the folder
name (`docker volume ls` shows it).

**Moving your local data to the server:** run `python scripts/backup.py` on
your Mac, copy the archive into the server's `backups/` folder, and use the
restore steps.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| "This host is not trusted by Voice Studio." | `STUDIO_PUBLIC_HOSTNAME` must exactly match the address in the browser. Restart after changing `.env`: `docker compose up -d`. |
| Signs in, then immediately signed out | `STUDIO_SECURE_COOKIE=1` needs HTTPS. Open the `https://` address. |
| "Registration is limited to approved email domains." | Working as intended. Add the domain to `STUDIO_SIGNUP_DOMAINS`. |
| Cloudflare error 1033 / 502 | `docker compose --profile tunnel logs tunnel`. Check the token and that the public hostname's service is `http://studio:8765`. |
| Caddy cannot get a certificate | Ports 80/443 must be open in both the Oracle security list and `iptables` (step 4B). |
| Export of a very long programme times out | Exports render in the request; Cloudflare closes requests after about 100 s. Export fewer scenes at a time. |

## Operational limits (alpha)

- One application process per data directory (SQLite + single render worker).
  Don't scale to multiple replicas; move to PostgreSQL + object storage first.
- Media is on the server's disk inside the Docker volume. Back it up.
- M4A uploads decode only on macOS (Apple's converter); use WAV/MP3/OGG on Linux.
