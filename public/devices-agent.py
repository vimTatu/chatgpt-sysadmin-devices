#!/usr/bin/env python3
"""Devices PoC agent: outbound HTTPS only, no listener, no shell, no root."""
import argparse
import getpass
import json
import os
from pathlib import Path
import platform
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

# Default for the published prototype. Other deployments must use --origin.
ORIGIN = "https://devices-plus-vim-27.rustycustard9.chatgpt.site"
WINDOWS = os.name == "nt"


def config_path():
    if WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "ChatGPTSysadminDevices" / "credentials.dpapi"
    return Path.home() / ".config" / "devices-agent" / "credentials.json"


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
    if not isinstance(site, str) or not site or any(c.isspace() for c in site):
        raise ValueError("Invalid Sites service-access credential")
    return {"device_token": secret, "site_auth": site,
            "origin": validate_origin(conf.get("origin", ORIGIN))}


def save_config(conf, path=None):
    conf = validate_config(conf)
    path = Path(path) if path is not None else config_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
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
    data = path.read_bytes()
    if WINDOWS:
        data = dpapi(data, decrypt=True)
    return validate_config(json.loads(data))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


CLIENT = urllib.request.build_opener(NoRedirect())


def configure(origin):
    origin = validate_origin(origin)
    print("Target Site: " + origin)
    print("Enter credentials locally. Never paste them into a chat or logs.")
    secret = getpass.getpass("Device token from the Devices dashboard: ").strip()
    site = getpass.getpass("Sites service-access bearer (not your ChatGPT password): ").strip()
    conf = validate_config({"device_token": secret, "site_auth": site, "origin": origin})
    save_config(conf)
    return conf


def post(path, payload, conf):
    req = urllib.request.Request(conf["origin"] + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Device-Token": conf["device_token"],
                 "OAI-Sites-Authorization": "Bearer " + conf["site_auth"]}, method="POST")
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


def hostname_command():
    if not WINDOWS:
        return ["hostname"]
    # Avoid selecting a program named hostname.exe in the current directory.
    import ctypes
    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetSystemDirectoryW(buffer, len(buffer))
    if not length or length >= len(buffer):
        raise OSError("Cannot determine the Windows system directory")
    return [str(Path(buffer.value) / "hostname.exe")]


def run_command(command):
    if command != "hostname":
        return 1, "Rejected: unsupported command"
    try:
        options = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}
        proc = subprocess.run(hostname_command(), capture_output=True, text=True,
                              errors="replace", shell=False, timeout=5, check=False, **options)
        return max(0, min(255, proc.returncode)), (proc.stdout or proc.stderr)[:512]
    except (OSError, subprocess.TimeoutExpired):
        return 1, "Hostname command failed"


def main():
    parser = argparse.ArgumentParser(description="Read-only Devices agent (Linux, Windows)")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--configure", action="store_true", help="Enter and save credentials locally")
    modes.add_argument("--self-test", action="store_true", help="Test hostname locally without credentials")
    parser.add_argument("--origin", help="Own Site's HTTPS origin; used with --configure")
    args = parser.parse_args()
    if args.origin and not args.configure:
        parser.error("--origin requires --configure")
    if privileged_user():
        raise SystemExit("Run as an unprivileged user (not root or Administrator).")
    if args.self_test:
        code, output = run_command("hostname")
        print(output.strip())
        return code
    try:
        conf = configure(args.origin or ORIGIN) if args.configure else load_config()
    except (OSError, ValueError, KeyError):
        raise SystemExit("Could not load or save credentials. Check the Site origin and run --configure.")
    print("Starting Devices agent for " + conf["origin"] + ". Only hostname diagnostics are supported.",
          flush=True)
    interval = 3
    while True:
        try:
            info = post("/api/agent/poll", {"hostname": socket.gethostname(),
                "platform": platform.system(), "arch": platform.machine()}, conf)
            interval = max(3, min(30, int(info.get("poll_after_seconds", 3))))
            job = info.get("job")
            if job:
                code, output = run_command(job.get("command"))
                post("/api/agent/result", {"job_id": job["id"], "exit_code": code, "output": output}, conf)
                print("Diagnostic completed (exit code %s)" % code, flush=True)
        except urllib.error.HTTPError as e:
            print("Connection rejected (HTTP %s). Check enrollment and Sites service access." % e.code,
                  file=sys.stderr, flush=True)
            if e.code in (401, 403):
                return 1
            interval = 15
        except (OSError, ValueError, KeyError, TypeError):
            print("Connection failed. Retrying in 15 seconds.", file=sys.stderr, flush=True)
            interval = 15
        time.sleep(interval)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        pass
