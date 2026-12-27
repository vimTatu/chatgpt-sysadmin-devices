#!/usr/bin/env python3
"""Devices agent: outbound HTTPS; explicit, bounded maintenance sessions."""
import argparse
import base64
import getpass
import json
import locale
import os
from pathlib import Path
import platform
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

# Default token-only relay for the published prototype. Other deployments use --origin.
ORIGIN = "https://devices-agent-relay-vim.rustycustard9.chatgpt.site"
LEGACY_ORIGIN = "https://devices-plus-vim-27.rustycustard9.chatgpt.site"
WINDOWS = os.name == "nt"
MAX_COMMAND = 4096
MAX_OUTPUT_BYTES = 8000
MAX_SESSION_MINUTES = 480
CONTINUOUS_LEASE_SECONDS = 600


def config_path():
    if WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "ChatGPTSysadminDevices" / "credentials.dpapi"
    home = Path.home()
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        import pwd
        home = Path(pwd.getpwuid(0).pw_dir)
    return home / ".config" / "devices-agent" / "credentials.json"


def dpapi(data, decrypt=False):
    """Encrypt/decrypt for this Windows user with the OS-provided DPAPI."""
    if not WINDOWS:
        raise OSError("DPAPI is available only on Windows")
    import ctypes
    from ctypes import wintypes

    class DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    raw = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source = DataBlob(len(data), ctypes.cast(raw, ctypes.POINTER(ctypes.c_ubyte)))
    result = DataBlob()
    crypt32 = ctypes.WinDLL("crypt32.dll", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    protection = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    # The description parameter is an optional out-pointer for UnprotectData
    # and an optional string for ProtectData. We pass NULL in both cases.
    protection.argtypes = [
        ctypes.POINTER(DataBlob),
        ctypes.POINTER(wintypes.LPWSTR) if decrypt else wintypes.LPCWSTR,
        ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p,
        wintypes.DWORD, ctypes.POINTER(DataBlob),
    ]
    protection.restype = wintypes.BOOL
    # CRYPTPROTECT_UI_FORBIDDEN. Without LOCAL_MACHINE, keys are user-scoped.
    if not protection(ctypes.byref(source), None, None, None, None, 0x1,
                      ctypes.byref(result)):
        if result.pbData:
            kernel32.LocalFree(ctypes.cast(result.pbData, ctypes.c_void_p))
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(result.pbData, ctypes.c_void_p))


def validate_origin(value):
    if not isinstance(value, str) or not value or any(c.isspace() or c in "\\"
                                                     for c in value):
        raise ValueError("Expected an HTTPS Site origin")
    try:
        uri = urllib.parse.urlsplit(value)
        # Accessing .port also validates malformed or out-of-range ports.
        _ = uri.port
        valid = (uri.scheme == "https" and uri.hostname and not uri.username
                 and not uri.password and "@" not in uri.netloc
                 and uri.path in ("", "/") and not uri.query and not uri.fragment)
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("Expected an HTTPS Site origin without path or credentials")
    return urllib.parse.urlunsplit(("https", uri.netloc, "", "", ""))


def validate_config(conf):
    if not isinstance(conf, dict):
        raise ValueError("Invalid configuration")
    secret, site = conf.get("device_token"), conf.get("site_auth")
    if not isinstance(secret, str) or not re.fullmatch(r"[0-9a-f]{64}", secret):
        raise ValueError("Invalid device token")
    origin = validate_origin(conf.get("origin", LEGACY_ORIGIN if site is not None else ORIGIN))
    result = {"device_token": secret, "origin": origin}
    # Existing direct-private-Site credentials still work. Never send a Site-wide
    # bearer to the published relay or request one for ordinary enrollment.
    if site is not None:
        if (not isinstance(site, str) or not site or len(site) > 4096
                or any(c.isspace() for c in site) or origin == ORIGIN):
            raise ValueError("Invalid or unnecessary legacy Sites service-access credential")
        result["site_auth"] = site
    return result


def require_root_owned(path, check_file=False):
    # In root mode never read or overwrite an unprivileged account's credentials.
    if not WINDOWS and hasattr(os, "geteuid") and os.geteuid() == 0:
        for item in ([path.parent, path] if check_file else [path.parent]):
            st = item.lstat()
            if item.is_symlink() or st.st_uid != 0 or st.st_mode & 0o077:
                raise OSError("Root credentials require a private, root-owned path")


def save_config(conf, path=None):
    conf = validate_config(conf)
    path = Path(path) if path is not None else config_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    require_root_owned(path)
    if not WINDOWS:
        path.parent.chmod(0o700)
    if path.is_symlink():
        raise OSError("Refusing to overwrite a credential symlink")
    data = json.dumps(conf, separators=(",", ":")).encode("utf-8")
    if WINDOWS:
        data = dpapi(data)
    # Atomically replace the file. The temporary file contains ciphertext on
    # Windows, and is user-only (0600) on POSIX.
    fd, temporary = tempfile.mkstemp(prefix=".credentials-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if not WINDOWS:
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def load_config(path=None):
    path = Path(path) if path is not None else config_path()
    if path.is_symlink():
        raise OSError("Refusing to read a credential symlink")
    require_root_owned(path, check_file=True)
    data = path.read_bytes()
    if WINDOWS:
        data = dpapi(data, decrypt=True)
    return validate_config(json.loads(data))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


CLIENT = urllib.request.build_opener(NoRedirect())


def configure(origin, legacy_site_access=False):
    origin = validate_origin(origin)
    print("Target agent endpoint: " + origin)
    print("Enter the device token locally. Never paste it into a chat or logs.")
    secret = getpass.getpass("Device token from the Devices dashboard: ").strip()
    values = {"device_token": secret, "origin": origin}
    if legacy_site_access:
        if origin == ORIGIN:
            raise ValueError("Do not configure a Sites credential for the relay")
        values["site_auth"] = getpass.getpass("Legacy private-Site service-access bearer: ").strip()
    conf = validate_config(values)
    save_config(conf)
    return conf


def post(path, payload, conf):
    headers = {"Content-Type": "application/json", "X-Device-Token": conf["device_token"]}
    if conf.get("site_auth") and conf["origin"] != ORIGIN:
        headers["OAI-Sites-Authorization"] = "Bearer " + conf["site_auth"]
    req = urllib.request.Request(conf["origin"] + path,
        data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with CLIENT.open(req, timeout=15) as res:
        if not res.headers.get("Content-Type", "").startswith("application/json"):
            raise ValueError("Expected JSON from Devices")
        return json.loads(res.read(32_768))


def privileged_user():
    if WINDOWS:
        import ctypes
        # False for an unelevated user, including a UAC-filtered admin account.
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    return hasattr(os, "geteuid") and os.geteuid() == 0


def windows_system_directory():
    # Avoid selecting a program named hostname.exe in the current directory.
    import ctypes
    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetSystemDirectoryW(buffer, len(buffer))
    if not length or length >= len(buffer):
        raise OSError("Cannot determine the Windows system directory")
    return Path(buffer.value)


def hostname_command():
    return [str(windows_system_directory() / "hostname.exe")] if WINDOWS else ["hostname"]


def run_hostname(command):
    if command != "hostname":
        return 1, "Rejected: unsupported command"
    try:
        options = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}
        proc = subprocess.run(hostname_command(), capture_output=True, text=True,
                              errors="replace", shell=False, timeout=5, check=False, **options)
        return max(0, min(255, proc.returncode)), (proc.stdout or proc.stderr)[:512]
    except (OSError, subprocess.TimeoutExpired):
        return 1, "Hostname command failed"


def agent_mode(args):
    """Privilege is established by the OS token at launch, never by the server."""
    elevated = privileged_user()
    mode = args.mode
    if mode == "root" and (platform.system() != "Linux" or not elevated):
        raise ValueError("Root mode requires Linux and sudo/root")
    if mode == "admin" and (not WINDOWS or not elevated):
        raise ValueError("Admin mode requires an Administrator PowerShell")
    if mode in ("diagnostics", "user") and elevated:
        raise ValueError("An elevated terminal requires explicit --mode root or --mode admin")
    if mode == "user" and platform.system() not in ("Linux", "Windows"):
        raise ValueError("User shell is supported only on Linux and Windows")
    return mode


def validate_shell_job(job, mode, session_id):
    if not isinstance(job, dict) or job.get("kind") != "shell":
        raise ValueError("Invalid shell job")
    job_id, script, privilege = job.get("id"), job.get("command"), job.get("privilege")
    reason, timeout = job.get("reason"), job.get("timeout_seconds")
    if not isinstance(job_id, str) or str(uuid.UUID(job_id)) != job_id:
        raise ValueError("Invalid job ID")
    if not session_id or job.get("session_id") != session_id:
        raise ValueError("Job does not belong to this maintenance session")
    if (not isinstance(script, str) or not script.strip()
            or len(script.encode("utf-16-le")) // 2 > MAX_COMMAND
            or any(ord(c) < 32 and c not in "\t\n\r" or ord(c) == 127 for c in script)):
        raise ValueError("Invalid command")
    if (not isinstance(reason, str) or not reason.strip()
            or len(reason.encode("utf-16-le")) // 2 > 240
            or any(ord(c) < 32 or ord(c) == 127 for c in reason)):
        raise ValueError("Invalid purpose")
    if type(timeout) is not int or not 5 <= timeout <= 300:
        raise ValueError("Invalid timeout")
    if privilege == "user" and mode != "user":
        raise ValueError("User shell is not enabled")
    if privilege == "elevated" and mode not in ("root", "admin"):
        raise ValueError("Elevation is not enabled")
    if privilege not in ("user", "elevated"):
        raise ValueError("Invalid privilege")
    return job_id, script, privilege, reason, timeout


def shell_command(script, privilege):
    if (privilege == "elevated") != privileged_user():
        raise OSError("Requested privilege differs from the agent's OS token")
    if WINDOWS:
        # EncodedCommand transports exact UTF-16 PowerShell text; no execution
        # policy bypass or UAC changes are made.
        exe = windows_system_directory() / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        return [str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]
    return ["/bin/bash", "--noprofile", "--norc", "-c", script]


def terminate_process(proc):
    # Best effort for the launched process tree, not a sandbox. Services or
    # detached children intentionally created by a script may remain running.
    if WINDOWS:
        try:
            subprocess.run([str(windows_system_directory() / "taskkill.exe"), "/PID",
                            str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=5, creationflags=subprocess.CREATE_NO_WINDOW, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.kill()
    except OSError:
        pass


def execute_shell(script, privilege, timeout):
    try:
        cmd = shell_command(script, privilege)
        options = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
                   if WINDOWS else {"start_new_session": True})
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, shell=False, bufsize=0, **options)
    except (OSError, ValueError):
        return 1, "Could not start the requested shell"
    captured = bytearray()
    truncated = False

    def drain():
        nonlocal truncated
        try:
            with proc.stdout:
                while True:
                    chunk = proc.stdout.read(4096)
                    if not chunk:
                        break
                    remaining = MAX_OUTPUT_BYTES - len(captured)
                    captured.extend(chunk[:remaining])
                    if len(chunk) > remaining:
                        truncated = True
        except OSError:
            pass

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        terminate_process(proc)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    except KeyboardInterrupt:
        terminate_process(proc)
        raise
    reader.join(timeout=1)
    output = bytes(captured).decode(locale.getpreferredencoding(False), errors="replace")
    if truncated or reader.is_alive():
        output += "\n[Output truncated or pipe remained open]"
    if timed_out:
        output += "\n[Command timed out; detached processes may remain]"
        return 124, output
    exit_code = proc.returncode
    return (min(255, abs(exit_code)) if exit_code is not None else 1), output



def process_job(job, mode, conf, session_id=None, deadline=None):
    if not isinstance(job, dict) or not isinstance(job.get("id"), str):
        raise ValueError("Invalid job")
    jid = job["id"]
    if job.get("kind", "hostname") == "hostname":
        code, output = run_hostname(job.get("command"))
    else:
        try:
            _, script, privilege, reason, timeout = validate_shell_job(job, mode, session_id)
            if deadline is None or deadline - time.monotonic() < 5:
                raise ValueError("Maintenance session expired")
        except (ValueError, TypeError):
            post("/api/agent/decline", {"job_id": jid, "session_id": session_id,
                                       "reason": "Invalid job or inactive maintenance session"}, conf)
            return
        # Fail closed unless the server acknowledges this exact live claim.
        started = post("/api/agent/start", {"job_id": jid, "session_id": session_id}, conf)
        remaining = deadline - time.monotonic()
        if not isinstance(started, dict) or started.get("ok") is not True or remaining < 1:
            return
        print("Executing maintenance job %s (%s): %s" %
              (jid, privilege, json.dumps(reason, ensure_ascii=True)), flush=True)
        code, output = execute_shell(script, privilege, min(timeout, remaining))
    post("/api/agent/result", {"job_id": jid, "exit_code": code, "output": output}, conf)
    print("Job completed (exit code %s)" % code, flush=True)


def poll_loop(conf, mode, session_minutes=60, always_on=False):
    """Continuously poll only after an explicit launch; lease renewal is device-initiated."""
    session_id = str(uuid.uuid4()) if mode != "diagnostics" else None
    deadline = time.monotonic() + session_minutes * 60 if session_id and not always_on else None
    lease_deadline = None
    auth_failed = False
    server_outdated = False
    interval = 3
    try:
        while deadline is None or time.monotonic() < deadline:
            try:
                now = time.monotonic()
                # Reconnection after a missed lease creates a distinct session
                # rather than reactivating old queued/claimed work.
                if always_on and lease_deadline is not None and now >= lease_deadline:
                    session_id = str(uuid.uuid4())
                    lease_deadline = None
                payload = {"hostname": socket.gethostname(), "platform": platform.system(),
                           "arch": platform.machine(), "agent_mode": mode}
                if session_id:
                    remaining = CONTINUOUS_LEASE_SECONDS if always_on else int(deadline - now)
                    if remaining <= 0:
                        break
                    payload.update(session_id=session_id, session_remaining_seconds=remaining)
                    if always_on:
                        payload["session_continuous"] = True
                info = post("/api/agent/poll", payload, conf)
                interval = max(3, min(30, int(info.get("poll_after_seconds", 3))))
                if always_on:
                    if "session_id" not in info or "session_continuous" not in info:
                        print("Always-on mode needs the updated Devices server. Stopping.", file=sys.stderr, flush=True)
                        server_outdated = True
                        return 78
                    lease = info.get("lease_seconds")
                    if (info.get("session_id") != session_id or info.get("session_continuous") is not True
                            or type(lease) is not int or not 0 < lease <= CONTINUOUS_LEASE_SECONDS):
                        # No shell execution unless this exact lease is acknowledged.
                        # Create a fresh session if the server let the old one expire.
                        session_id = str(uuid.uuid4())
                        lease_deadline = None
                        time.sleep(interval)
                        continue
                    lease_deadline = now + lease
                job = info.get("job")
                if job:
                    process_job(job, mode, conf, session_id, lease_deadline if always_on else deadline)
            except urllib.error.HTTPError as e:
                print("Connection or job rejected (HTTP %s). Check enrollment and job status." % e.code,
                      file=sys.stderr, flush=True)
                if e.code in (401, 403):
                    auth_failed = True
                    print("Authorization rejected; agent stopped. Re-enroll or restore credentials locally.", file=sys.stderr, flush=True)
                    # An intentionally stopped background agent must not keep
                    # restarting after revocation. Invalid credentials fail shut.
                    return 0 if always_on else 1
                interval = 3 if e.code == 409 else 15
            except (OSError, ValueError, KeyError, TypeError):
                print("Connection failed. Retrying in 15 seconds.", file=sys.stderr, flush=True)
                interval = 15
            if deadline is not None:
                interval = min(interval, max(0, deadline - time.monotonic()))
            time.sleep(interval)
    finally:
        if session_id and not auth_failed and not server_outdated:
            try:
                post("/api/agent/end_session", {"session_id": session_id}, conf)
            except (OSError, ValueError):
                pass
            print("Maintenance session closed.", flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description="Devices agent (Linux, Windows)")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--configure", action="store_true", help="Enter and save credentials locally")
    modes.add_argument("--self-test", action="store_true", help="Test hostname locally without credentials")
    parser.add_argument("--origin", help="Your agent relay HTTPS origin; used with --configure")
    parser.add_argument("--legacy-site-access", action="store_true", help="Explicitly configure direct private-Site access (requires --configure and --origin)")
    parser.add_argument("--mode", choices=["diagnostics", "user", "root", "admin"], default="diagnostics",
                        help="Explicit session privileges; root/admin require an elevated OS token")
    duration = parser.add_mutually_exclusive_group()
    duration.add_argument("--session-minutes", type=int,
                          help="Maintenance session duration (1–480 minutes; default 60)")
    duration.add_argument("--always-on", action="store_true",
                          help="Keep the selected maintenance mode running via short renewable leases until stopped")
    args = parser.parse_args()
    if args.legacy_site_access and (not args.configure or not args.origin):
        parser.error("--legacy-site-access requires --configure and an explicit private-Site --origin")
    if args.origin and not args.configure:
        parser.error("--origin requires --configure")
    if args.session_minutes is not None and not 1 <= args.session_minutes <= MAX_SESSION_MINUTES:
        parser.error("--session-minutes must be 1–480")
    if args.always_on and args.mode == "diagnostics":
        parser.error("Diagnostics already run continuously; --always-on requires --mode user, root or admin")
    try:
        mode = agent_mode(args)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    if args.self_test:
        code, output = run_hostname("hostname")
        print(output.strip())
        return code
    try:
        conf = configure(args.origin or ORIGIN, args.legacy_site_access) if args.configure else load_config()
    except (OSError, ValueError, KeyError):
        print("Could not load or save credentials. Check the Site origin and run --configure.", file=sys.stderr, flush=True)
        return 78
    print("Starting Devices agent for " + conf["origin"] + ". Mode: " + mode, flush=True)
    if mode != "diagnostics":
        if args.always_on:
            print("WARNING: always-on maintenance enables commands without local prompts until stopped. "
                  "The device renews a 10-minute lease while connected.", flush=True)
        else:
            print("WARNING: commands execute without local prompts for %d minutes with this OS identity." %
                  (args.session_minutes or 60), flush=True)
        print("Stop with Ctrl+C or your service manager. Use only your private, trusted Devices deployment.", flush=True)
    return poll_loop(conf, mode, args.session_minutes or 60, args.always_on)


def request_shutdown(_signal, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    # systemd sends SIGTERM when stopped. Use the same cleanup as Ctrl+C;
    # forced termination or power loss still lets the server-side lease expire.
    signal.signal(signal.SIGTERM, request_shutdown)
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        pass
