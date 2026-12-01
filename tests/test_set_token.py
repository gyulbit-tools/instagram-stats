"""Exercise the token helper without reading or writing a credential file."""
import base64
import os
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parent.parent
POWERSHELL = shutil.which("powershell") if os.name == "nt" else None
HARNESS = r"""
$ErrorActionPreference = 'Stop'
$env:LOCALAPPDATA = Join-Path $env:IG_TEST_ROOT 'tests\missing-test-config'
function Test-Path { return $false }
function Read-Host {
    param([switch]$AsSecureString, [string]$Prompt)
    Write-Host 'Fake token prompt reached'
    ConvertTo-SecureString 'EAA_TEST_FIXTURE' -AsPlainText -Force
}
function Invoke-RestMethod {
    param($Method, $Uri, $MaximumRedirection, $TimeoutSec)
    $request = [uri]$Uri
    if ($Method -ne 'Get' -or $request.Host -ne 'graph.facebook.com' -or
        $request.AbsolutePath -ne '/v27.0/555' -or $MaximumRedirection -ne 0) {
        return [pscustomobject]@{ ignored = $true }
    }
    Write-Host 'Requested the supplied Page ID'
    return [pscustomobject]@{ id = '555' }
}
$helper = Join-Path $env:IG_TEST_ROOT 'set_token.ps1'
switch ($env:IG_TEST_CASE) {
    'missing' { & $helper }
    'invalid' { & $helper -PageId 'not-a-number' }
    'invalid-ig' { & $helper -PageId '555' -IgUserId 'not-a-number' }
    'page' { & $helper -PageId '555' }
}
exit $LASTEXITCODE
"""


@unittest.skipUnless(POWERSHELL, "Windows PowerShell required")
class TestSetToken(unittest.TestCase):
    def run_helper(self, case):
        command = base64.b64encode(HARNESS.encode("utf-16-le")).decode("ascii")
        result = subprocess.run(
            [POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
            env=dict(os.environ, IG_TEST_ROOT=str(ROOT), IG_TEST_CASE=case),
            capture_output=True, timeout=30,
        )
        output = result.stdout.decode("utf-8", errors="replace")
        self.assertEqual(result.returncode, 1, output)
        self.assertNotIn("EAA_TEST_FIXTURE", output)
        return output

    def test_missing_or_invalid_page_id_stops_before_prompt(self):
        for case in ("missing", "invalid"):
            with self.subTest(case=case):
                output = self.run_helper(case)
                self.assertIn("Supply -PageId", output)
                self.assertNotIn("Fake token prompt reached", output)

    def test_invalid_optional_instagram_id_stops_before_prompt(self):
        output = self.run_helper("invalid-ig")
        self.assertIn("IgUserId must contain only ASCII digits", output)
        self.assertNotIn("Fake token prompt reached", output)

    def test_uses_supplied_page_id_without_instagram_id(self):
        output = self.run_helper("page")
        self.assertIn("Requested the supplied Page ID", output)
        self.assertIn("The response did not contain a page token", output)
