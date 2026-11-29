# Voice Direction Studio

Cast character voices, direct each line, pinpoint performance issues, and export scene audio — all in your browser.

## What you need

- **macOS or Linux** (Windows: use WSL)
- **Python 3.12** — check with `python3 --version`
- **Node.js 18 or newer** — check with `node --version`

## Run it locally (3 steps)

**1. Get the code**

```sh
git clone https://github.com/gokulkrishnas-glitch/Voice-Studio.git
cd Voice-Studio
```

**2. Add your settings** (optional — the app works without keys)

```sh
cp .env.example .env
```

Open `.env` and fill in only what you need:

| Setting | What it turns on |
| --- | --- |
| `OPENAI_API_KEY` | AI review of takes and AI direction planning |
| `VOICE_ENABLE_GENERATION=1` + `VOICE_CREDENTIALS_FILE` | Rendering new takes with the Chatterbox voice service |
| `ELEVENLABS_API_KEY` | AI ambience/SFX with SFX v3 and original music with Music v2.5 |
| `MAIL_ENABLED=1` + the `SMTP_*` values | Welcome and password-reset emails |

Never commit `.env` — it is already ignored by Git.

**3. Start the studio**

```sh
./scripts/start.sh
```

The first run installs everything automatically (takes a minute or two). Then open **http://127.0.0.1:8765**, create an account, and **save the recovery code** it shows you.

## Using it

1. Pick a scene and a line. Press play.
2. **Pinpoint an issue:** drag across the waveform (or use *Mark start* / *Mark end*), type what should change, and click *Save issue*.
3. **AI review** (needs `OPENAI_API_KEY`): open *Review this take* → *Run AI review*. Each finding shows where it happens in the audio; *Pinpoint & play* jumps straight to it.
4. Click *Use in retake* to add a note to the direction, save, then *Render one take*.
5. Approve the best take. Download one scene from the scene bar (WAV or MP3), or open **Export audio** in the sidebar to merge several scenes, in any order, into one track with a cue sheet.
6. Open **Sound Library** to generate, record, or upload reusable ambience, Foley/SFX, and music. AI generation is shown as unavailable until `ELEVENLABS_API_KEY` is configured; it never substitutes a demo clip.

## Common problems

| Problem | Fix |
| --- | --- |
| "Voice Studio is already running" | It's already up — just open the URL shown. To restart, run the `kill <PID>` command it prints, then start again. |
| `python3: command not found` or wrong version | Install Python 3.12 from [python.org](https://www.python.org/downloads/). |
| `npm: command not found` | Install Node.js LTS from [nodejs.org](https://nodejs.org/). |
| Port 8765 is taken | Run `STUDIO_PORT=8800 ./scripts/start.sh` and open port 8800 instead. |
| *Render one take* is greyed out | Set `VOICE_ENABLE_GENERATION=1` and the voice credentials in `.env`, then restart. |

Your projects and audio are saved in the `.data/` folder. Delete it to start fresh.

## Put it online for your team

One Docker container runs the backend and frontend together, with PostgreSQL alongside ([database design](docs/database.md)). Free setup on Oracle Cloud with HTTPS (Cloudflare Tunnel or Caddy), sign-ups limited to your org's email domain, and nightly backups: **[docs/deployment.md](docs/deployment.md)**.

## Run the tests

```sh
.venv/bin/python -m unittest discover -s tests
```

Against PostgreSQL too (needs Docker): `scripts/test_postgres.sh`

## More detail

- [Engineering guide](docs/README.md) and [build map](docs/build-map.md)
- [Correction & AI review workflow](docs/corrections.md)
- [Scene masters and multi-scene export](docs/systems/export.md)
- [Chatterbox provider setup and verification](docs/advanced-setup.md)
