param(
    [string]$Action = "once"
)

try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]
    $mType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
    $pType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType = WindowsRuntime]
    $sType = [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType = WindowsRuntime]
    $asTaskM = $asTaskGeneric.MakeGenericMethod($mType)
    $asTaskP = $asTaskGeneric.MakeGenericMethod($pType)
    $asTaskS = $asTaskGeneric.MakeGenericMethod($sType)
    $asTaskB = $asTaskGeneric.MakeGenericMethod([System.Boolean])
    $asStreamMethod = [System.IO.WindowsRuntimeStreamExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsStream' -and $_.GetParameters().Count -eq 1 }

    $script:cachedMgr = $null

    function Get-TargetSession {
        if ($null -eq $script:cachedMgr) {
            $op = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()
            $task = $asTaskM.Invoke($null, @($op))
            $task.Wait(1200) | Out-Null
            $script:cachedMgr = $task.Result
        }
        if ($null -eq $script:cachedMgr) { return $null }

        $sessions = $script:cachedMgr.GetSessions()
        if ($sessions) {
            foreach ($s in $sessions) {
                try {
                    $pbInfo = $s.GetPlaybackInfo()
                    if ($pbInfo -and "$($pbInfo.PlaybackStatus)" -eq "Playing") {
                        return $s
                    }
                } catch {}
            }
        }
        return $script:cachedMgr.GetCurrentSession()
    }

    function Get-MediaLine {
        try {
            $sess = Get-TargetSession
            if ($null -eq $sess) { return "NO_SESSION" }

            $pb = $sess.GetPlaybackInfo()
            $status = if ($pb -and $pb.PlaybackStatus) { "$($pb.PlaybackStatus)" } else { "Unknown" }

            $pOp = $sess.TryGetMediaPropertiesAsync()
            $pTask = $asTaskP.Invoke($null, @($pOp))
            $pTask.Wait(1200) | Out-Null
            $props = $pTask.Result
            if ($null -eq $props) { return "NO_SESSION" }

            $title = if ($props.Title) { $props.Title } else { "Unknown Title" }
            $artist = if ($props.Artist) { $props.Artist } else { "Unknown Artist" }

            $artPath = ""
            $cacheDir = Join-Path $env:TEMP "notch_art_cache"
            if (-not (Test-Path $cacheDir)) { New-Item -ItemType Directory -Path $cacheDir -Force | Out-Null }
            $safeKey = [System.Text.RegularExpressions.Regex]::Replace("$title`_$artist", "[^a-zA-Z0-9]", "_")
            if ($safeKey.Length -gt 80) { $safeKey = $safeKey.Substring(0, 80) }
            $targetPath = Join-Path $cacheDir "art_$safeKey.png"

            if ((Test-Path $targetPath) -and (Get-Item $targetPath).Length -gt 100) {
                $artPath = $targetPath
            } elseif ($props.Thumbnail) {
                try {
                    $sOp = $props.Thumbnail.OpenReadAsync()
                    $sTask = $asTaskS.Invoke($null, @($sOp))
                    if ($sTask.Wait(1200)) {
                        $stream = $sTask.Result
                        if ($stream) {
                            $netStream = $asStreamMethod.Invoke($null, @($stream))
                            $fileStream = [System.IO.File]::Create($targetPath)
                            $netStream.CopyTo($fileStream)
                            $fileStream.Close()
                            $netStream.Dispose()
                            if ((Test-Path $targetPath) -and (Get-Item $targetPath).Length -gt 100) {
                                $artPath = $targetPath
                            }
                        }
                    }
                } catch {}
            }

            $posFloat = 0.0
            $durFloat = 0.0
            try {
                $tl = $sess.GetTimelineProperties()
                if ($tl) {
                    $durFloat = [Math]::Max(0.0, ($tl.EndTime - $tl.StartTime).TotalSeconds)
                    $posFloat = [Math]::Max(0.0, ($tl.Position - $tl.StartTime).TotalSeconds)
                    if ($status -eq "Playing" -and $durFloat -gt 0.0 -and $tl.LastUpdatedTime.Year -gt 2000) {
                        $elapsed = ([DateTimeOffset]::UtcNow - $tl.LastUpdatedTime.ToUniversalTime()).TotalSeconds
                        if ($elapsed -gt 0.0 -and $elapsed -lt 3600.0) {
                            $posFloat = [Math]::Min($durFloat, $posFloat + $elapsed)
                        }
                    }
                }
            } catch {}

            $inv = [System.Globalization.CultureInfo]::InvariantCulture
            $posSec = $posFloat.ToString("0.00", $inv)
            $durSec = $durFloat.ToString("0.00", $inv)
            return "$title|||$artist|||$status|||$artPath|||$posSec|||$durSec"
        } catch {
            $script:cachedMgr = $null
            return "NO_SESSION"
        }
    }

    function Set-MediaPosition {
        param([double]$targetSec)
        try {
            $sess = Get-TargetSession
            if ($null -eq $sess) { return "SEEK_ERR" }

            $clampedSec = [Math]::Max(0.0, $targetSec)
            $startTicks = 0
            try {
                $tl = $sess.GetTimelineProperties()
                if ($tl) {
                    $startTicks = $tl.StartTime.Ticks
                    $spanSec = ($tl.EndTime - $tl.StartTime).TotalSeconds
                    if ($spanSec -gt 0) {
                        $clampedSec = [Math]::Min($clampedSec, $spanSec)
                    }
                }
            } catch {}

            $ticks = $startTicks + [long][Math]::Round($clampedSec * 10000000.0)
            $sOp = $sess.TryChangePlaybackPositionAsync($ticks)
            $sTask = $asTaskB.Invoke($null, @($sOp))
            $sTask.Wait(1200) | Out-Null
            if ($sTask.Result) { return "SEEK_OK" }
            return "SEEK_FALSE"
        } catch {
            $script:cachedMgr = $null
            return "SEEK_ERR"
        }
    }

    if ($Action -eq "daemon") {
        [Console]::WriteLine("READY")
        [Console]::Out.Flush()
        while ($true) {
            $line = [Console]::In.ReadLine()
            if ($null -eq $line) { break }
            $cmd = $line.Trim()
            if ($cmd -eq "quit" -or $cmd -eq "exit") { break }
            if ($cmd -like "seek *") {
                $valStr = $cmd.Substring(5).Trim()
                $sec = 0.0
                if ([double]::TryParse($valStr, [System.Globalization.NumberStyles]::Float, [System.Globalization.CultureInfo]::InvariantCulture, [ref]$sec)) {
                    [Console]::WriteLine((Set-MediaPosition $sec))
                } else {
                    [Console]::WriteLine("SEEK_ERR")
                }
                [Console]::Out.Flush()
                continue
            }
            [Console]::WriteLine((Get-MediaLine))
            [Console]::Out.Flush()
        }
    } else {
        [Console]::WriteLine((Get-MediaLine))
    }
} catch {
    [Console]::WriteLine("NO_SESSION")
}
