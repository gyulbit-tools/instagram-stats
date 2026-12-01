# Run interactively. The long-lived Facebook user token is read with SecureString.
# Fetch the page token and linked account ID, verify them with the CLI, then replace the saved token.
# Supply a PageId. An optional IgUserId must match the Instagram account linked to that Page.
param(
    [string]$IgUserId = '',
    [string]$PageId = '',
    [string]$Python = 'python',
    [string]$Tool = (Join-Path $PSScriptRoot 'ig_stats.py')
)
$ErrorActionPreference = 'Stop'
if ($IgUserId -and $IgUserId -notmatch '^[0-9]+\z') { Write-Host 'IgUserId must contain only ASCII digits.'; exit 1 }
if (-not $PageId -or $PageId -notmatch '^[0-9]+\z') { Write-Host 'Supply -PageId with the numeric Facebook Page ID.'; exit 1 }
$dir = Join-Path $env:LOCALAPPDATA 'instagram-stats'
$path = Join-Path $dir 'token.json'

# Redact supplied tokens and token-shaped strings before printing diagnostics.
$script:secrets = @()
function Hide-Secrets([string]$text) {
    foreach ($s in $script:secrets) {
        if ($s) {
            $text = $text.Replace($s, '***')
            $encoded = [regex]::Escape([uri]::EscapeDataString($s))
            $text = [regex]::Replace($text, $encoded, '***', [Text.RegularExpressions.RegexOptions]::IgnoreCase)
        }
    }
    $text = [regex]::Replace($text, '(?i)(access_token(?:=|%3D))[^&\s"'']+', '$1***')
    return [regex]::Replace($text, '(EAA|IGAA)[A-Za-z0-9_-]{8,}', '***')
}

# Clean up abandoned staging directories directly under the config directory before reading input.
# Report cleanup failures even if token input or the request fails later.
$notes = @()
function Write-Notes { foreach ($note in $notes) { Write-Host (Hide-Secrets $note) } }
$staleName = '^stage-[0-9a-f]{32}\z'
if (Test-Path -LiteralPath $dir) {
    try {
        foreach ($old in @(Get-ChildItem -LiteralPath $dir -Directory -ErrorAction Stop | Where-Object { $_.Name -match $staleName })) {
            try { Remove-Item -LiteralPath $old.FullName -Recurse -Force -ErrorAction Stop } catch { }
            if (Test-Path -LiteralPath $old.FullName) { $notes += ('Warning: could not remove a previous staging directory (' + $old.FullName + '). Remove it manually because it might contain a token.') }
        }
    } catch {
        $notes += 'Warning: could not check for previous staging directories.'
    }
}

$secure = Read-Host -AsSecureString 'Paste the long-lived user token and press Enter (input hidden)'
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $plain = ([Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)).Trim()
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}
if (-not $plain) { Write-Host 'The token was empty. Nothing was saved.'; Write-Notes; exit 1 }
if (-not $plain.StartsWith('EAA')) {
    Write-Host 'Expected a Facebook user token starting with EAA. The saved token was left unchanged.'
    Write-Notes
    exit 1
}
$script:secrets = @($plain)

function Get-GraphErrorCode($record, [Net.HttpWebResponse]$response) {
    try {
        # Invoke-RestMethod can read the response stream before raising the error.
        $body = if ($record.ErrorDetails) { $record.ErrorDetails.Message } else {
            $stream = $response.GetResponseStream()
            if ($null -eq $stream) { return }
            $reader = [IO.StreamReader]::new($stream)
            try { $reader.ReadToEnd() } finally { $reader.Dispose() }
        }
        if ($body) {
            $code = ($body | ConvertFrom-Json -ErrorAction Stop).error.code
            if ($code -is [int] -or $code -is [long]) { return $code }
        }
    } catch { }
}

# Use a credential-free URI. PowerShell can retain caught request objects in its session error list.
$pageTok = $null
$pageNote = $null
$pageNetworkFailure = $false
$pageRateLimited = $false
$linkedIgId = $null
$previousError = if ($Error.Count -gt 0) { $Error[0] } else { $null }
$previousProtocol = [Net.ServicePointManager]::SecurityProtocol
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    # The linked account field requires the user token used in this request.
    $uri = "https://graph.facebook.com/v27.0/$PageId" + '?fields=access_token,instagram_business_account'
    $resp = Invoke-RestMethod -Method Get -Uri $uri -Headers @{ Authorization = "Bearer $plain" } -MaximumRedirection 0 -TimeoutSec 30
    if ($resp.access_token -is [string] -and $resp.access_token.Trim()) {
        $pageTok = $resp.access_token.Trim()
        $script:secrets += $pageTok
        $linkedIgId = [string]$resp.instagram_business_account.id
    } else {
        $pageNote = 'The response did not contain a page token.'
    }
} catch {
    $failure = $_.Exception
    while ($failure -and $failure -isnot [Net.WebException]) { $failure = $failure.InnerException }
    if ($failure -and $failure.Status -in @([Net.WebExceptionStatus]::NameResolutionFailure, [Net.WebExceptionStatus]::ConnectFailure, [Net.WebExceptionStatus]::Timeout, [Net.WebExceptionStatus]::ConnectionClosed, [Net.WebExceptionStatus]::ReceiveFailure, [Net.WebExceptionStatus]::SendFailure, [Net.WebExceptionStatus]::ProxyNameResolutionFailure)) { $pageNetworkFailure = $true }
    $status = 0
    if ($failure -and $failure.Response -is [Net.HttpWebResponse]) {
        $status = [int]$failure.Response.StatusCode
        if ($status -ge 400 -and $status -lt 500 -and $status -ne 429) {
            $pageRateLimited = (Get-GraphErrorCode $_ $failure.Response) -in @(4, 17, 32, 613, 80002)
        }
    }
    $pageNote = if ($status -ge 100 -and $status -le 599) { "HTTP $status." } else { 'The request failed.' }
} finally {
    [Net.ServicePointManager]::SecurityProtocol = $previousProtocol
    while ($Error.Count -gt 0 -and -not [object]::ReferenceEquals($Error[0], $previousError)) {
        $Error.RemoveAt(0)
    }
    $resp = $null
}

if (-not $pageTok) {
    Write-Host "Could not obtain a page token. The saved token was left unchanged. $pageNote"
    if ($pageNetworkFailure) {
        Write-Host "Check the network connection and try again."
    } elseif ($status -eq 429 -or ($status -ge 500 -and $status -le 599) -or $pageRateLimited) {
        Write-Host "The service is unavailable or rate limited. Try again after it recovers or the limit resets."
    } else {
        Write-Host "Check the user token lifetime, Page ID ($PageId), and pages_show_list permission. A temporary service outage is also possible; wait and try again."
    }
    Write-Notes
    exit 1
}

if ($IgUserId -and $linkedIgId -cne $IgUserId) {
    Write-Host 'The supplied Instagram account does not match the account linked to the Page. The saved token was left unchanged.'
    Write-Notes
    exit 1
}

if ($linkedIgId -notmatch '^[0-9]+\z') {
    Write-Host 'The Page did not return a valid linked Instagram account. The saved token was left unchanged.'
    Write-Notes
    exit 1
}

$now = (Get-Date).ToUniversalTime()
$obj = [ordered]@{
    access_token = $pageTok
    token_type = 'page'
    expires_at = $null
    ig_user_id = $linkedIgId
    page_id = $PageId
    saved_at = $now.ToString('o')
}
$json = $obj | ConvertTo-Json -Compress

# Point the verification subprocess at the staged credentials through LOCALAPPDATA.
# Replace the saved token only after exit 0 and a single nonblank account name.
# The staging directory contains a token. Clean it up in finally and report leftovers.
$stage = Join-Path $dir ('stage-' + [guid]::NewGuid().ToString('N'))
$stageFile = Join-Path (Join-Path $stage 'instagram-stats') 'token.json'
$verifyOut = @()
$verifyExit = 1
$replaced = $false
$verifyWarning = $null
try {
    try {
        New-Item -ItemType Directory -Force (Split-Path -Parent $stageFile) | Out-Null
        [IO.File]::WriteAllText($stageFile, $json, (New-Object Text.UTF8Encoding $false))
        $start = New-Object Diagnostics.ProcessStartInfo
        $start.FileName = $Python
        $start.Arguments = '"' + $Tool + '" me --name-only'
        $start.UseShellExecute = $false
        $start.RedirectStandardOutput = $true
        $start.RedirectStandardError = $true
        $start.StandardOutputEncoding = [Text.Encoding]::UTF8
        $start.StandardErrorEncoding = [Text.Encoding]::UTF8
        $start.EnvironmentVariables['LOCALAPPDATA'] = $stage
        $child = [Diagnostics.Process]::Start($start)
        try {
            # Drain both streams concurrently so a full pipe cannot block verification.
            $outputTask = $child.StandardOutput.ReadToEndAsync()
            $errorTask = $child.StandardError.ReadToEndAsync()
            $child.WaitForExit()
            $verifyOut = @($outputTask.GetAwaiter().GetResult() -split '\r?\n' | Where-Object { $_ })
            $verifyError = $errorTask.GetAwaiter().GetResult()
            $verifyExit = $child.ExitCode
            if ($verifyError.Trim()) {
                $verifyWarning = 'Token verification reported a diagnostic on standard error.'
                if ($verifyExit -ne 0) {
                    # Translate the verifier's fixed markers without displaying its raw stderr.
                    switch -Regex ($verifyError) {
                        '(?m)^verify-connection ' { $verifyWarning = 'Check the network connection and try verification again.' }
                        '(?m)^verify-token ' { $verifyWarning = 'Obtain a new long-lived user token and run setup again.' }
                        '(?m)^verify-permissions ' { $verifyWarning = 'Check the Page and Instagram permissions for the linked account.' }
                        '(?m)^verify-config ' { $verifyWarning = 'Check that the staged token file can be read by the selected Python interpreter.' }
                    }
                }
            }
        } finally {
            $child.Dispose()
        }
    } catch {
        $verifyExit = 1
        $verifyOut = @('Could not run token verification.')
    }

    # The subprocess can exit successfully with an empty response, so check the output as well.
    if ($verifyExit -eq 0 -and @($verifyOut | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ }).Count -ne 1) {
        $verifyExit = 1
        $verifyOut = @('Token verification did not return a single account name.')
    }
    if ($verifyExit -eq 0) {
        try {
            if (Test-Path -LiteralPath $path) {
                # A same-volume overwrite rename avoids ReplaceFile's partial failure states.
                # The staged file keeps its ACL when renamed, so apply the destination ACL first.
                Set-Acl -LiteralPath $stageFile -AclObject (Get-Acl -LiteralPath $path)
                Add-Type -AssemblyName Microsoft.VisualBasic
                [Microsoft.VisualBasic.FileIO.FileSystem]::MoveFile($stageFile, $path, $true)
            } else {
                [IO.File]::Move($stageFile, $path)
            }
            $replaced = $true
        } catch {
            $verifyOut = @(Hide-Secrets ('Could not replace token.json: ' + $_.Exception.GetType().Name))
        }
    }
} finally {
    $plain = $null; $pageTok = $null; $json = $null; $obj = $null
    try { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction Stop } catch { }
    if (Test-Path -LiteralPath $stage) { $notes += ('Warning: could not remove the staging directory (' + $stage + '). Remove it manually because it might contain a token.') }
}

foreach ($line in $verifyOut) { Write-Host (Hide-Secrets ([string]$line)) }
if ($verifyWarning) { Write-Host $verifyWarning }
Write-Notes
if (-not $replaced) {
    Write-Host 'The saved token was left unchanged.'
    exit 1
}
Write-Host 'Saved the page token in %LOCALAPPDATA%\instagram-stats\token.json'
exit 0
