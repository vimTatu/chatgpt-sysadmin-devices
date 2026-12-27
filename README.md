# ChatGPT Sysadmin Devices

Manage your own computers from ChatGPT using a lightweight agent and an MCP-enabled device registry. Agents make outbound HTTPS requests only: no SSH server, incoming device ports, static IP addresses, or port forwarding are required.

> **Status: early proof of concept.** A private Sites-hosted MCP plugin has been published successfully on ChatGPT Plus. Real-device enrollment and the native ChatGPT sidebar extension still require end-to-end validation. Pro and Business compatibility is planned, not yet tested. The agents support Bash, PowerShell and native RouterOS scripts in explicitly launched maintenance sessions, including Linux root, Windows Administrator and a separate RouterOS Administrator preview. These sessions execute commands without per-command device approval; use only on devices you own or administer.

## Requirements

- A ChatGPT account with access to ChatGPT Sites and permission to create a Sites-hosted MCP plugin.
- An owner-private Devices Site with D1 storage and a separate public HTTPS agent relay. The relay holds the Site service credential server-side. Devices only receive their own enrollment token.
- For the agent: Raspberry Pi OS/Debian Linux or Windows 10/11, Python 3.10+, an outbound internet connection, and a local user account. Linux root and Windows Administrator modes require the corresponding elevated OS token. The prototype uses only Python's standard library.
- For the native MikroTik preview: recent RouterOS v7 with JSON serialization/deserialization, HTTPS Fetch, Scheduler, and a trusted TLS certificate chain. Python and containers are not required.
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
node tests/relay.test.mjs
python3 tests/test_agent.py
npx tsc --noEmit
npm run build
```

The build produces a server-backed Site in `dist/server/`. The database schema and migrations are included in `db/` and `drizzle/`. These commands are for development and checks; they do not create a ChatGPT plugin or deploy a private Site automatically.

### 2. Publish your own private ChatGPT Site

1. Create or select a Site that you own, using the supported ChatGPT Sites development and publishing workflow. Use this repository as the source for your implementation.
2. In `.openai/hosting.json`, replace the original `project_id` with **your own Site's project ID**. Keep the `DB` D1 binding and the `mcp` capability. Apply the included database migrations through the Site deployment workflow.
3. Deploy a separate token-protected relay (see [Relay deployment](#relay-deployment)) for your own private Site. Configure your downloaded agents with that relay's HTTPS origin, not the private dashboard origin. The checked-in default points to the author's relay; do not send credentials to it unless it belongs to your own deployment. For a self-hosted instance, update the default `ORIGIN` in `public/devices-agent.py`, the two `cdOrigin` values in the native RouterOS scripts, and the displayed endpoint in `app/page.tsx` before publishing.
4. Publish the Site with access restricted to its owner. Publishing with the MCP capability creates or refreshes its associated ChatGPT plugin.
5. Confirm that the Site dashboard loads while signed in and its plugin is available under **Plugins → Personal → Created by you**. Connect it if required.

See OpenAI's [Hosting a plugin with ChatGPT Sites](https://help.openai.com/en/articles/20001547-hosting-a-plugin-with-chatgpt-sites) and [Plugins in ChatGPT](https://help.openai.com/en/articles/20001256-plugins-in-chatgpt) documentation. This repository includes the independently deployable relay Worker, but not a one-click Sites deployment script.

#### Relay deployment

The management Site stays **owner-private**. A separate internet-reachable, token-protected Worker exposes only the five device-agent endpoints: poll, start, result, decline and end_session. It forwards to the private Site; all device authorization, registry state, command queuing, session leases and revocation remain upstream. The relay does not expose a dashboard, enrollment, MCP, or management API; it does not accept client-supplied upstream destinations or forward inbound authorization/cookie/identity headers. It refuses redirects, limits request and response sizes, never caches responses, and does not retry requests that may already have applied. HTTPS protects both legs.

To deploy your own relay:

1. Create a separate Sites Worker project that you own. Use `relay/worker.mjs` as the Worker source (an ESM module exporting `default.fetch`), preserving the new Site's own project ID. Do not copy the management project's manifest.
2. In the relay's **server-side production environment**, configure `PRIVATE_DEVICES_ORIGIN` to your own owner-private Devices Site's HTTPS origin and `SITES_SERVICE_BEARER` as a **secret** using the supported Sites service-access credential for that Site. Never put the bearer in Git, client code, logs or a device configuration. No device stores it in relay mode.
3. Publish only this distinct agent relay with public network reachability; the device-specific secret is still mandatory. Keep the original management Site owner-private. No D1 database, browser UI or MCP capability is needed in the relay.
4. Test that a missing or invalid device token fails, management paths return 404, and an enrolled device can check in. Set your clients' relay origin to this new public endpoint.

For the author's published prototype, the relay is https://devices-agent-relay-vim.rustycustard9.chatgpt.site and is already set in the downloadable agents. A self-hosted installation must configure its own relay. If the upstream service credential expires or changes, update the relay's secret and redeploy it; devices do not need new credentials solely for that change. A broken upstream authorization is a retryable relay failure (503), not a revocation of every device. Device revocation is still immediate at the private Site.

### 3. Install and enroll an agent

Use the same Python agent on Linux and Windows, or the separate native RouterOS script below. No separate server or Python packages are required on the device.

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
4. Run the agent's configuration command. If you operate a different deployment, append `--origin https://your-agent-relay.example` with your own relay's exact HTTPS origin.

Linux:

```bash
python3 devices-agent.py --configure
```

Windows PowerShell:

```powershell
py -3 .\devices-agent.py --configure
```

Enter only the **device token** from the dashboard. The default hosted agent already knows the relay's origin. No ChatGPT password, API key, cookie or Sites service bearer is required. The relay handles private Site authentication on the server. Never paste the device token into chat, logs or Git.

Existing Python direct-private-Site configurations remain compatible. To migrate, stop the old agent, reconfigure using a fresh enrollment token if the old token is unavailable, confirm the new connection, then revoke the superseded enrollment. If intentionally using legacy direct access to a private Site, specify `--configure --origin https://your-private-site.example --legacy-site-access` (only then is a manual service credential required). Prefer relay mode.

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

Stop the agent with Ctrl+C. Use **Revoke** in the dashboard to disable a device token. Do not copy credential files between Windows users or machines: DPAPI protects the credentials for the original Windows user. The next section documents explicit background startup and shutdown.

### 4. Launch a maintenance session

The default is `diagnostics` mode, which supports the hostname check. The other modes enable arbitrary Bash or PowerShell scripts for the local maintenance session, **without additional approval on the device**. Only start a mode whose permissions you intend to delegate to your private Devices deployment.

| Mode | Linux | Windows | Execution identity |
| --- | --- | --- | --- |
| `diagnostics` (default) | Yes | Yes | Normal user; hostname only |
| `user` | Yes | Yes | Current, non-elevated user |
| `root` | Yes | — | Linux root |
| `admin` | — | Yes | Current elevated Administrator |

By default, maintenance modes expire after 60 minutes. Select 1–480 minutes with `--session-minutes`, or use the separate `--always-on` flag for continuous maintenance. A new launch creates a new session ID. Commands queued for an expired or replaced session cannot run in a later one.

**Linux — current user:**

```bash
python3 devices-agent.py --mode user
```

**Linux — root (including Raspberry Pi):**

Review the agent source and install a root-owned copy so the elevated process does not execute from a directory writable by unprivileged users:

```bash
sudo install -d -m 0755 -o root -g root /opt/devices-agent
sudo install -m 0644 -o root -g root devices-agent.py /opt/devices-agent/devices-agent.py
sudo -H python3 /opt/devices-agent/devices-agent.py --mode root --configure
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

### 5. Always-on (24/7) access

**Only enable always-on access on a device you own or administer and a private Site you control.** The agent has the selected OS privileges, including full system access in root/Admin mode. It does not prompt on the device for each command. Use user mode when elevation is unnecessary.

After enrollment, stop any foreground agent using the same device token. Launch in the desired mode:

```bash
# Linux user
python3 devices-agent.py --mode user --always-on

# Linux root — use the reviewed, root-owned copy installed above
sudo -H python3 /opt/devices-agent/devices-agent.py --mode root --always-on
```

```powershell
# Windows Administrator PowerShell
py -3 .\devices-agent.py --mode admin --always-on

# Or use --mode user in a normal, non-elevated terminal.
```

`--always-on` and `--session-minutes` cannot be combined. Always-on sessions renew a ten-minute server-side lease via authenticated polling. Normal command timeouts and ownership checks remain in place. After a connection outage longer than the lease, the agent creates a fresh session instead of reusing stale queued jobs. The agent stops upon an authentication rejection; it never silently re-enrolls. The flag keeps the process alive, but **does not itself register startup persistence**.

#### Linux — start at boot with systemd

For Raspberry Pi OS/Debian root mode, first complete root enrollment from section 4, verify it appears online, then stop the foreground agent. From a reviewed checkout of this repository:

```bash
sudo install -d -m 0755 -o root -g root /opt/devices-agent
sudo install -m 0644 -o root -g root public/devices-agent.py /opt/devices-agent/devices-agent.py
sudo install -m 0644 -o root -g root deploy/systemd/devices-agent.service /etc/systemd/system/devices-agent.service
sudo systemctl daemon-reload
sudo systemctl enable --now devices-agent.service
```

Verify and inspect logs:

```bash
sudo systemctl status devices-agent.service
sudo journalctl -u devices-agent.service -n 50
```

Stop and disable boot startup:

```bash
sudo systemctl disable --now devices-agent.service
```

For current-user mode instead, enroll as that user, stop the foreground agent and install the separate user unit. The optional lingering command enables that user's systemd manager at boot without login; it requires local authorization.

```bash
install -d -m 0700 ~/.local/lib/devices-agent ~/.config/systemd/user
install -m 0600 public/devices-agent.py ~/.local/lib/devices-agent/devices-agent.py
install -m 0600 deploy/systemd/devices-agent-user.service ~/.config/systemd/user/devices-agent-user.service
systemctl --user daemon-reload
systemctl --user enable --now devices-agent-user.service
sudo loginctl enable-linger "$USER"
```

Stop with `systemctl --user disable --now devices-agent-user.service`. Only disable lingering if other services for that account do not rely on it. Both units restart unexpected failures but stop on explicit shutdown, invalid configuration, or authentication rejection. See the [systemd service documentation](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html).

#### Windows — start at boot with Task Scheduler

Use a system-wide Python installation and protect the elevated agent source from modification by ordinary users (for example, copy a reviewed file into `C:\Program Files\ChatGPTSysadminDevices` from an Administrator terminal). Enroll while signed in as the **same Windows account** the task will use; DPAPI credentials are tied to that account. Stop the foreground agent first. In Task Scheduler choose **Create Task** (not Create Basic Task):

1. **General:** name it `ChatGPT Sysadmin Devices`. Select the enrolled Windows user. For boot operation even if logged off select **Run whether user is logged on or not** and use the account's actual password when Windows requests it. For Administrator mode check **Run with highest privileges**; for user mode leave it unchecked. Do not use SYSTEM or a different account to reuse the existing DPAPI credentials. Do not select the passwordless/S4U option; it may lack access to network or protected profile data.
2. **Triggers:** add **At startup**. If the account cannot use password-backed startup, use **At log on** instead (the agent will then not be available when nobody is signed in).
3. **Actions:** choose Start a program. Use the full path of the trusted, system-wide Python executable (find it with `py -3 -c "import sys; print(sys.executable)"`). Set arguments to `-u "C:\Program Files\ChatGPTSysadminDevices\devices-agent.py" --mode admin --always-on`. For normal-user mode substitute `--mode user`.
4. **Conditions:** allow the task on battery if desired; avoid requiring an interactive session.
5. **Settings:** uncheck **Stop the task if it runs longer than** (the default Windows limit is 72 hours). Enable restart on failure, for example every minute up to three attempts. Choose **Do not start a new instance** when already running.
6. Save the task, start it once from Task Scheduler and check that the device appears Online with Always on access. Check Last Run Result and Task History if it fails. Verify after reboot. Credentials are entered locally into Windows, not into the agent script, GitHub, chat, or the task arguments.

To stop and disable the task from the appropriate local administrator terminal:

```powershell
Disable-ScheduledTask -TaskName "ChatGPT Sysadmin Devices"
Stop-ScheduledTask -TaskName "ChatGPT Sysadmin Devices"
```

See [Microsoft's task execution time limit documentation](https://learn.microsoft.com/windows/win32/taskschd/tasksettings-executiontimelimit). These instructions intentionally require explicit local OS configuration; the agent does not silently install a service or task.

**Remote revocation:** revoke the device in the owner-only dashboard to reject subsequent requests, even if its background process has not yet stopped. This does not undo a job that already started. After revocation, stop/disable the OS service or task if it is no longer required.

### Native MikroTik RouterOS agent (preview)

RouterOS can run its own scripts on a persistent scheduler and make outbound HTTPS POST requests with JSON. The native agent is designed for constrained routers such as the hAP ac³ (ARM32, 256 MB RAM), without a Python runtime, container package, inbound management API, public IP, or port forwarding. There are two native agents: the independent **read-only diagnostics** script below and the opt-in **RouterOS Administrator** script in the next section. Existing Linux and Windows shell modes are unchanged.

**Prerequisites:** a recent RouterOS v7 release with native JSON, Fetch and Scheduler support. The relevant features are documented in the current v7 manual; the exact minimum supported version and actual router/CHR execution are not yet verified. Do not install on a production router before local review and testing.

1. Confirm the router version and device-mode settings in a local WinBox terminal. Check that its clock, DNS, and certificate trust work. Test native JSON support:

   ```routeros
   /system/resource/print
   /system/device-mode/print
   :put [:serialize to=json options=json.no-string-conversion value=({"ok"=true})]
   :put ([:deserialize from=json options=json.no-string-conversion value="{\"ok\":true}"]->"ok")
   ```

   If Fetch or Scheduler is restricted by device-mode, consult the vendor manual; any feature change must be authorized locally and can require physical confirmation and a reboot. Never disable certificate validation.

2. Enroll a device in your own private Devices dashboard, e.g. **MikroTik hAP ac³**, and copy its device token. The native script contacts the token-protected relay and requires no Sites service bearer. Real-router execution still requires validation.

3. For read-only mode, download [devices-routeros.rsc](public/devices-routeros.rsc). In WinBox, open **System → Scripts → Add**, name the script `chatgpt-devices`, and select only the `read,test` policies. Leave **Don't Require Permissions** unchecked. Paste the file's script body into Source (do not import the file as a configuration). Edit only `cdToken` with the device token from step 2. The relay origin is already set. For a self-hosted deployment, set `cdOrigin` to your own relay HTTPS origin without a trailing slash.

   **Credential storage:** RouterOS script source contains the device token in plaintext. Users who can access the script or router backups may be able to read them. Use a dedicated private router and protect script access/backups. Never publish, export, screenshot or paste the populated script into chat. Do not grant `write`, `reboot`, `policy`, or `sensitive` to the read-only agent. For full access, use the separate Administrator source below. If your RouterOS release reports insufficient Fetch permissions, check the approved local permissions and its version-specific documentation rather than enabling every policy or bypassing checks.

4. Run once from the terminal and check the private dashboard for an Online device, mode **RouterOS diagnostics**:

   ```routeros
   /system/script/run chatgpt-devices
   ```

   Queue **Hostname** or **System resources**, then run the script again and confirm the result. If the run fails, inspect the local log for a generic error. Avoid exposing the request headers or populated Source. The agent validates TLS, refuses redirects, and never evaluates returned text as code.

5. Once the test succeeds, schedule the agent to run continuously (every 15 seconds, including after router restarts):

   ```routeros
   /system/scheduler/add name=chatgpt-devices on-event=chatgpt-devices start-time=00:00:00 interval=15s policy=read,test disabled=no
   ```

   Check Scheduler's Run Count, verify the dashboard stays online, and verify again after a normal maintenance reboot. Only one invocation should run at a time. A failed HTTPS poll is retried on a later invocation; job results are not silently replayed. The scheduler does not bypass local device-mode restrictions. No maintenance lease is needed for the read-only RouterOS profiles.

6. To stop, disable the scheduler locally. To uninstall, remove the schedule and script, and revoke the device in the dashboard:

   ```routeros
   /system/scheduler/disable [find name="chatgpt-devices"]
   /system/scheduler/remove [find name="chatgpt-devices"]
   /system/script/remove [find name="chatgpt-devices"]
   ```

   Dashboard revocation rejects subsequent agent requests; it does not automatically remove or disable the router's scheduler. Revoke an exposed device token and create a new enrollment.

Supported diagnostics (via **Router diagnostics** in the dashboard, or `run_routeros_diagnostic` followed by `get_job_result`):

| Profile | Output |
| --- | --- |
| `resource` | RouterOS/board version, architecture, uptime, CPU, memory and storage |
| `interfaces` | Interface names, types, operational state and MTU |
| `ipv4_addresses` | IPv4 address and interface assignments |
| `default_routes` | IPv4 default gateways, routing tables and route status |
| `bridge_ports` | Bridge membership, configured hardware offload, VLAN PVID and disabled status |
| `socks_status` | SOCKS configuration status, version, authentication method and connection limits; no user credentials |
| `fasttrack_stats` | IPv4 FastTrack activity, packet/byte counters and FastPath setting |

List-style results are bounded to the first 24 entries and approximately 8 KB (including output truncation). A bridge port's `hw` setting is configuration, not verification of active hardware offload. The implementation includes server protocol and static source contract tests; **actual RouterOS script execution and real enrollment have not been tested**. Native script syntax, permission requirements and scheduling behavior need verification on a router or CHR.

Vendor reference: [RouterOS scripting](https://manual.mikrotik.com/docs/developer-guides/scripting/), [Fetch](https://manual.mikrotik.com/docs/cli-reference/tool/fetch/), [Scheduler](https://manual.mikrotik.com/docs/system-information-and-utilities/scheduler/), [device-mode](https://manual.mikrotik.com/docs/system-information-and-utilities/device-mode/), [hAP ac³ hardware](https://mikrotik.com/product/hap_ac3).

### RouterOS Administrator (opt-in preview)

The separate [`devices-routeros-admin.rsc`](public/devices-routeros-admin.rsc) supports arbitrary native RouterOS console scripts using the same `run_command` interface and elevated, renewable maintenance lease as the Linux and Windows agents. There is no command allowlist and there is no approval prompt on the router for each job. The owner deliberately enables the mode locally; the dashboard cannot elevate an existing read-only agent.

**Important:** unrestricted administration means that an authorized script can change firewall, routes, bridge, users, services, packages and other settings permitted by its locally assigned RouterOS policies, including potentially disconnecting or rebooting the router. The agent does not bypass device-mode, physical confirmation, OS permissions or other platform restrictions. It is not the interactive WinBox terminal, and cannot answer interactive prompts. Prefer finite scripts and use noninteractive command options where applicable. Commands, purposes and captured output are retained in the owner-private Site's job log. Avoid entering passwords or requesting credential dumps. Save a protected local backup before risky changes and retain local recovery access. Do not enable this on a router you cannot physically recover until it has been tested.

#### Local installation (WinBox)

1. Test on a spare RouterOS v7 instance or CHR with JSON, Fetch, Scheduler, `:rndstr`, `:convert`, `:parse`, background `:execute` and `/file/read` support. The current design follows the RouterOS 7.26 manual; earlier versions are not certified. Check local device-mode, TLS trust and the clock as in the read-only setup. Save a protected local backup.
2. If replacing the read-only agent, disable its scheduler first, stop any active script jobs, and revoke its previous device enrollment. Enroll a **new** device for Administrator mode in your own private dashboard; never run two agents using the same device token.
3. From your local RouterOS administrator terminal, provision one dedicated RAM-backed output folder, bounded to 2 MB. Before adding it, verify the name is not already in use. It avoids writing command output to NAND and caps the capture storage used by ordinary commands.

   ```routeros
   /disk/print where slot="chatgpt-devices-output"
   /disk/add type=tmpfs slot=chatgpt-devices-output mount-point-template="[slot]" tmpfs-max-size=2M
   /disk/print where slot="chatgpt-devices-output"
   /file/print where name="chatgpt-devices-output"
   ```

   Confirm the disk is mounted at `chatgpt-devices-output` and the RAM limit is set. Do not substitute a flash directory; the agent refuses to start unless it finds the dedicated, bounded tmpfs.

4. In WinBox, open **System → Scripts → Add**. Name it `chatgpt-devices-admin`. Paste the body of the downloaded Administrator script into Source. Locally set `cdToken` (and `cdOrigin` only if using your own relay) as described for diagnostics, and explicitly change `cdAdminOptIn` from `false` to `true`.
5. For full administration, assign the script policies `ftp,reboot,read,write,policy,test,password,sniff,sensitive,romon`, the complete script/scheduler policy set documented for RouterOS v7. Leave **Don't Require Permissions** unchecked. The local operator must already have the corresponding authority. Review the script before enabling it. All future jobs run with those policies; use the diagnostics agent instead when full authority is not needed.
6. Run a single invocation with the script's configured permissions:

   ```routeros
   /system/script/run chatgpt-devices-admin use-script-permissions
   ```

   Confirm the dashboard shows **RouterOS Administrator · Always on** and an active renewable lease. Queue a harmless RouterOS script such as `:put "Administrator test"` with privilege `elevated` and run the agent one more time. Confirm output and status. Queue another such as `/system/resource/print`. In a disposable test instance, verify a reversible configuration change and a deliberately failing script before enabling on a production router. Verify timeout behavior with a harmless delayed script (`:delay 20s` with a five-second timeout).

7. Only after local tests pass, create the persistent 15-second schedule with the same policies. Invoking with `use-script-permissions` explicitly selects the script's configured policy set.

   ```routeros
   /system/scheduler/add name=chatgpt-devices-admin start-time=00:00:00 interval=15s on-event="/system/script/run chatgpt-devices-admin use-script-permissions" policy=ftp,reboot,read,write,policy,test,password,sniff,sensitive,romon disabled=no
   ```

   Validate run count, dashboard lease renewals and reboot recovery. One invocation handles at most one job. A long command can temporarily show the router offline, and the next poll starts a fresh lease after an extended gap. The agent uses outbound HTTPS, verifies the certificate chain, rejects redirects and requires the server to acknowledge the exact claim and session before executing. There is no inbound management listener.

#### Use from ChatGPT

Select the RouterOS Administrator device and use **Run command** in the dashboard, or ask ChatGPT to run a native RouterOS script via `run_command` with `privilege: "elevated"` and an explicit reason. The fixed `run_routeros_diagnostic` profiles remain available. The server limits script text to 4,096 characters and captured output to approximately 8 KB; split longer scripts into deliberate commands. These limits are not command allowlists. Jobs are single-claim and are not replayed on a new lease.

The agent starts each authorized script as a RouterOS background job, captures console output in the bounded tmpfs, and removes its temporary output file. A status marker marks normal completion; script errors and missing markers report failure. The configured 5–300 second timeout is a **best-effort termination of the direct script job**, not a rollback or guarantee that separately spawned tasks stop. Reboots, network cuts or killed sessions can prevent result delivery, leaving status expired/unknown even when changes applied. If a direct job cannot be stopped or remains active after an interrupted invocation, the local agent blocks future work pending inspection. Do not automatically retry an ambiguous configuration change.

#### Stop or uninstall

Disable the schedule to prevent new invocations; revocation in the private dashboard prevents new server jobs and credentials from being accepted. Neither operation undoes or necessarily stops already-started work. Inspect local running jobs before removing the script or its output folder:

```routeros
/system/scheduler/disable [find name="chatgpt-devices-admin"]
/system/script/job/print
```

Wait for the current invocation and its child to finish, or stop the identified job(s) from WinBox after reviewing their purpose. When stopped, revoke the device, remove the dedicated schedule and script, and if no other task uses it remove the agent's dedicated tmpfs:

```routeros
/system/scheduler/remove [find name="chatgpt-devices-admin"]
/system/script/remove [find name="chatgpt-devices-admin"]
/disk/remove [find slot="chatgpt-devices-output" type=tmpfs]
:global cdDevicesAdminSession; :set cdDevicesAdminSession ""
:global cdDevicesAdminLastPoll; :set cdDevicesAdminLastPoll ""
```

For a blocked agent, inspect the RouterOS job list and resulting configuration locally; do not reset the block until you've confirmed there is no orphaned job. After disabling the scheduler and completing recovery, reset the volatile block and session before any new authorized launch:

```routeros
:global cdDevicesAdminBlocked; :set cdDevicesAdminBlocked false
:global cdDevicesAdminActiveChild; :set cdDevicesAdminActiveChild ""
:global cdDevicesAdminSession; :set cdDevicesAdminSession ""
```

**Verification status:** the server protocol and static source contracts are tested. The Administrator script itself has not yet run on actual hardware/CHR; validate execution, output capture, error/timeout behavior, reboot startup and full-policy permissions on your version. Enrollment uses only the per-device token; the relay retains the service credential server-side. Never copy that credential into public GitHub files or chats. See [RouterOS script permissions and execution](https://manual.mikrotik.com/docs/developer-guides/scripting/), [RAM-backed output storage](https://manual.mikrotik.com/docs/hardware/disks/), and [configuration backup/recovery](https://manual.mikrotik.com/docs/getting-started/configuration-management/).

### 6. Test from ChatGPT


Open a conversation with your Devices plugin enabled. Try these prompts in order:

- `List my registered devices and their active maintenance modes.`
- `Run the hostname diagnostic on my Raspberry Pi.`
- `On my Raspberry Pi, run ip -br addr in the active maintenance session.`
- `Show the result of that command.`

On Windows use a harmless PowerShell command such as `Get-Service` to check service status. On RouterOS Administrator start with `/system/resource/print`. Start a root or Administrator session before requesting elevated repairs.

The tools are `list_devices`, `run_hostname`, `run_routeros_diagnostic`, `run_command`, `get_job_result`, and `cancel_job`. The dashboard provides **Run command** for devices with an active maintenance session and shows the current mode, purpose, progress and captured output. Jobs are bound to one device and the exact active session. A queue acknowledgement does not mean a script ran. ChatGPT may separately request confirmation for actions; the device itself does not prompt per command.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| `503` from the relay | Check relay deployment and server-side Sites authentication; no token rotation is normally needed. |
| `401` / `403` from the agent | Correct relay origin and non-revoked device token; for legacy direct access, check the Site service credential. |
| Device stays pending | Complete initial enrollment within 15 minutes; check outbound HTTPS and the device's clock. |
| Device goes offline | Restart the agent in the intended mode. During a long-running command it may temporarily appear offline; heartbeats resume after the command finishes. |
| Command remains queued or running | Check the active session and job status. Queued/claimed jobs expire after two minutes; running jobs expire after six minutes. Jobs are never silently replayed. |
| Shell job rejected | Check the launch mode and session expiration. Root or admin mode requires the matching OS token; the device does not elevate itself. |
| Local dashboard says `Sign in required` | Local tests do not provide hosted Sites identity; use the private deployed Site for authenticated interaction. |
| Plugin tools are missing | Check the Site publication and connection in ChatGPT; a new chat may be necessary. |

## Security model

- Devices are scoped to the authenticated Sites owner; device tokens are stored as hashes in the registry.
- Diagnostics mode has no arbitrary shell access. User/root/admin modes are explicit at process launch and use a locally selected bounded session or an opt-in always-on mode with renewable short leases. Linux uses Bash; Windows uses the system Windows PowerShell executable. Root and Administrator modes inherit the OS-granted privileges and do not bypass OS elevation checks. RouterOS has a separate locally enabled Administrator script, using a continuous lease, native script policies and best-effort direct-job timeout.
- Shell requests are bound to the authenticated device, privilege and current session. Before execution the agent verifies the job and obtains a fresh claim acknowledgement; cancelled, revoked, stale or wrong-session jobs cannot start. No command allowlist is applied to active shell sessions.
- Elevated access is intentionally powerful. The private Site is a trusted command issuer; do not enable root/admin mode on third-party or unmanaged devices. The agent logs job IDs and reasons, and the dashboard stores command history and output. Treat output as untrusted data; never place secrets in scripts.
- No inbound device listener or SSH is required. The agent contacts only the configured HTTPS origin and does not follow redirects. Windows agent credentials are encrypted using DPAPI.
- Public source code does not imply public access to the dashboard, device registry, or enrolled computers.

## Automated tests

The [Agent tests workflow](.github/workflows/agent-tests.yml) runs the same Python test suite on Linux and Windows. The Windows runner additionally tests real DPAPI encryption/decryption and the system hostname executable. Both runners exercise a harmless native shell script and bounded output, plus privilege-mode and session validation. The server tests cover owner and device isolation, elevated-mode checks, expiry, cancellation and no replay. Relay tests cover path and method restrictions, token headers, bounded JSON, credential non-disclosure, and upstream failure handling. Real elevated-device enrollment, background boot startup and live repairs are not yet verified.

## Roadmap

- Validate Linux systemd and Windows Task Scheduler startup on real devices; add and validate macOS support.
- Native **Devices** sidebar integration and more granular audit/session controls.
- Validate support across ChatGPT Plus, Pro and Business.
