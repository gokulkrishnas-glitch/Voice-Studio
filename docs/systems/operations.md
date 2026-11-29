# Jobs and operations

**Owns** service availability, credential isolation, spend controls and deployment.

## Local development

Bind the server to loopback. Require an account for all studio, audio and export routes. Use server-side configuration for the service endpoint, proxy credentials and live generation toggle. Disable paid calls by default. A read-only health check verifies access separately. Keep private key files, generated media, databases, build products and dependencies out of Git. Do not expose the local server as a team service.

Use durable candidate jobs and serialize provider work for the first slice. Distinguish queued work, active dispatch, successful audio, explicit failure and uncertain completion. Resume safe queued work after restart. Reconcile interrupted active work before any re-dispatch. A repeated request with the same key cannot bill twice. No automatic retries on generation.

The launcher defaults `STUDIO_HOST=127.0.0.1` and the application accepts only `127.0.0.1`, `localhost` and `::1`. A deliberate team deployment may change `STUDIO_HOST` and `STUDIO_ALLOWED_HOSTS`; it must also provide trusted HTTPS, `STUDIO_SECURE_COOKIE=1`, an external `MAIL_STUDIO_URL`, backups and a single writer process for the local SQLite data directory. Host allowlisting does not replace ingress authentication or TLS.

## Production rollout

- Isolate workspaces and roles. Enforce voice permissions before dispatch and again at export. Keep operator secrets in the host’s secret manager. Bound upload size, sniff media type and use signed playback URLs.
- Add job leases, heartbeats, attempt IDs, interactive capacity and per-tenant limits. Reserve estimated budget transactionally, reconcile actual charges, and surface unknown cost separately.
- Record provider, shot, model/checkpoint and recipe revision, tokens or GPU seconds, timing, cost and outcome. Include rejected work and shared costs in cost per approved line and minute. An unreported provider cost is unknown.
- Benchmark warm and cold preview latency separately. Initial experiment is five concurrent creators with five-second lines and a warm p95 goal of eight seconds. Run backup/restore, provider-outage, cross-workspace and duplicate-dispatch drills before production use.

**Verify** no proxy values in the browser, committed files, logs, untrusted redirects or error responses. A 503 allowance response stops after a single attempt. Make a real generation only when the service owner enables capacity and the creator requests a take.

### Local recovery

GET /api/studio lists each job ID and status. An uncertain job blocks further renders for its line. After checking provider history, record the result with `.venv/bin/python scripts/reconcile_job.py JOB_ID --note "verified outcome"`. This acknowledges the ambiguity and permits an explicit new request. It neither retries nor recovers unreturned audio. Run the command against the same STUDIO_DATA_DIR as the server.

## Correction workflow update

The [implemented correction workflow](../corrections.md) covers note compilation, automated take review, timestamped human issues, editable suggestions and final approval. It supersedes the initial manual-only milestone above.
