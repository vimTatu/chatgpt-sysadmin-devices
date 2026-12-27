"""Agent tests, runnable on both POSIX and Windows without network credentials."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import socket
import tempfile
import time
import uuid
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "public" / "devices-agent.py"
spec = importlib.util.spec_from_file_location("devices_agent", SOURCE)
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.conf = {
            "device_token": "a" * 64,
            "site_auth": "test-only-service-credential",
            "origin": "https://my-private-site.example",
        }

    def test_origin_validation(self):
        self.assertEqual(agent.validate_origin("https://example.com/"), "https://example.com")
        for origin in ["http://example.com", "https://user:password@example.com",
                       "https://example.com/path", "https://example.com?x=y", "https://exa mple.com",
                       "https://example.com\\bad", "https://", "https://example.com:99999"]:
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                agent.validate_origin(origin)

    def test_validate_config(self):
        self.assertEqual(agent.validate_config(self.conf), self.conf)
        with self.assertRaises(ValueError):
            agent.validate_config({**self.conf, "device_token": "bad"})
        with self.assertRaises(ValueError):
            agent.validate_config({**self.conf, "site_auth": "bad\nheader"})
        legacy = {k: v for k, v in self.conf.items() if k != "origin"}
        self.assertEqual(agent.validate_config(legacy)["origin"], agent.ORIGIN)

    def test_roundtrip_config(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "subdir" / "credentials"
            agent.save_config(self.conf, path)
            self.assertEqual(agent.load_config(path), self.conf)
            raw = path.read_bytes()
            if os.name == "nt":
                self.assertNotIn(self.conf["site_auth"].encode(), raw)
                self.assertNotIn(self.conf["device_token"].encode(), raw)
            else:
                self.assertEqual(json.loads(raw), self.conf)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
            changed = {**self.conf, "origin": "https://another.example"}
            agent.save_config(changed, path)
            self.assertEqual(agent.load_config(path), changed)

    def test_windows_dpapi(self):
        if os.name != "nt":
            self.skipTest("Requires Windows")
        encrypted = agent.dpapi(b"test only")
        self.assertNotEqual(encrypted, b"test only")
        self.assertEqual(agent.dpapi(encrypted, decrypt=True), b"test only")

    def test_credential_path(self):
        if os.name == "nt":
            self.assertEqual(agent.config_path().name, "credentials.dpapi")
            self.assertEqual(agent.config_path().parent.name, "ChatGPTSysadminDevices")
        else:
            self.assertEqual(agent.config_path().name, "credentials.json")
            self.assertEqual(agent.config_path().parent.name, "devices-agent")

    def test_diagnostic_allowlist(self):
        with patch.object(agent.subprocess, "run") as subprocess_run:
            code, output = agent.run_hostname("hostname; arbitrary")
            self.assertEqual(code, 1)
            self.assertIn("Rejected", output)
            subprocess_run.assert_not_called()

    def test_hostname_command(self):
        if os.name == "nt":
            executable = Path(agent.hostname_command()[0])
            self.assertTrue(executable.is_absolute())
            self.assertEqual(executable.name.lower(), "hostname.exe")
            self.assertTrue(executable.is_file())
        code, output = agent.run_hostname("hostname")
        self.assertEqual(code, 0)
        self.assertTrue(output.strip())
        self.assertEqual(output.strip().lower(), socket.gethostname().lower())

    def test_agent_http_uses_configured_origin(self):
        with patch.object(agent.CLIENT, "open") as opener:
            response = opener.return_value.__enter__.return_value
            response.headers = {"Content-Type": "application/json"}
            response.read.return_value = b'{"job":null}'
            self.assertEqual(agent.post("/api/agent/poll", {}, self.conf), {"job": None})
            request = opener.call_args.args[0]
            self.assertEqual(request.full_url, self.conf["origin"] + "/api/agent/poll")
            self.assertEqual(request.get_header("X-device-token"), self.conf["device_token"])

    def shell_job(self, session, privilege="user"):
        return {"id": str(uuid.uuid4()), "kind": "shell", "session_id": session,
                "command": "echo hello", "reason": "Test harmless output",
                "privilege": privilege, "timeout_seconds": 10}

    def test_privilege_modes_require_os_token(self):
        with patch.object(agent, "WINDOWS", False), patch.object(agent.platform, "system", return_value="Linux"):
            with patch.object(agent, "privileged_user", return_value=False):
                self.assertEqual(agent.agent_mode(argparse.Namespace(mode="user")), "user")
                with self.assertRaises(ValueError):
                    agent.agent_mode(argparse.Namespace(mode="root"))
            with patch.object(agent, "privileged_user", return_value=True):
                self.assertEqual(agent.agent_mode(argparse.Namespace(mode="root")), "root")
                for mode in ("user", "diagnostics", "admin"):
                    with self.assertRaises(ValueError):
                        agent.agent_mode(argparse.Namespace(mode=mode))
        with patch.object(agent, "WINDOWS", True), patch.object(agent, "privileged_user", return_value=True):
            self.assertEqual(agent.agent_mode(argparse.Namespace(mode="admin")), "admin")
        with patch.object(agent, "WINDOWS", True), patch.object(agent, "privileged_user", return_value=False):
            with self.assertRaises(ValueError):
                agent.agent_mode(argparse.Namespace(mode="admin"))

    def test_script_execution_on_current_os(self):
        # Harmless real script under the test runner's existing OS token.
        script = "Write-Output 'maintenance-test'" if agent.WINDOWS else "printf 'maintenance-test'"
        privilege = "elevated" if agent.privileged_user() else "user"
        code, output = agent.execute_shell(script, privilege, 20)
        self.assertEqual(code, 0, output)
        self.assertIn("maintenance-test", output)

    def test_output_bounded(self):
        script = "Write-Output ('a' * 12000)" if agent.WINDOWS else "printf '%12000s' x"
        privilege = "elevated" if agent.privileged_user() else "user"
        code, output = agent.execute_shell(script, privilege, 20)
        self.assertEqual(code, 0)
        self.assertLessEqual(len(output), 8192)
        self.assertIn("truncated", output)

    def test_job_must_match_launch_mode_and_session(self):
        session = str(uuid.uuid4())
        job = self.shell_job(session, "elevated")
        self.assertEqual(agent.validate_shell_job(job, "root", session)[2], "elevated")
        for mode, sid in [("user", session), ("diagnostics", session), ("root", str(uuid.uuid4()))]:
            with self.assertRaises(ValueError):
                agent.validate_shell_job(job, mode, sid)

    def test_job_executes_only_after_live_claim(self):
        session = str(uuid.uuid4())
        job = self.shell_job(session)
        with patch.object(agent, "post", side_effect=[{"ok":True},{"ok":True}]) as post, patch.object(agent, "execute_shell", return_value=(0,"hello")) as execute:
            agent.process_job(job, "user", self.conf, session, time.monotonic()+60)
            execute.assert_called_once_with("echo hello","user",10)
            self.assertEqual(post.call_args_list[0].args[0], "/api/agent/start")
            self.assertEqual(post.call_args_list[1].args[0], "/api/agent/result")
        with patch.object(agent, "post", return_value={"ok":False}), patch.object(agent, "execute_shell") as execute:
            agent.process_job(job, "user", self.conf, session, time.monotonic()+60)
            execute.assert_not_called()
        with patch.object(agent, "post") as post, patch.object(agent, "execute_shell") as execute:
            agent.process_job(job, "user", self.conf, session, time.monotonic()-1)
            execute.assert_not_called()
            self.assertEqual(post.call_args.args[0], "/api/agent/decline")
        with patch.object(agent, "post") as post, patch.object(agent, "execute_shell") as execute:
            agent.process_job(job, "diagnostics", self.conf, None, None)
            execute.assert_not_called()
            self.assertEqual(post.call_args.args[0], "/api/agent/decline")


if __name__ == "__main__":
    unittest.main(verbosity=2)
