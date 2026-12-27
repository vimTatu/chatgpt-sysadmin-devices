"""Agent tests, runnable on both POSIX and Windows without network credentials."""
import importlib.util
import json
import os
from pathlib import Path
import socket
import tempfile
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
            code, output = agent.run_command("hostname; arbitrary")
            self.assertEqual(code, 1)
            self.assertIn("Rejected", output)
            subprocess_run.assert_not_called()

    def test_hostname_command(self):
        if os.name == "nt":
            executable = Path(agent.hostname_command()[0])
            self.assertTrue(executable.is_absolute())
            self.assertEqual(executable.name.lower(), "hostname.exe")
            self.assertTrue(executable.is_file())
        code, output = agent.run_command("hostname")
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
