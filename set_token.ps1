# Run interactively. The long-lived Facebook user token is read with SecureString.
# Fetch a page token, verify it with the CLI in a staging directory, then replace the saved token.
# Supply a PageId. When IgUserId is omitted, the CLI resolves it from that page.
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
    foreach ($s in $script:secrets) { if ($s) { $text = $text.Replace($s, '***') } }
    $text = [regex]::Replace($text, '(access_token=)[^&\s"'']+', '$1***')
    return [regex]::Replace($text, '(?<![A-Za-z0-9])(EAA|IGAA)[A-Za-z0-9_\-]{8,}', '***')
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

# Fetch the page token without following redirects. Exception text can contain the request URL and token.
$pageTok = $null
$pageNote = $null
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $uri = "https://graph.facebook.com/v27.0/$PageId" + '?fields=access_token&access_token=' + [uri]::EscapeDataString($plain)
    $resp = Invoke-RestMethod -Method Get -Uri $uri -MaximumRedirection 0 -TimeoutSec 30
    if ($resp.access_token -is [string] -and $resp.access_token.Trim()) {
        $pageTok = $resp.access_token.Trim()
        $script:secrets += $pageTok
    } else {
        $pageNote = 'The response did not contain a page token.'
    }
} catch {
    $status = ''
    try { $status = [string][int]$_.Exception.Response.StatusCode } catch { }
    $detail = ''
    try { $detail = [string](($_.ErrorDetails.Message | ConvertFrom-Json).error.message) } catch { }
    $pageNote = Hide-Secrets ("HTTP $status $detail".Trim())
}
$uri = $null; $resp = $null

if (-not $pageTok) {
    Write-Host "Could not obtain a page token. The saved token was left unchanged. $pageNote"
    Write-Host "Check the user token lifetime, Page ID ($PageId), and pages_show_list permission."
    Write-Notes
    exit 1
}

$now = (Get-Date).ToUniversalTime()
$ig = $null; if ($IgUserId) { $ig = $IgUserId }
$obj = [ordered]@{
    access_token = $pageTok
    token_type = 'page'
    expires_at = $null
    ig_user_id = $ig
    page_id = $PageId
    user_access_token = $plain
    user_expires_at = $now.AddDays(60).ToString('o')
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
$origLocal = $env:LOCALAPPDATA
$origEnc = $null
try { $origEnc = [Console]::OutputEncoding } catch { }
try {
    try {
        New-Item -ItemType Directory -Force (Split-Path -Parent $stageFile) | Out-Null
        [IO.File]::WriteAllText($stageFile, $json, (New-Object Text.UTF8Encoding $false))
        $env:LOCALAPPDATA = $stage
        # Decode the Python subprocess as UTF-8 even if the PowerShell console uses a legacy code page.
        try { [Console]::OutputEncoding = (New-Object Text.UTF8Encoding $false) } catch { }
        $verifyOut = @(& $Python $Tool me --name-only)  # Capture the account name or a redacted error.
        $verifyExit = $LASTEXITCODE
    } catch {
        $verifyExit = 1
        $verifyOut = @(Hide-Secrets ('Could not start token verification: ' + $_.Exception.GetType().Name))
    } finally {
        $env:LOCALAPPDATA = $origLocal
        if ($origEnc) { try { [Console]::OutputEncoding = $origEnc } catch { } }
    }

    # The subprocess can exit successfully with an empty response, so check the output as well.
    if ($verifyExit -eq 0 -and @($verifyOut | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ }).Count -ne 1) {
        $verifyExit = 1
        $verifyOut = @('Token verification did not return a single account name.')
    }
    if ($verifyExit -eq 0) {
        try {
            # File.Replace requires a typed null when no backup should be written.
            if (Test-Path -LiteralPath $path) { [IO.File]::Replace($stageFile, $path, [NullString]::Value) } else { [IO.File]::Move($stageFile, $path) }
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
Write-Notes
if (-not $replaced) {
    Write-Host 'The saved token was left unchanged. Check the token and permissions before trying again.'
    exit 1
}
Write-Host 'Saved the page token in %LOCALAPPDATA%\instagram-stats\token.json'
exit 0
