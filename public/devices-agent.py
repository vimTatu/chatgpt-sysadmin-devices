#!/usr/bin/env python3
"""Devices PoC agent. Outbound HTTPS only, no listener, no shell, no root."""
import argparse
import getpass
import json
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import re

ORIGIN = "https://devices-plus-vim-27.rustycustard9.chatgpt.site"
CONFIG = Path.home() / ".config" / "devices-agent" / "credentials.json"

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
CLIENT = urllib.request.build_opener(NoRedirect())

def configure():
    print("Enter credentials locally. Never paste them into a chat or logs.")
    secret = getpass.getpass("Device token from the Devices dashboard: ").strip()
    if not re.fullmatch(r"[0-9a-f]{64}", secret):
        raise SystemExit("Invalid device token.")
    site = getpass.getpass("Sites service-access bearer (not your ChatGPT password): ").strip()
    if not site:
        raise SystemExit("Private Site access requires a supported service-access credential.")
    CONFIG.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    CONFIG.parent.chmod(0o700)
    if CONFIG.is_symlink():
        raise SystemExit("Refusing to overwrite a symlink.")
    fd = os.open(CONFIG, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"device_token":secret,"site_auth":site},f)
    os.chmod(CONFIG, 0o600)
    return {"device_token":secret,"site_auth":site}

def post(path, payload, conf):
    req = urllib.request.Request(ORIGIN+path, data=json.dumps(payload).encode(),
        headers={"Content-Type":"application/json","X-Device-Token":conf["device_token"],
                 "OAI-Sites-Authorization":"Bearer "+conf["site_auth"]},method="POST")
    with CLIENT.open(req, timeout=15) as res:
        if not res.headers.get("Content-Type","").startswith("application/json"):
            raise ValueError("Expected JSON from Devices")
        return json.loads(res.read(32_768))

def run_command(command):
    if command != "hostname":
        return 1, "Rejected: unsupported command"
    try:
        proc = subprocess.run(["hostname"], capture_output=True, text=True,
                              shell=False, timeout=5, check=False)
        return max(0, min(255, proc.returncode)), (proc.stdout or proc.stderr)[:512]
    except (OSError,subprocess.TimeoutExpired):
        return 1, "Hostname command failed"

def main():
    parser = argparse.ArgumentParser(description="Read-only Devices agent")
    parser.add_argument("--configure",action="store_true",help="Enter and save credentials locally")
    args = parser.parse_args()
    if hasattr(os,"geteuid") and os.geteuid()==0:
        raise SystemExit("Run as an unprivileged user; root is not needed.")
    if args.configure:
        conf=configure()
    else:
        try:
            conf=json.loads(CONFIG.read_text())
        except (OSError,ValueError):
            raise SystemExit("Run with --configure first.")
    print("Starting Devices agent. Only hostname diagnostics are supported.")
    interval=3
    while True:
        try:
            info=post("/api/agent/poll",{"hostname":socket.gethostname(),
                "platform":platform.system(),"arch":platform.machine()},conf)
            interval=max(3,min(30,int(info.get("poll_after_seconds",3))))
            job=info.get("job")
            if job:
                code, output=run_command(job.get("command"))
                post("/api/agent/result",{"job_id":job["id"],"exit_code":code,"output":output},conf)
                print("Diagnostic completed (exit code %s)"%code,flush=True)
        except urllib.error.HTTPError as e:
            print("Connection rejected (HTTP %s). Check enrollment and Sites service access."%e.code,file=sys.stderr,flush=True)
            if e.code in (401,403):return 1
            interval=15
        except (OSError,ValueError,KeyError) as e:
            print("Connection failed. Retrying in 15 seconds.",file=sys.stderr,flush=True)
            interval=15
        time.sleep(interval)
if __name__=="__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        pass
