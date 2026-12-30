# Database (Neon PostgreSQL 18) & Daily Local Backup Setup

This guide covers running **Atithi Desk (L. R RESIDENCY)** with **Neon PostgreSQL 18** and automated **daily local backups** on both **macOS** (development) and **Windows** (hotel PC).

---

## Key Paths (Windows Task Scheduler)

Assuming the repository is copied to `C:\LR-Residency`:

| Setting | Value |
| --- | --- |
| **Program / script (`.bat`)** | `backend\scripts\backup_neon_to_local.bat` *(full example: `C:\LR-Residency\backend\scripts\backup_neon_to_local.bat`)* |
| **Start in (folder)** | `backend\scripts` *(full example: `C:\LR-Residency\backend\scripts`)* |
| **Backup `.sql` files** | `backend\backups\lr_residency_YYYY-MM-DD_HHMMSS.sql` |
| **Backup logs** | `backend\backups\logs\backup_YYYY-MM-DD_HHMMSS.log` |
| **Local backup DBs** | `lr_residency_backup_YYYYMMDD_HHMMSS` |
| **Retention** | Last **14** good backups **plus the first good backup of each month** (and matching local backup databases). Older ones are deleted **only after** dump, restore, and row-count check all succeed. |
| **Size Warning** | Logs a `[WARNING]` line whenever a `.sql` dump exceeds **100 MB** (backup still completes). |

---

## Environment Variables (`backend/.env`)

Never commit `backend/.env` or paste passwords into code/logs/chat.

```env
# App (Neon pooled connection string)
DATABASE_URL=postgresql://USER:PASSWORD@HOST-pooler.REGION.aws.neon.tech/neondb?sslmode=require

# Alembic migrations & weekly backup (Neon direct / unpooled connection string)
DIRECT_DATABASE_URL=postgresql://USER:PASSWORD@HOST.REGION.aws.neon.tech/neondb?sslmode=require

# Local PostgreSQL 18 binary folder (leave blank if pg_dump/psql are already on PATH)
PG_BIN_DIR=
LOCAL_PG_HOST=127.0.0.1
LOCAL_PG_PORT=5432
LOCAL_PG_USER=postgres
LOCAL_PG_PASSWORD=
```

---

## macOS Setup (Development & Testing)

1. **Install PostgreSQL 18**
   ```bash
   brew install postgresql@18
   ```
   Optional — start a local Postgres server so the backup script can test full restore locally:
   ```bash
   brew services start postgresql@18
   ```
   *(On Homebrew macOS, `LOCAL_PG_USER` is usually your macOS username and `LOCAL_PG_PASSWORD` can stay blank with trust auth.)*

2. **Install Python dependencies**
   ```bash
   cd backend
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

3. **Run Alembic migrations (uses `DIRECT_DATABASE_URL`)**
   ```bash
   cd backend
   .venv/bin/alembic upgrade head
   ```

4. **Test the daily backup manually**
   - Full dump + restore + row-count verification:
     ```bash
     ./backend/scripts/backup_neon_to_local.sh
     ```
   - Dump-only (if local Postgres server is not running):
     ```bash
     ./backend/scripts/backup_neon_to_local.sh --dump-only
     ```

5. **Optional: Schedule daily on macOS (`launchd`)**
   Add a plist at `~/Library/LaunchAgents/com.lrresidency.dailybackup.plist` pointing `ProgramArguments` to `<repo>/backend/scripts/backup_neon_to_local.sh` with `StartCalendarInterval` (`Hour=2, Minute=30`), then load it with `launchctl load ~/Library/LaunchAgents/com.lrresidency.dailybackup.plist`.

---

## Windows Setup (Hotel PC)

1. **Install PostgreSQL 18**
   - Download the **PostgreSQL 18** installer from https://www.postgresql.org/download/windows/.
   - During setup, keep **PostgreSQL Server** and **Command Line Tools** checked, port `5432`, and note the password you set for the `postgres` user.
   - Set these in `backend\.env`:
     ```env
     PG_BIN_DIR=C:\Program Files\PostgreSQL\18\bin
     LOCAL_PG_HOST=127.0.0.1
     LOCAL_PG_PORT=5432
     LOCAL_PG_USER=postgres
     LOCAL_PG_PASSWORD=<your-local-postgres-password>
     ```

2. **Install Python dependencies**
   ```bat
   cd backend
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
   *(All pinned packages, including `tzdata`, `psycopg[binary]`, `zxing-cpp`, `pyaadhaar`, `rapidocr-onnxruntime`, `pillow`, and `phonenumbers`, have Windows wheels or are pure Python.)*

3. **Run the backup manually once to verify**
   ```bat
   backend\scripts\backup_neon_to_local.bat
   ```
   Check the latest log under `backend\backups\logs\` for `Verification PASSED` and `Daily backup completed successfully`.

4. **Schedule Daily Backup in Windows Task Scheduler**
   1. Press `Win + R` → type `taskschd.msc` → Enter.
   2. Click **Create Task...**
   3. **General tab:** Name it `LR Residency Daily DB Backup`. Select **Run whether user is logged on or not**.
   4. **Triggers tab:** Click **New...** → **Daily** → pick your preferred time (e.g. `02:30 AM`).
   5. **Actions tab:** Click **New...**
      - Action: **Start a program**
      - **Program/script:** `C:\<your-folder>\backend\scripts\backup_neon_to_local.bat`
      - **Start in (optional):** `C:\<your-folder>\backend\scripts`
   6. **Conditions tab:** Uncheck *Start only on AC power* if using a laptop; check *Wake the computer* only if desired.
   7. **Settings tab:** Check **Run task as soon as possible after a scheduled start is missed**.
   8. Save, then right-click the task → **Run** once to confirm exit code `0` and check `backend\backups\logs\`.

---

## How to Verify or Restore a Backup

- **Verify row counts in a log:** open the latest `backend/backups/logs/backup_*.log`.
- **Inspect a local backup DB:** connect with `psql` or pgAdmin/DBeaver to `lr_residency_backup_YYYYMMDD_HHMMSS`.
- **Emergency restore into a new database:**
  ```bash
  psql -h 127.0.0.1 -p 5432 -U postgres -d postgres -c "CREATE DATABASE lr_residency_restore;"
  psql -h 127.0.0.1 -p 5432 -U postgres -d lr_residency_restore -v ON_ERROR_STOP=1 -f backend/backups/lr_residency_YYYY-MM-DD_HHMMSS.sql
  ```

---

## Security Notes
- Passwords are **never** hardcoded, passed as command-line arguments, or printed in logs (`PGPASSWORD` env var only + automatic log scrubbing).
- `backend/.env`, `backend/backups/`, and `backend/data/` are ignored by Git.
- Existing good `.sql` backups and local backup databases are **never** deleted if any step fails.

---

## Not Tested Directly on Windows
Because development & verification happened on macOS (`arm64`), the following must be confirmed on the Windows hotel PC:
1. Running `backend\scripts\backup_neon_to_local.bat` end-to-end (including `.venv\Scripts\python.exe` path lookup and `ERRORLEVEL` exit code).
2. Resolving `pg_dump.exe` / `psql.exe` from `PG_BIN_DIR=C:\Program Files\PostgreSQL\18\bin` (paths containing spaces).
3. Windows Task Scheduler running the `.bat` unattended on schedule and after a missed start.
4. Installing `rapidocr-onnxruntime` and `zxing-cpp` wheels on your exact Windows Python version (recommended: Python **3.10–3.12 64-bit**).
