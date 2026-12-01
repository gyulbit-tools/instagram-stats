"""Exercise the token helper without reading or writing a credential file."""
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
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


class HelperPolicyMixin:
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        command = base64.b64encode(HARNESS.encode("utf-16-le")).decode("ascii")
        probe = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
                               env=dict(os.environ, IG_TEST_ROOT=str(ROOT), IG_TEST_CASE="invalid"),
                               capture_output=True, timeout=30)
        if b"PSSecurityException" in probe.stderr or b"UnauthorizedAccess" in probe.stderr:
            raise unittest.SkipTest("PowerShell execution policy blocks set_token.ps1")
        if b"Supply -PageId" not in probe.stdout:
            raise AssertionError("Could not verify that the helper started")


@unittest.skipUnless(POWERSHELL, "Windows PowerShell required")
class TestSetToken(HelperPolicyMixin, unittest.TestCase):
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


REPAIR_HARNESS = r"""
$ErrorActionPreference = 'Stop'
$env:LOCALAPPDATA = $env:IG_REPAIR_CONFIG
function Read-Host {
    param([switch]$AsSecureString, [string]$Prompt)
    ConvertTo-SecureString 'EAA_USER_TEST_FIXTURE' -AsPlainText -Force
}
function Invoke-RestMethod {
    param($Method, $Uri, $MaximumRedirection, $TimeoutSec, $Headers)
    if ($env:IG_REPAIR_CASE -eq 'exchange-http') { return ([Net.WebRequest]::Create($env:IG_REPAIR_HTTP)).GetResponse() }
    if ($env:IG_REPAIR_CASE -eq 'exchange-rest') {
        return Microsoft.PowerShell.Utility\Invoke-RestMethod -Method Get -Uri $env:IG_REPAIR_HTTP -TimeoutSec 5
    }
    if ($env:IG_REPAIR_CASE -in @('exchange-dns', 'exchange-timeout')) {
        $status = if ($env:IG_REPAIR_CASE -eq 'exchange-dns') { [Net.WebExceptionStatus]::NameResolutionFailure } else { [Net.WebExceptionStatus]::Timeout }
        throw [Net.WebException]::new('synthetic failure', $status)
    }
    if ($env:IG_REPAIR_CASE -eq 'exchange-error') {
        $fixtureHeaderOk = (
            [uri]$Uri -and ([uri]$Uri).Query -notmatch 'access_token=' -and
            $Headers -and $Headers.Authorization -eq 'Bearer EAA_USER_TEST_FIXTURE'
        )
        Write-Host ('Fixture bearer only: ' + [bool]$fixtureHeaderOk)
        $problem = [System.Management.Automation.ErrorRecord]::new(
            [Exception]::new('Synthetic request failure'), 'FixtureFailure',
            [System.Management.Automation.ErrorCategory]::InvalidOperation, 'EAA_USER_TEST_FIXTURE')
        throw $problem
    }
    $fields = ([uri]$Uri).Query -eq '?fields=access_token,instagram_business_account'
    $userBearer = $Headers.Authorization -ceq 'Bearer EAA_USER_TEST_FIXTURE'
    $linkedId = if ($fields -and $userBearer -and $env:IG_REPAIR_CASE -ne 'missing-link') { '700' }
    return [pscustomobject]@{
        access_token = 'EAA_PAGE_TEST_FIXTURE'
        instagram_business_account = [pscustomobject]@{ id = $linkedId }
    }
}
$helper = Join-Path $env:IG_REPAIR_ROOT 'set_token.ps1'
if ($env:IG_REPAIR_CASE -eq 'replace-1176') {
    function Invoke-OldReplaceFixture($Source, $Destination) {
        [IO.File]::Delete($Destination)
        throw [IO.IOException]::new('Synthetic ReplaceFile error 1176', -2147023720)
    }
    $fixture = Join-Path $env:IG_REPAIR_CONFIG 'replace-fixture.ps1'
    $text = [IO.File]::ReadAllText($helper).Replace(
        '[IO.File]::Replace($stageFile, $path, [NullString]::Value)',
        '(Invoke-OldReplaceFixture $stageFile $path)')
    [IO.File]::WriteAllText($fixture, $text)
    $helper = $fixture
}
$fixtureToken = Join-Path $env:IG_REPAIR_CONFIG 'instagram-stats\token.json'
$lock = $null
if ($env:IG_REPAIR_CASE -eq 'lock-replace') {
    $lock = [IO.File]::Open($fixtureToken, 'Open', 'Read', 'ReadWrite')
}
if ($env:IG_REPAIR_CASE -eq 'private-acl') {
    $acl = Get-Acl -LiteralPath $fixtureToken
    $acl.SetAccessRuleProtection($true, $true)
    Set-Acl -LiteralPath $fixtureToken -AclObject $acl
    $beforeAcl = (Get-Acl -LiteralPath $fixtureToken).Sddl
}
if ($env:IG_REPAIR_CASE -eq 'strict') { Set-StrictMode -Version Latest }
$Error.Clear()
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::SystemDefault
$verifyArgs = @{ PageId = '555'; Python = $env:IG_REPAIR_PYTHON; Tool = $env:IG_REPAIR_CHILD }
switch ($env:IG_REPAIR_CASE) {
    'default' { }
    'missing-link' { }
    'mismatch' { $verifyArgs.IgUserId = '701' }
    default { $verifyArgs.IgUserId = '700' }
}
try {
    & $helper @verifyArgs
    $status = $LASTEXITCODE
} finally {
    if ($null -ne $lock) { $lock.Dispose() }
}
if ($env:IG_REPAIR_CASE -eq 'private-acl') {
    Write-Host ('Fixture ACL preserved: ' + ((Get-Acl -LiteralPath $fixtureToken).Sddl -ceq $beforeAcl))
}
Write-Host ('TLS policy restored: ' + ([Net.ServicePointManager]::SecurityProtocol -eq [Net.SecurityProtocolType]::SystemDefault))
if ($env:IG_REPAIR_CASE -eq 'exchange-error') {
    $containsToken = @($Error | Where-Object {
        [string]$_.TargetObject -like '*EAA_USER_TEST_FIXTURE*' -or
        [string]$_.Exception.Message -like '*EAA_USER_TEST_FIXTURE*'
    }).Count -gt 0
    Write-Host ('Fixture session contains secret: ' + $containsToken)
}
exit $status
"""

CHILD = """
import json
import os
from pathlib import Path
import sys

staged = Path(os.environ["LOCALAPPDATA"]) / "instagram-stats" / "token.json"
data = json.loads(staged.read_text(encoding="utf-8"))
Path(os.environ["IG_REPAIR_PROBE"]).write_text(json.dumps(sorted(data)), encoding="utf-8")
case = os.environ["IG_REPAIR_CASE"]
if case in ("default", "verify-network", "verify-access", "verify-expired", "verify-config"):
    import importlib.util
    import io
    from urllib.error import HTTPError, URLError

    tool = Path(os.environ["IG_REPAIR_ROOT"]) / "ig_stats.py"
    spec = importlib.util.spec_from_file_location("ig_stats", tool)
    ig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ig)

    def fake_urlopen(request, timeout=None):
        if (request.selector.split("?")[0] != "/v27.0/700"
                or request.get_header("Authorization") != "Bearer EAA_PAGE_TEST_FIXTURE"):
            raise AssertionError("unexpected validation request")
        if case == "verify-network":
            raise URLError("private provider diagnostic EAA_PAGE_TEST_FIXTURE")
        if case == "verify-access":
            body = b'{"error":{"message":"private provider diagnostic EAA_PAGE_TEST_FIXTURE","code":200}}'
            raise HTTPError(request.full_url, 403, "Forbidden", None, io.BytesIO(body))
        if case == "verify-expired":
            body = b'{"error":{"message":"private provider diagnostic EAA_PAGE_TEST_FIXTURE","code":190,"error_subcode":463}}'
            raise HTTPError(request.full_url, 400, "Bad Request", None, io.BytesIO(body))
        return io.BytesIO(b'{"username":"fixture_account"}')

    if case == "verify-config":
        staged.unlink()
    ig.urlopen = fake_urlopen
    ig.main()
    sys.exit(0)
if case == "verify-fail":
    sys.exit(1)
print("fixture_account")
if case == "verify-stderr":
    print("child diagnostic EAA_PAGE_TEST_FIXTURE", file=sys.stderr)
"""


@unittest.skipUnless(POWERSHELL, "Windows PowerShell required")
class TestSetTokenRepairs(HelperPolicyMixin, unittest.TestCase):
    def run_case(self, case, http_url=""):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as d:
            temporary = Path(d)
            target = temporary / "instagram-stats" / "token.json"
            previous = b'{"before":true}'
            if case != "first-install":
                target.parent.mkdir()
                target.write_bytes(previous)
            child = temporary / "fake verification.py"
            child.write_text(CHILD, encoding="utf-8")
            probe = temporary / "probe.json"
            command = base64.b64encode(REPAIR_HARNESS.encode("utf-16-le")).decode("ascii")
            proc = subprocess.run(
                [POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
                env=dict(os.environ, IG_REPAIR_ROOT=str(ROOT), IG_REPAIR_CONFIG=d, IG_REPAIR_CASE=case,
                         IG_REPAIR_PYTHON=sys.executable, IG_REPAIR_CHILD=str(child), IG_REPAIR_PROBE=str(probe), IG_REPAIR_HTTP=http_url,
                         PYTHONDONTWRITEBYTECODE="1"),
                capture_output=True, timeout=30,
            )
            self.assertEqual(sorted(p.name for p in target.parent.iterdir()), ["token.json"])
            keys = json.loads(probe.read_text(encoding="utf-8")) if probe.exists() else None
            return proc, target.read_bytes(), previous, keys

    def assert_no_secrets(self, proc):
        for stream in (proc.stdout, proc.stderr):
            for marker in (b"EAA_USER_TEST_FIXTURE", b"EAA_PAGE_TEST_FIXTURE"):
                self.assertNotIn(marker, stream)

    def test_http_and_graph_limits_advise_service_retry(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(self.server.test_status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(self.server.test_body)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            cases = (
                ("exchange-http", 429, None, True), ("exchange-http", 503, None, True),
                ("exchange-http", 400, 32, True), ("exchange-rest", 400, 4, True),
                ("exchange-rest", 403, 17, True), ("exchange-rest", 400, 613, True),
                ("exchange-rest", 400, 80002, True), ("exchange-rest", 400, 190, False),
                ("exchange-rest", 403, "4", False), ("exchange-rest", 400, None, False),
            )
            for mode, status, graph_code, retry in cases:
                with self.subTest(mode=mode, status=status, graph_code=graph_code):
                    server.test_status = status
                    server.test_body = (b"unparseable fixture" if graph_code is None else json.dumps(
                        {"error": {"code": graph_code, "message": "synthetic response detail EAA_USER_TEST_FIXTURE"}}
                    ).encode())
                    proc, target, previous, keys = self.run_case(mode, "http://127.0.0.1:%d/" % server.server_port)
                    self.assertEqual((proc.returncode, target, keys), (1, previous, None))
                    self.assertIn(("HTTP %d" % status).encode(), proc.stdout)
                    self.assertEqual(b"the service is unavailable or rate limited" in proc.stdout.lower(), retry)
                    if not retry:
                        self.assertIn(b"temporary service outage", proc.stdout.lower())
                    self.assertEqual(b"pages_show_list permission" in proc.stdout, not retry)
                    self.assertNotIn(b"synthetic response detail", proc.stdout + proc.stderr)
                    self.assert_no_secrets(proc)
        finally:
            server.shutdown()
            thread.join()
            server.server_close()

    def test_exchange_network_failures_offer_connection_recovery(self):
        for case in ("exchange-dns", "exchange-timeout"):
            with self.subTest(case=case):
                proc, target, previous, keys = self.run_case(case)
                self.assertEqual((proc.returncode, target, keys), (1, previous, None))
                self.assertIn(b"Check the network connection", proc.stdout)
                self.assertNotIn(b"pages_show_list permission", proc.stdout)
                self.assert_no_secrets(proc)

    def test_exchange_failure_keeps_session_error_free_of_tokens(self):
        proc, target, previous, _ = self.run_case("exchange-error")
        self.assertEqual((proc.returncode, target), (1, previous))
        self.assert_no_secrets(proc)
        self.assertIn(b"Fixture bearer only: True", proc.stdout)
        self.assertIn(b"Fixture session contains secret: False", proc.stdout)

    def test_caller_tls_policy_is_restored_after_exchange(self):
        for case, expected in (("success", 0), ("exchange-error", 1)):
            with self.subTest(case=case):
                proc, _, _, _ = self.run_case(case)
                self.assert_no_secrets(proc)
                self.assertEqual(proc.returncode, expected)
                self.assertIn(b"TLS policy restored: True", proc.stdout)

    def test_success_replaces_file_and_stores_only_page_secret(self):
        proc, target, _, staged_keys = self.run_case("success")
        self.assertEqual(proc.returncode, 0, (proc.stdout, proc.stderr))
        self.assert_no_secrets(proc)
        self.assertIn(b"fixture_account", proc.stdout)
        self.assertEqual(json.loads(target)["access_token"], "EAA_PAGE_TEST_FIXTURE")
        for names in (staged_keys, json.loads(target)):
            self.assertNotIn("user_access_token", names)
            self.assertNotIn("user_expires_at", names)

    def test_page_only_setup_verifies_linked_ig_account_in_real_cli(self):
        proc, target, _, _ = self.run_case("default")
        self.assert_no_secrets(proc)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn(b"fixture_account", proc.stdout)
        saved = json.loads(target)
        self.assertEqual(saved["ig_user_id"], "700")
        self.assertNotIn("user_access_token", saved)

    def test_missing_link_preserves_token_and_skips_verifier(self):
        proc, target, previous, staged_keys = self.run_case("missing-link")
        self.assert_no_secrets(proc)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(target, previous)
        self.assertIn(b"did not return a valid linked Instagram account", proc.stdout)
        self.assertIsNone(staged_keys)

    def test_child_stderr_never_reaches_either_stream_unmasked(self):
        proc, target, _, _ = self.run_case("verify-stderr")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(target)["access_token"], "EAA_PAGE_TEST_FIXTURE")
        self.assert_no_secrets(proc)

    def test_verifier_failures_show_specific_safe_recovery(self):
        for case, expected in (
            ("verify-network", b"Check the network connection"),
            ("verify-access", b"Check the Page and Instagram permissions"),
            ("verify-expired", b"Obtain a new long-lived user token"),
            ("verify-config", b"Check that the staged token file can be read"),
        ):
            with self.subTest(case=case):
                proc, target, previous, staged_keys = self.run_case(case)
                self.assertEqual((proc.returncode, target), (1, previous))
                self.assertIsNotNone(staged_keys)
                self.assert_no_secrets(proc)
                self.assertNotIn(b"private provider diagnostic", proc.stdout + proc.stderr)
                self.assertIn(expected, proc.stdout)

    def test_verification_failure_preserves_bytes_after_child_runs(self):
        proc, target, previous, staged_keys = self.run_case("verify-fail")
        self.assertEqual((proc.returncode, target), (1, previous))
        self.assertIsNotNone(staged_keys)
        self.assert_no_secrets(proc)

    def test_mismatched_linked_account_does_not_launch_verifier(self):
        proc, target, previous, staged_keys = self.run_case("mismatch")
        self.assertEqual((proc.returncode, target, staged_keys), (1, previous, None))
        self.assertIn(b"does not match the account linked", proc.stdout)
        self.assert_no_secrets(proc)


    def test_file_replace_1176_path_cannot_remove_both_files(self):
        proc, target, previous, staged_keys = self.run_case("replace-1176")
        self.assert_no_secrets(proc)
        self.assertIsNotNone(staged_keys)
        if proc.returncode:
            self.assertTrue(target == previous)
        else:
            self.assertTrue(json.loads(target)["ig_user_id"] == "700")

    def test_locked_destination_keeps_previous_file_and_cleans_stage(self):
        proc, target, previous, staged_keys = self.run_case("lock-replace")
        self.assert_no_secrets(proc)
        self.assertIsNotNone(staged_keys)
        self.assertEqual(proc.returncode, 1)
        self.assertTrue(target == previous)

    def test_replacement_preserves_destination_acl(self):
        proc, _, _, _ = self.run_case("private-acl")
        self.assert_no_secrets(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIn(b"Fixture ACL preserved: True", proc.stdout)

    def test_strict_mode_with_empty_error_history(self):
        proc, _, _, staged_keys = self.run_case("strict")
        self.assert_no_secrets(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIsNotNone(staged_keys)

    def test_first_install_creates_token_after_verification(self):
        proc, target, _, staged_keys = self.run_case("first-install")
        self.assert_no_secrets(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIsNotNone(staged_keys)
        self.assertTrue(json.loads(target)["ig_user_id"] == "700")


class TestManualSetupDocumentation(unittest.TestCase):
    def test_execution_policy_points_to_manual_setup(self):
        for filename, marker, instruction in (("README.md", "For manual setup", "follow the manual setup below"), ("README.ko.md", "수동으로 설정하려면", "아래 수동 설정 절차를 따릅니다")):
            with self.subTest(filename=filename):
                readme = (ROOT / filename).read_text(encoding="utf-8")
                example = readme.index(r".\set_token.ps1 -PageId 'YOUR_PAGE_ID'")
                manual = readme.index(marker, example)
                hint = readme[example:manual]
                def check(text):
                    for phrase in ("Get-ExecutionPolicy", "Restricted", instruction): self.assertIn(phrase, text)
                check(hint)
                with self.assertRaises(AssertionError): check(hint.replace(instruction, "STOP"))
                for phrase in ("access_token", "instagram_business_account.id", "token.json"): self.assertIn(phrase, readme[manual:])
