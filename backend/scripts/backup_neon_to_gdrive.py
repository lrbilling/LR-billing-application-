"""
Cloud daily backup: Neon PostgreSQL -> gzip -> AES-256 encrypt -> Google Drive (OAuth2).

Designed to run inside GitHub Actions (zero local PC required, zero extra pip packages).
Uses only Python standard library + pg_dump (PostgreSQL 18) + openssl.

Required environment variables (set via GitHub Actions Secrets):
  DIRECT_DATABASE_URL    Neon direct connection string (non-pooled)
  GDRIVE_CLIENT_ID       Google Cloud Desktop OAuth client ID
  GDRIVE_CLIENT_SECRET   Google Cloud Desktop OAuth client secret
  GDRIVE_REFRESH_TOKEN   OAuth2 refresh token for the dedicated Gmail (drive.file scope)
  BACKUP_ENCRYPTION_KEY  Strong passphrase for AES-256-CBC PBKDF2 encryption

Optional environment variables:
  GDRIVE_FOLDER_NAME     Drive folder name (default: LR-Residency-Backups)
  GDRIVE_FOLDER_ID       Existing Drive folder ID (auto-created if unset)
  BACKUP_KEEP            Recent backups to keep besides 1st of each month (default: 14)
  FORCE_BACKUP           "true" to run even if today's backup already exists in Drive
"""

from __future__ import annotations

import json
import gzip
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
BACKUP_PREFIX = "lr_residency_"
BACKUP_SUFFIX = ".sql.gz.enc"
BACKUP_NAME_RE = re.compile(r"^lr_residency_(\d{4}-\d{2}-\d{2})_(\d{6})\.sql\.gz\.enc$")
WARN_SIZE_BYTES = 100 * 1024 * 1024  # 100 MiB uncompressed SQL warning
DEFAULT_KEEP = 14
DEFAULT_FOLDER_NAME = "LR-Residency-Backups"
FOLDER_MIME = "application/vnd.google-apps.folder"
TOKEN_URL = "https://oauth2.googleapis.com/token"
DRIVE_API_BASE = "https://www.googleapis.com/drive/v3"
DRIVE_UPLOAD_BASE = "https://www.googleapis.com/upload/drive/v3"
CHUNK_SIZE = 8 * 1024 * 1024  # 8 MiB resumable upload chunks (multiple of 256 KiB)


class CloudBackupError(RuntimeError):
    """Raised on any backup, encryption, upload, or verification error."""


def _now_ist() -> datetime:
    return datetime.now(IST)


def _scrub(text: str, secrets: list[str]) -> str:
    out = text
    for sec in secrets:
        if sec and len(sec) >= 4:
            out = out.replace(sec, "***")
    return out


def _log(level: str, message: str, secrets: list[str]) -> None:
    ts = _now_ist().strftime("%Y-%m-%d %H:%M:%S IST")
    sys.stdout.write(f"[{ts}] [{level}] {_scrub(message, secrets)}\n")
    sys.stdout.flush()


def _extract_pg_env(direct_url: str) -> tuple[dict[str, str], str]:
    parts = urllib.parse.urlsplit(direct_url.strip())
    if not parts.scheme.startswith("postgres") or not parts.hostname:
        raise CloudBackupError("DIRECT_DATABASE_URL is not a valid PostgreSQL URL.")
    db_name = urllib.parse.unquote((parts.path or "").lstrip("/"))
    if not db_name:
        raise CloudBackupError("DIRECT_DATABASE_URL is missing the database name.")
    env_vars: dict[str, str] = {
        "PGHOST": parts.hostname,
        "PGPORT": str(parts.port or 5432),
        "PGDATABASE": db_name,
    }
    if parts.username:
        env_vars["PGUSER"] = urllib.parse.unquote(parts.username)
    password = urllib.parse.unquote(parts.password) if parts.password else ""
    if password:
        env_vars["PGPASSWORD"] = password
    query = urllib.parse.parse_qs(parts.query)
    if "sslmode" in query and query["sslmode"]:
        env_vars["PGSSLMODE"] = query["sslmode"][0]
    else:
        env_vars["PGSSLMODE"] = "require"
    return env_vars, password


def select_drive_backups_to_prune(files: list[dict[str, Any]], keep: int = DEFAULT_KEEP) -> list[dict[str, Any]]:
    """
    Retention rule (identical to local backup script):
    - Always keep the `keep` most recent backup files matching BACKUP_NAME_RE.
    - Always keep the FIRST (earliest timestamp) backup file of each calendar month.
    - Ignores any unrelated files in the Drive folder.
    """
    if keep <= 0:
        return []
    matched: list[tuple[str, str, dict[str, Any]]] = []
    for item in files:
        name = str(item.get("name") or "")
        m = BACKUP_NAME_RE.match(name)
        if m:
            matched.append((m.group(1), name, item))
    if not matched:
        return []

    # Sort newest -> oldest by filename timestamp
    matched_desc = sorted(matched, key=lambda t: t[1], reverse=True)
    keep_names = {t[1] for t in matched_desc[: max(1, keep)]}

    # Earliest (first) backup of each YYYY-MM month
    by_month: dict[str, list[str]] = {}
    for date_str, name, _ in matched:
        ym = date_str[:7]
        by_month.setdefault(ym, []).append(name)
    for names in by_month.values():
        keep_names.add(min(names))

    return [item for _, name, item in matched_desc if name not in keep_names]


def has_todays_backup(files: list[dict[str, Any]], today_date: str) -> Optional[str]:
    prefix = f"{BACKUP_PREFIX}{today_date}_"
    matches = sorted(
        (str(f.get("name") or "") for f in files if BACKUP_NAME_RE.match(str(f.get("name") or "")) and str(f.get("name") or "").startswith(prefix)),
        reverse=True,
    )
    return matches[0] if matches else None


def encrypt_file_openssl(src_path: Path, dst_path: Path, passphrase: str) -> None:
    """Encrypts src_path -> dst_path using AES-256-CBC + PBKDF2 (key passed via env, never CLI)."""
    if not shutil.which("openssl"):
        raise CloudBackupError("openssl executable not found in PATH.")
    env = os.environ.copy()
    env["BACKUP_ENCRYPTION_KEY"] = passphrase
    res = subprocess.run(
        [
            "openssl",
            "enc",
            "-aes-256-cbc",
            "-pbkdf2",
            "-iter",
            "200000",
            "-salt",
            "-in",
            str(src_path),
            "-out",
            str(dst_path),
            "-pass",
            "env:BACKUP_ENCRYPTION_KEY",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0 or not dst_path.exists() or dst_path.stat().st_size == 0:
        raise CloudBackupError(f"OpenSSL encryption failed: {res.stderr.strip()}")


def decrypt_file_openssl(src_path: Path, dst_path: Path, passphrase: str) -> None:
    """Decrypts an AES-256-CBC PBKDF2 file created by encrypt_file_openssl."""
    env = os.environ.copy()
    env["BACKUP_ENCRYPTION_KEY"] = passphrase
    res = subprocess.run(
        [
            "openssl",
            "enc",
            "-d",
            "-aes-256-cbc",
            "-pbkdf2",
            "-iter",
            "200000",
            "-in",
            str(src_path),
            "-out",
            str(dst_path),
            "-pass",
            "env:BACKUP_ENCRYPTION_KEY",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0 or not dst_path.exists():
        raise CloudBackupError(f"OpenSSL decryption failed: {res.stderr.strip()}")


def _http_json(req: urllib.request.Request) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise CloudBackupError(f"HTTP {exc.code} from {req.full_url.split('?', 1)[0]}: {err_body[:400]}") from exc
    except urllib.error.URLError as exc:
        raise CloudBackupError(f"Network error contacting Google API: {exc.reason}") from exc


def get_access_token(client_id: str, client_secret: str, refresh_token: str) -> str:
    payload = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        TOKEN_URL,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    data = _http_json(req)
    token = str(data.get("access_token") or "")
    if not token:
        raise CloudBackupError("Google OAuth2 response did not contain an access_token.")
    return token


def backup_folder_path(dt: datetime) -> tuple[str, str, str]:
    """Returns (Year, MM-MonthName, Week-N) folder names for neat Drive organization."""
    year_name = dt.strftime("%Y")
    month_name = f"{dt.strftime('%m')}-{dt.strftime('%B')}"
    week_num = (dt.day - 1) // 7 + 1  # Days 1-7: Week-1, 8-14: Week-2, ..., 29-31: Week-5
    return year_name, month_name, f"Week-{week_num}"


def find_or_create_folder(
    access_token: str,
    folder_name: str,
    parent_id: Optional[str] = None,
) -> str:
    safe_name = folder_name.replace("'", "\\'")
    parts = [f"mimeType='{FOLDER_MIME}'", f"name='{safe_name}'", "trashed=false"]
    if parent_id:
        parts.append(f"'{parent_id}' in parents")
    q = " and ".join(parts)
    params = urllib.parse.urlencode({"q": q, "fields": "files(id,name)", "pageSize": 10})
    req = urllib.request.Request(
        f"{DRIVE_API_BASE}/files?{params}",
        headers={"Authorization": f"Bearer {access_token}"},
        method="GET",
    )
    found = _http_json(req).get("files") or []
    if found:
        return str(found[0]["id"])

    body_dict: dict[str, Any] = {"name": folder_name, "mimeType": FOLDER_MIME}
    if parent_id:
        body_dict["parents"] = [parent_id]
    meta = json.dumps(body_dict).encode("utf-8")
    create_req = urllib.request.Request(
        f"{DRIVE_API_BASE}/files?fields=id,name",
        data=meta,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        },
        method="POST",
    )
    created = _http_json(create_req)
    fid = str(created.get("id") or "")
    if not fid:
        raise CloudBackupError(f"Failed to create Google Drive folder '{folder_name}'.")
    return fid


def list_folder_backups(access_token: str, folder_id: str) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    page_token: Optional[str] = None
    while True:
        query_params: dict[str, Any] = {
            "q": f"'{folder_id}' in parents and trashed=false",
            "fields": "nextPageToken,files(id,name,size,createdTime)",
            "pageSize": 1000,
        }
        if page_token:
            query_params["pageToken"] = page_token
        req = urllib.request.Request(
            f"{DRIVE_API_BASE}/files?{urllib.parse.urlencode(query_params)}",
            headers={"Authorization": f"Bearer {access_token}"},
            method="GET",
        )
        data = _http_json(req)
        files.extend(data.get("files") or [])
        page_token = data.get("nextPageToken")
        if not page_token:
            break
    return files


def upload_file_resumable(access_token: str, folder_id: str, file_path: Path, remote_name: str) -> dict[str, Any]:
    total_size = file_path.stat().st_size
    meta = json.dumps({"name": remote_name, "parents": [folder_id]}).encode("utf-8")
    init_req = urllib.request.Request(
        f"{DRIVE_UPLOAD_BASE}/files?uploadType=resumable&fields=id,name,size",
        data=meta,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": "application/octet-stream",
            "X-Upload-Content-Length": str(total_size),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(init_req, timeout=60) as resp:
            upload_url = resp.headers.get("Location") or ""
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise CloudBackupError(f"Failed to start resumable upload (HTTP {exc.code}): {err_body[:400]}") from exc
    if not upload_url:
        raise CloudBackupError("Google Drive did not return a resumable upload Location header.")

    with file_path.open("rb") as fh:
        offset = 0
        while offset < total_size:
            chunk = fh.read(CHUNK_SIZE)
            end = offset + len(chunk) - 1
            put_req = urllib.request.Request(
                upload_url,
                data=chunk,
                headers={
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {offset}-{end}/{total_size}",
                    "Content-Type": "application/octet-stream",
                },
                method="PUT",
            )
            try:
                with urllib.request.urlopen(put_req, timeout=180) as resp:
                    if resp.status in (200, 201):
                        return json.loads(resp.read().decode("utf-8"))
                    raise CloudBackupError(f"Unexpected upload status: HTTP {resp.status}")
            except urllib.error.HTTPError as exc:
                if exc.code == 308:
                    offset += len(chunk)
                    continue
                err_body = exc.read().decode("utf-8", errors="replace")
                raise CloudBackupError(f"Chunk upload failed (HTTP {exc.code}): {err_body[:400]}") from exc
    raise CloudBackupError("Resumable upload ended before completion response.")


def delete_drive_file(access_token: str, file_id: str) -> None:
    req = urllib.request.Request(
        f"{DRIVE_API_BASE}/files/{urllib.parse.quote(file_id)}",
        headers={"Authorization": f"Bearer {access_token}"},
        method="DELETE",
    )
    try:
        with urllib.request.urlopen(req, timeout=60):
            return
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise CloudBackupError(f"Failed deleting stale Drive file {file_id} (HTTP {exc.code}): {err_body[:300]}") from exc


def record_backup_notification(
    pg_env_vars: dict[str, str],
    *,
    kind: str,
    icon: str,
    message: str,
    severity: str,
    secrets: list[str],
    is_admin_only: bool = True,
    link_url: str = "/reports",
) -> bool:
    """
    Best-effort insert into Neon's `app_notifications` table via `psql`
    so Admin sees the daily backup status right in the in-app Notification Center.
    Never raises or fails the backup job if notification insertion fails.
    """
    psql_bin = shutil.which("psql")
    if not psql_bin:
        _log("WARNING", "psql not found; skipping in-app notification.", secrets)
        return False
    ntf_id = f"ntf-{uuid.uuid4().hex[:12]}"
    clean_msg = " ".join(str(message or "").split())[:235]
    created_at_iso = datetime.now(timezone.utc).isoformat()
    sql = (
        "INSERT INTO app_notifications "
        "(id, kind, icon, message, severity, link_url, is_admin_only, actor_user_id, created_at) "
        "VALUES (:'id', :'kind', :'icon', :'message', :'severity', :'link_url', :'is_admin_only'::boolean, NULL, :'created_at'::timestamptz);"
    )
    env = os.environ.copy()
    env.update(pg_env_vars)
    try:
        res = subprocess.run(
            [
                psql_bin,
                "-X",
                "-v",
                "ON_ERROR_STOP=1",
                "-v",
                f"id={ntf_id}",
                "-v",
                f"kind={kind}",
                "-v",
                f"icon={icon}",
                "-v",
                f"message={clean_msg}",
                "-v",
                f"severity={severity}",
                "-v",
                f"link_url={link_url}",
                "-v",
                f"is_admin_only={'true' if is_admin_only else 'false'}",
                "-v",
                f"created_at={created_at_iso}",
            ],
            input=sql,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if res.returncode != 0:
            _log("WARNING", f"Could not insert in-app notification: {res.stderr.strip()[:250]}", secrets)
            return False
        _log("INFO", f"In-app notification recorded ({kind}).", secrets)
        return True
    except Exception as exc:
        _log("WARNING", f"Could not insert in-app notification: {exc}", secrets)
        return False


def main() -> int:
    direct_url = (os.environ.get("DIRECT_DATABASE_URL") or "").strip()
    client_id = (os.environ.get("GDRIVE_CLIENT_ID") or "").strip()
    client_secret = (os.environ.get("GDRIVE_CLIENT_SECRET") or "").strip()
    refresh_token = (os.environ.get("GDRIVE_REFRESH_TOKEN") or "").strip()
    enc_key = (os.environ.get("BACKUP_ENCRYPTION_KEY") or "").strip()
    folder_name = (os.environ.get("GDRIVE_FOLDER_NAME") or DEFAULT_FOLDER_NAME).strip()
    folder_id_env = (os.environ.get("GDRIVE_FOLDER_ID") or "").strip()
    keep_count = int((os.environ.get("BACKUP_KEEP") or "0").strip())
    force = (os.environ.get("FORCE_BACKUP") or "").strip().lower() in ("1", "true", "yes")

    secrets = [direct_url, client_id, client_secret, refresh_token, enc_key]
    pg_env_vars: dict[str, str] = {}

    try:
        missing = [
            name
            for name, val in [
                ("DIRECT_DATABASE_URL", direct_url),
                ("GDRIVE_CLIENT_ID", client_id),
                ("GDRIVE_CLIENT_SECRET", client_secret),
                ("GDRIVE_REFRESH_TOKEN", refresh_token),
                ("BACKUP_ENCRYPTION_KEY", enc_key),
            ]
            if not val
        ]
        if missing:
            raise CloudBackupError("Missing required environment variable(s): " + ", ".join(missing))

        pg_env_vars, neon_pw = _extract_pg_env(direct_url)
        if neon_pw:
            secrets.append(neon_pw)

        pg_dump_bin = shutil.which("pg_dump")
        if not pg_dump_bin:
            raise CloudBackupError("pg_dump executable not found in PATH.")

        _log("INFO", "Authenticating with Google Drive OAuth2 ...", secrets)
        access_token = get_access_token(client_id, client_secret, refresh_token)
        secrets.append(access_token)

        root_folder_id = folder_id_env or find_or_create_folder(access_token, folder_name)
        now_ist = _now_ist()
        today_str = now_ist.strftime("%Y-%m-%d")
        year_name, month_name, week_name = backup_folder_path(now_ist)
        year_folder_id = find_or_create_folder(access_token, year_name, parent_id=root_folder_id)
        month_folder_id = find_or_create_folder(access_token, month_name, parent_id=year_folder_id)
        folder_id = find_or_create_folder(access_token, week_name, parent_id=month_folder_id)
        _log(
            "INFO",
            f"Using Drive path '{folder_name}/{year_name}/{month_name}/{week_name}' (id={folder_id}).",
            secrets,
        )

        existing_files = list_folder_backups(access_token, folder_id)

        if not force:
            todays = has_todays_backup(existing_files, today_str)
            if todays:
                _log("SKIPPED", f"Successful Drive backup already exists today ({todays}); skipping.", secrets)
                return 0

        stamp = now_ist.strftime("%Y-%m-%d_%H%M%S")
        remote_name = f"{BACKUP_PREFIX}{stamp}{BACKUP_SUFFIX}"

        with tempfile.TemporaryDirectory(prefix="lr_backup_") as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            sql_path = tmp_dir / f"{BACKUP_PREFIX}{stamp}.sql"
            gz_path = tmp_dir / f"{BACKUP_PREFIX}{stamp}.sql.gz"
            enc_path = tmp_dir / remote_name

            _log("INFO", f"Running pg_dump from Neon database '{pg_env_vars['PGDATABASE']}' ...", secrets)
            dump_env = os.environ.copy()
            dump_env.update(pg_env_vars)
            res = subprocess.run(
                [
                    pg_dump_bin,
                    "--format=plain",
                    "--no-owner",
                    "--no-acl",
                    "--encoding=UTF8",
                    f"--file={sql_path}",
                ],
                env=dump_env,
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode != 0 or not sql_path.exists() or sql_path.stat().st_size == 0:
                raise CloudBackupError(f"pg_dump failed (exit {res.returncode}): {res.stderr.strip()[:500]}")

            sql_size = sql_path.stat().st_size
            _log("INFO", f"SQL dump created: {sql_size / 1024:.1f} KB (uncompressed).", secrets)
            if sql_size > WARN_SIZE_BYTES:
                _log(
                    "WARNING",
                    f"Uncompressed SQL dump ({sql_size / (1024 * 1024):.1f} MB) exceeds 100 MB threshold.",
                    secrets,
                )

            with sql_path.open("rb") as f_in, gzip.open(gz_path, "wb", compresslevel=6) as f_out:
                shutil.copyfileobj(f_in, f_out)
            sql_path.unlink(missing_ok=True)

            encrypt_file_openssl(gz_path, enc_path, enc_key)
            gz_path.unlink(missing_ok=True)

            local_enc_size = enc_path.stat().st_size
            _log("INFO", f"Encrypted backup ready: {remote_name} ({local_enc_size / 1024:.1f} KB).", secrets)

            uploaded = upload_file_resumable(access_token, folder_id, enc_path, remote_name)
            remote_size = int(uploaded.get("size") or -1)
            if remote_size != local_enc_size:
                raise CloudBackupError(
                    f"Upload size mismatch! local={local_enc_size} bytes, remote={remote_size} bytes."
                )
            _log(
                "INFO",
                f"Upload verified in Google Drive: {remote_name} (id={uploaded.get('id')}, {remote_size} bytes).",
                secrets,
            )

        # Prune ONLY when BACKUP_KEEP > 0 AND upload & size verification succeeded.
        # BACKUP_KEEP=0 keeps EVERY backup forever in Google Drive.
        if keep_count > 0:
            refreshed_files = list_folder_backups(access_token, folder_id)
            to_prune = select_drive_backups_to_prune(refreshed_files, keep=keep_count)
            for stale in to_prune:
                stale_id = str(stale["id"])
                stale_name = str(stale["name"])
                delete_drive_file(access_token, stale_id)
                _log("INFO", f"Pruned old Drive backup: {stale_name}", secrets)
        else:
            _log("INFO", "Retention: keeping all Drive backups forever (BACKUP_KEEP=0).", secrets)

        _log("SUCCEEDED", f"Daily encrypted Google Drive backup completed: {remote_name}", secrets)
        record_backup_notification(
            pg_env_vars,
            kind="daily_backup_succeeded",
            icon="check",
            message=f"Daily backup completed successfully ({today_str})",
            severity="success",
            secrets=secrets,
            is_admin_only=True,
            link_url="/reports",
        )
        return 0

    except CloudBackupError as exc:
        _log("FAILED", str(exc), secrets)
        _log("FAILED", "Existing Google Drive backups were NOT deleted.", secrets)
        if pg_env_vars:
            record_backup_notification(
                pg_env_vars,
                kind="daily_backup_failed",
                icon="info",
                message="Daily backup failed — please check GitHub Actions",
                severity="error",
                secrets=secrets,
                is_admin_only=True,
                link_url="/reports",
            )
        return 1
    except Exception as exc:
        _log("FAILED", f"Unexpected error: {exc}", secrets)
        _log("FAILED", "Existing Google Drive backups were NOT deleted.", secrets)
        if pg_env_vars:
            record_backup_notification(
                pg_env_vars,
                kind="daily_backup_failed",
                icon="info",
                message="Daily backup failed — please check GitHub Actions",
                severity="error",
                secrets=secrets,
                is_admin_only=True,
                link_url="/reports",
            )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
