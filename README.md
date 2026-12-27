# ChatGPT Sysadmin Devices

Manage your own computers from ChatGPT using a lightweight agent and an MCP-enabled device registry. Agents make outbound HTTPS requests only: no SSH server, incoming device ports, static IP addresses, or port forwarding are required.

> **Status: early proof of concept.** A private Sites-hosted MCP plugin has been published successfully on ChatGPT Plus. Real-device enrollment and the native ChatGPT sidebar extension still require end-to-end validation. Pro and Business compatibility is planned, not yet tested. The current agent executes only the fixed read-only `hostname` diagnostic.

## Requirements

- A ChatGPT account with access to ChatGPT Sites and permission to create a Sites-hosted MCP plugin.
- An owner-private Site with D1 storage and a supported non-interactive Sites service-access credential for each agent.
- For the agent: Raspberry Pi OS/Debian Linux or Windows 10/11, Python 3.10+, an outbound internet connection, and an unprivileged user account. The prototype uses only Python's standard library.
- For development: Git, Node.js 22.13 or later, and npm.

## Installation

### 1. Prepare the server source

```bash
git clone https://github.com/vimTatu/chatgpt-sysadmin-devices.git
cd chatgpt-sysadmin-devices
npm ci
```

Validate the prototype before deployment:

```bash
node --experimental-strip-types tests/devices.test.mjs
python3 tests/test_agent.py
npx tsc --noEmit
npm run build
```

The build produces a server-backed Site in `dist/server/`. The database schema and migrations are included in `db/` and `drizzle/`. These commands are for development and checks; they do not create a ChatGPT plugin or deploy a private Site automatically.

### 2. Publish your own private ChatGPT Site

1. Create or select a Site that you own, using the supported ChatGPT Sites development and publishing workflow. Use this repository as the source for your implementation.
2. In `.openai/hosting.json`, replace the original `project_id` with **your own Site's project ID**. Keep the `DB` D1 binding and the `mcp` capability. Apply the included database migration through the Site deployment workflow.
3. When enrolling an agent, use `--origin https://your-site.example` with the exact HTTPS origin of **your own Site**. The checked-in default is the author's private prototype; do not send credentials to it unless you own that Site. For a downloadable agent customized for your deployment, update `ORIGIN` in `public/devices-agent.py` before publishing.
4. Publish the Site with access restricted to its owner. Publishing with the MCP capability creates or refreshes its associated ChatGPT plugin.
5. Confirm that the Site dashboard loads while signed in and its plugin is available under **Plugins → Personal → Created by you**. Connect it if required.

See OpenAI's [Hosting a plugin with ChatGPT Sites](https://help.openai.com/en/articles/20001547-hosting-a-plugin-with-chatgpt-sites) and [Plugins in ChatGPT](https://help.openai.com/en/articles/20001256-plugins-in-chatgpt) documentation. This repository does not yet include a one-click deploy script or an independent hosting backend.

### 3. Install and enroll an agent

Use the same Python agent on Linux and Windows. No separate server or Python packages are required on the device.

#### Raspberry Pi / Debian

Install Python if it is not already available:

```bash
sudo apt update
sudo apt install -y python3
python3 --version
```

Download `devices-agent.py` from your own private dashboard (or use `public/devices-agent.py` from your checkout). In the folder containing the file:

```bash
python3 devices-agent.py --self-test
```

#### Windows 10/11

1. Install Python 3.10+ from [python.org](https://www.python.org/downloads/windows/) if it is not already installed. Enable the Python launcher or make Python available on `PATH`.
2. Open **ordinary PowerShell**, not an Administrator terminal. Download `devices-agent.py` from your own dashboard or copy it from `public/devices-agent.py`.
3. Change to the folder containing the downloaded file and verify the Windows diagnostic:

```powershell
py -3 --version
py -3 .\devices-agent.py --self-test
```

If the `py` launcher is unavailable, use `python` instead. The self-test runs the local, allowlisted Windows system `hostname.exe`; no enrollment or network credentials are needed.

#### Enroll the device

1. Open your private Devices dashboard.
2. Select **Add device**, enter a name such as `Raspberry Pi 4B` or `Windows PC`, and select **Create enrollment**.
3. Copy the device token privately. It is displayed once and the initial enrollment expires after 15 minutes.
4. Configure the agent with the exact HTTPS origin of your own private Site. Replace the example origin in the appropriate command below:

Linux:

```bash
python3 devices-agent.py --configure --origin https://your-site.example
```

Windows PowerShell:

```powershell
py -3 .\devices-agent.py --configure --origin https://your-site.example
```

The agent displays the selected origin, then prompts for two separate credentials:

- **Device token:** the token generated by the dashboard.
- **Sites service-access bearer:** a credential issued through a supported private-Sites service access mechanism for your Site. This is not your device token, ChatGPT password, session cookie, or a generic OpenAI API key.

**Enrollment blocker:** the prototype does not provision or distribute the Sites service credential. If you cannot obtain a supported credential for your Site, a separately authenticated outbound relay is required. Do not make the private device-management Site public as a workaround; never paste either credential into a chat, terminal history, Git commits, or logs.

Credentials are kept in the current user's profile:

| Platform | Storage | Protection |
| --- | --- | --- |
| Linux | `~/.config/devices-agent/credentials.json` | Mode `0600`; directory mode `0700` |
| Windows | `%LOCALAPPDATA%\ChatGPTSysadminDevices\credentials.dpapi` | Windows DPAPI, encrypted for the signed-in user |

The agent polls approximately every three seconds. Leave it running in the foreground for the first test. The dashboard should show the device as **Online** and report its operating system and architecture.

To restart the agent with the saved origin and credentials:

```bash
python3 devices-agent.py
```

```powershell
py -3 .\devices-agent.py
```

Stop the agent with Ctrl+C. Use **Revoke** in the dashboard to disable a device token. Do not copy credential files between Windows users or machines: DPAPI protects the credentials for the original Windows user. There is no background service installer yet.

### 4. Test from ChatGPT

Open a ChatGPT conversation with your Devices plugin enabled. Try these prompts in order:

- `List my registered devices.`
- `Run the hostname diagnostic on my Windows PC.`
- `Show the result of that diagnostic.`

The underlying MCP tools are `list_devices`, `run_hostname`, and `get_job_result`. The dashboard also has a **Hostname** button. A command is queued, picked up by the online agent, and its output returned to the caller. Do not expect arbitrary shell commands or privileged operations to work in this version.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| `401` / `403` from the agent | Correct Site origin, platform-issued service credential, and non-revoked device token. |
| Device stays pending | Complete initial enrollment within 15 minutes; check outbound HTTPS and the device's clock. |
| Device goes offline | Restart the unprivileged agent; it is only considered online while heartbeats are recent. |
| Diagnostic remains queued or running | Ensure the agent is online. Jobs expire after two minutes and are not silently replayed. |
| Local dashboard says `Sign in required` | Local tests do not provide hosted Sites identity; use the private deployed Site for authenticated interaction. |
| Plugin tools are missing | Check the Site publication and connection in ChatGPT; a new chat may be necessary. |

## Security model

- Devices are scoped to the authenticated Sites owner; device tokens are stored as hashes in the registry.
- The agent accepts only the allowlisted `hostname` command, invokes it without a shell, and refuses to run as root or as an elevated Windows Administrator. Windows uses the absolute Windows system directory for `hostname.exe`.
- No inbound device listener or SSH is required. The agent contacts only the configured HTTPS origin and does not follow redirects. Windows agent credentials are encrypted using DPAPI.
- Public source code does not imply public access to the dashboard, device registry, or enrolled computers.

## Automated tests

The [Agent tests workflow](.github/workflows/agent-tests.yml) runs the same Python test suite on Linux and Windows. The Windows runner additionally tests real DPAPI encryption/decryption and the system hostname executable. It does not perform live enrollment.

## Roadmap

- Secure, supported non-interactive enrollment without distributing broad platform credentials.
- Background services for Linux and Windows; add and validate macOS support.
- Native **Devices** sidebar integration and scoped approval for additional administrative operations.
- Validate support across ChatGPT Plus, Pro and Business.
