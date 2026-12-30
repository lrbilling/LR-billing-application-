# Daily Encrypted Neon Backup → Google Drive (`lrbillingapp@gmail.com`)

Your backups run automatically in **GitHub Actions** every day at **10:00 AM IST** (`04:30 UTC`), even when all laptops/PCs are turned off. Nothing is stored on Render's temporary disk, and no backup files ever touch Git.

- **Folder structure in Google Drive:** `LR-Residency-Backups / <Year> / <MM-Month> / <Week-N> /` *(auto-created, e.g. `2026/12-December/Week-5/` and `2027/01-January/Week-1/`)*
- **Format:** `lr_residency_YYYY-MM-DD_HHMMSS.sql.gz.enc` (gzip-compressed + AES-256-CBC PBKDF2 encrypted)
- **Retention:** Keeps **every daily backup forever** (`BACKUP_KEEP: "0"` — never deletes old backups from Google Drive)
- **Privacy scope:** Uses `drive.file`, so the script can **only** access the folder and backup files it creates — never your emails or other Drive files.

---

## Step 1: One-Time Google Cloud Setup (Signed in as `lrbillingapp@gmail.com`)

1. Open [Google Cloud Console](https://console.cloud.google.com/) signed in as **`lrbillingapp@gmail.com`**.
2. Create a new project (e.g. **`LR-Residency-Backups`**).
3. Go to **APIs & Services → Library**, search for **Google Drive API**, and click **Enable**.
4. Go to **APIs & Services → OAuth consent screen**:
   - Choose **External** → click **Create**.
   - App name: `LR Residency Backup`, User support email & Developer email: `lrbillingapp@gmail.com`.
   - On **Scopes**, add: `https://www.googleapis.com/auth/drive.file`.
   - On **Test users**, add `lrbillingapp@gmail.com`.
   - **IMPORTANT:** Click **Publish App** on the OAuth consent screen (leave it unpublished only if you're okay with tokens expiring every **7 days**). You do *not* need Google verification for your own personal backup script — click through the "Unverified app → Advanced → Go to LR Residency Backup" warning once during Step 2.
5. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   - Application type: **Desktop app**
   - Name: `LR Residency GitHub Actions Backup`
   - Copy the **Client ID** and **Client Secret** (do **not** paste them into chat or commit them).

---

## Step 2: Generate the Refresh Token (One-Time on Your Mac)

Run in Terminal:

```bash
python3 backend/scripts/get_gdrive_refresh_token.py
```

- Paste your **Client ID** and **Client Secret** when prompted.
- In the browser window that opens, sign in as **`lrbillingapp@gmail.com`** and allow access.
- Copy the printed **`GDRIVE_REFRESH_TOKEN`** (keep it private!).

---

## Step 3: Pick a Strong Backup Encryption Key

Generate a random passphrase (save a copy in a password manager — you **must** have it to decrypt backups later):

```bash
openssl rand -base64 32
```

---

## Step 4: Add 5 Secrets to GitHub

Open your repo on GitHub → **Settings → Secrets and variables → Actions → New repository secret**, and add:

| Secret Name | Value |
|---|---|
| `DIRECT_DATABASE_URL` | Your Neon **direct** (non-pooled) connection string from `backend/.env` |
| `GDRIVE_CLIENT_ID` | From Step 1 |
| `GDRIVE_CLIENT_SECRET` | From Step 1 |
| `GDRIVE_REFRESH_TOKEN` | From Step 2 |
| `BACKUP_ENCRYPTION_KEY` | From Step 3 (saved safely in your password manager!) |

*(Remember: push the new workflow & script files to GitHub `main` first so the Actions tab sees the workflow.)*

---

## Step 5: Test It Right Now

1. Go to your GitHub repo → **Actions → Daily Neon Backup to Google Drive**.
2. Click **Run workflow** → **Run workflow**.
3. Wait ~30–60 seconds for a green checkmark.
4. Open Google Drive as **`lrbillingapp@gmail.com`** and verify the folder **`LR-Residency-Backups`** contains `lr_residency_YYYY-MM-DD_HHMMSS.sql.gz.enc`.

---

## Step 6: How to Decrypt & Restore a Backup Anytime

Download any `.sql.gz.enc` file from Google Drive, then run:

```bash
# 1. Decrypt (prompts for BACKUP_ENCRYPTION_KEY safely)
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
  -in lr_residency_YYYY-MM-DD_HHMMSS.sql.gz.enc \
  -out backup.sql.gz

# 2. Decompress
gunzip backup.sql.gz

# 3. Restore into a fresh PostgreSQL database
psql "$TARGET_DATABASE_URL" -v ON_ERROR_STOP=1 -f backup.sql
```

---

## Good to Know
- **Cost:** Free (uses ~15 minutes/month out of GitHub's 2,000 free min/month on private repos, and ~50–100 MB/year in your 15 GB Google Drive).
- **60-day inactivity rule:** If your GitHub repo has zero commits for 60 days, GitHub emails you and pauses scheduled workflows until you click **Enable workflow** in the Actions tab.
- **No Render disk / No hotel PC needed:** Render hosts the live website; Neon holds the live database; Google Drive holds encrypted off-site backups.
