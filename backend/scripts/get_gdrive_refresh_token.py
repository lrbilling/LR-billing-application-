"""
One-time helper to generate a Google OAuth2 refresh token for lrbillingapp@gmail.com.

Uses the narrow `drive.file` scope (the backup script can ONLY access the folder and
files it creates — it cannot read your personal Gmail or other Drive files).

Nothing is written to disk or committed to Git. Copy the printed GDRIVE_REFRESH_TOKEN
straight into GitHub -> Settings -> Secrets and variables -> Actions.

Usage:
  python3 backend/scripts/get_gdrive_refresh_token.py
"""

from __future__ import annotations

import getpass
import http.server
import json
import secrets
import urllib.parse
import urllib.request
import webbrowser

SCOPE = "https://www.googleapis.com/auth/drive.file"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def main() -> int:
    print("=== Google Drive OAuth2 Refresh Token Helper ===")
    print("Sign in with your dedicated backup Gmail (lrbillingapp@gmail.com) when the browser opens.\n")
    client_id = input("Paste GDRIVE_CLIENT_ID: ").strip()
    client_secret = getpass.getpass("Paste GDRIVE_CLIENT_SECRET (hidden): ").strip()
    if not client_id or not client_secret:
        print("Error: Both client ID and client secret are required.")
        return 1

    state = secrets.token_urlsafe(24)
    result: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            params = urllib.parse.parse_qs(parsed.query)
            if params.get("state", [""])[0] != state:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"Invalid OAuth state. Close this tab and retry.")
                return
            if "error" in params:
                result["error"] = params["error"][0]
            elif "code" in params:
                result["code"] = params["code"][0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                b"<h2>Authorization complete.</h2><p>You can close this browser tab and return to Terminal.</p>"
            )

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}/callback"

    auth_params = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
    )
    url = f"{AUTH_URL}?{auth_params}"
    print(f"\nOpening browser for authorization...\nIf it does not open automatically, visit:\n{url}\n")
    webbrowser.open(url)
    server.handle_request()
    server.server_close()

    if "error" in result:
        print(f"Authorization failed: {result['error']}")
        return 1
    code = result.get("code")
    if not code:
        print("Authorization failed: no code received.")
        return 1

    body = urllib.parse.urlencode(
        {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        TOKEN_URL,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        token_data = json.loads(resp.read().decode("utf-8"))

    refresh_token = token_data.get("refresh_token")
    if not refresh_token:
        print("Error: Google did not return a refresh_token. Retry and ensure you consent.")
        return 1

    print("\nSUCCESS! Copy this value directly into GitHub Actions Secret `GDRIVE_REFRESH_TOKEN`")
    print("(Do NOT paste it into chat or commit it to Git):\n")
    print(refresh_token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
