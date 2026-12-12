# Public Integration API

WorkSense AI exposes a **read-only** HTTP API at `http://127.0.0.1:8765/api/v1/public`.
It exists so browser extensions, team dashboards, personal automations, and
scripts can reuse local activity data without scraping the dashboard.

- **Version:** `1.0`
- **OpenAPI:** `/api/v1/public/openapi.json`
- **Human docs:** `/api/v1/public/docs`
- **Live demo:** [`../www/integration-demo.html`](../www/integration-demo.html)
- **SDK:** [`../www/static/company-dairy-client.js`](../www/static/company-dairy-client.js)

Nothing in this API can write, delete, change settings, start/stop tracking, or
send email. It is intentionally smaller than the dashboard API.

---

## Quick start

```bash
curl http://127.0.0.1:8765/api/v1/public/health
curl "http://127.0.0.1:8765/api/v1/public/daily-summary?workspace=company"
curl "http://127.0.0.1:8765/api/v1/public/recall?q=roadmap&days=7"
```

```js
const client = new CompanyDairyClient({ baseUrl: 'http://127.0.0.1:8765' });
const health = await client.health();
const summary = await client.dailySummary({ workspace: 'company' });
```

```python
import requests

BASE = "http://127.0.0.1:8765/api/v1/public"
summary = requests.get(f"{BASE}/daily-summary", params={"workspace": "company"}, timeout=10).json()
print(summary["summary"]["active_seconds"])
```

---

## Authentication

The API key is **optional**.

1. Open the dashboard → **Settings and Privacy** → **Public Integration API**.
2. Click **Generate key**, copy it once, and store it safely.
3. Send it on every data request:

```http
GET /api/v1/public/daily-summary?workspace=company HTTP/1.1
X-API-Key: <key>
```

`Authorization: Bearer <key>` is also accepted. `/health`, `/docs`, and
`/openapi.json` stay open so clients can discover the contract.

`<img>` tags cannot send headers, so the two screenshot routes additionally
accept `?api_key=<key>`. All JSON endpoints still require the header.

If no key is set, access is limited to the CORS allowlist and local processes.
Set a key before exposing the agent on a LAN, VPN, or tunnel.

---

## CORS allowlist

The dashboard CORS policy stays loopback-only. The public API has a separate
allowlist, configured in **Settings → Public Integration API** (comma-separated
origins, for example `https://myapp.example.com`).

These are always accepted:

- `http://localhost`, `https://localhost`
- `http://127.0.0.1`, `https://127.0.0.1`
- `http://[::1]`, `https://[::1]`
- `capacitor://localhost`
- `https://mangomrs.me` and `https://reddisekharyadav.github.io` (project demo)

`*` is accepted only when explicitly configured and should be used only on a
trusted machine. Preflight requests are answered by a dedicated middleware and
include `Access-Control-Allow-Private-Network: true` for browsers that require
it when an HTTPS page calls loopback.

---

## Workspace scopes

| `workspace` | Stored workspaces returned |
|-------------|------------------------------|
| `company` (default) | `company` |
| `development` | `development` |
| `combined` | `company` + `development` |
| `unclassified` | `unclassified` |
| `personal` | `personal` — requires `include_personal=true` |
| `all` | every workspace — requires `include_personal=true` |

Requests for `personal`/`all` without the opt-in return **403**.

---

## Endpoints

### `GET /health`

No personal data. Useful for liveness checks.

```json
{
  "status": "ok",
  "api": "worksense-public",
  "api_version": "1.0",
  "app_version": "3.0",
  "auth_required": false,
  "read_only": true,
  "redaction": true,
  "workspaces": ["company", "development", "combined", "unclassified"],
  "docs": "/api/v1/public/docs"
}
```

### `GET /daily-summary`

| Query | Type | Notes |
|-------|------|-------|
| `workspace` | string | default `company` |
| `period` | string | `daily`, `weekly`, `monthly`, `custom`, `all` |
| `date` | `YYYY-MM-DD` | shortcut for one day |
| `start`, `end` | ISO date/datetime | explicit range |
| `days` | integer 1–3660 | rolling window |
| `include_personal` | boolean | required for personal/all |

Returns `summary` (KPIs), `categories`, `projects`, `languages`, `period`,
`limitations`, and a `privacy` block. The dashboard's internal `notes` list is
removed.

### `GET /recall`

| Query | Type | Notes |
|-------|------|-------|
| `q` | string | empty returns recent frames |
| `limit` | integer 1–100 | default 20 |
| `days` | integer | default 7 |
| `workspace` | string | default `company` |
| `include_personal` | boolean | required for personal/all |

Each result contains `id`, `timestamp`, `source`, `window_title`, `category`,
`summary`, `text_preview`, `workspace`, `has_thumbnail`, `thumbnail_url`, and
`image_url`. Filesystem paths are never included. Matches are intersected with
the requested workspace and date range, so a stale search index cannot leak a
frame from another workspace.

### `GET /screenshots`

Returns recent frames whose stored screenshot is inside an allowed WorkSense
directory and whose window is not privacy-excluded. Same parameters as
`/recall` except `q`; `limit` is 1–50 (default 12).

### `GET /screenshots/{id}/thumbnail` and `/image`

Serve a WebP thumbnail or the original stored image. The route:

1. resolves the frame and checks it belongs to the requested scope,
2. re-applies the privacy blacklist,
3. requires the stored path to resolve inside a WorkSense screenshot root.

Anything else returns **404**, including files placed outside the roots.

### `GET /report`

Returns the same structured report the Markdown/PDF/DOCX/Excel renderers use.
Absolute `file_path` values are removed (relative paths remain), `notes` are
dropped from the summary, and text fields are scrubbed. Supports `workspace`,
`period`, `date`, `start`, `end`, `days`, and `include_personal`.

---

## Privacy rules

- Rows whose process or window title matches the privacy blacklist are dropped.
  Defaults include password managers, banking/credit-card/SSN titles, sign-in
  pages, and private/incognito browsing.
- Text fields are scrubbed for e-mail addresses, 16-digit card numbers, and
  SSNs, replaced with `[REDACTED]`.
- Screenshot serving re-checks containment on every request; a corrupted or
  imported database row cannot turn the endpoint into an arbitrary file reader.
- Scope filtering happens both in SQL and again in memory for search results.

---

## Errors

| Status | Meaning |
|--------|---------|
| `401` | API key configured but missing/wrong |
| `403` | Origin not allowlisted, or personal/all requested without opt-in |
| `404` | Frame/screenshot not found, outside the roots, or privacy-excluded |
| `500` | Local failure; details stay in the WorkSense log |

Error bodies are intentionally generic (`{"detail": "..."}`) and never include
filesystem paths or exception text.

---

## Versioning

`api_version` is returned by `/health` and included in every response. Additive
fields may appear within `1.x`; removing or renaming a field requires a new
major version under a new prefix. The SDK tolerates unknown fields.
