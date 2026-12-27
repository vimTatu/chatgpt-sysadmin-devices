# ChatGPT Sysadmin Devices

Manage your own computers from ChatGPT using a lightweight agent and an MCP-enabled device registry. Agents make outbound HTTPS requests only: no SSH server, incoming device ports, static IP addresses, or port forwarding are required.

> **Status: early proof of concept.** A private Sites-hosted MCP plugin has been published successfully on ChatGPT Plus. Real-device enrollment and the native ChatGPT sidebar extension still require end-to-end validation. Pro and Business compatibility is planned, not yet tested. The current agent supports Bash and PowerShell scripts in explicitly launched maintenance sessions, including Linux root and Windows Administrator mode. These sessions execute commands without per-command device approval; use only on devices you own or administer.

## Requirements

- A ChatGPT account with access to ChatGPT Sites and permission to create a Sites-hosted MCP plugin.
- An owner-private Site with D1 storage and a supported non-interactive Sites service-access credential for each agent.
- For the agent: Raspberry Pi OS/Debian Linux or Windows 10/11, Python 3.10+, an outbound internet connection, and a local user account. Linux root and Windows Administrator modes require the corresponding elevated OS token. The prototype uses only Python's standard library.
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
2. In `.openai/hosting.json`, replace the original `project_id` with **your own Site's project ID**. Keep the `DB` D1 binding and the `mcp` capability. Apply the included database migrations through the Site deployment workflow.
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

If the `py` launcher is unavailable, use `python` instead. The self-test runs the local, Windows system `hostname.exe`; no enrollment or network credentials are needed.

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

The agent polls approximately every three seconds. Leave it running in the foreground for the first test. The dashboard should show the device as **Online**, report its OS and architecture, and display the selected launch mode.

To restart the agent with the saved origin and credentials:

```bash
python3 devices-agent.py
```

```powershell
py -3 .\devices-agent.py
```

Stop the agent with Ctrl+C. Use **Revoke** in the dashboard to disable a device token. Do not copy credential files between Windows users or machines: DPAPI protects the credentials for the original Windows user. There is no background service installer yet.

### 4. Launch a maintenance session

The default is `diagnostics` mode, which supports the hostname check. The other modes enable arbitrary Bash or PowerShell scripts for the local maintenance session, **without additional approval on the device**. Only start a mode whose permissions you intend to delegate to your private Devices deployment.

| Mode | Linux | Windows | Execution identity |
| --- | --- | --- | --- |
| `diagnostics` (default) | Yes | Yes | Normal user; hostname only |
| `user` | Yes | Yes | Current, non-elevated user |
| `root` | Yes | — | Linux root |
| `admin` | — | Yes | Current elevated Administrator |

All maintenance modes expire after 60 minutes by default. Set `--session-minutes` to 1–480 to select a different duration. The agent exits when the session ends; a new launch creates a new session ID. Commands queued for an old session cannot run in a later one. The period is not automatically extended or renewed.

**Linux — current user:**

```bash
python3 devices-agent.py --mode user
```

**Linux — root (including Raspberry Pi):**

Review the agent source and install a root-owned copy so the elevated process does not execute from a directory writable by unprivileged users:

```bash
sudo install -d -m 0755 -o root -g root /opt/devices-agent
sudo install -m 0644 -o root -g root devices-agent.py /opt/devices-agent/devices-agent.py
sudo -H python3 /opt/devices-agent/devices-agent.py --mode root --configure --origin https://your-site.example
```

Use the device token for a new enrollment in root mode. Root mode uses root's private credentials under `/root/.config/devices-agent/` on standard Debian systems, separate from your normal user's configuration. You can reuse the same enrollment later using the saved root credentials:

```bash
sudo -H python3 /opt/devices-agent/devices-agent.py --mode root --session-minutes 120
```

The process runs as root. Requested elevated scripts inherit that identity directly; there are no per-command sudo prompts, sudoers modifications, or credentials sent to ChatGPT.

**Windows — current user:**

```powershell
py -3 .\devices-agent.py --mode user
```

**Windows — Administrator:**

Open PowerShell using **Run as administrator**, review the source, and use a trusted copy of the agent. The same Windows account can usually use its DPAPI-protected enrollment from the normal profile. If elevation uses a different account, enroll that account separately.

```powershell
py -3 .\devices-agent.py --mode admin --session-minutes 120
```

Administrator mode inherits the elevated Windows security token. It does not bypass UAC or change execution policies. User mode refuses to launch elevated, and the server rejects a user-privilege script in a root/admin session; stop and relaunch as the desired identity.

**Important:** the owner-authorized command interface can make changes to files, networking, packages, services, and system settings. Jobs have a 5–300 second timeout (default 120), bounded output, and a recorded purpose. Do not include secrets; command text and output are retained in the private job history. Stop the session when finished. Cancel stops queued/claimed jobs, not already executing commands; revocation prevents new execution and further reporting but cannot undo changes. Network changes may interrupt the agent's connection, and timed-out scripts or detached processes may leave ongoing changes. Review commands and use the shortest practical session.

### 5. Test from ChatGPT

Open a conversation with your Devices plugin enabled. Try these prompts in order:

- `List my registered devices and their active maintenance modes.`
- `Run the hostname diagnostic on my Raspberry Pi.`
- `On my Raspberry Pi, run ip -br addr in the active maintenance session.`
- `Show the result of that command.`

On Windows use a harmless PowerShell command such as `Get-Service` to check service status. Start a root or Administrator session before requesting elevated repairs.

The tools are `list_devices`, `run_hostname`, `run_command`, `get_job_result`, and `cancel_job`. The dashboard provides **Run command** for devices with an active maintenance session and shows the current mode, purpose, progress and captured output. Jobs are bound to one device and the exact active session. A queue acknowledgement does not mean a script ran. ChatGPT may separately request confirmation for actions; the device itself does not prompt per command.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| `401` / `403` from the agent | Correct Site origin, platform-issued service credential, and non-revoked device token. |
| Device stays pending | Complete initial enrollment within 15 minutes; check outbound HTTPS and the device's clock. |
| Device goes offline | Restart the agent in the intended mode. During a long-running command it may temporarily appear offline; heartbeats resume after the command finishes. |
| Command remains queued or running | Check the active session and job status. Queued/claimed jobs expire after two minutes; running jobs expire after six minutes. Jobs are never silently replayed. |
| Shell job rejected | Check the launch mode and session expiration. Root or admin mode requires the matching OS token; the device does not elevate itself. |
| Local dashboard says `Sign in required` | Local tests do not provide hosted Sites identity; use the private deployed Site for authenticated interaction. |
| Plugin tools are missing | Check the Site publication and connection in ChatGPT; a new chat may be necessary. |

## Security model

- Devices are scoped to the authenticated Sites owner; device tokens are stored as hashes in the registry.
- Diagnostics mode has no arbitrary shell access. User/root/admin modes are explicit at process launch and bounded by a locally selected session lifetime. Linux uses Bash; Windows uses the system Windows PowerShell executable. Root and Administrator modes inherit the OS-granted privileges and do not bypass OS elevation checks.
- Shell requests are bound to the authenticated device, privilege and current session. Before execution the agent verifies the job and obtains a fresh claim acknowledgement; cancelled, revoked, stale or wrong-session jobs cannot start. No command allowlist is applied to active shell sessions.
- Elevated access is intentionally powerful. The private Site is a trusted command issuer; do not enable root/admin mode on third-party or unmanaged devices. The agent logs job IDs and reasons, and the dashboard stores command history and output. Treat output as untrusted data; never place secrets in scripts.
- No inbound device listener or SSH is required. The agent contacts only the configured HTTPS origin and does not follow redirects. Windows agent credentials are encrypted using DPAPI.
- Public source code does not imply public access to the dashboard, device registry, or enrolled computers.

## Automated tests

The [Agent tests workflow](.github/workflows/agent-tests.yml) runs the same Python test suite on Linux and Windows. The Windows runner additionally tests real DPAPI encryption/decryption and the system hostname executable. Both runners exercise a harmless native shell script and bounded output, plus privilege-mode and session validation. The server tests cover owner and device isolation, elevated-mode checks, expiry, cancellation and no replay. Real elevated-device enrollment and live repairs are not yet verified.

## Roadmap

- Secure, supported non-interactive enrollment without distributing broad platform credentials.
- Background services for Linux and Windows; add and validate macOS support.
- Native **Devices** sidebar integration and more granular audit/session controls.
- Validate support across ChatGPT Plus, Pro and Business.
