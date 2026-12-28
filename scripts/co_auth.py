#!/usr/bin/env python3
"""co_auth.py — sign this machine in to your cost-optimizer account (OAuth, no key to paste).

Standard library only. Read it: it is short on purpose.

    co_auth.py login [--server URL]   open your browser, sign in on the service, pick nothing else to paste
    co_auth.py whoami                 print the account id and plan this machine is signed in to
    co_auth.py logout                 revoke the token at the service and delete the local file

How it works (OAuth 2.1 authorization code with PKCE S256, a loopback redirect on 127.0.0.1, RFC 7591 client registration):
the service's metadata is read from /.well-known/oauth-authorization-server, this machine registers as a public client, your
browser opens the service's sign-in and consent page, and the token request is made here with a code verifier that never left
this process. The refresh token and the short-lived access token are kept in ~/.cost-optimizer/auth.json (folder 0700, file
0600). Nothing here is ever printed except the account id and plan.

Other scripts import `access_token(env)`: an explicit key (COST_OPTIMIZER_API_KEY, or the plugin's CLAUDE_PLUGIN_OPTION_API_KEY)
wins, so CI and scripts keep working; otherwise a fresh access token from auth.json (refreshed, and the rotated pair saved, when
less than 60 seconds are left); None when nothing is configured or the refresh failed. Switching accounts: logout, then login.
The token is only ever sent to the server it was issued by, https only (http only for localhost); redirects are refused.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import json
import os
import re
import secrets
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

DEFAULT_SERVER = "https://cost-optimizer.force-field.ai"
LOGIN_WAIT_SECONDS = 300
REFRESH_MARGIN_SECONDS = 60
LOCK_WAIT_SECONDS = 15
LOCK_STALE_SECONDS = 90   # longer than the worst refresh: two requests at 20 s each, with room for a slow metadata read
MAX_BODY = 1 << 20
LOOPBACK = ("localhost", "127.0.0.1", "::1")


class AuthError(Exception):
    """A refusal whose text is written here and safe to print: it never carries a token, a code or a server reply header."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _default_opener():
    return urllib.request.build_opener(_NoRedirect()).open


# -- where the file lives -----------------------------------------------------------------------------------------------
def auth_dir(env) -> Path | None:
    """COST_OPTIMIZER_AUTH_DIR, else <home>/.cost-optimizer from the environment given (HOME or USERPROFILE). An environment
    with neither (a test's) has no auth file, so a developer's real sign-in is never read by accident."""
    override = (env.get("COST_OPTIMIZER_AUTH_DIR") or "").strip()
    if override:
        return Path(override)
    home = (env.get("HOME") or env.get("USERPROFILE") or "").strip()
    return Path(home) / ".cost-optimizer" if home else None


def _auth_file(env) -> Path | None:
    d = auth_dir(env)
    return d / "auth.json" if d else None


def load_auth(env) -> dict | None:
    path = _auth_file(env)
    if not path:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("server"), str) or not isinstance(data.get("client_id"), str) \
            or not isinstance(data.get("refresh_token"), str):
        return None
    return data


def save_auth(env, data: dict) -> None:
    """Atomic: a temporary file made 0600 from the start, then os.replace. The folder is 0700 (best effort on Windows)."""
    path = _auth_file(env)
    if not path:
        raise AuthError("no home folder to keep the sign-in in (set HOME or COST_OPTIMIZER_AUTH_DIR)")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(prefix="auth.", suffix=".tmp", dir=str(path.parent))   # mkstemp creates the file 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def delete_auth(env) -> None:
    path = _auth_file(env)
    if path:
        try:
            path.unlink()
        except OSError:
            pass


# -- http helpers -------------------------------------------------------------------------------------------------------
def _norm_server(server: str) -> str:
    u = urllib.parse.urlsplit(server.strip().rstrip("/"))
    local = u.hostname in LOOPBACK
    if u.scheme not in ("https", "http") or not u.hostname or (u.scheme == "http" and not local) or "@" in u.netloc \
            or u.query or u.fragment:
        raise AuthError("server must be an https URL (http only for localhost), without credentials or a query")
    return f"{u.scheme}://{u.netloc}{u.path.rstrip('/')}"


def _read_json(resp) -> dict:
    out = json.loads(resp.read(MAX_BODY))
    return out if isinstance(out, dict) else {}


def _request(opener, req: urllib.request.Request) -> tuple[int, dict]:
    """(status, json body). An HTTP error status is returned, not raised; a network failure raises AuthError (no detail)."""
    try:
        with opener(req, timeout=20) as resp:
            return resp.status, _read_json(resp)
    except urllib.error.HTTPError as e:
        try:
            return e.code, _read_json(e)
        except (ValueError, OSError):
            return e.code, {}
    except (urllib.error.URLError, OSError, ValueError):
        raise AuthError("the service could not be reached or answered badly") from None


def _get_json(opener, url: str) -> dict:
    status, body = _request(opener, urllib.request.Request(url, headers={"accept": "application/json"}))
    if status != 200:
        raise AuthError(f"the service answered {status} for its sign-in metadata")
    return body


def _post(opener, url: str, *, form: dict | None = None, js: dict | None = None, bearer: str | None = None) -> tuple[int, dict]:
    if form is not None:
        data, ctype = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
    else:
        data, ctype = json.dumps(js).encode(), "application/json"
    headers = {"content-type": ctype, "accept": "application/json"}
    if bearer:
        headers["authorization"] = f"Bearer {bearer}"
    return _request(opener, urllib.request.Request(url, data=data, method="POST", headers=headers))


def _meta_url(meta: dict, key: str, server: str) -> str:
    """An endpoint from the metadata; it must be on the same scheme and host as the server we were told to use."""
    url = meta.get(key)
    if not isinstance(url, str):
        raise AuthError(f"the service's metadata has no usable {key}")
    u, s = urllib.parse.urlsplit(url), urllib.parse.urlsplit(server)
    if u.scheme != s.scheme or u.netloc != s.netloc:
        raise AuthError(f"the service's metadata has no usable {key}")
    return url


# -- tokens -------------------------------------------------------------------------------------------------------------
def _token_record(server: str, client_id: str, body: dict, now: float, old_refresh: str | None = None) -> dict:
    access, refresh = body.get("access_token"), body.get("refresh_token") or old_refresh
    expires = body.get("expires_in")
    if not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh \
            or not isinstance(expires, (int, float)) or isinstance(expires, bool) or expires <= 0:
        raise AuthError("the service's token answer was incomplete")
    return {"server": server, "client_id": client_id, "refresh_token": refresh, "access_token": access,
            "access_expires_at": int(now + expires)}


class _Lock:
    """One refresh at a time across processes: the service retires a refresh token the moment it is used, and a second use of
    the old one would revoke the whole sign-in. O_EXCL lock file holding its owner (pid, time, random); a lock older than
    LOCK_STALE_SECONDS is a crashed holder's and is taken by renaming it away (only one of several takers wins that rename).
    A caller that did not get the lock (`held` is False) must not refresh."""

    def __init__(self, env):
        d = auth_dir(env)
        self.path = d / "auth.lock" if d else None
        self.owner = f"{os.getpid()} {int(time.time())} {secrets.token_hex(4)}"
        self.held = False

    @staticmethod
    def _stale(path: Path) -> bool:
        try:
            parts = path.read_text(encoding="ascii", errors="replace").split()
            stamp = float(parts[1]) if len(parts) >= 2 else path.stat().st_mtime   # empty so far: just created, use its mtime
            return time.time() - stamp > LOCK_STALE_SECONDS
        except (OSError, ValueError):
            return False

    def _take_over(self) -> None:
        if not self._stale(self.path):
            return
        grave = self.path.with_name(f"auth.lock.{os.getpid()}.{secrets.token_hex(4)}.stale")
        try:
            os.rename(self.path, grave)          # atomic: of several takers only one moves this file
        except OSError:
            return
        try:
            if not self._stale(grave):           # not the crashed lock after all: a new holder's, made since we looked
                try:
                    os.link(grave, self.path)    # put it back (fails, harmlessly, if the slot is taken again)
                except OSError:
                    pass
        finally:
            try:
                os.unlink(grave)
            except OSError:
                pass

    def still_mine(self) -> bool:
        try:
            return self.held and self.path.read_text(encoding="ascii", errors="replace") == self.owner
        except OSError:
            return False

    def __enter__(self):
        if not self.path:
            return self
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        self.path.parent.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                self._take_over()
                if time.monotonic() > deadline:
                    return self          # not held: the caller must not refresh (it may still use a token that has time left)
                time.sleep(0.1)
                continue
            try:
                os.write(fd, self.owner.encode("ascii"))
            finally:
                os.close(fd)
            self.held = True
            return self

    def __exit__(self, *exc):
        if self.held and self.still_mine():      # never remove a lock somebody else holds now
            try:
                self.path.unlink()
            except OSError:
                pass


def _usable(auth: dict | None, now: float, margin: float = 0) -> str | None:
    """The stored access token when it has more than `margin` seconds left."""
    token, exp = (auth or {}).get("access_token"), (auth or {}).get("access_expires_at")
    if isinstance(token, str) and token and isinstance(exp, (int, float)) and not isinstance(exp, bool) and exp - now > margin:
        return token
    return None


def _refresh(env, auth: dict, opener, now: float) -> str | None:
    server = auth["server"]
    try:
        meta = _get_json(opener, server + "/.well-known/oauth-authorization-server")
        status, body = _post(opener, _meta_url(meta, "token_endpoint", server),
                             form={"grant_type": "refresh_token", "refresh_token": auth["refresh_token"],
                                   "client_id": auth["client_id"]})
    except AuthError:
        return None                      # unreachable: keep the file, try again next time
    if status == 400 and body.get("error") == "invalid_grant":
        current = load_auth(env)         # delete only the sign-in that failed: another process may have saved a newer one
        if current is None or current.get("refresh_token") == auth["refresh_token"]:
            delete_auth(env)             # the grant is gone (revoked, expired, reused): the person must sign in again
            return None
        return _usable(current, now)
    if status != 200:
        return None                      # includes 400 temporarily_unavailable (the account waits for its card): keep the file
    try:
        rec = _token_record(server, auth["client_id"], body, now, auth["refresh_token"])
    except AuthError:
        return None
    save_auth(env, rec)
    return rec["access_token"]


def _key_may_go_to(server: str | None, explicit: bool) -> bool:
    """An API key is not tied to a server, and an environment variable can come from a project. So it goes to the default
    server or to this machine, and to another server only when the person names it with --server."""
    if server is None or explicit:
        return True
    s = _norm_server(server)
    return s == _norm_server(DEFAULT_SERVER) or urllib.parse.urlsplit(s).hostname in LOOPBACK


def access_token(env, server: str | None = None, opener=None, now: float | None = None, explicit: bool = False) -> str | None:
    """A bearer credential for the service, or None.

    1. COST_OPTIMIZER_API_KEY / CLAUDE_PLUGIN_OPTION_API_KEY when set (an API key keeps working, and wins), for
       the servers of _key_may_go_to only.
    2. The access token in auth.json when it has more than 60 s left.
    3. Otherwise a refresh (the rotated pair is saved atomically under a lock).
    `server`, when given, must be the server the sign-in was made for; a different server gets None, so a token is never sent
    to a host it was not issued by. invalid_grant deletes auth.json (run `co_auth.py login`)."""
    key = (env.get("COST_OPTIMIZER_API_KEY") or env.get("CLAUDE_PLUGIN_OPTION_API_KEY") or "").strip()
    try:
        if key and _key_may_go_to(server, explicit):
            return key
        auth = load_auth(env)
        if not auth:
            return None
        if server is not None and _norm_server(server) != _norm_server(auth["server"]):
            return None
        now = time.time() if now is None else now
        token = _usable(auth, now, REFRESH_MARGIN_SECONDS)
        if token:
            return token
        opener = opener or _default_opener()
        with _Lock(env) as lock:
            auth = load_auth(env)        # another process may have refreshed while we waited for the lock
            if not auth:
                return None
            token = _usable(auth, now, REFRESH_MARGIN_SECONDS)
            if token:
                return token
            if not lock.still_mine():    # never refresh without the lock: a second use of the old refresh token ends the sign-in
                return _usable(auth, now)   # the stored token while it has any time left, else None
            return _refresh(env, auth, opener, now)
    except (AuthError, OSError, ValueError):
        return None


# -- the MCP call used by login and whoami ------------------------------------------------------------------------------
def account_line(server: str, token: str, opener=None) -> str:
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "account_status", "arguments": {}}}
    status, out = _post(opener or _default_opener(), server + "/mcp", js=body, bearer=token)
    result = out.get("result") if isinstance(out, dict) else None
    sc = result.get("structuredContent") if isinstance(result, dict) else None
    if status != 200 or not isinstance(sc, dict) or not isinstance(sc.get("account"), str):
        raise AuthError("signed in, but the service did not answer account_status")
    plan = sc.get("plan_label") or sc.get("plan") or "unknown plan"
    return f"account {sc['account']}, plan {plan}"


# -- login --------------------------------------------------------------------------------------------------------------
def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge


class _Callback(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        u = urllib.parse.urlsplit(self.path)
        if u.path != "/callback":
            self.send_response(404)
            self.end_headers()
            return
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        if not secrets.compare_digest(str(q.get("state", "")), self.server.state):   # type: ignore[attr-defined]
            # not this sign-in's answer (a stray or hostile request to the loopback port): ignore it and keep waiting
            self.send_response(400)
            self.send_header("content-length", "0")
            self.end_headers()
            return
        self.server.result = q          # type: ignore[attr-defined]
        page = (b"<!doctype html><meta charset=utf-8><title>cost-optimizer</title>"
                b"<p>You can close this tab and return to your terminal.</p>")
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("content-length", str(len(page)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write(page)

    def log_message(self, *args):  # silence: the query carries the one-time code
        pass


def login(server: str, env, opener=None, out=sys.stdout, open_browser=webbrowser.open, wait: float = LOGIN_WAIT_SECONDS) -> int:
    server = _norm_server(server)
    opener = opener or _default_opener()
    meta = _get_json(opener, server + "/.well-known/oauth-authorization-server")
    status, reg = _post(opener, _meta_url(meta, "registration_endpoint", server),
                        js={"client_name": "cost-optimizer plugin", "redirect_uris": ["http://127.0.0.1/callback"]})
    client_id = reg.get("client_id")
    if status not in (200, 201) or not isinstance(client_id, str) or not client_id:
        raise AuthError(f"the service refused client registration ({status})")
    authorize = _meta_url(meta, "authorization_endpoint", server)
    token_url = _meta_url(meta, "token_endpoint", server)

    httpd = http.server.HTTPServer(("127.0.0.1", 0), _Callback)
    httpd.result = None                  # type: ignore[attr-defined]
    httpd.timeout = 0.5
    redirect_uri = f"http://127.0.0.1:{httpd.server_address[1]}/callback"
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(24)
    httpd.state = state                  # type: ignore[attr-defined]
    url = authorize + ("&" if "?" in authorize else "?") + urllib.parse.urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri, "code_challenge": challenge,
        "code_challenge_method": "S256", "state": state, "scope": "mcp", "resource": server + "/mcp"})
    print("Opening your browser to sign in. If it does not open, open this address yourself:", file=out)
    print(url, file=out)
    try:
        try:
            open_browser(url)
        except Exception:  # noqa: BLE001 — the URL is printed; a missing browser is not fatal
            pass
        deadline = time.monotonic() + wait
        while httpd.result is None and time.monotonic() < deadline:   # type: ignore[attr-defined]
            httpd.handle_request()
    finally:
        httpd.server_close()
    result = httpd.result                # type: ignore[attr-defined]
    if result is None:
        raise AuthError("timed out waiting for the sign-in in the browser; nothing was saved")
    if not secrets.compare_digest(str(result.get("state", "")), state):
        raise AuthError("the sign-in answer did not match this request (state); nothing was saved")
    if result.get("error"):
        raise AuthError(f"the sign-in was not completed ({re.sub(r'[^A-Za-z0-9_ .-]', '', result['error'])[:60]})")
    code = result.get("code")
    if not code:
        raise AuthError("the sign-in answer had no code; nothing was saved")
    status, body = _post(opener, token_url, form={"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
                                                  "client_id": client_id, "code_verifier": verifier, "resource": server + "/mcp"})
    if status != 200:
        raise AuthError(f"the service refused the code ({status}: {re.sub(r'[^A-Za-z0-9_ .-]', '', str(body.get('error', '')))[:40]})")
    rec = _token_record(server, client_id, body, time.time())
    with _Lock(env):                     # a refresh running now must not overwrite or delete this new sign-in
        save_auth(env, rec)
    print("Signed in: " + account_line(server, rec["access_token"], opener), file=out)
    return 0


# -- logout / whoami ----------------------------------------------------------------------------------------------------
def logout(env, opener=None, out=sys.stdout) -> int:
    auth = load_auth(env)
    if not auth:
        print("not signed in on this machine", file=out)
        return 0
    revoked = False
    try:
        opener = opener or _default_opener()
        meta = _get_json(opener, auth["server"] + "/.well-known/oauth-authorization-server")
        status, _ = _post(opener, _meta_url(meta, "revocation_endpoint", auth["server"]),
                          form={"token": auth["refresh_token"], "client_id": auth["client_id"]})
        revoked = status == 200
    except AuthError:
        pass
    delete_auth(env)
    print("signed out; the token was revoked at the service" if revoked else
          "signed out on this machine; the service could not be reached to revoke the token (remove it on your account page)",
          file=out)
    return 0


def whoami(env, server: str | None = None, opener=None, out=sys.stdout) -> int:
    auth = load_auth(env)
    srv = _norm_server(server or (auth or {}).get("server") or env.get("COST_OPTIMIZER_SERVER") or DEFAULT_SERVER)
    token = access_token(env, srv, opener, explicit=bool(server))
    if not token:
        print("not signed in (run co_auth.py login)", file=out)
        return 1
    print(account_line(srv, token, opener), file=out)
    return 0


def main(argv=None, env=os.environ, out=sys.stdout, opener=None, open_browser=webbrowser.open) -> int:
    ap = argparse.ArgumentParser(description="cost-optimizer sign-in for this machine")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_login = sub.add_parser("login")
    p_login.add_argument("--server")
    sub.add_parser("logout")
    p_who = sub.add_parser("whoami")
    p_who.add_argument("--server")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "login":
            return login(a.server or env.get("COST_OPTIMIZER_SERVER") or env.get("CLAUDE_PLUGIN_OPTION_SERVER_URL") or DEFAULT_SERVER,
                         env, opener, out, open_browser)
        if a.cmd == "logout":
            return logout(env, opener, out)
        return whoami(env, a.server, opener, out)
    except AuthError as e:
        print(f"co_auth: {e}", file=out)
        return 1
    except Exception as e:  # noqa: BLE001 — never a traceback with a path or a token in it
        print(f"co_auth failed ({type(e).__name__})", file=out)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
