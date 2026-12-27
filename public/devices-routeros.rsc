# ChatGPT Sysadmin Devices - native RouterOS v7 diagnostic agent (preview).
# Paste this BODY into System > Scripts > Source, name: chatgpt-devices.
# Fill ONLY the three values below locally. Never publish the filled source.
# Use read,test policies on script and scheduler, no write/reboot/sensitive.
# One invocation polls at most one job. The scheduler supplies repetition.
# The router never evaluates a command supplied by the server.
:local cdOrigin "https://YOUR-PRIVATE-SITE.example"
:local cdToken "REPLACE_WITH_DEVICE_TOKEN"
:local cdBearer "REPLACE_WITH_SITES_SERVICE_BEARER"

:if ([:len $cdToken] != 64 || !($cdToken ~ "^[0-9a-f]+$")) do={ :error "Devices: configure a valid device token locally" }
:if ($cdBearer = "REPLACE_WITH_SITES_SERVICE_BEARER" || [:len $cdBearer] < 1 || [:len $cdBearer] > 4096 || !($cdBearer ~ "^[A-Za-z0-9._~+/=-]+$")) do={ :error "Devices: configure a valid service bearer locally" }
:if (!($cdOrigin ~ "^https://[A-Za-z0-9.-]+(:[0-9]+)?$") || $cdOrigin = "https://YOUR-PRIVATE-SITE.example") do={ :error "Devices: configure your exact private HTTPS Site origin" }
:if ([/system/script/job/print count-only as-value where script=[:jobname]] > 1) do={ :error "Devices: already running" }

:global cdDevicesFailures
:if ([:typeof $cdDevicesFailures] != "num") do={ :set cdDevicesFailures 0 }
:local cdHeaders ("Content-Type:application/json,X-Device-Token:" . $cdToken . ",OAI-Sites-Authorization:Bearer " . $cdBearer)
:local cdIdentity [/system/identity/get name]
:local cdArch [/system/resource/get architecture-name]
:local cdHeartbeat [:serialize to=json options=json.no-string-conversion value=({"hostname"=$cdIdentity; "platform"="RouterOS"; "arch"=$cdArch; "agent_mode"="routeros"})]

:onerror cdTransport in={
    :local cdWire [/tool/fetch url=($cdOrigin . "/api/agent/poll") http-method=post http-header-field=$cdHeaders http-data=$cdHeartbeat output=user as-value check-certificate=yes http-max-redirect-count=0 idle-timeout=10s]
    :if (($cdWire->"status") != "finished") do={ :error "Devices poll failed" }
    :local cdReply [:deserialize from=json options=json.no-string-conversion value=($cdWire->"data")]
    :if ([:typeof ($cdReply->"device_id")] != "str") do={ :error "Devices unexpected response" }

    :local cdJob ($cdReply->"job")
    :if ([:typeof $cdJob] = "array") do={
        :local cdJobId ($cdJob->"id")
        :local cdKind ($cdJob->"kind")
        :local cdDiagnostic ($cdJob->"command")
        :if ([:typeof $cdJobId] != "str" || [:len $cdJobId] != 36 || !($cdJobId ~ "^[a-f0-9-]+$")) do={ :error "Devices invalid job ID" }
        :local cdExit 1
        :local cdOutput "Unsupported RouterOS diagnostic"
        :local cdRows 0
        # Fixed, bounded read-only profiles. No raw RouterOS command evaluation.
        :onerror cdDiagError in={
            :if (($cdKind = "hostname") && ($cdDiagnostic = "hostname")) do={
                :set cdOutput $cdIdentity
                :set cdExit 0
            }
            :if (($cdKind = "routeros_diagnostic") && (($cdJob->"privilege") = "user")) do={
                :if ($cdDiagnostic = "resource") do={
                    :set cdOutput [:serialize to=json options=json.no-string-conversion value=({"version"=[/system/resource/get version]; "board-name"=[/system/resource/get board-name]; "architecture"=$cdArch; "uptime"=[:tostr [/system/resource/get uptime]]; "cpu-load"=[/system/resource/get cpu-load]; "free-memory"=[/system/resource/get free-memory]; "total-memory"=[/system/resource/get total-memory]; "free-hdd-space"=[/system/resource/get free-hdd-space]; "total-hdd-space"=[/system/resource/get total-hdd-space]})]
                    :set cdExit 0
                }
                :if ($cdDiagnostic = "interfaces") do={
                    :set cdOutput "Interfaces (JSON lines; first 24)\n"
                    :foreach cdRow in=[/interface/print as-value] do={
                        :if (($cdRows < 24) && ([:len $cdOutput] < 7400)) do={
                            :local cdLine [:serialize to=json options=json.no-string-conversion value=({"name"=($cdRow->"name"); "type"=($cdRow->"type"); "running"=($cdRow->"running"); "disabled"=($cdRow->"disabled"); "actual-mtu"=($cdRow->"actual-mtu")})]
                            :set cdOutput ($cdOutput . $cdLine . "\n")
                        }
                        :set cdRows ($cdRows + 1)
                    }
                    :set cdExit 0
                }
                :if ($cdDiagnostic = "ipv4_addresses") do={
                    :set cdOutput "IPv4 addresses (JSON lines; first 24)\n"
                    :foreach cdRow in=[/ip/address/print as-value] do={
                        :if (($cdRows < 24) && ([:len $cdOutput] < 7400)) do={
                            :local cdLine [:serialize to=json options=json.no-string-conversion value=({"address"=[:tostr ($cdRow->"address")]; "interface"=($cdRow->"interface"); "disabled"=($cdRow->"disabled"); "dynamic"=($cdRow->"dynamic")})]
                            :set cdOutput ($cdOutput . $cdLine . "\n")
                        }
                        :set cdRows ($cdRows + 1)
                    }
                    :set cdExit 0
                }
                :if ($cdDiagnostic = "default_routes") do={
                    :set cdOutput "IPv4 default routes (JSON lines; first 24)\n"
                    :foreach cdRow in=[/ip/route/print as-value where dst-address=0.0.0.0/0] do={
                        :if (($cdRows < 24) && ([:len $cdOutput] < 7400)) do={
                            :local cdLine [:serialize to=json options=json.no-string-conversion value=({"dst-address"=[:tostr ($cdRow->"dst-address")]; "gateway"=[:tostr ($cdRow->"gateway")]; "routing-table"=($cdRow->"routing-table"); "distance"=($cdRow->"distance"); "active"=($cdRow->"active"); "disabled"=($cdRow->"disabled")})]
                            :set cdOutput ($cdOutput . $cdLine . "\n")
                        }
                        :set cdRows ($cdRows + 1)
                    }
                    :set cdExit 0
                }
                :if ($cdDiagnostic = "bridge_ports") do={
                    :set cdOutput "Bridge ports (JSON lines; first 24; hw is configuration, not proof of active offload)\n"
                    :foreach cdRow in=[/interface/bridge/port/print as-value] do={
                        :if (($cdRows < 24) && ([:len $cdOutput] < 7400)) do={
                            :local cdLine [:serialize to=json options=json.no-string-conversion value=({"bridge"=($cdRow->"bridge"); "interface"=($cdRow->"interface"); "hw"=($cdRow->"hw"); "pvid"=($cdRow->"pvid"); "disabled"=($cdRow->"disabled")})]
                            :set cdOutput ($cdOutput . $cdLine . "\n")
                        }
                        :set cdRows ($cdRows + 1)
                    }
                    :set cdExit 0
                }
                :if ($cdDiagnostic = "socks_status") do={
                    :set cdOutput [:serialize to=json options=json.no-string-conversion value=({"enabled"=[/ip/socks/get enabled]; "port"=[/ip/socks/get port]; "version"=[/ip/socks/get version]; "auth-method"=[/ip/socks/get auth-method]; "max-connections"=[/ip/socks/get max-connections]; "connection-idle-timeout"=[:tostr [/ip/socks/get connection-idle-timeout]]})]
                    :set cdExit 0
                }
                :if ($cdDiagnostic = "fasttrack_stats") do={
                    :set cdOutput [:serialize to=json options=json.no-string-conversion value=({"allow-fast-path"=[/ip/settings/get allow-fast-path]; "ipv4-fasttrack-active"=[/ip/settings/get ipv4-fasttrack-active]; "ipv4-fasttrack-packets"=[/ip/settings/get ipv4-fasttrack-packets]; "ipv4-fasttrack-bytes"=[/ip/settings/get ipv4-fasttrack-bytes]})]
                    :set cdExit 0
                }
            }
        } do={
            :set cdExit 1
            :set cdOutput "RouterOS diagnostic failed: check supported version and read/test permissions"
        }
        :if ($cdRows > 0) do={ :set cdOutput ($cdOutput . "Rows found: " . $cdRows . "\n") }
        :if ([:len $cdOutput] > 7800) do={ :set cdOutput ([:pick $cdOutput 0 7800] . "\n[output truncated]") }
        :local cdResult [:serialize to=json options=json.no-string-conversion value=({"job_id"=$cdJobId; "exit_code"=$cdExit; "output"=$cdOutput})]
        :local cdDone [/tool/fetch url=($cdOrigin . "/api/agent/result") http-method=post http-header-field=$cdHeaders http-data=$cdResult output=user as-value check-certificate=yes http-max-redirect-count=0 idle-timeout=10s]
        :if (($cdDone->"status") != "finished") do={ :error "Devices result rejected" }
        :log info "Devices: diagnostic completed"
    }
    :if ($cdDevicesFailures > 0) do={ :log info "Devices: connection recovered" }
    :set cdDevicesFailures 0
} do={
    # Never log the HTTP headers, request body, raw remote reply or error string.
    :set cdDevicesFailures ($cdDevicesFailures + 1)
    :if (($cdDevicesFailures = 1) || (($cdDevicesFailures % 20) = 0)) do={ :log warning "Devices: HTTPS poll/result failed; check private Site, clock, certificates, enrollment and policies" }
}
