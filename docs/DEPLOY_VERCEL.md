# Deploying BharaKorbo to Vercel

The project is already configured. No `vercel.json` is needed — Vercel detects
Flask from `requirements.txt` and looks for an `app` instance at a supported
entrypoint, which is exactly what `app.py` exports.

---

## Before you push: set up secrets locally

The MongoDB password is no longer hardcoded. Create your local secrets file:

```bash
cp api_keys.example.py api_keys.py     # Windows: copy api_keys.example.py api_keys.py
```

Open `api_keys.py` and fill in `MONGODB_URI`, `SECRET_KEY`, and optionally
`GOOGLE_MAPS_API_KEY`. That file is in `.gitignore`, so it never reaches
GitHub. `python app.py` then works exactly as before.

**Rotate the Atlas password first.** The one currently in your Git history has
been sitting in a Git repository, so treat it as compromised: Atlas → Database
Access → Edit User → new password, then put the new connection string in
`api_keys.py`.

If it is already committed in your Git history, changing the password is the
fix that matters — removing the file from future commits does not erase it
from earlier ones.

---

## Step 1 — Push to GitHub

```bash
git add .
git commit -m "Admin panel, live notifications, deploy config"
git push origin <your-branch>
```

Check that `api_keys.py` is **not** in the file list. If it was committed
before, untrack it:

```bash
git rm --cached api_keys.py
git commit -m "Stop tracking local secrets"
```

---

## Step 2 — Import the project on Vercel

1. vercel.com → **Add New → Project**
2. Import `CSE471-project`
3. Leave the framework preset as detected. No build command, no output
   directory, no root directory change.
4. Do **not** deploy yet — add the environment variables first (next step),
   or the first build fails with the `MONGODB_URI is not set` error.

---

## Step 3 — Environment variables

Settings → Environment Variables. Add all three for **Production, Preview and
Development**:

| Name | Value |
|---|---|
| `MONGODB_URI` | your Atlas connection string |
| `SECRET_KEY` | any long random string — keep it stable |
| `GOOGLE_MAPS_API_KEY` | your Maps Embed API key, or leave unset |

`SECRET_KEY` signs the session cookie. If it changes, every logged-in user is
logged out, so set it once and leave it.

You do **not** set `VERCEL` — Vercel sets that itself, and the code reads it to
switch into serverless mode.

---

## Step 4 — Let Vercel reach MongoDB

Atlas → **Network Access** → Add IP Address → **Allow access from anywhere**
(`0.0.0.0/0`).

Serverless functions get dynamic IPs, so an allowlist cannot work. Without
this every page times out with a server-selection error.

---

## Step 5 — Deploy, then seed the admin

Hit Deploy. When it finishes, create the admin account by running the seeder
**on your own machine**, pointed at the same Atlas database:

```bash
python bootstrap_admin.py
```

It is a one-off script, not something Vercel runs. It also auto-approves your
existing listings so the renter dashboard is not empty.

Then open your deployment URL, log in as the admin, and you land on `/admin`.

---

## What changed to make this work

| Problem on serverless | Fix |
|---|---|
| `os.makedirs("static/uploads")` at import crashed the app — the filesystem is read-only apart from `/tmp` | `UPLOAD_FOLDER` becomes `/tmp/uploads` when `VERCEL` is set |
| Files in `/tmp` are not covered by Flask's static handler | New `/media/<filename>` route serves from `UPLOAD_FOLDER`; `save_upload_file` now returns `/media/...` |
| 16 MB upload limit vs Vercel's 4.5 MB request cap | Limit drops to 4 MB on serverless, so the browser fails fast instead of mid-upload |
| Socket.IO pushes are unreliable across function instances | `init_realtime` returns `None` on serverless; the bell polls instead |
| Credentials hardcoded in `app.py` | `get_secret()` — env var first, then git-ignored `api_keys.py` |

---

## Known limitations of the Vercel deployment

**Uploaded images disappear.** They are written to `/tmp`, which is wiped when
the function recycles. For your demo, use the **Media URLs** field on the
listing form — paste an image link and it persists. A permanent fix means an
object store like Cloudinary or S3.

**Notifications arrive within 20 seconds, not instantly.** The bell polls
`/api/notifications`. Nothing is lost — alerts are written to MongoDB first
and pushed second, so the database is always the source of truth — but the
live toast does not fire.

**Cold starts.** The first request after idle pays a container start plus the
Atlas handshake. If you see a 504, raise Settings → Functions → Function Max
Duration to 30–60 seconds.

### If you want the instant toast for your demo

Deploy to **Render** instead, which runs a real long-lived process:

1. `pip install gunicorn eventlet` and add both to `requirements.txt`
2. Create a `Procfile` containing:
   `web: gunicorn -k eventlet -w 1 app:app`
3. Same three environment variables, same Atlas network setting

The `-w 1` matters: multiple workers each hold their own set of sockets, and
sharing rooms between them needs Redis. One worker keeps it simple.

Everything else in the codebase is identical — no code changes needed to move
between the two hosts.
