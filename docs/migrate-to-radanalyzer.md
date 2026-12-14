# Runbook: move flashcards from `radanalyzer-flashcards` into `radanalyzer`

Status: **prepared, not executed.** Merging the PR that adds this file changes nothing live.
`firebase deploy` with no flags still targets `radanalyzer-flashcards` via `firebase.json`.

## What runs today (checked 2026-12-14, read-only)

| Piece | Where | Who calls it |
|---|---|---|
| Hosting site `radanalyzer-flashcards` (static `public/`) | `radanalyzer-flashcards.web.app`, custom domain `flashcards.radanalyzer.com` (Namecheap CNAME → `radanalyzer-flashcards.web.app`) | People via radanalyzer.com Tools page + footer (`radanalyzer-main-site`); ~77 MB/30 days. Live files match `public/` in this repo. |
| Function `app` (gen 2, Python 3.11, Cloud Run `app`, us-central1, public) | Hosting rewrite `/api/**` → `app` | Only the site's `script.js`: `GET`/`POST /api/cards/<PIN>`. Last 180 days: one real call (2026-11-21, `GET /api/cards/` with an empty PIN). Every 4xx (~207/30 days) is a vulnerability scanner probing `/api/graphql`, `/api/.env`, `/api/.git/config`, etc. → 404. |
| Firestore `(default)` (nam5) | Admin SDK inside `app` | Collection `flashcards` (doc id = PIN, `{cards, updatedAt}`). Only collection. Rules are fully open (`allow read, write: if true`) but no client SDK is used. |
| `script.js` fallback | browser `localStorage` | Used when `/api` fails, so the site keeps working even if the function is down. |

No secrets, no scheduled jobs, no Auth. Function runtime env is Firebase-injected only.

## Target layout in `radanalyzer`

| Piece | Name in `radanalyzer` | Why |
|---|---|---|
| Hosting site | `ra-flashcards` (→ `ra-flashcards.web.app`) | The default site belongs to the main product. Site IDs are global; `radanalyzer-flashcards` is held by the old project. Pick another ID if taken and update `firebase.radanalyzer.json`. |
| Function | `flashcards_api` (Cloud Run service `flashcards-api`), codebase `flashcards` | No clash with existing functions; separate codebase means a deploy never touches (or offers to delete) radanalyzer's other functions. |
| Firestore | named database `flashcards`, location `nam5` | Never touches radanalyzer's production `(default)` DB or its rules. |
| Rules | `firestore.radanalyzer.rules` (deny all clients) | The function uses the Admin SDK; nothing needs client access. |

Config lives in `firebase.radanalyzer.json` + `functions/.env.radanalyzer` (non-secret:
`FLASHCARDS_FUNCTION_NAME`, `FLASHCARDS_FIRESTORE_DB`). Without that env file `main.py`
behaves exactly as before (function `app`, `(default)` DB).

**Every command below targeting `radanalyzer` must use `--config firebase.radanalyzer.json --project radanalyzer`.**
Running plain `firebase deploy --project radanalyzer` would use `firebase.json` and could overwrite
radanalyzer's default Hosting site and its production Firestore rules.

## Steps

Each step that creates or changes something needs Tomas's go first.

### 0. Pre-checks (read-only)
```bash
firebase --version                     # >= 13.x (named DB + codebase support)
gcloud firestore databases list --project radanalyzer
firebase hosting:sites:list --project radanalyzer
gcloud functions list --project radanalyzer | grep -i flashcards   # expect nothing
```

### 1. Create the named database and the Hosting site
```bash
gcloud firestore databases create --database=flashcards --location=nam5 --project=radanalyzer
firebase hosting:sites:create ra-flashcards --project radanalyzer
```

### 2. Copy data (optional — tiny or empty in practice)
Firestore export needs a bucket both projects' service agents can use.
```bash
BUCKET=gs://radanalyzer-flashcards-migration       # create in radanalyzer, delete after
gcloud firestore export $BUCKET/export-$(date +%Y%m%d) \
  --project=radanalyzer-flashcards --database='(default)' --collection-ids=flashcards
# grant radanalyzer's Firestore service agent read on the bucket, then:
gcloud firestore import $BUCKET/export-YYYYMMDD --project=radanalyzer --database=flashcards
```
Given one real API call in 180 days, skipping the copy and letting any user's
`localStorage` copy re-populate is a reasonable alternative — decide before step 5.

### 3. Deploy to radanalyzer (nothing user-facing changes yet)
```bash
firebase --config firebase.radanalyzer.json --project radanalyzer deploy --only firestore:rules
firebase --config firebase.radanalyzer.json --project radanalyzer deploy --only functions:flashcards
firebase --config firebase.radanalyzer.json --project radanalyzer deploy --only hosting
```
If the CLI prompts to delete any function, **answer no and stop** — the codebase is wrong.
Confirm the deployed function is public (`allUsers` → `roles/run.invoker` on `flashcards-api`);
Firebase normally sets this for `on_request`, but radanalyzer org policy may block it.

### 4. Verify on `https://ra-flashcards.web.app`
- Page loads; styles/fonts OK.
- Enter a test PIN (e.g. `migration-test`), add a card, reload → card still there
  (proves `/api/cards` → `flashcards_api` → named DB). Check Network tab: `/api/cards/...` returns 200 JSON.
- `gcloud logging read 'resource.labels.service_name="flashcards-api"' --project radanalyzer --limit 20`
- Delete the test doc afterwards.

### 5. Move the custom domain
1. Firebase console → radanalyzer → Hosting → `ra-flashcards` → Add custom domain `flashcards.radanalyzer.com`.
   It will ask for a TXT verification record; add it at **Namecheap** (radanalyzer.com).
2. Remove the domain from the old site (`radanalyzer-flashcards`), then at Namecheap change
   `flashcards` CNAME from `radanalyzer-flashcards.web.app` to `ra-flashcards.web.app`
   (or the A records the console shows).
3. Wait for the certificate (minutes to ~24 h). Expect a short window of TLS errors.
4. Verify `https://flashcards.radanalyzer.com` serves from the new site (step 4 checks again).
Links on radanalyzer.com do not change — same hostname.

If you copied data in step 2, re-run the step 2 export/import after the cutover to
catch any writes that hit the old project during the switch.

### 6. Shut down the old project (after ~2 weeks of clean traffic on the new site)
1. Confirm zero requests on old Cloud Run `app` and old Hosting.
2. Final Firestore export to the bucket and keep it (cheap).
3. `firebase hosting:disable --project radanalyzer-flashcards`, delete function `app`.
4. Shut down project `radanalyzer-flashcards` (30-day recovery window). Its site ID
   `radanalyzer-flashcards` will not become reusable.
5. In this repo: make `radanalyzer` the default in `.firebaserc`, fold
   `firebase.radanalyzer.json` into `firebase.json`, update `deploy.md`.

## Rollback
Until step 5, nothing user-facing changed — just delete the new site, function and DB.
After step 5, point the Namecheap CNAME back to `radanalyzer-flashcards.web.app` and re-add
the domain on the old site (old project stays intact until step 6).
