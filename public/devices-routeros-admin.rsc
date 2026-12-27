# ChatGPT Sysadmin Devices - native RouterOS v7 Administrator agent (preview).
# Install only on a router you own/administer; follow the README, not /import.
# Source name: chatgpt-devices-admin. Fill credentials locally and explicitly opt in.
# Full script/scheduler policies are assigned by the local administrator.
# Never publish this source after inserting credentials.
# A private Site and a dedicated bounded RAM-backed output folder are required.
# Accepted jobs execute native RouterOS console scripts without a local prompt.
:local cdAdminOptIn false
:local cdOrigin "https://YOUR-PRIVATE-SITE.example"
:local cdToken "REPLACE_WITH_DEVICE_TOKEN"
:local cdBearer "REPLACE_WITH_SITES_SERVICE_BEARER"

:if ($cdAdminOptIn != true) do={ :error "Devices: Administrator mode must be enabled locally" }
:if ([:len $cdToken] != 64 || !($cdToken ~ "^[0-9a-f]+\$")) do={ :error "Devices: configure a valid device token locally" }
:if ($cdBearer = "REPLACE_WITH_SITES_SERVICE_BEARER" || [:len $cdBearer] < 1 || [:len $cdBearer] > 4096 || !($cdBearer ~ "^[A-Za-z0-9._~+/=-]+\$")) do={ :error "Devices: configure a valid service bearer locally" }
:if (!($cdOrigin ~ "^https://[A-Za-z0-9.-]+(:[0-9]+)?\$") || $cdOrigin = "https://YOUR-PRIVATE-SITE.example") do={ :error "Devices: configure your exact private HTTPS Site origin" }
:if ([/system/script/job/print count-only as-value where script=[:jobname]] > 1) do={ :error "Devices: already running" }

:global cdDevicesFailures
:if ([:typeof $cdDevicesFailures] != "num") do={ :set cdDevicesFailures 0 }
:local cdHeaders ("Content-Type:application/json,X-Device-Token:" . $cdToken . ",OAI-Sites-Authorization:Bearer " . $cdBearer)
:local cdIdentity [/system/identity/get name]
:local cdArch [/system/resource/get architecture-name]
# Fail closed unless a bounded, dedicated tmpfs is mounted. Never spill output to flash.
:local cdRamDisk [/disk/find where slot="chatgpt-devices-output" and type=tmpfs]
:if ([:len $cdRamDisk] != 1) do={ :error "Devices: create the dedicated bounded tmpfs first" }
:local cdRamLimit [/disk/get $cdRamDisk tmpfs-max-size]
:if ([:typeof $cdRamLimit] != "num" || $cdRamLimit < 100000 || $cdRamLimit > 2100000) do={ :error "Devices: output tmpfs must be capped at about 1-2 MB" }
:local cdMount [/disk/get $cdRamDisk mount-point]
:if ($cdMount != "chatgpt-devices-output" || [:len [/file/find where name=$cdMount]] != 1) do={ :error "Devices: output tmpfs not mounted at the expected path" }

# This global is only a non-secret, volatile lease ID. Restart, prolonged
# missed polls, explicit stop, and transport errors rotate it; no old job replays.
:global cdDevicesAdminSession
:global cdDevicesAdminLastPoll
:global cdDevicesAdminBlocked
:global cdDevicesAdminActiveChild
# Detect a direct child left behind if the previous scheduler invocation was interrupted.
:if ([:typeof $cdDevicesAdminActiveChild] = "id") do={
    :if ([:len [/system/script/job/find where .id=$cdDevicesAdminActiveChild]] > 0) do={
        :set cdDevicesAdminBlocked true
    }
}
:if ($cdDevicesAdminBlocked = true) do={ :error "Devices: previous script could not be stopped; inspect local jobs before resetting" }
:set cdDevicesAdminActiveChild ""
:local cdUptime [/system/resource/get uptime]
:if ([:typeof $cdDevicesAdminLastPoll] != "time") do={ :set cdDevicesAdminSession "" } else={
    :if (($cdUptime < $cdDevicesAdminLastPoll) || (($cdUptime - $cdDevicesAdminLastPoll) > 45s)) do={ :set cdDevicesAdminSession "" }
}
:if ([:typeof $cdDevicesAdminSession] != "str" || [:len $cdDevicesAdminSession] != 36) do={
    :local cdHex [:rndstr from="0123456789abcdef" length=32]
    :set cdDevicesAdminSession ([:pick $cdHex 0 8] . "-" . [:pick $cdHex 8 12] . "-" . [:pick $cdHex 12 16] . "-" . [:pick $cdHex 16 20] . "-" . [:pick $cdHex 20 32])
}
:local cdSession $cdDevicesAdminSession
:local cdHeartbeat [:serialize to=json options=json.no-string-conversion value=({"hostname"=$cdIdentity; "platform"="RouterOS"; "arch"=$cdArch; "agent_mode"="routeros-admin"; "session_id"=$cdSession; "session_remaining_seconds"=600; "session_continuous"=true})]

:onerror cdTransport in={
    :local cdWire [/tool/fetch url=($cdOrigin . "/api/agent/poll") http-method=post http-header-field=$cdHeaders http-data=$cdHeartbeat output=user as-value check-certificate=yes http-max-redirect-count=0 idle-timeout=10s]
    :if (($cdWire->"status") != "finished") do={ :error "Devices poll failed" }
    :local cdReply [:deserialize from=json options=json.no-string-conversion value=($cdWire->"data")]
    :if ([:typeof ($cdReply->"device_id")] != "str") do={ :error "Devices unexpected response" }

    # An old server, invalid lease, or a mode/session switch cannot execute a command.
    :if (($cdReply->"session_id") != $cdSession || ($cdReply->"session_continuous") != true || [:typeof ($cdReply->"lease_seconds")] != "num" || ($cdReply->"lease_seconds") < 1) do={ :error "Devices Administrator lease not acknowledged" }
    :set cdDevicesAdminLastPoll [/system/resource/get uptime]

    :local cdJob ($cdReply->"job")
    :if ([:typeof $cdJob] = "array") do={
        :local cdJobId ($cdJob->"id")
        :local cdKind ($cdJob->"kind")
        :local cdDiagnostic ($cdJob->"command")
        :if ([:typeof $cdJobId] != "str" || [:len $cdJobId] != 36 || !($cdJobId ~ "^[a-f0-9-]+\$")) do={ :error "Devices invalid job ID" }
        :local cdExit 1
        :local cdOutput "Unsupported RouterOS diagnostic"
        :local cdRows 0
        # Keep fixed read-only profiles, also usable in Administrator mode.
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

        # Native admin jobs use the same claim/start protocol as Linux/Windows.
        # The server must acknowledge this exact job and live session BEFORE execution.
        :if ($cdKind = "shell") do={
            :local cdTimeout ($cdJob->"timeout_seconds")
            :if (($cdJob->"privilege") != "elevated" || ($cdJob->"session_id") != $cdSession || [:typeof $cdDiagnostic] != "str" || [:len $cdDiagnostic] < 1 || [:len $cdDiagnostic] > 4096 || [:typeof $cdTimeout] != "num" || $cdTimeout < 5 || $cdTimeout > 300) do={ :error "Devices rejected incompatible Administrator job" }
            :local cdStartBody [:serialize to=json options=json.no-string-conversion value=({"job_id"=$cdJobId; "session_id"=$cdSession})]
            :local cdStartWire [/tool/fetch url=($cdOrigin . "/api/agent/start") http-method=post http-header-field=$cdHeaders http-data=$cdStartBody output=user as-value check-certificate=yes http-max-redirect-count=0 idle-timeout=10s]
            :if (($cdStartWire->"status") != "finished") do={ :error "Devices job start failed" }
            :local cdStartReply [:deserialize from=json options=json.no-string-conversion value=($cdStartWire->"data")]
            :if (($cdStartReply->"ok") != true) do={ :error "Devices job start not acknowledged" }

            :local cdOutputPath ($cdMount . "/devices-" . $cdJobId . ".txt")
            :local cdChild ""
            :local cdTimedOut false
            :local cdMarker ("DEVICES-END-" . $cdJobId . "-OK")
            :local cdFailedMarker ("DEVICES-END-" . $cdJobId . "-ERROR")
            :set cdExit 1
            :set cdOutput "RouterOS script failed or did not report completion"
            :onerror cdRunFailure in={
                :if ([:len [/file/find where name=$cdOutputPath]] != 0) do={ :error "Devices output file already exists" }
                # Encode the original command to preserve its exact text without interpolating
                # strings/quotes into our wrapper. The wrapper invokes it as a RouterOS function.
                :local cdEncoded [:convert from=raw to=base64 $cdDiagnostic]
                :local cdWrapped (":onerror cdRunnerError in={ :local cdRunnerFn [:parse [:convert from=base64 to=raw \"" . $cdEncoded . "\"]]; \$cdRunnerFn; :put \"" . $cdMarker . "\" } do={ :put (\"RouterOS error: \" . \$cdRunnerError); :put \"" . $cdFailedMarker . "\" }")
                :local cdStarted [/system/resource/get uptime]
                :local cdDuration [:totime ($cdTimeout . "s")]
                # This is the only dynamic execution path, after local opt-in and live start ACK.
                :set cdDevicesAdminActiveChild [:execute script=$cdWrapped file=$cdOutputPath]
                :set cdChild $cdDevicesAdminActiveChild
                :if ([:typeof $cdChild] != "id") do={
                    :set cdDevicesAdminBlocked true
                    :error "Devices unexpected background job identifier; inspect locally"
                }
                :while (([:len [/system/script/job/find where .id=$cdChild]] > 0) && (([/system/resource/get uptime] - $cdStarted) < $cdDuration)) do={ :delay 1s }
                :if ([:len [/system/script/job/find where .id=$cdChild]] > 0) do={
                    :set cdTimedOut true
                    /system/script/job/remove $cdChild
                    :delay 1s
                    :if ([:len [/system/script/job/find where .id=$cdChild]] > 0) do={ :error "Devices child job still active" }
                }
                :delay 1s
                :local cdFile [/file/find where name=$cdOutputPath]
                :if ([:len $cdFile] = 1) do={
                    :local cdSize [/file/get $cdFile size]
                    :if ($cdSize > 0) do={
                        :local cdReadSize $cdSize
                        :if ($cdReadSize > 7500) do={ :set cdReadSize 7500 }
                        :local cdChunk [/file/read file=$cdOutputPath offset=0 chunk-size=$cdReadSize as-value]
                        :set cdOutput ($cdChunk->"data")
                        :local cdTail $cdOutput
                        :if ($cdSize > $cdReadSize) do={
                            :local cdTailOffset ($cdSize - 160)
                            :local cdTailChunk [/file/read file=$cdOutputPath offset=$cdTailOffset chunk-size=160 as-value]
                            :set cdTail ($cdTailChunk->"data")
                            :set cdOutput ($cdOutput . "\n[output truncated]\n")
                        }
                        :if (!$cdTimedOut && [:typeof [:find $cdTail $cdMarker]] = "num") do={ :set cdExit 0 }
                        # Strip our status markers from visible output where present.
                        :local cdMarkerPos [:find $cdOutput $cdMarker]
                        :if ([:typeof $cdMarkerPos] = "num") do={ :set cdOutput [:pick $cdOutput 0 $cdMarkerPos] }
                        :local cdFailPos [:find $cdOutput $cdFailedMarker]
                        :if ([:typeof $cdFailPos] = "num") do={ :set cdOutput [:pick $cdOutput 0 $cdFailPos] }
                    }
                }
                :if ($cdTimedOut) do={
                    :set cdExit 124
                    :set cdOutput ("RouterOS direct script job timed out; already-applied changes are not rolled back.\n" . $cdOutput)
                }
            } do={
                :set cdExit 1
                :set cdOutput "RouterOS Administrator execution or output capture failed; verify the local log and resulting configuration. Changes may already have applied."
            }
            # Clean up only the direct job and our exact temporary file. If the direct
            # job cannot be stopped, block new work until an administrator checks it.
            :if ([:typeof $cdChild] = "id") do={
                :if ([:len [/system/script/job/find where .id=$cdChild]] > 0) do={
                    :onerror cdStopFailure in={ /system/script/job/remove $cdChild } do={}
                    :delay 1s
                    :if ([:len [/system/script/job/find where .id=$cdChild]] > 0) do={
                        :set cdDevicesAdminBlocked true
                        :set cdExit 125
                        :set cdOutput "RouterOS direct script could not be stopped; agent blocked pending local administrator inspection."
                    }
                }
            }
            :if ($cdDevicesAdminBlocked != true) do={
                :set cdDevicesAdminActiveChild ""
                :onerror cdCleanupFailure in={
                    :local cdRemoveFile [/file/find where name=$cdOutputPath]
                    :if ([:len $cdRemoveFile] = 1) do={ /file/remove $cdRemoveFile }
                } do={ :log warning "Devices: temporary RAM output cleanup failed" }
            }
        }

        :if ($cdRows > 0) do={ :set cdOutput ($cdOutput . "Rows found: " . $cdRows . "\n") }
        :if ([:len $cdOutput] > 7800) do={ :set cdOutput ([:pick $cdOutput 0 7800] . "\n[output truncated]") }
        :local cdResult [:serialize to=json options=json.no-string-conversion value=({"job_id"=$cdJobId; "exit_code"=$cdExit; "output"=$cdOutput})]
        :local cdDone [/tool/fetch url=($cdOrigin . "/api/agent/result") http-method=post http-header-field=$cdHeaders http-data=$cdResult output=user as-value check-certificate=yes http-max-redirect-count=0 idle-timeout=10s]
        :if (($cdDone->"status") != "finished") do={ :error "Devices result rejected" }
        :log info "Devices: job completed"
    }
    :if ($cdDevicesFailures > 0) do={ :log info "Devices: connection recovered" }
    :set cdDevicesFailures 0
} do={
    # Never log the HTTP headers, request body, raw remote reply or error string.
    :set cdDevicesAdminSession ""
    :set cdDevicesFailures ($cdDevicesFailures + 1)
    :if (($cdDevicesFailures = 1) || (($cdDevicesFailures % 20) = 0)) do={ :log warning "Devices: HTTPS poll/result failed; check private Site, clock, certificates, enrollment and policies" }
}
