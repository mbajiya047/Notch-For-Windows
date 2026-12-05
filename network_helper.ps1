param(
    [string]$Action = "status",
    [string]$Target = "",
    [string]$State = ""
)

try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]

    function Await-Op($op, $resultType, $waitMs = 6000) {
        $task = $asTaskGeneric.MakeGenericMethod($resultType).Invoke($null, @($op))
        $task.Wait($waitMs) | Out-Null
        return $task.Result
    }

    function Get-TetheringManager {
        $cp = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
        if (-not $cp) {
            $profiles = [Windows.Networking.Connectivity.NetworkInformation]::GetConnectionProfiles()
            foreach ($p in $profiles) {
                if ($p.GetNetworkConnectivityLevel() -ne [Windows.Networking.Connectivity.NetworkConnectivityLevel]::None) {
                    $cp = $p
                    break
                }
            }
            if (-not $cp -and $profiles.Count -gt 0) {
                $cp = $profiles[0]
            }
        }
        if ($cp) {
            return [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($cp)
        }
        return $null
    }

    function Get-StatusString {
        $wifiOn = $false
        $btOn = $false
        $radios = Await-Op ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
        foreach ($r in $radios) {
            if ($r.Kind -eq [Windows.Devices.Radios.RadioKind]::WiFi -and $r.State -eq [Windows.Devices.Radios.RadioState]::On) {
                $wifiOn = $true
            }
            if ($r.Kind -eq [Windows.Devices.Radios.RadioKind]::Bluetooth -and $r.State -eq [Windows.Devices.Radios.RadioState]::On) {
                $btOn = $true
            }
        }

        $ssid = ""
        if ($wifiOn) {
            $wlanOut = netsh wlan show interfaces 2>$null
            foreach ($line in $wlanOut) {
                if ($line -match "^\s*SSID\s*:\s*(.+)$") {
                    $ssid = $Matches[1].Trim()
                    break
                }
            }
        }

        $btDevice = ""
        if ($btOn) {
            try {
                $btNames = New-Object System.Collections.Generic.List[string]
                $sel1 = [Windows.Devices.Bluetooth.BluetoothDevice]::GetDeviceSelectorFromConnectionStatus([Windows.Devices.Bluetooth.BluetoothConnectionStatus]::Connected)
                $devs1 = Await-Op ([Windows.Devices.Enumeration.DeviceInformation]::FindAllAsync($sel1)) ([Windows.Devices.Enumeration.DeviceInformationCollection])
                foreach ($d in $devs1) {
                    if ($d.Name -and -not $btNames.Contains($d.Name)) { $btNames.Add($d.Name) }
                }
                $sel2 = [Windows.Devices.Bluetooth.BluetoothLEDevice]::GetDeviceSelectorFromConnectionStatus([Windows.Devices.Bluetooth.BluetoothConnectionStatus]::Connected)
                $devs2 = Await-Op ([Windows.Devices.Enumeration.DeviceInformation]::FindAllAsync($sel2)) ([Windows.Devices.Enumeration.DeviceInformationCollection])
                foreach ($d in $devs2) {
                    if ($d.Name -and -not $btNames.Contains($d.Name)) { $btNames.Add($d.Name) }
                }
                if ($btNames.Count -eq 1) {
                    $btDevice = $btNames[0]
                } elseif ($btNames.Count -gt 1) {
                    $btDevice = "$($btNames[0]) +$($btNames.Count - 1)"
                }
            } catch {}
        }

        $airplaneOn = $false
        try {
            $regVal = (Get-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\RadioManagement\SystemRadioState" -Name "(default)" -ErrorAction SilentlyContinue)."(default)"
            if ($regVal -eq 1) { $airplaneOn = $true }
        } catch {}

        $hotspotOn = $false
        try {
            $tm = Get-TetheringManager
            if ($tm -and $tm.TetheringOperationalState -eq [Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationalState]::On) {
                $hotspotOn = $true
            }
        } catch {}

        return "$wifiOn|||$ssid|||$btOn|||$btDevice|||$airplaneOn|||$hotspotOn"
    }

    function Invoke-Toggle($tTarget, $tState) {
        $desiredOn = ($tState -eq "on")
        if ($tTarget -eq "wifi" -or $tTarget -eq "bluetooth") {
            $kind = if ($tTarget -eq "wifi") { [Windows.Devices.Radios.RadioKind]::WiFi } else { [Windows.Devices.Radios.RadioKind]::Bluetooth }
            $newState = if ($desiredOn) { [Windows.Devices.Radios.RadioState]::On } else { [Windows.Devices.Radios.RadioState]::Off }
            $radios = Await-Op ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
            foreach ($r in $radios) {
                if ($r.Kind -eq $kind) {
                    $null = Await-Op ($r.SetStateAsync($newState)) ([Windows.Devices.Radios.RadioAccessStatus])
                }
            }
            Start-Sleep -Milliseconds 120
        }
        elseif ($tTarget -eq "hotspot") {
            $tm = Get-TetheringManager
            if ($tm) {
                $op = if ($desiredOn) { $tm.StartTetheringAsync() } else { $tm.StopTetheringAsync() }
                $null = Await-Op $op ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult]) 7000
                $expected = if ($desiredOn) {
                    [Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationalState]::On
                } else {
                    [Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationalState]::Off
                }
                for ($i = 0; $i -lt 15; $i++) {
                    $tmCheck = Get-TetheringManager
                    if ($tmCheck -and $tmCheck.TetheringOperationalState -eq $expected) {
                        break
                    }
                    Start-Sleep -Milliseconds 150
                }
            } else {
                Start-Process "ms-settings:network-mobilehotspot"
            }
        }
        return (Get-StatusString)
    }

    [Windows.Devices.Radios.Radio, Windows.Devices.Radios, ContentType=WindowsRuntime] | Out-Null
    [Windows.Devices.Bluetooth.BluetoothDevice, Windows.Devices.Bluetooth, ContentType=WindowsRuntime] | Out-Null
    [Windows.Devices.Bluetooth.BluetoothLEDevice, Windows.Devices.Bluetooth, ContentType=WindowsRuntime] | Out-Null
    [Windows.Devices.Enumeration.DeviceInformation, Windows.Devices.Enumeration, ContentType=WindowsRuntime] | Out-Null
    [Windows.Networking.Connectivity.NetworkInformation, Windows.Networking.Connectivity, ContentType=WindowsRuntime] | Out-Null
    [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager, Windows.Networking.NetworkOperators, ContentType=WindowsRuntime] | Out-Null

    if ($Action -eq "status") {
        [Console]::WriteLine((Get-StatusString))
    }
    elseif ($Action -eq "toggle") {
        [Console]::WriteLine((Invoke-Toggle $Target $State))
    }
    elseif ($Action -eq "daemon") {
        [Console]::WriteLine("READY")
        [Console]::Out.Flush()
        while ($true) {
            $line = [Console]::In.ReadLine()
            if ($null -eq $line) { break }
            $cmd = $line.Trim()
            if ($cmd -eq "quit" -or $cmd -eq "exit") { break }
            try {
                if ($cmd -eq "status") {
                    [Console]::WriteLine((Get-StatusString))
                } elseif ($cmd.StartsWith("toggle|")) {
                    $p = $cmd.Split("|")
                    if ($p.Length -ge 3) {
                        [Console]::WriteLine((Invoke-Toggle $p[1] $p[2]))
                    } else {
                        [Console]::WriteLine((Get-StatusString))
                    }
                } else {
                    [Console]::WriteLine("UNKNOWN")
                }
            } catch {
                [Console]::WriteLine("ERROR:$($_.Exception.Message)")
            }
            [Console]::Out.Flush()
        }
    }
} catch {
    [Console]::WriteLine("ERROR:$($_.Exception.Message)")
}
