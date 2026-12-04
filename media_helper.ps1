try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $asTaskGeneric = [System.WindowsRuntimeSystemExtensions].GetMethods() | ? { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }
    $op = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]::RequestAsync()
    $mType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
    $asTask = $asTaskGeneric.MakeGenericMethod($mType)
    $task = $asTask.Invoke($null, @($op))
    $task.Wait(1200) | Out-Null
    $mgr = $task.Result
    if ($mgr -eq $null) {
        Write-Output "NO_SESSION"
        exit
    }
    $sess = $mgr.GetCurrentSession()
    if ($sess -eq $null) {
        Write-Output "NO_SESSION"
        exit
    }
    $pb = $sess.GetPlaybackInfo()
    $status = if ($pb -and $pb.PlaybackStatus) { "$($pb.PlaybackStatus)" } else { "Unknown" }

    $pOp = $sess.TryGetMediaPropertiesAsync()
    $pType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType = WindowsRuntime]
    $asTaskP = $asTaskGeneric.MakeGenericMethod($pType)
    $pTask = $asTaskP.Invoke($null, @($pOp))
    $pTask.Wait(1200) | Out-Null
    $props = $pTask.Result
    $title = if ($props.Title) { $props.Title } else { "Unknown Title" }
    $artist = if ($props.Artist) { $props.Artist } else { "Unknown Artist" }

    $artPath = ""
    if ($props.Thumbnail) {
        try {
            $sOp = $props.Thumbnail.OpenReadAsync()
            $sType = [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType = WindowsRuntime]
            $asTaskS = $asTaskGeneric.MakeGenericMethod($sType)
            $sTask = $asTaskS.Invoke($null, @($sOp))
            if ($sTask.Wait(1500)) {
                $stream = $sTask.Result
                if ($stream) {
                    $asStreamMethod = [System.IO.WindowsRuntimeStreamExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsStream' -and $_.GetParameters().Count -eq 1 }
                    $netStream = $asStreamMethod.Invoke($null, @($stream))
                    $cacheDir = Join-Path $env:TEMP "notch_art_cache"
                    if (-not (Test-Path $cacheDir)) { New-Item -ItemType Directory -Path $cacheDir -Force | Out-Null }
                    $safeTitle = [System.Text.RegularExpressions.Regex]::Replace("$title", "[^a-zA-Z0-9]", "_")
                    $targetPath = Join-Path $cacheDir "art_$safeTitle.png"
                    $fileStream = [System.IO.File]::Create($targetPath)
                    $netStream.CopyTo($fileStream)
                    $fileStream.Close()
                    if ((Test-Path $targetPath) -and (Get-Item $targetPath).Length -gt 100) {
                        $artPath = $targetPath
                    }
                }
            }
        } catch {}
    }

    Write-Output "$title|||$artist|||$status|||$artPath"
} catch {
    Write-Output "NO_SESSION"
}
