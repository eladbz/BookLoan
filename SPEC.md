# Book Loan System — Specification

> A specification of the existing application, written so the system can be re-implemented
> from scratch (in any stack) without reading the current code. It captures **what the system
> does and why**, the **exact business rules**, the **data contracts**, and notes where the
> current implementation is fragile so a rewrite can improve on it.

---

## 1. Purpose & Context

The application automates the **textbook lending ("book loan") program** at the **David Yalin
school**. At the start of the school year, staff hand out sets of loaned textbooks to students.
The app is the point-of-distribution tool used by staff: they look a student up, confirm the
student's identity, record who physically received the books, and prevent the same student from
receiving books twice.

- **Audience / users:** a small number of school staff operating a distribution desk. Not students.
- **Language & direction:** the entire UI is **Hebrew, right-to-left (RTL)**. All user-facing
  strings, table headers, and data column names are in Hebrew.
- **Scale:** ~1000 students, a handful of staff users, one distribution event per year.
  Low concurrency, low traffic.
- **Hosting:** self-hosted / platform-agnostic. The system must **not** depend on any Google
  Cloud Platform service (see §8). It should run anywhere a container can run.

---

## 2. Roles & Permissions

There are two effective roles:

| Role | Who | Capabilities |
|------|-----|--------------|
| **Staff user** | Any non-admin account in the users store | Log in, look up students, record a distribution, view the status table, download the status CSV. |
| **Admin** | Any account flagged `is_admin` | Everything above, **plus** reset all distributions, upload/replace the student roster, manage staff accounts, and configure school branding (name + logo). |

- Admin is an **`is_admin` flag (role) on the user record**, not a hard-coded username. There may
  be more than one admin.
- **First-run bootstrap:** if the users store contains **no admin**, the application enters a
  one-time **setup flow** that forces creation of the first admin account before anything else can
  be used (see §3.1). Once at least one admin exists, the setup flow is never shown again.
- There is no public self-service registration. After bootstrap, additional accounts (staff or
  admin) are created by an existing admin (see §7).

---

## 3. Core Workflows

### 3.0 First-Run Setup (admin bootstrap)

On every request, the system checks whether **any admin account exists**.

- **If no admin exists:** all routes redirect to a **setup page** that asks for a username +
  password (and confirmation) to create the **first admin**. No login is required to reach it
  (there is no one to log in as yet). Submitting it creates an admin account, logs that user in,
  and proceeds to the main screen.
- **If an admin already exists:** the setup page is unavailable (redirects to login/home). This
  prevents anyone from creating a privileged account after bootstrap.
- This flow replaces the previous out-of-band "run a script to create the first user" step.

**Concurrency (must handle atomically).** Two staff opening the freshly deployed app at the same
time can both reach the setup page and both submit. The backend must make "create the first
admin" a single atomic operation so this cannot produce two admins or a crash:
- Enforce a **unique constraint on `username`** and perform the create inside a transaction (or an
  atomic "create admin only if zero admins exist" check-and-insert).
- The **first** submission wins and is logged in as admin. The **second** must **fail gracefully**
  — either treat the now-existing admin as already-created and redirect the loser to the login
  page with a clear message ("An administrator already exists — please log in"), or, if their
  chosen username is unique, create them as a normal staff account; do **not** 500.
- After the first admin exists, the setup route is closed for everyone (per the rule above).

### 3.1 Authentication

- Unauthenticated users hitting any protected page are redirected to the **login page**.
- Login form: **username** + **password**. On success, a session is established and the user is
  redirected to the main "receive books" screen. On failure, the form re-renders with a flash
  message: *"Invalid username or password"* (currently English; should be Hebrew in a rewrite).
- An already-authenticated user visiting the login page is redirected to the main screen.
- **Logout** clears the session and returns to login.
- Passwords are stored only as salted hashes (never plaintext). Verification compares the
  submitted password against the stored hash.

### 3.2 Receive Books (the primary screen) — `/receive-books`

This is a **two-step form** on a single route. The screen also shows a **distribution
statistics panel** (§3.2.1) above/alongside the form.

**Step 1 — Lookup.** The staff member enters:
- **Student national ID** (`תעודת זהות`): exactly **9 digits**, enforced client-side. Israeli IDs
  commonly have **leading zeros** (e.g. `001234567`), so the ID is a **9-character string**, not a
  number — see the ID-handling rule in §4.1. Lookup must zero-pad/normalize the entered value to 9
  characters before matching, so `1234567` and `001234567` resolve to the same student.
- **Grade** (`שכבה`): a dropdown (see grade mapping in §5).
- **Class number** (`מספר כיתה`): a dropdown 1–7. Disabled/ignored when the grade is the
  special "א" grade.

On submit, the system looks the student up by **(id, grade, class)**. Possible outcomes:
1. **Not found** → flash *"תלמיד %s לא נמצא. אנא בדוק את הפרטים ונסה שוב"* and return to the empty form.
2. **Found but already received books** → flash *"התלמיד %s כבר קיבל ספרים הושאל ע״י "* + the
   name of the person who received them, and return to the empty form. (This is the
   double-distribution guard.)
3. **Found and not yet distributed** → render Step 2 showing the student's details
   (name, id, formatted grade+class string).

**Step 2 — Confirm.** The student-details card includes a **"receiver name"** (`שם המקבל`) field —
the name of the person physically collecting the books (often a parent/guardian). Rules:
- Receiver name must be **at least two words**, each word **≥ 2 characters** (validated
  client-side; the confirm button stays disabled until valid).
- Hidden fields carry the student id and student name through to submission, plus a `confirm`
  flag distinguishing Step 2 from Step 1.
- On confirm, a distribution record is appended (see §4.3) and the user sees the success flash
  *"הספרים הושאלו בהצלחה!"*, returning to the empty lookup form.

> **Note / current gap:** the "already received" check happens only during Step 1 lookup, not at
> confirm time. A rewrite should re-check (and ideally enforce uniqueness at the storage layer)
> at confirm time to close the race where the same student is confirmed twice.

#### 3.2.1 Distribution Statistics Panel (on the main screen)

The main screen displays a live summary of **how many students have already loaned (received)
their books**, broken down **by grade** and as a **grand total**.

- **Per-grade breakdown (required format):** one entry per grade level **א–ו**, each showing
  **received / total-in-grade** plus a **percentage** — e.g. *"ג: 68 / 90 (76%)"*. Use the Hebrew
  grade letters (per the §5 mapping), in grade order א→ו.
  - **`received`** = students of that grade with a distribution record.
  - **`total-in-grade`** (the denominator) = the number of students of that grade in the
    **current roster** (§4.1).
  - **`percentage`** = `received / total-in-grade`, rounded to a whole number; display **0%** when
    a grade has no students (never divide by zero / show `NaN`).
- **Total (required):** a prominent grand total in the same format — **total received / total
  roster size (overall %)**, e.g. *"סה״כ: 390 / 1000 (39%)"*.
- The panel reflects the **current** state and updates after each confirmed distribution (i.e. it
  is recomputed on each page load / after a successful confirm).

**Data implication (mandatory design).** The **numerator** (`received` per grade) is computed from
the **grade snapshot stored on each distribution record** at confirm time (§4.3) — **not** by
joining back to the current roster. This is mandatory: a student may be in 2nd grade this year,
receive books, and then the roster is replaced for the new school year; an on-read join would
break or misrepresent that historical count. Snapshotting grade (and class) at the moment of
distribution is the only way to keep an immutable, correct audit/statistics trail.

The **denominator** (`total-in-grade`) comes from the **current roster** (§4.1) — it is the count
of students of that grade in the active roster. So if the roster is replaced while distributions
exist, denominators (and percentages) shift accordingly — this is expected.

Because numerator and denominator come from different sources, they can disagree: a student who
received books but is **no longer in the current roster** is counted in the numerator/total but
not in the denominator (see the orphaned-record rule in §3.6). This can make a grade's
`received` exceed its `total-in-grade` (>100%); the UI must tolerate this rather than break, and
the upload flow should warn about it.

**1st grade (א)** is its own bucket (stored grade `7`, class-less per §5); grades ב–ו map from
stored grade numbers `1–5`.

### 3.3 Status — `/status`

- Shows a table of **all distributions** with columns: **date, student id, student name, receiver**.
- The table is **client-side sortable** by clicking any column header (date sorts
  chronologically; other columns sort as Hebrew-locale strings; clicking toggles asc/desc).
- A **"Download CSV"** button exports the currently displayed table to a CSV file named
  `distribution-status_YYYY-MM-DD.csv`. The export quotes every field and prepends a **UTF-8 BOM**
  so Hebrew opens correctly in Hebrew Excel.
- **The exported column headers must be the Hebrew names from the §4.3 contract**
  (`תעודת זהות, שם תלמיד, מקבל, זמן קבלה`, plus the snapshot columns if exported) — not the
  internal English keys — since the audience uses Hebrew Excel. IDs must export as text with
  leading zeros preserved (§4.1).

### 3.4 Admin: Reset — `/reset`

- **Admin only.** Non-admins get a flash *"You do not have permission…"* and are redirected to status.
- Clears all distribution records (keeps the header/empty schema), then flashes
  *"File reset successfully"* and redirects to status. Used to wipe data between events/test runs.

### 3.5 Admin: Distributions Bulk Replace (maintenance API)

- **Admin only.** A maintenance endpoint to **overwrite** the entire distributions dataset
  (useful for migrating/restoring recorded data). This is distinct from the self-serve **roster**
  upload in §3.6.
- Accepts a distributions CSV (columns per §4.3) and **replaces** the dataset atomically.
- Validates the header's first four columns are exactly
  `['תעודת זהות', 'שם תלמיד', 'מקבל', 'זמן קבלה']`; rejects malformed input with a `4xx` and a
  clear message; returns the number of data rows written.
- The current implementation is a raw-`text/csv`-body API; a rewrite **should** front it with the
  same confirm + re-auth UI as §3.6 (it is destructive). Non-admins are blocked (HTML flash for
  browser flows, `403` for any API flow).

### 3.6 Self-Serve Student Roster Upload — `/upload-roster`

The start-of-year flow for loading/refreshing the **~1000-student roster**. This is the feature
that lets staff maintain the student list themselves instead of an engineer hand-placing a CSV.

- **Who:** **admin only.** A non-admin cannot reach the page (redirect + flash for browser flows).
- **Input format:** an **Excel `.xlsx` file** "in a specific format" — the **student roster
  format** of §4.1, i.e. first worksheet with header columns exactly `ת.ז תלמיד, שם תלמיד, שכבה`,
  one student per row, `שכבה` holding whitespace-separated grade + class. This is the school's
  file uploaded **as-is**, with no manual CSV conversion. The page must show the expected format
  and, ideally, offer a downloadable `.xlsx` template.
- **Upload mechanism:** a normal **multipart file upload** (a file picker in the UI), not a raw
  request body.
- **Validation (before anything is written):**
  - **Blocking (reject the whole file):** a missing/empty file, a non-`.xlsx`/unreadable workbook,
    or a wrong/missing header on the first worksheet. These mean the file isn't a usable roster.
  - **Non-blocking (warn only, import still proceeds):** per-row issues such as a `תעודת זהות`
    that fails the Luhn check (§5.2) or a `שכבה` that doesn't parse cleanly. List them in the
    preview (row number + reason) so the admin sees them, but they **do not stop the import** — the
    school's file is the source of truth and may contain edge-case data.
  - Show a **preview / summary** (e.g. "1023 students will replace the current 998") before commit,
    including any non-blocking warnings.
- **Explicit authorization (required to commit):** the upload only takes effect after the admin
  **explicitly confirms** — they must acknowledge that this **overwrites the existing roster**
  (an explicit "I authorize replacing the roster" confirmation) **and re-enter their password**.
  Both gates are required. No confirmation → no change.
- **Effect:** on confirm, the roster is **replaced** (full overwrite, not a merge) **atomically**
  (write temp file in the destination directory, then atomic rename) so readers never see a
  partial file. Show a success summary (rows written). Existing **distributions are untouched.**
- **Orphaned distributions (business rule).** Because the roster is a full overwrite while
  distributions persist, a new roster may **omit a student who already received books** (e.g. a
  mid-event re-upload that adds 5 new students but accidentally drops others). Required behavior:
  - **Never delete or silently lose distribution records** when the roster changes — distributions
    are the authoritative loan log.
  - During upload, **compute and warn** about any existing distribution whose student ID is **not
    present in the new roster** (e.g. "⚠ 3 students who already received books are missing from
    this roster: …"). Surface this in the preview **before** the admin authorizes the overwrite.
  - Such orphaned records **still count** in the statistics **numerator/total** (they did receive
    books), even though they no longer contribute to any grade's **denominator** (current roster).
    This is the source of the possible >100% case noted in §3.2.1 — by design, not a bug.
  - Because grade/class are **snapshotted** on the distribution record (§4.3), an orphaned record's
    grade bucket is still known and correctly attributed without the roster.
- **Auditing (recommended):** record who replaced the roster and when.

---

### 3.7 Admin: School Branding Settings — `/settings`

Admins can configure how the school is presented in the UI:

- **School name** (text): replaces/accompanies the system title shown in the header and page
  titles. Stored in persistent settings (see §4.4) and rendered everywhere the app name appears.
- **School logo/image:** an admin can **upload a new logo image** that replaces the one shown in
  the header. Validate it is an image (allowed types e.g. JPG/PNG, with a sane size limit), store
  it in persistent storage, and serve it as the header logo. The previous hard-coded
  `logo.jpg` becomes an admin-managed asset with a sensible default if none is set.
- **Who:** admin only. Changes take effect immediately for all users.

## 4. Data Model & Storage

The system is **file-based (CSV)** today — there is no database. A rewrite is free to move to a
real datastore, but must preserve the column semantics below because external CSVs (uploads,
downloads, the school's source files) depend on them.

### 4.1 Students (roster source data) — Excel `.xlsx`

The roster the school provides is an **Excel workbook** (e.g. `students.xlsx`), **not** a CSV.
The first worksheet (named `students`) has a header row, then one student per row. Columns:

| Column (Hebrew) | Meaning | Format |
|-----------------|---------|--------|
| `ת.ז תלמיד` | Student national ID | 9-digit integer |
| `שם תלמיד` | Student full name | text |
| `שכבה` | Grade + class, whitespace-separated | e.g. `"4  3 "` = grade 4, class 3 |

- The `שכבה` cell packs **grade and class** into one string with **irregular whitespace** (one or
  more spaces, and possible **leading/trailing spaces**). Parsing must trim and split on
  runs of whitespace, then parse two integers. Do not assume a single, clean separator.
- **ID handling — treat as a 9-character string, never an integer (critical).** Israeli national
  IDs (`תעודת זהות`) frequently start with **one or two leading zeros** (e.g. `001234567`). Excel
  often stores the ID as a numeric cell, which silently drops leading zeros (`001234567` →
  `1234567`). The application **must left-pad every ID to 9 characters** on import and keep it a
  **string** through the entire lifecycle — Excel parsing, storage, lookup matching, distribution
  records, and the 9-digit client/server validation. Never round-trip an ID through an integer
  type. This same rule applies to IDs read from the distributions store (§4.3).
- ~1000 rows. Provided by the school, now maintained via the self-serve roster upload (§3.6).
- **Note:** the *current* code reads `students.csv` (an intermediate CSV exported from this
  workbook). A rewrite should read the **Excel file directly** so staff upload the school's file
  as-is, with no manual CSV conversion step.

### 4.2 Users

One row/record per account. Fields:

| Field | Meaning |
|-------|---------|
| `username` | Login name (unique) |
| `password_hash` | Salted password hash (never plaintext) |
| `is_admin` | Boolean role flag — `true` grants admin capabilities (§2) |

The legacy `users.csv` had only `username, password_hash`; the rewrite adds `is_admin`. The
first admin is created by the first-run setup flow (§3.0).

### 4.3 Distributions (the system's mutable state) — `distributions.csv`

UTF-8. Columns (order matters — they are the upload/download contract):

| Column (Hebrew) | Meaning | Format |
|-----------------|---------|--------|
| `תעודת זהות` | Student ID | **9-character string** (zero-padded — see §4.1) |
| `שם תלמיד` | Student name | text |
| `מקבל` | Receiver name (who collected the books) | text, ≥2 words |
| `זמן קבלה` | Timestamp received | `YYYY-MM-DD HH:MM:SS` |
| `שכבה` *(new)* | Grade **snapshot** at time of distribution | Hebrew letter א–ו (or the grade level) |
| `כיתה` *(new)* | Class **snapshot** at time of distribution | integer; `0` for 1st grade (א) |
| `נרשם ע״י` *(new)* | Staff operator who recorded it | username (§ "record the operator") |

- A new record is **appended** on each confirmed distribution.
- **Grade & class are stored as an immutable snapshot** (mandatory — see §3.2.1). They are
  captured from the matched roster student **at confirm time** and never recomputed by joining to
  the roster later. This keeps historical statistics and the audit trail correct even after the
  roster is replaced for a new school year. (The legacy schema had only the first four columns;
  the snapshot columns are added by the rewrite.)
- "Already received" is determined by the presence of **any** row with a matching student ID.
- Internally these Hebrew columns are mapped to English keys for the status view:
  `student_id, student_name, receiver, date`.

### 4.4 School Settings (admin-configurable)

Persistent application settings managed via §3.7:

| Setting | Meaning | Default |
|---------|---------|---------|
| `school_name` | Display name shown in header/title | the generic system title |
| `logo` | Header logo image (uploaded asset) | a bundled default logo |

Store these so they survive restarts and apply to all users (a small settings table/record or a
JSON/config file alongside the data, plus the uploaded image in persistent storage).

---

## 5. Business Rules

### 5.1 Grade Mapping (critical, easy to get wrong)

The school's grade taxonomy and the UI/storage representations do **not** line up 1:1, and the
**stored grade number is offset from the real grade level**. This is the single most error-prone
part of the system and must be reproduced exactly.

**Grade levels.** The school covers grades **1 through 6**, written in Hebrew as the letters
א (1st) through ו (6th): `א=1, ב=2, ג=3, ד=4, ה=5, ו=6`.

**Key facts about the data:**
- In the roster's `שכבה` cell, the **stored grade number is the real grade minus one** for grades
  2–6 — i.e. stored `1` means **2nd grade (ב)**, stored `2` = 3rd (ג), … stored `5` = 6th (ו).
- **1st grade (א)** is the exception: it is stored as **`7` with class `0`** (`"7  0"`), because
  **first-graders are not split into classes** — they have no class number.

**The full mapping (single source of truth):**

| Real grade | Hebrew letter | Stored `שכבה` grade number | Class | Form dropdown value |
|-----------|---------------|----------------------------|-------|---------------------|
| 1st | א | `7` | always `0` (no class) | `0` |
| 2nd | ב | `1` | 1..n | `1` |
| 3rd | ג | `2` | 1..n | `2` |
| 4th | ד | `3` | 1..n | `3` |
| 5th | ה | `4` | 1..n | `4` |
| 6th | ו | `5` | 1..n | `5` |

Rules to implement:
- **Lookup matching:** the form dropdown sends `0..5`. Values `1..5` are used **as-is** to match
  the stored grade number (so they match 2nd–6th grade). The value `0` (UI "א", 1st grade) is
  **remapped to stored grade `7`** and its **class forced to `0`** — for 1st grade the class
  dropdown is disabled and ignored.
- **Display string** (`grade_str`) shown on the confirm card:
  - If the (remapped) stored grade is `7` (1st grade) → display just `"א"` (no class).
  - Otherwise → `"<letter>'<class>"` using the letter map below. Example: stored grade `1`,
    class `2` → `"ב'2"` (a 2nd-grade, class-2 student).
- **Stored-grade-number → Hebrew letter map:** `7→א, 1→ב, 2→ג, 3→ד, 4→ה, 5→ו`.

> A rewrite should collapse these encodings into **one** canonical grade representation (e.g. the
> real grade level 1–6, with 1st grade flagged as class-less) and convert only at the edges —
> rather than carrying the offset/`7`-for-1st-grade quirk through the whole codebase. But the
> **roster file contract must still be honored on import**: stored `1..5` → grades 2..6, and
> `"7  0"` → 1st grade with no class.

### 5.2 Israeli National ID Validation (Luhn check digit)

The student ID (`תעודת זהות`) is an Israeli ID number whose **last digit is a check digit**
computed with the **Israeli variant of the Luhn algorithm**. The app must reject IDs that are the
right length but mathematically invalid (typos, transposed digits), not just non-9-digit input.

**Algorithm (the Israeli "control digit" check):**
1. Normalize the input: strip spaces/non-digits, then **left-pad with zeros to 9 digits**
   (per §4.1). If it is not 9 digits after that, it is invalid.
2. Walk the 9 digits left→right. Multiply each digit by an alternating weight of **1, 2, 1, 2, …**
   (first digit ×1, second ×2, …).
3. For each product, if it is **> 9**, replace it with the **sum of its digits** (equivalently,
   subtract 9).
4. **Sum** all the resulting values.
5. The ID is **valid iff that sum is divisible by 10** (`sum % 10 == 0`).

**Where it applies:**
- **Lookup (§3.2, Step 1):** validate on the client (immediate feedback) **and re-validate on the
  server** (client checks are bypassable). On failure show a clear Hebrew message, e.g.
  *"מספר תעודת הזהות אינו תקין"* ("the ID number is not valid"), and do **not** run the student
  lookup.
- **Roster import (§3.6):** a row whose `תעודת זהות` fails the Luhn check is shown as a **non-blocking
  warning** in the preview (row number + reason) so bad IDs in the source file are surfaced, but it
  **does not block the import** — the roster (including those rows) is imported as-is once the admin
  authorizes the overwrite. Rationale: the school's file is the source of truth and may legitimately
  contain edge-case or imperfect IDs; the app warns rather than refusing to load the roster.

> Validity ≠ existence: a Luhn-valid ID may still not match any roster student (that is the
> "not found" path). The Luhn check only catches malformed/mistyped IDs early.

---

## 6. URL / Route Map

| Route | Methods | Auth | Purpose |
|-------|---------|------|---------|
| `/health` | GET | public | Liveness/health check for the host & UptimeRobot (§8); returns `200` quickly, no auth, no DB-heavy work |
| `/setup` | GET, POST | public *(only when no admin exists)* | First-run admin bootstrap (§3.0) |
| `/login` | GET, POST | public | Authenticate |
| `/logout` | GET (POST preferred) | public | End session |
| `/` , `/index` | GET | required | Redirect to `/receive-books` |
| `/receive-books` | GET, POST | required | Two-step lookup + confirm |
| `/status` | GET | required | Distributions table + CSV download |
| `/reset` | POST | admin | Clear all distributions (with confirmation) |
| `/upload-roster` | GET, POST | admin | Self-serve roster upload: preview → confirm + re-auth → atomic replace (§3.6) |
| `/upload-distributions` | GET, POST | admin | Maintenance: replace distributions dataset (§3.5) |
| `/settings` | GET, POST | admin | School name + logo (§3.7) |
| `/users` | GET, POST | admin | Manage staff/admin accounts (§7) |

UI pages are **server-rendered HTML templates** with **flash messages** for all user feedback.
Route names are illustrative; preserve the behavior, not the exact paths.

---

## 7. Operational / Admin Tooling

- **First admin:** created via the first-run setup flow (§3.0) — no script required.
- **User management (in-app):** admins create additional staff/admin accounts and reset
  passwords through an **admin UI** (`/users`). Creating a user hashes the password, enforces
  unique usernames, and sets the `is_admin` flag. At least one admin must always remain (block
  removing/demoting the last admin).
- **Roster maintenance:** self-serve via `/upload-roster` (§3.6).
- **Test-data generation:** a developer-only helper may still generate fake distribution records
  for local testing; it is not part of the deployed app.

---

## 8. Deployment & Runtime

**Requirement: no Google Cloud Platform.** Remove every GCP dependency from the current
project — Cloud Run, Google Container Registry, the GCP GitHub Actions deploy workflow,
`app.yaml` (App Engine), `build-n-deploy.sh`, and the committed service-account key JSON.

**Deployment target: Render.com.**

- **Web stack:** a server-rendered web app (current: Flask + Flask-Login + Jinja + Bootstrap,
  served by gunicorn — any equivalent is fine). Self-host static assets (don't hard-require a
  CDN, so the app works without external network access).
- **Service type:** a Render **Web Service**, deployed either from the `Dockerfile` or as a native
  Python service. It must bind to the host-provided **`PORT`** env var (Render sets this) and
  listen on `0.0.0.0`.
- **Blueprint:** define the service declaratively in a **`render.yaml`** committed to the repo so
  the service, disk, env vars, and health check are reproducible.
- **Persistence (free tier → managed PostgreSQL).** Render's container filesystem is **ephemeral**
  — wiped on every deploy/restart, and free web services have **no persistent disk** option. So
  **all mutable state lives in a managed PostgreSQL database**: distributions, users, roster,
  school settings, **and the uploaded logo** (stored as bytes in the DB). `render.yaml` provisions
  a **free Render PostgreSQL** instance and injects its connection string as `DATABASE_URL`.
  Nothing is written to local disk for durability, so the whole stack runs on the **free tier**.
  - The app uses **SQLAlchemy**: `DATABASE_URL` (PostgreSQL) in production, a local **SQLite** file
    for development — same code both ways. The legacy `postgres://` scheme is normalized to
    `postgresql://`.
  - The only filesystem use is a **transient** staging dir for a roster file held between the
    preview and confirm steps; losing it just means "re-upload", so ephemeral storage is fine.
- **Config via environment (set in Render):** `SECRET_KEY` (required — no insecure default in
  production), `PORT` (provided by Render), and `DATABASE_URL` (provided by the Render database).
  Keep all secrets in Render's env/secret settings, never in the repo.
- **Health check:** configure Render's health check path to **`/health`** (§6) so failed
  deploys are caught and unhealthy instances are restarted.
- **Auto-deploy:** enable deploy-on-push to `main` (Render's native Git integration) — no GCP
  CI/CD pipeline needed.

### 8.1 Uptime Monitoring — UptimeRobot

- Configure an **UptimeRobot** HTTP(s) monitor against the public Render URL's **`/health`**
  endpoint, checking **every 5 minutes**.
- Purpose is twofold: (1) alert on outages, and (2) **keep the service warm** — Render web
  services (especially lower tiers) **spin down when idle** and incur a cold-start delay on the
  next request; a 5-minute health ping keeps the instance from idling out during school hours.
- `/health` must be **unauthenticated, fast, and side-effect-free** (a simple `200 OK`), so the
  monitor never trips on auth redirects and never mutates data.
- Set an alert contact (email/etc.) in UptimeRobot so staff are notified if the service is down.

---

## 9. Known Issues & Things to Fix in a Rewrite

These are real defects/fragilities in the current implementation — call-outs for the rewrite:

1. **Persistence must survive restarts.** CSV files on an ephemeral container filesystem can lose
   recorded distributions. Use a **database** (or a persistent volume) for distributions, users,
   roster, and settings (see §8).
2. **Path/config inconsistency.** The app computes data-file paths relative to the source
   directory, while the container seeds files into a different directory and copies others to the
   app root — these don't reliably line up. Centralize all paths in config, environment-driven.
3. **Double-distribution race.** The "already received" guard runs only at lookup, not at
   confirm. Enforce uniqueness at the storage layer (unique constraint on student id) and
   re-check at write time.
4. **No CSRF protection** on state-changing POST forms — add it.
5. **`/reset` is a destructive GET** today — make it POST + confirmation.
6. **No server-side validation** of the 9-digit ID or the receiver-name rule; both are
   client-side only and trivially bypassed. Re-validate everything on the server (including
   roster-upload rows, §3.6).
7. **Concurrency on CSV writes.** Distribution appends are read-modify-write and not safe under
   concurrent requests. A database resolves this; otherwise serialize writes + atomic rename.
8. **Mixed languages in flash messages** (some English, some Hebrew). Standardize on Hebrew.
9. **A minor JS bug** in receiver-name validation sets a non-existent property (`confirmButton.d`)
   on the too-few-words path. Reproduce the *intended* behavior (disable until valid), not the bug.
10. **Secrets committed to the repo** (a GCP service-account key JSON, `.env`). The rewrite must
    keep all secrets out of source control; the exposed GCP key should be **revoked/rotated** and,
    since GCP is being removed entirely, deleted.

**Resolved by the new requirements:** hard-coded admin → `is_admin` role + first-run bootstrap
(§2, §3.0); engineer-placed roster → self-serve upload (§3.6); GCP coupling → removed (§8).

---

## 10. Acceptance Criteria (behavioral, for the rewrite)

A re-implementation is correct if:

- **First run, no admin:** every route redirects to the setup page; submitting it creates the
  first admin, logs them in, and the setup page is then permanently unavailable.
- An unauthenticated user (after bootstrap) can only reach the login page; all other pages
  redirect to login.
- Valid credentials log in; invalid ones re-show the form with an error; logout ends the session.
- Looking up an existing, not-yet-distributed student by (id, grade, class) shows the correct
  name and a grade string formatted per §5.
- Entering an ID that fails the **Israeli Luhn check digit** (§5.2) is rejected with a clear Hebrew
  message and does not run a lookup — validated both client- and server-side; leading-zero IDs
  (e.g. `001234567`) are normalized to 9 chars before the check.
- Looking up a Luhn-valid but non-existent student shows the "not found" message.
- Looking up a student who already received books shows the "already received" message **including
  the original receiver's name**, and does not allow a second distribution.
- Confirming a distribution requires a receiver name of ≥2 words (each ≥2 chars), appends a record
  with the correct four fields and a timestamp, and shows the success message.
- The main screen shows a statistics panel with **received / total-in-grade (percentage)** per
  grade (א–ו) and a **grand total** in the same format, reflecting the current data, updating
  after each confirmed distribution, and showing **0%** (not `NaN`) for an empty grade.
- The status page lists all distributions, is sortable by every column, and downloads a
  BOM-prefixed, fully-quoted UTF-8 CSV named `distribution-status_<today>.csv`.
- Admin-only: reset clears all records (POST + confirmation); the distributions maintenance
  replace validates the header, rejects malformed input with `4xx`, and atomically replaces the
  dataset returning a row count.
- **Roster upload (admin):** uploading a valid roster `.xlsx` shows a preview, requires an explicit
  overwrite confirmation **and** password re-entry, then atomically **replaces** the roster
  (~1000 students) without touching distributions; invalid files are rejected with row-level
  errors and no data is changed.
- **School branding (admin):** changing the school name and uploading a new logo persist across
  restarts and appear for all users; sensible defaults apply when unset.
- **Account management (admin):** an admin can create staff/admin accounts; the last admin cannot
  be removed/demoted.
- Non-admins are blocked from setup, reset, roster/distribution uploads, settings, and user
  management.
- **No GCP dependency remains** anywhere in the codebase or deployment.
- **Render-deployable (free tier):** the app binds to Render's `PORT`; a committed `render.yaml`
  defines a free web service **plus a free managed PostgreSQL** database wired via `DATABASE_URL`;
  and all mutable data (incl. the uploaded logo) persists across redeploys in the database, not on
  the ephemeral filesystem.
- **Health check:** `GET /health` returns `200` without auth, fast and side-effect-free; it is
  wired as Render's health-check path and polled by an UptimeRobot monitor every 5 minutes.
- The entire UI renders in Hebrew, RTL.
