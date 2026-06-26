# Book Loan System — David Yalin School

A Hebrew/RTL web app for running the school's start-of-year textbook lending
("book loan") program. Staff look a student up by ID + grade + class, confirm who
collected the books, and the app records it while preventing double-distribution.
See [SPEC.md](SPEC.md) for the full functional specification.

## Stack

- **Backend:** Python / Flask + Flask-Login + Flask-WTF (CSRF) + Flask-SQLAlchemy
- **Storage:** SQLAlchemy — **PostgreSQL in production** (Render's free managed
  database), **SQLite locally** (same code). Holds users, roster, distributions,
  settings, and the uploaded logo (stored as bytes), so nothing depends on a
  persistent disk — it runs on Render's **free tier**.
- **Frontend:** server-rendered Jinja templates + Bootstrap 5 (RTL) + HTMX
  (vendored/self-hosted under `app/static/vendor/`)
- **Deploy:** Docker container on Render.com (`render.yaml`), health check at
  `/health`, kept warm by an UptimeRobot monitor

## Running locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python run.py            # http://127.0.0.1:5000
```

Locally the data goes into a SQLite file at `./data/books.sqlite3` (no setup
needed). Set `DATABASE_URL` to a PostgreSQL URL to use Postgres instead. On first
run the app has no admin, so every page redirects to `/setup` to create the first
admin account. After that:

1. **Settings** — set the school name and upload a logo.
2. **Students** — upload the school's roster `.xlsx`
   (columns: `ת.ז תלמיד`, `שם תלמיד`, `שכבה`).
3. **Users** — add staff accounts.

### With Docker (Postgres via DATABASE_URL)

```bash
docker build -t book-loan .
docker run -p 8080:8080 \
  -e SECRET_KEY=change-me \
  -e DATABASE_URL=postgresql://user:pass@host:5432/bookloan \
  book-loan
```

## Deployment (Render.com — free tier)

`render.yaml` defines a free Docker web service **plus a free managed PostgreSQL
database**, wired together via `DATABASE_URL`, with a generated `SECRET_KEY` and a
`/health` check. Because all data (including the logo) lives in Postgres, no
persistent disk is needed — it runs entirely on the free tier. Push to `main` to
auto-deploy.

Configure an UptimeRobot HTTP monitor on `https://<your-app>.onrender.com/health`
every 5 minutes (outage alerts + keeps the free instance warm so it doesn't spin
down).

> Free-tier caveats: the web service sleeps after ~15 min idle (the UptimeRobot
> ping mitigates this), and Render's free PostgreSQL has storage/retention limits
> — fine for this app's scale, but review them before relying on it long-term.

## Configuration (environment variables)

| Var            | Purpose                                          | Default            |
|----------------|--------------------------------------------------|--------------------|
| `SECRET_KEY`   | Flask session signing (**set in prod**)          | insecure dev value |
| `DATABASE_URL` | PostgreSQL connection string (Render provides it) | local SQLite file  |
| `PORT`         | Port to bind (Render sets this)                  | `8080` (Docker)    |
| `TMP_DIR`      | Scratch dir for staged roster uploads (transient) | system temp dir   |

## Security note

A GCP service-account key was previously committed to this repo. It has been
removed; **revoke/rotate that key** if it hasn't been already.
