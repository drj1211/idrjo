"""Authenticated local automation-browser connections, isolated by tenant.

The HTTP adapter supplies the authenticated identity and explicit legacy-owner
decision. Each profile has one worker thread; WebDriver never crosses threads.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import queue
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from common import connections as browser
from common import paths, safe_mode
from common.models import Settings

BOARDS = ("hirist", "instahyre", "cutshort", "wellfound")
OPERATIONS = ("open", "check", "close", "switch", "disconnect")
TRANSITIONAL = ("opening", "checking", "closing", "switching", "disconnecting")
logger = logging.getLogger(__name__)


def connection_failure(error, phase, browser_open=False):
    """Return only fixed diagnostics; WebDriver text can contain auth secrets."""
    from selenium.common.exceptions import (InvalidSessionIdException, NoSuchDriverException,
                                            NoSuchWindowException, SessionNotCreatedException,
                                            TimeoutException)

    if phase == "navigating" and isinstance(error, TimeoutException):
        if browser_open:
            return "page_load_timeout", ("The account page is taking too long to load. Its browser is still open. "
                "Wait for the page, finish sign-in if needed, then select Check sign-in. "
                "If the page stays blank, reload that tab and check again.")
        return "browser_disconnected", "The automation browser closed or stopped responding while loading the account page. Select Open sign-in to reconnect."
    if isinstance(error, (InvalidSessionIdException, NoSuchWindowException)):
        return "browser_disconnected", "The automation browser is no longer available. Select Open sign-in to reconnect."
    if isinstance(error, NoSuchDriverException):
        return "driver_unavailable", "Idrjo could not prepare the Chrome automation driver. Check this computer's internet connection, then select Open sign-in to retry."
    if isinstance(error, SessionNotCreatedException):
        return "browser_start_failed", "Chrome could not start the private automation browser. Close any other window using this automation profile, then select Open sign-in to retry. Your saved login is kept."
    if phase in ("preparing_profile", "saving") and isinstance(error, OSError):
        return "profile_storage_failed", "Idrjo could not save this connection on this computer. Check the workspace folder's permissions and available disk space, then retry."
    if phase == "preparing_profile" or (phase == "starting" and isinstance(error, ValueError)):
        return "profile_unavailable", "The private automation profile could not be opened. Close any other window using this profile, then select Open sign-in to retry."
    if phase == "starting":
        return "browser_start_failed", "The private automation browser could not start. Select Open sign-in to retry. If it still fails, check Chrome and the local runner on this computer."
    if phase == "navigating":
        if browser_open:
            return "page_load_failed", ("The account page could not load, but its browser is still open. "
                "Check this computer's internet connection and reload that tab, then select Check sign-in.")
        return "page_load_failed", "The account page could not be opened. Check this computer's internet connection, then select Open sign-in to retry."
    if phase == "verifying":
        return "verification_failed", "Idrjo could not complete the sign-in check. Reopen the account browser, finish sign-in, then select Check sign-in again."
    if phase in ("switching", "disconnecting"):
        return "account_change_failed", "Idrjo could not finish changing this account. Reopen the automation browser and retry Change account before signing in with another account."
    return "browser_step_failed", "The automation browser could not complete this step. Select Open sign-in to reconnect, then retry the action."


CLOSED_SAVED = "Browser closed. The saved session will be reused on this computer."
CLOSED_UNCHECKED = ("Browser closed before the sign-in was confirmed. Select Open sign-in, sign in if the site asks, "
                    "then select Check sign-in.")


class ConnectionError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Session:
    def __init__(self, service, base, resource, owner):
        self.service, self.base, self.resource, self.owner = service, base, resource, owner
        self.queue = queue.Queue()
        self.driver = None  # Accessed exclusively by this worker's thread.
        self.open = False
        self.pending = False
        self.current_provider = ""
        self.phase = "idle"  # Fixed worker stages; never includes a URL or account.
        self.tabs = {}  # Provider -> tab handle; used only by this worker.
        self.signing_in = set()  # Providers opened here for sign-in and not yet confirmed.
        self.touched = time.monotonic()
        self.thread = threading.Thread(target=self.work, daemon=True, name="idrjo-connection")
        self.thread.start()

    def work(self):
        while True:
            try:
                item = self.queue.get(timeout=1)
            except queue.Empty:
                with self.service.lock:
                    expired = (self.open and not self.pending and not self.service._external_busy(self.base)
                               and time.monotonic() - self.touched > 900)
                    if expired:
                        self.pending = True
                if expired:
                    self.close()
                    with self.service.lock:
                        self.service.sessions.pop(self.base, None)
                    return
                continue
            if item is None:
                self.close()
                return
            provider, operation = item
            try:
                self.perform(provider, operation)
            except Exception as error:
                # Driver exceptions can include page URLs, auth codes and debug
                # endpoints. Keep only a fixed stage, class name and error code.
                from selenium.common.exceptions import WebDriverException
                keep_open = (self.phase == "navigating" and isinstance(error, WebDriverException)
                             and self.current_window_open())
                code, message = connection_failure(error, self.phase, keep_open)
                logger.warning("Automation connection failed (phase=%s, exception=%s, code=%s)",
                               self.phase, type(error).__name__, code)
                try:
                    self.service.set_record(self.base, provider.id, state="needs_attention",
                        message=message, error_code=code, error_phase=self.phase,
                        last_verified_at=None, verified_account="", identity_verified=False)
                except OSError:
                    pass  # In-memory state is retained even when storage is full.
                finally:
                    if not keep_open:
                        self.close()
            finally:
                self.phase = "idle"
                with self.service.lock:
                    self.pending = False
                    self.touched = time.monotonic()
                    retired = not self.open
                    if retired:
                        self.service.sessions.pop(self.base, None)
                self.queue.task_done()
            if retired:
                return

    def current_window_open(self):
        """Probe the existing window only; never reload or replace its page."""
        if self.driver is None or not self.open:
            return False
        try:
            return self.driver.current_window_handle in list(self.driver.window_handles)
        except Exception:
            return False

    def save(self, provider, **values):
        self.phase = "saving"
        self.service.set_record(self.base, provider.id, error_code="", error_phase="", **values)

    def navigate(self, url):
        self.phase = "navigating"
        self.driver.get(url)

    def close(self):
        if self.driver is not None:
            try:
                self.driver.quit()
            except Exception:
                pass
        self.driver = None
        self.tabs.clear()
        with self.service.lock:
            self.open = False
            self.current_provider = ""

    def select_provider_tab(self, provider):
        """Reuse this site's tab without overwriting another site's sign-in.

        Tabs are inspected locally; handles and page URLs never enter the API.
        A known Google OAuth tab is kept in place so checking cannot interrupt it.
        """
        from selenium.common.exceptions import NoSuchWindowException

        handles = list(self.driver.window_handles)
        preferred = self.tabs.get(provider.id)
        ordered = ([preferred] if preferred in handles else []) + [handle for handle in handles if handle != preferred]
        blank = oauth = None
        for handle in ordered:
            try:
                self.driver.switch_to.window(handle)
                url = self.driver.current_url
                if browser.allowed_host(url, provider):
                    self.tabs[provider.id] = handle
                    return True
                if handle == preferred and urlsplit(url).scheme == "https" and urlsplit(url).hostname == "accounts.google.com":
                    oauth = handle
                if url in ("about:blank", "data:,"):
                    blank = handle
            except NoSuchWindowException:
                continue  # A user may close a tab between enumeration and inspection.
        if oauth:
            self.driver.switch_to.window(oauth)
            return True
        if blank:
            self.driver.switch_to.window(blank)
        else:
            self.driver.switch_to.new_window("tab")
        self.tabs[provider.id] = self.driver.current_window_handle
        return False

    def perform(self, provider, operation):
        if operation == "close":
            self.phase = "closing"
            previous = self.service.record(self.base, provider.id).get("before_close", "needs_sign_in")
            confirmed = self.confirm_sign_ins(provider, previous)
            self.close()
            for provider_id, result in confirmed.items():
                if provider_id != provider.id:
                    self.service.set_record(self.base, provider_id, error_code="", error_phase="", **dict(result, message=CLOSED_SAVED))
            if provider.id in confirmed:
                self.save(provider, **dict(confirmed[provider.id], message=CLOSED_SAVED))
            else:
                self.save(provider, state=previous, message=CLOSED_SAVED if previous == "connected" else CLOSED_UNCHECKED)
            return
        if self.driver is None:
            self.phase = "preparing_profile"
            browser.private_dir(self.base)
            browser.mark_managed(self.base)
            self.phase = "starting"
            self.driver = self.service.driver_factory(Settings(browser_profile_dir=str(self.base), session_only=True))
            with self.service.lock:
                self.open = True
        with self.service.lock:
            self.current_provider = provider.id
        self.phase = "selecting_tab"
        existing_tab = self.select_provider_tab(provider)
        if operation in ("switch", "disconnect"):
            self.phase = "switching" if operation == "switch" else "disconnecting"
            (self.signing_in.add if operation == "switch" else self.signing_in.discard)(provider.id)
            browser.clear_provider(self.driver, provider)
            self.save(provider, state="needs_sign_in", last_verified_at=None,
                verified_account="", identity_verified=False,
                message="Saved sign-in removed. Sign in to the replacement account, then check." if operation == "switch" else "Saved sign-in removed from this automation profile.")
            if operation == "disconnect":
                self.close()
            return
        if not existing_tab:
            self.navigate(provider.check if operation == "check" else provider.login)
        elif operation == "check" and provider.id == "hirist" and browser.allowed_host(self.driver.current_url, provider):
            # Hirist's homepage can hide every account control after sign-in.
            # Check its own-profile page in this same tab; the verifier still
            # requires loaded account details and rejects login/setup redirects.
            # A mapped Google OAuth tab stays untouched until sign-in returns.
            if urlsplit(self.driver.current_url).path.rstrip("/") != urlsplit(provider.check).path.rstrip("/"):
                self.navigate(provider.check)
        if operation == "open":
            prior = self.service.record(self.base, provider.id)
            if existing_tab and prior.get("before_open") == "connected" and prior.get("last_verified_at"):
                self.save(provider, state="connected",
                    message="This account's tab is open. Its previous sign-in check is saved; check again to refresh it.")
                return
            self.signing_in.add(provider.id)
            self.save(provider, state="needs_sign_in",
                message="Sign in in the automation browser, complete any security check, then select Check sign-in.",
                last_verified_at=None, verified_account="", identity_verified=False)
            return
        expected = self.service.record(self.base, provider.id).get("expected_account", "")
        deadline = time.monotonic() + self.service.verify_timeout
        from selenium.common.exceptions import StaleElementReferenceException
        self.phase = "verifying"
        while True:
            try:
                result = self.service.verifier(self.driver, provider, expected)
            except StaleElementReferenceException:
                result = {"state": "needs_attention", "retryable": True,
                          "message": "The account page is still changing. Wait for it to finish loading, then check sign-in again."}
            retryable = result.pop("retryable", False) or result.get("state") == "needs_sign_in"
            if not retryable or time.monotonic() >= deadline:
                break
            time.sleep(0.3)
        if result.get("state") != "connected":
            result.update(last_verified_at=None, verified_account="", identity_verified=False)
        else:
            self.signing_in.discard(provider.id)
        self.save(provider, **result)

    def site_tab(self, provider):
        """Switch to a tab already on this provider's own site; nothing is opened or reloaded."""
        from selenium.common.exceptions import NoSuchWindowException

        handles = list(self.driver.window_handles)
        preferred = self.tabs.get(provider.id)
        for handle in ([preferred] if preferred in handles else []) + [handle for handle in handles if handle != preferred]:
            try:
                self.driver.switch_to.window(handle)
                if browser.allowed_host(self.driver.current_url, provider):
                    return True
            except NoSuchWindowException:
                continue  # A tab the user closed meanwhile.
        return False

    def confirm_sign_ins(self, closing, closing_state):
        """Before the window closes, confirm sign-ins finished in it without Check sign-in.

        Only sites opened here for sign-in are read, from their tabs as they are: nothing is
        clicked, opened or reloaded. A page that cannot be read leaves that site unconfirmed
        and never stops the browser from closing.
        """
        confirmed = {}
        if self.driver is None or not self.open:
            return confirmed
        for provider_id in sorted(self.signing_in):
            provider = browser.PROVIDERS.get(provider_id)
            record = self.service.record(self.base, provider_id)
            if provider is None or (closing_state if provider_id == closing.id else record.get("state")) == "connected":
                continue
            self.phase = "verifying"
            try:
                if not self.site_tab(provider):
                    continue
                result = dict(self.service.verifier(self.driver, provider, record.get("expected_account", "")))
            except Exception:
                continue
            finally:
                self.phase = "closing"
            result.pop("retryable", None)
            if result.get("state") == "connected":
                confirmed[provider_id] = result
        return confirmed


class ConnectionService:
    MAX_OPEN = 3

    def __init__(self, root, runner=None, *, driver_factory=None, verifier=None, availability=None, verify_timeout=6):
        self.root = Path(root).resolve()
        self.runner = runner
        self.lock = threading.RLock()
        self.sessions = {}
        self.external_reservations = {}
        self.records = {}
        self.driver_factory = driver_factory or browser.create_driver
        self.verifier = verifier or browser.verify
        self.availability = availability or browser.chrome_binary
        self.verify_timeout = verify_timeout
        self.closed = False

    def _tenant(self, user, owner):
        if user is None and owner:
            return "local"
        try:
            return str(UUID(str((user or {}).get("tenant_id") or (user or {}).get("id") or "")))
        except ValueError:
            raise ConnectionError(403, "A verified workspace identity is required.") from None

    def _scope(self, scope):
        if scope not in ("main", *("lane:" + board for board in BOARDS)):
            raise ConnectionError(400, "Choose Main browser or a supported parallel board lane.")
        return scope

    def _owner_base(self, provider, scope):
        # Read only the two configured paths; never expose .env or credentials.
        from dotenv import dotenv_values
        values = dotenv_values(self.root / ".env")
        main = os.getenv("BROWSER_PROFILE_DIR") or values.get("BROWSER_PROFILE_DIR") or "user/browser/naukri"
        linkedin = os.getenv("LINKEDIN_BROWSER_PROFILE_DIR") or values.get("LINKEDIN_BROWSER_PROFILE_DIR") or "user/browser/linkedin"
        base = Path(linkedin if provider == "linkedin" else main).expanduser()
        if not base.is_absolute():
            base = self.root / base
        if scope.startswith("lane:"):
            base = base.parent / "lanes" / scope.split(":", 1)[1]
        return base

    def _base(self, user, owner, provider, scope):
        tenant = self._tenant(user, owner)
        self._scope(scope)
        if provider not in browser.PROVIDERS:
            raise ConnectionError(404, "Choose a supported account provider.")
        if scope != "main" and provider not in ("google", scope.split(":", 1)[1]):
            raise ConnectionError(400, "This provider is not used by the selected parallel lane.")
        if owner:
            path = self._owner_base(provider, scope)
        else:
            group = "linkedin" if provider == "linkedin" else "main" if scope == "main" else scope.replace(":", "-")
            path = self.root / paths.user_dir() / "private" / "connections" / tenant / group
        # Reject traversal and symlink aliases, including links to personal
        # Chrome. Configuration does not authorize importing those profiles.
        try:
            relative = path.relative_to(self.root)
        except ValueError:
            raise ConnectionError(409, "Move the automation profile inside this workspace before connecting it.") from None
        current = self.root
        for part in relative.parts:
            if part in ("..", "."):
                raise ConnectionError(409, "Use a dedicated automation profile inside this workspace.")
            current /= part
            if current.is_symlink() and not self._idrjo_browser_link(current):
                raise ConnectionError(409, "Automation profiles cannot link to another browser profile.")
        return path

    def _idrjo_browser_link(self, link):
        home = paths.browser_dir()
        if not home.is_absolute():
            home = self.root / home
        try:
            return link == home and link.resolve() == paths.private_browser_home(self.root).resolve()
        except OSError:
            return False

    def record(self, base, provider):
        with self.lock:
            if base not in self.records:
                self.records[base] = browser.read_metadata(base)
            result = self.records[base].get(provider, {})
            return dict(result) if isinstance(result, dict) else {}

    def set_record(self, base, provider, **values):
        with self.lock:
            prior = self.record(base, provider)
            prior.update(values)
            self.records[base][provider] = prior
            browser.write_metadata(base, self.records[base])

    def _resource(self, provider, scope="main"):
        if scope.startswith("lane:"):
            return "browser:" + scope
        return "browser:linkedin" if provider == "linkedin" else "browser:main"

    def _run_busy(self, resource, owner):
        if not owner or not self.runner:
            return False
        active = getattr(self.runner, "runs", None)
        if isinstance(active, dict):
            # Callers hold runner.lock. Avoid copying private activity output
            # merely to check whether a browser resource is reserved.
            return any(run.result is None and (resource in run.resources or "workspace" in run.resources)
                       for run in active.values())
        runs = self.runner.snapshot(after=0).get("runs", [])
        return any(row.get("running") and (resource in row.get("resources", []) or "workspace" in row.get("resources", [])) for row in runs)

    def _external_busy(self, base):
        """Call under service.lock; aliases of the configured profile share one lease."""
        return Path(base).resolve() in self.external_reservations

    def reserve_external_browser(self, base, resource="browser:main"):
        """Reserve Main Chrome for a Studio task; return an idempotent release().

        A reservation does not create a connection Session or transfer its
        WebDriver between threads. It prevents concurrent connection actions,
        runner starts and the existing session's idle expiry while an external
        browser agent attaches through that same profile's verified CDP endpoint.
        """
        base = Path(base).resolve()
        if resource != "browser:main" or base != self._owner_base("google", "main").resolve():
            raise ConnectionError(409, "Studio must use the Main browser configured in Idrjo Connections.")
        runner_lock = self.runner.lock if self.runner else contextlib.nullcontext()
        token = object()
        with runner_lock, self.lock:
            if self.closed:
                raise ConnectionError(503, "The connection service is shutting down.")
            if self._run_busy(resource, True):
                raise ConnectionError(409, "A Idrjo workflow is using the Main browser. Wait for it to finish before using Studio.")
            if self._external_busy(base):
                raise ConnectionError(409, "Another Studio task is using the Main browser. Wait for it to finish.")
            matching = [session for path, session in self.sessions.items() if path.resolve() == base]
            if any(session.pending for session in matching):
                raise ConnectionError(409, "Idrjo Connections is finishing a browser action. Wait a moment, then try Studio again.")
            self.external_reservations[base] = {"token": token, "resource": resource}

        def release():
            with runner_lock, self.lock:
                current = self.external_reservations.get(base)
                if current and current["token"] is token:
                    del self.external_reservations[base]
                    for path, session in self.sessions.items():
                        if path.resolve() == base:
                            session.touched = time.monotonic()
        return release

    def list(self, user, owner=False, scope="main"):
        self._tenant(user, owner)
        self._scope(scope)
        rows = []
        runner_lock = self.runner.lock if self.runner else contextlib.nullcontext()
        with runner_lock, self.lock:
            for key, provider in browser.PROVIDERS.items():
                if scope != "main" and key not in ("google", scope.split(":", 1)[1]):
                    continue
                try:
                    base = self._base(user, owner, key, scope)
                    saved = self.record(base, key)
                    session = self.sessions.get(base)
                    opened = bool(session and session.open)
                    pending = bool(session and session.pending)
                    run_busy = self._run_busy(self._resource(key, scope), owner)
                    external_busy = self._external_busy(base)
                    profile_busy = not opened and browser.profile_locked(base)
                    busy = run_busy or external_busy or profile_busy
                    busy_reason = "workflow" if run_busy else "studio" if external_busy else "browser_profile" if profile_busy else ""
                    state = saved.get("state", "not_connected")
                    if state in TRANSITIONAL and not pending:
                        state = "needs_sign_in"
                        saved["message"] = "Browser setup was interrupted. Reopen the automation browser to continue."
                    row = {"id": key, "label": provider.label, "state": state,
                        "message": saved.get("message", "Connect your account in its private automation browser."),
                        "error_code": saved.get("error_code", ""), "error_phase": saved.get("error_phase", ""),
                        "expected_account": saved.get("expected_account", ""),
                        "account_configured": bool(saved),
                        "verified_account": saved.get("verified_account", ""),
                        "identity_verified": bool(saved.get("identity_verified")),
                        "last_verified_at": saved.get("last_verified_at"),
                        "browser_open": opened, "profile_busy": busy, "busy_reason": busy_reason, "pending": pending,
                        "browser_group": "linkedin" if key == "linkedin" else scope,
                        "browser_provider": session.current_provider if session else "",
                        "browser_active": bool(opened and session.current_provider == key),
                        "session_scope": "LinkedIn browser" if key == "linkedin" else "Main browser · Google, Naukri and boards" if scope == "main" else "Parallel lane · " + scope.split(":", 1)[1],
                        "can_open": not busy and not pending and bool(self.availability()),
                        "can_check": not busy and not pending and bool(self.availability()),
                        "can_close": opened and not pending and not external_busy,
                        "fix": ("A workflow is using this browser. Wait for it to finish, or stop it from Activity."
                                if run_busy else
                                "Studio is using this shared browser. Wait for its task to finish."
                                if external_busy else
                                "This automation browser profile is in use or could not be confirmed idle. Close its other Chrome window, then select Check connection status."
                                if profile_busy else
                                "Finish sign-in, check it, then close the browser before running a workflow.")}
                except ConnectionError as exc:
                    row = {"id": key, "label": provider.label, "state": "needs_attention", "message": str(exc),
                           "fix": str(exc), "browser_open": False, "profile_busy": True, "pending": False,
                           "browser_group": "linkedin" if key == "linkedin" else scope, "browser_provider": "", "browser_active": False,
                           "can_open": False, "can_check": False, "can_close": False}
                rows.append(row)
            active = sum(bool(item.open or item.pending) for item in self.sessions.values())
        chrome = bool(self.availability())
        closed = self.closed_providers()
        safe = bool(closed)
        if safe:
            for row in rows:
                if row.get("id") in closed:
                    # Closing a browser that is already open stays possible; opening and checking do not.
                    row.update(safe_mode_blocked=True, can_open=False, can_check=False,
                               fix=self.safe_mode_text(row.get("id")))
        return {"connections": rows, "scope": scope, "safe_mode": safe,
                "safe_mode_sites": [safe_mode.site_name(key) for key in closed if key != "google"],
                "scopes": [{"id": "main", "label": "Main browser"},
                    *({"id": "lane:" + board, "label": "Parallel lane · " + browser.PROVIDERS[board].label} for board in BOARDS)],
                "browser_available": chrome, "automation_available": bool(owner),
                "runtime": {"available": True, "chrome_available": chrome, "automation_available": bool(owner),
                            "active_browsers": active, "max_browsers": self.MAX_OPEN,
                            "claude_installed": bool(shutil.which("claude")), "kiro_installed": bool(shutil.which("kiro-cli")),
                            "pdftotext_available": bool(shutil.which("pdftotext")),
                            "location": "This computer", "containers_supported": False}}

    def safe_mode(self):
        """SAFE_MODE as .env sets it now (on unless it says false)."""
        return safe_mode.env_file_enabled(self.root / ".env")

    def closed_providers(self):
        """The Connections safe mode keeps shut now: the sites SAFE_MODE_SITES names, and Google sign-in."""
        sites = safe_mode.env_file_sites(self.root / ".env")
        return sites + ("google",) if sites else ()

    @staticmethod
    def safe_mode_text(provider):
        if provider == "google":
            return ("Safe mode is on: Idrjo never signs in to Google in its own browser. Gmail is read with an "
                    "app password: use Connect Gmail on the Job list page.")
        return ("Safe mode is on: Idrjo never opens %s. Sign in there yourself in your own browser; "
                "leave it out of SAFE_MODE_SITES in .env to allow it." % safe_mode.site_name(provider))

    def action(self, user, owner, provider, operation, payload=None):
        if operation != "close" and provider in self.closed_providers():
            raise ConnectionError(403, self.safe_mode_text(provider))
        payload = {} if payload is None else payload
        if not isinstance(payload, dict) or set(payload) - {"scope", "expected_account"}:
            raise ConnectionError(400, "Send only the scope and optional account email.")
        if operation not in OPERATIONS:
            raise ConnectionError(404, "Choose a supported connection action.")
        scope = payload.get("scope", "main")
        base = self._base(user, owner, provider, scope)
        try:
            hint = browser.account_hint(payload["expected_account"]) if "expected_account" in payload else None
        except ValueError as exc:
            raise ConnectionError(400, str(exc)) from None
        # Same lock ordering as Runner.start_guard; reservation and the active
        # run check are atomic with launching a job.
        runner_lock = self.runner.lock if self.runner else contextlib.nullcontext()
        with runner_lock:
            with self.lock:
                if self.closed:
                    raise ConnectionError(503, "The connection service is shutting down.")
                if self._external_busy(base):
                    raise ConnectionError(409, "Studio is using this shared browser. Wait for its task to finish before changing the connection.")
                session = self.sessions.get(base)
                if session and session.pending:
                    raise ConnectionError(409, "This browser is finishing the previous action. Wait a moment.")
                if self._run_busy(self._resource(provider, scope), owner):
                    raise ConnectionError(409, "A workflow is using this browser. Wait until it finishes before changing the login.")
                if not (session and session.open) and browser.profile_locked(base):
                    raise ConnectionError(409, "This profile is already open. Close its other browser window, then reconnect.")
                if operation == "close" and not (session and session.open):
                    return self.list(user, owner, scope)
                if not self.availability():
                    raise ConnectionError(409, "Install Google Chrome on this computer before connecting an account.")
                if not (session and session.open) and sum(bool(item.open or item.pending) for item in self.sessions.values()) >= self.MAX_OPEN:
                    raise ConnectionError(409, "Close another automation browser before opening this one.")
                previous = self.record(base, provider)
                if hint is not None and hint != previous.get("expected_account", ""):
                    previous.update(expected_account=hint, last_verified_at=None, verified_account="", identity_verified=False, state="needs_sign_in")
                previous["before_close"] = previous.get("state") if previous.get("state") == "connected" else "needs_sign_in"
                previous["before_open"] = previous.get("state") if previous.get("state") == "connected" else "needs_sign_in"
                previous.update(state={"open": "opening", "check": "checking", "close": "closing", "switch": "switching", "disconnect": "disconnecting"}[operation],
                                message="The automation browser is updating this connection.", error_code="", error_phase="")
                self.set_record(base, provider, **previous)
                if not session:
                    session = Session(self, base, self._resource(provider, scope), owner)
                    self.sessions[base] = session
                session.pending = True
                session.current_provider = provider
                session.touched = time.monotonic()
                session.queue.put((browser.PROVIDERS[provider], operation))
        return self.list(user, owner, scope)

    def blocks_command(self, command, action):
        from web.runner import resources_for
        resources = resources_for(command, action)
        with self.lock:
            if any(item["resource"] in resources or "workspace" in resources for item in self.external_reservations.values()):
                return "Studio is using the Main browser. Wait for its task to finish before starting this workflow."
            if any(item.owner and (item.open or item.pending) and (item.resource in resources or "workspace" in resources)
                   for item in self.sessions.values()):
                return "Close the automation sign-in browser in Connections before starting this workflow. Your saved login will be reused."
        return ""

    def shutdown(self):
        with self.lock:
            self.closed = True
            sessions = list(self.sessions.values())
        for session in sessions:
            session.queue.put(None)
        for session in sessions:
            session.thread.join(timeout=2)
