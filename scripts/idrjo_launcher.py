#!/usr/bin/env python3
"""Start and stop this checkout's complete local beta, without account services."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / "reports" / "idrjo"
START_TIMEOUT = 60
STOP_TIMEOUT = 10


class LauncherError(Exception):
    pass


def state_path():
    return RUNTIME / "launcher.json"


@contextmanager
def locked():
    RUNTIME.mkdir(parents=True, exist_ok=True)
    with (RUNTIME / "launcher.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def process_started(pid):
    result = subprocess.run(
        ["ps", "-p", str(pid), "-o", "lstart="], capture_output=True, text=True
    )
    if result.returncode and result.stderr.strip():
        raise LauncherError(result.stderr.strip())
    return result.stdout.strip()


def owned_process(state):
    if not state or state.get("root") != str(ROOT):
        return False
    pid = state.get("pid")
    if type(pid) is not int or pid <= 1 or not state.get("started"):
        return False
    for member, started in ((pid, state["started"]), (state.get("server_pid"), state.get("server_started"))):
        if type(member) is not int or member <= 1 or not started:
            continue
        try:
            if os.getpgid(member) == pid and process_started(member) == started:
                return True
        except ProcessLookupError:
            pass
    return False


def load_state():
    try:
        state = json.loads(state_path().read_text())
    except FileNotFoundError:
        return None
    except ValueError as error:
        raise LauncherError(f"Cannot read launcher state: {state_path()}") from error
    if not isinstance(state, dict) or type(state.get("port")) is not int or not 1 <= state["port"] <= 65535:
        raise LauncherError(f"Invalid launcher state: {state_path()}")
    return state


def write_state(state):
    pending = RUNTIME / "launcher.tmp"
    with pending.open("w") as handle:
        os.chmod(pending, 0o600)
        json.dump(state, handle)
        handle.flush()
        os.fsync(handle.fileno())
    pending.replace(state_path())


def port_in_use(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except ConnectionRefusedError:
        return False


def beta_ready(port):
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/api/session", timeout=1) as response:
            data = json.load(response)
        return data.get("mode") == "local" and data.get("legacy_access") is True and data.get("user") is None
    except (OSError, ValueError, AttributeError, urllib.error.URLError):
        return False


def listener_pids(port):
    result = subprocess.run(
        ["lsof", "-nP", "-t", f"-iTCP:{port}", "-sTCP:LISTEN"],
        capture_output=True, text=True,
    )
    return [int(pid) for pid in result.stdout.split()]


def describe_listener(port):
    """(pid, command) of the process listening on the port, or None when nothing can be told."""
    try:
        for pid in listener_pids(port):
            result = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True)
            return pid, " ".join(result.stdout.split())[:120]
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None


def listener_hint(port):
    """How to free a port idrjo did not claim, naming the process so the person is not guessing."""
    holder = describe_listener(port)
    if holder is None:
        return ""
    pid, command = holder
    what = f"PID {pid} ({command})" if command else f"PID {pid}"
    return f"It belongs to {what}, which idrjo did not start, so idrjo stop will not touch it. Stop it with: kill {pid}"


def foreign_idrjo_root(port):
    """The checkout whose dashboard server holds the port, when it is not this one."""
    for pid in listener_pids(port):
        result = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True)
        for argument in result.stdout.split():
            if argument.endswith("froned-dashbord/server.py"):
                root = Path(argument).parent.parent
                if root != ROOT:
                    return root
    return None


def listener_owned(port, group):
    """A racing server must not satisfy our readiness check."""
    pids = listener_pids(port)
    if not pids:
        return False
    try:
        return all(os.getpgid(int(pid)) == group for pid in pids)
    except (ProcessLookupError, ValueError):
        return False


def group_alive(pid):
    try:
        os.killpg(pid, 0)
        return True
    except ProcessLookupError:
        return False


def stop_group(pid):
    # This is called only for a verified group or a child we just started.
    for sig, timeout in ((signal.SIGINT, STOP_TIMEOUT), (signal.SIGTERM, 5), (signal.SIGKILL, 2)):
        try:
            os.killpg(pid, sig)
        except ProcessLookupError:
            return
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                pass
            if not group_alive(pid):
                return
            time.sleep(0.1)
    raise LauncherError(f"Process group {pid} did not stop. See {RUNTIME / 'dashboard.log'}.")


def check_dependencies():
    if not shutil.which("node") or not shutil.which("npm"):
        raise LauncherError("Install Node.js 22.19 or newer, then run idrjo start again.")
    version = subprocess.run(["node", "--version"], capture_output=True, text=True, check=True)
    try:
        supported = tuple(int(part) for part in version.stdout.strip().lstrip("v").split(".")[:2]) >= (22, 19)
    except ValueError:
        supported = False
    if not supported:
        raise LauncherError("Idrjo needs Node.js 22.19 or newer.")
    if not shutil.which("lsof"):
        raise LauncherError("Install lsof so Idrjo can verify which server it starts.")
    frontend = ROOT / "froned-dashbord"
    if not (frontend / "package.json").exists():
        raise LauncherError("Dashboard files are missing. Run git submodule update --init --recursive.")
    if not (frontend / "node_modules" / ".bin" / "esbuild").exists():
        print("Installing dashboard dependencies…", flush=True)
        subprocess.run(["npm", "ci"], cwd=frontend, check=True)


def start(port):
    state = load_state()
    if owned_process(state):
        if state["port"] != port:
            raise LauncherError(f"Idrjo is already using port {state['port']}. Run idrjo stop first.")
        if not listener_owned(port, state["pid"]) or not beta_ready(port):
            raise LauncherError("Idrjo is running but is not ready. Check idrjo logs, then idrjo restart.")
        print(f"Idrjo beta is already running: http://127.0.0.1:{port}")
        return
    if port_in_use(port):
        other = foreign_idrjo_root(port)
        if other is not None:
            raise LauncherError(
                f"Port {port} is held by Idrjo from another checkout: {other}\n"
                f"Stop it there (idrjo stop in that checkout, or kill its server), then run idrjo start again."
            )
        hint = listener_hint(port)
        raise LauncherError(
            f"Port {port} is used by another server. {hint + ' Or' if hint else 'Stop that server, or'} use idrjo start --port 8116."
        )
    check_dependencies()
    env = os.environ.copy()
    env.update(IDRJO_MODE="beta", DASHBOARD_PYTHON=sys.executable, PYTHONUNBUFFERED="1")
    log_path = RUNTIME / "dashboard.log"
    print("Starting Idrjo beta · building the dashboard and starting local tools…", flush=True)
    with log_path.open("w") as log:
        process = subprocess.Popen(
            ["node", "scripts/start.mjs", "--mode", "beta", "--port", str(port)],
            cwd=ROOT / "froned-dashbord", env=env, stdin=subprocess.DEVNULL,
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
        )
    try:
        started = process_started(process.pid)
        if not started:
            raise LauncherError(f"Idrjo exited during startup. See {log_path}.")
        state = {"pid": process.pid, "started": started, "root": str(ROOT), "port": port, "mode": "beta"}
        write_state(state)
        deadline = time.monotonic() + START_TIMEOUT
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise LauncherError(f"Idrjo could not start (exit {process.returncode}). See {log_path}.")
            if beta_ready(port) and listener_owned(port, process.pid):
                # Keep ownership verifiable even if the Node parent later dies.
                server_pids = listener_pids(port)
                if not server_pids:
                    continue
                server_started = process_started(server_pids[0])
                if not server_started:
                    continue
                state.update(server_pid=server_pids[0], server_started=server_started)
                write_state(state)
                print(f"Idrjo beta is ready: http://127.0.0.1:{port}\nStop: idrjo stop · Logs: idrjo logs")
                return
            time.sleep(0.25)
        raise LauncherError(f"Idrjo did not become ready within {START_TIMEOUT}s. See {log_path}.")
    except BaseException:
        stop_group(process.pid)
        state_path().unlink(missing_ok=True)
        raise


def stop():
    state = load_state()
    if not owned_process(state):
        state_path().unlink(missing_ok=True)
        print("Idrjo beta is stopped.")
        port = state.get("port") if isinstance(state, dict) else None
        hint = listener_hint(port or 8100) if port_in_use(port or 8100) else ""
        if hint:
            print(f"Port {port or 8100} is still in use. {hint}")
        return
    print("Stopping Idrjo beta and its local tasks…", flush=True)
    stop_group(state["pid"])
    state_path().unlink(missing_ok=True)
    print("Idrjo beta is stopped.")


def status():
    state = load_state()
    if not owned_process(state):
        print("Idrjo beta is stopped. Start it with: idrjo start")
        return 0
    if not listener_owned(state["port"], state["pid"]) or not beta_ready(state["port"]):
        print("Idrjo is running but is not ready. Check: idrjo logs")
        return 1
    print(f"Idrjo beta is running: http://127.0.0.1:{state['port']}\nCheckout: {ROOT}")
    return 0


def other_checkout(path):
    path = Path(path)
    if path.name == "idrjo" and path.parent.name == "scripts" and path.parent.parent != ROOT:
        return path.parent.parent
    return None


def install():
    target = Path.home() / ".local" / "bin" / "idrjo"
    source = ROOT / "scripts" / "idrjo"
    if target.exists() or target.is_symlink():
        current = target.resolve()
        if current != source:
            previous = other_checkout(current) if target.is_symlink() else None
            if previous is None:
                raise LauncherError(f"{target} already points elsewhere; it has not been changed.")
            # A link into another checkout (an old worktree, a moved clone) keeps
            # `idrjo start` running stale code. This checkout takes the command over.
            target.unlink()
            target.symlink_to(source)
            print(f"{target} pointed at the other checkout {previous}; it now runs this checkout.")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(source)
    print(f"Installed {target}\nStart Idrjo beta with: idrjo start")
    if str(target.parent) not in os.environ.get("PATH", "").split(os.pathsep):
        print('Add this to your shell profile: export PATH="$HOME/.local/bin:$PATH"')


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the complete local Idrjo beta.")
    parser.add_argument("command", nargs="?", default="start", choices=("start", "stop", "restart", "status", "logs", "install"))
    parser.add_argument("mode", nargs="?", choices=("beta",), help="The launcher always uses beta mode.")
    parser.add_argument("--port", type=int, help="Local port for start/restart (default: 8100).")
    args = parser.parse_args(argv)
    if args.port is not None and (args.command not in ("start", "restart") or not 1 <= args.port <= 65535):
        parser.error("--port must be 1–65535 and is only available with start or restart.")
    try:
        if args.command == "install":
            install()
        elif args.command == "logs":
            log_path = RUNTIME / "dashboard.log"
            if not log_path.exists():
                raise LauncherError("No startup log yet. Run idrjo start first.")
            return subprocess.call(["tail", "-n", "40", "-f", str(log_path)])
        else:
            with locked():
                if args.command == "status":
                    return status()
                if args.command == "stop":
                    stop()
                else:
                    state = load_state()
                    port = args.port or (state["port"] if owned_process(state) else 8100)
                    if args.command == "restart":
                        stop()
                    start(port)
    except (LauncherError, OSError, subprocess.SubprocessError) as error:
        print(f"Idrjo: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
