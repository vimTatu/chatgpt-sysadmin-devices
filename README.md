# Devices — Plus proof of concept

Private ChatGPT Site with a hosted MCP endpoint. This version intentionally supports only the fixed `hostname` diagnostic. It does not expose an arbitrary shell, install services, escalate privileges, or accept inbound device connections.

## Connect a device

1. Open the private dashboard and create an enrollment. Keep the one-time-displayed device credential private.
2. Use only a supported private-Sites service-access credential for agent requests; it is separate from the device token. Do not use ChatGPT session cookies or passwords. If service access cannot be provisioned on the current plan, the agent needs a separately authenticated outbound relay; do not make this dashboard public as a workaround.
3. Download `public/devices-agent.py` to the device. Run `python3 devices-agent.py --configure` as an unprivileged user; it stores the two credentials locally with mode 0600 (POSIX).
4. The device polls outbound HTTPS every three seconds and reports hostname diagnostics. Revoke its credential from the dashboard when removing a device.

Device ownership is scoped to the authenticated Sites identity. Tokens are stored as hashes; enrollment validity is 15 minutes until the first poll. Jobs expire after two minutes. Jobs may be lost if an agent disconnects during execution; they are never silently replayed.

## ChatGPT plugin

MCP implements discovery and the three tools `list_devices`, `run_hostname`, `get_job_result`. Tool calls are authenticated by Sites and restricted to the calling owner. The user can also use the private Site dashboard. A custom native sidebar extension package is not included in this PoC; assess support across Plus, Pro, Business after the live proof.
