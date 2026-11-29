# Advanced setup and verification

Moved from the top-level README. For the quick start, see [../README.md](../README.md).

## Supplied Chatterbox deployment

> **Lifecycle note (November 2026):** the official upstream Chatterbox repository now describes the project as retired, unmaintained research. The supplied private deployment still authenticated during local verification, so the application keeps using it through the provider adapter for this build. Production launch needs a maintained replacement or owned fork qualified behind the same boundary.

From the project directory after setup, run the non-generating authentication check:

```sh
export VOICE_CREDENTIALS_FILE="$HOME/Downloads/chatterbox_voice_api.txt"
.venv/bin/python scripts/provider_check.py
```

Alternatively set `VOICE_MODAL_KEY` and `VOICE_MODAL_SECRET` in the server process environment. The default server address is the Voice Director deployment from the supplied PDF. `VOICE_API_URL` overrides it for a trusted HTTPS deployment. Keep both input credential files outside the repository. The browser only accesses the local studio API.

The supplied `chatterbox_voice_api.txt` is the preferred local credential source: set `VOICE_CREDENTIALS_FILE` to its absolute path. The backend extracts the `wk-` proxy token ID and `ws-` proxy secret and sends them only as the service’s `Modal-Key` and `Modal-Secret` request headers. Do not use the separate `ak-` and `as-` CLI credentials for generation requests, and never place either token pair in frontend code.

The authenticated health check succeeded on 28 November 2026. It reported Chatterbox Original 0.1.7, MP3/WAV output, 250 dialogue characters, 30 seconds / 5 MiB for the reference, and one concurrent inference. GPU readiness is checked on generation. The deployment returned 404 for `/openapi.json`. The adapter’s multipart field names follow the PDF’s CLI example and still need verification with the deployed client or an authorized real generation.

The PDF records both test attempts as spent. When the service owner enables allowance, set `VOICE_ENABLE_GENERATION=1` in the server environment and restart. Only the explicit render action creates a job. A failed or uncertain dispatch is surfaced to the editor. Operator reconciliation precedes any manual repeat of an uncertain request.

## Verification

```sh
.venv/bin/python -m unittest discover -s tests -v
(cd frontend && npm run build)
```

The suite uses synthetic credentials, an injected transport and temporary databases. It exercises the actual multipart encoder and audio decoder without spending provider allowance. The live health check above is separate.

