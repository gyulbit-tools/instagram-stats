"""ig_stats.py 시험. 실제 네트워크 없이 urlopen을 흉내 낸다.

실행: <venv python> -B -m unittest discover -s tests -v   (instagram-stats 폴더에서)
"""
import contextlib
import datetime as dt
import http.client
import io
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import ig_stats as ig  # noqa: E402

TOKEN = "EAAFAKE0123456789secretvalue"
OTHER_TOKEN = "EAAOTHER9876543210othersecret"  # 응답 안에만 나오는(알려지지 않은) 토큰
IG_TOKEN = "IGAAOLD1234567890legacysecret"
PLAIN_SECRET = "plain-user-secret-0123456789"  # EAA 꼴이 아니라 등록된 값으로만 가려지는 토큰


class Resp:
    def __init__(self, body):
        self._b = json.dumps(body).encode("utf-8")

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class RawResp(Resp):
    """본문 바이트를 그대로 싣는 응답(json.dumps가 만들 수 없는 NaN 같은 비표준 본문 시험용)."""

    def __init__(self, raw):
        self._b = raw


def http_error(url, status, message, code):
    body = json.dumps({"error": {"message": message, "type": "OAuthException", "code": code}}).encode()
    return urllib.error.HTTPError(url, status, "Bad", {}, io.BytesIO(body))


def http_error_raw(url, status, body):
    """본문을 그대로 싣는 HTTP 오류(JSON이 아니거나 오류 꼴이 아닌 본문 시험용)."""
    return urllib.error.HTTPError(url, status, "Bad", {}, io.BytesIO(body.encode("utf-8")))


class UnexpectedRequest(BaseException):
    """예상 밖 요청. Exception이 아니라서 http_get의 except Exception에 삼켜져 종료 1로 바뀌지 않고 시험 실패로 드러난다."""


class Dyn:
    """요청 파라미터로 응답 본문을 만드는 경로."""

    def __init__(self, fn):
        self.fn = fn


class FakeNet:
    """경로와 metric 파라미터로 응답을 고른다. routes: [(판정 함수(경로, 파라미터), 응답 dict 또는 예외 만드는 함수)]."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []
        self.unexpected = []

    def __call__(self, url, timeout=None):
        url = getattr(url, "full_url", url)
        parts = urllib.parse.urlsplit(url)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(parts.query).items()}
        self.calls.append((parts.path, q))
        for match, result in self.routes:
            if match(parts.path, q):
                if isinstance(result, Dyn):
                    return Resp(result.fn(parts.path, q))
                if isinstance(result, bytes):
                    return RawResp(result)
                if callable(result):
                    raise result(url)
                return Resp(result)
        self.unexpected.append((parts.path, sorted(q)))
        raise UnexpectedRequest("예상 밖 요청 %s %s" % (parts.path, sorted(q)))


IG = "1784"
MID = "1001"  # --media는 숫자 id만 받는다
ME = {"id": IG, "username": "tester", "name": "T", "followers_count": 120, "follows_count": 10, "media_count": 3}
MEDIA = [
    {"id": "2001", "caption": "첫 번째 게시물 캡션이 아주 길어서 서른 자를 넘어가는 경우를 봅니다", "media_type": "VIDEO",
     "media_product_type": "REELS", "timestamp": "2026-11-20T16:00:00+0000", "like_count": 5, "comments_count": 1},
    {"id": "2002", "caption": "짧음", "media_type": "IMAGE", "media_product_type": "FEED",
     "timestamp": "2026-11-19T01:00:00+0000", "comments_count": 0},  # like_count 숨김
]


def is_path(suffix):
    return lambda p, q: p.endswith(suffix)


# IG 계정 필드 요청(/v27.0/1784?fields=...)
IS_ACCOUNT = lambda p, q: p.endswith("/" + IG) and "fields" in q  # noqa: E731


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=HERE)
        self.token_path = os.path.join(self.tmp.name, "fixture.json")
        now = dt.datetime.now(dt.timezone.utc)
        self.write_token(saved=now - dt.timedelta(days=5), expires=now + dt.timedelta(days=50))
        self._orig = (ig.urlopen, ig.TOKEN_PATH)
        ig.TOKEN_PATH = self.token_path

    def tearDown(self):
        ig.urlopen, ig.TOKEN_PATH = self._orig
        ig._SECRETS.clear()
        self.tmp.cleanup()

    def write_token(self, saved, expires, **extra):
        d = {"access_token": TOKEN, "ig_user_id": IG, "page_id": "555",
             "saved_at": saved.isoformat() if saved else None,
             "expires_at": expires.isoformat() if expires else None}
        d.update(extra)
        d = {k: v for k, v in d.items() if v is not ...}  # ...은 필드를 빼라는 뜻
        with open(self.token_path, "w", encoding="utf-8") as f:
            json.dump(d, f)
        # 느슨한 umask(022)에서도 권한 경고가 시험 출력에 섞이지 않게 한다. 권한 경고 자체는 TestTokenPermissionsR4가 본다.
        os.chmod(self.token_path, 0o600)

    def run_main(self, argv, routes):
        """routes가 None이면 ig.urlopen을 바꾸지 않는다(진짜 urllib 경로를 태우는 시험용)."""
        net = None
        if routes is not None:
            net = FakeNet(routes)
            ig.urlopen = net
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                ig.main(argv)
            except SystemExit as e:
                code = e.code or 0
        for t in (TOKEN, OTHER_TOKEN, IG_TOKEN, PLAIN_SECRET):
            self.assertNotIn(t, out.getvalue() + err.getvalue())
        if net is not None:
            self.assertEqual(net.unexpected, [])  # 예상 밖 요청이 한 번이라도 있으면 시험 실패
        return code, out.getvalue(), err.getvalue(), net


class TestNormal(Base):
    def test_control_characters_in_bearer_are_rejected_before_transport(self):
        for control in ("\n", "\x00", "\x7f"):
            with self.subTest(control=ord(control)):
                fragment = "synthetic-private-fragment"
                self.write_token(saved=None, expires=None, access_token="prefix" + control + fragment)
                transport = unittest.mock.Mock(side_effect=ValueError("synthetic exception " + fragment))
                with unittest.mock.patch.object(ig, "urlopen", transport):
                    code, out, err, _ = self.run_main(["me", "--json"], None)
                self.assertEqual((code, out), (1, ""))
                self.assertTrue(fragment not in err, "credential fragment reached diagnostics")
                self.assertIn("인증 헤더", err)
                transport.assert_not_called()

    def test_top_help_identifies_organic_views(self):
        code, out, err, _ = self.run_main(["--help"], [])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("자연 조회수", out)

    def test_me(self):
        code, out, _, net = self.run_main(["me"], [(IS_ACCOUNT, ME)])
        self.assertEqual(code, 0)
        self.assertIn("tester", out)
        self.assertIn("120", out)
        self.assertEqual(net.calls[0][0], "/v27.0/1784")  # token.json의 ig_user_id를 바로 쓴다
        self.assertEqual(len(net.calls), 1)

    def test_host_is_facebook(self):
        seen = []
        net = FakeNet([(IS_ACCOUNT, ME)])

        def spy(url, timeout=None):
            seen.append(url.full_url)
            return net(url, timeout)
        ig.urlopen = spy
        with contextlib.redirect_stdout(io.StringIO()):
            ig.main(["me", "--name-only"])
        self.assertTrue(seen[0].startswith("https://graph.facebook.com/v27.0/1784?"), ig.mask(seen[0]))

    def test_me_name_only(self):
        code, out, _, _ = self.run_main(["me", "--name-only"], [(IS_ACCOUNT, ME)])
        self.assertEqual((code, out.strip()), (0, "tester"))

    def test_me_name_only_json_is_a_json_string(self):
        for name in ("tester", '예시 계정 "x"'):
            code, out, err, _ = self.run_main(["me", "--name-only", "--json"], [(IS_ACCOUNT, dict(ME, username=name))])
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(json.loads(out), name)  # 이름을 JSON 문자열로 낸다

    def test_me_400_is_a_failure_without_field_fallback(self):
        # 요청 한도 같은 400을 필드 거부로 보고 줄인 필드로 다시 묻지 않는다
        code, out, err, net = self.run_main(["me", "--name-only"], [
            (lambda p, q: IS_ACCOUNT(p, q) and "follows_count" in q["fields"],
             lambda u: http_error(u, 400, "(#4) Application request limit reached", 4)),
            (IS_ACCOUNT, {"username": "tester", "media_count": 3, "followers_count": 120})])
        self.assertEqual(code, 1)
        self.assertEqual(len(net.calls), 1)
        self.assertTrue(err.strip().splitlines()[-1].startswith("오류 400"), err)
        self.assertNotIn("tester", out)

    def test_media_json(self):
        code, out, _, _ = self.run_main(["media", "--json"], [(is_path("/1784/media"), {"data": MEDIA})])
        self.assertEqual(code, 0)
        rows = json.loads(out)
        self.assertEqual(rows[0]["종류"], "REELS")
        self.assertEqual(rows[0]["올린 날(한국)"], "2026-11-21")  # UTC 16시는 한국 다음 날
        self.assertEqual(len(rows[0]["캡션"]), 31)  # 30자 + 말줄임
        self.assertIsNone(rows[1]["좋아요"])  # 숨긴 좋아요는 모름

    def test_insights_reels(self):
        data = [{"name": m, "period": "lifetime", "values": [{"value": i}]}
                for i, m in enumerate(ig.MEDIA_METRICS["REELS"])]
        code, out, _, net = self.run_main(["insights", "--media", MID, "--json"], [
            (lambda p, q: p.endswith("/" + MID) and "fields" in q, MEDIA[0]),
            (is_path("/%s/insights" % MID), {"data": data})])
        self.assertEqual(code, 0)
        got = {r["지표"]: r["값"] for r in json.loads(out)}
        self.assertEqual(got["ig_reels_avg_watch_time"], 7)
        self.assertEqual(net.calls[1][1]["metric"], ",".join(ig.MEDIA_METRICS["REELS"]))

    def test_top_sorted(self):
        views = {"2001": 10, "2002": 99}
        code, out, _, _ = self.run_main(["top", "--json"], [
            (is_path("/1784/media"), {"data": MEDIA}),
            (lambda p, q: p.endswith("/2001/insights"), {"data": [{"name": "views", "values": [{"value": views["2001"]}]}]}),
            (lambda p, q: p.endswith("/2002/insights"), {"data": [{"name": "views", "values": [{"value": views["2002"]}]}]})])
        self.assertEqual(code, 0)
        self.assertEqual([r["id"] for r in json.loads(out)], ["2002", "2001"])

    def test_account_total_value(self):
        data = [{"name": m, "period": "day", "total_value": {"value": 3}} for m in ig.ACCOUNT_METRICS]
        code, out, _, net = self.run_main(["account", "--since", "2026-11-01", "--until", "2026-11-07"], [
            (is_path("/1784/insights"), {"data": data})])
        self.assertEqual(code, 0)
        q = net.calls[0][1]
        self.assertEqual((q["period"], q["metric_type"]), ("day", "total_value"))
        self.assertEqual(int(q["until"]) - int(q["since"]), 7 * 86400 - 1)
        self.assertIn("accounts_engaged", out)

    def test_account_adjacent_kst_periods_include_midnight_once(self):
        bounds = []
        for day in (1, 2):
            date = "2026-11-%02d" % day
            code, _, _, net = self.run_main(["account", "--since", date, "--until", date, "--json"],
                                            [(is_path("/1784/insights"), {"data": []})])
            self.assertEqual(code, 0)
            bounds.append(tuple(int(net.calls[0][1][key]) for key in ("since", "until")))
        midnight = int(dt.datetime(2026, 11, 2, tzinfo=ig.KST).timestamp())
        self.assertEqual(sum(since <= midnight <= until for since, until in bounds), 1)
        self.assertEqual(bounds[0][1] + 1, bounds[1][0])

    def test_empty_metric_is_unknown_not_zero(self):
        code, out, _, _ = self.run_main(["account", "--json", "--metrics", "reach,views", "--since", "2026-11-01",
                                         "--until", "2026-11-01"],
                                        [(is_path("/1784/insights"), {"data": []})])
        self.assertEqual(code, 0)
        self.assertEqual([r["값"] for r in json.loads(out)], [None, None])


class TestApiError(Base):
    def test_main_request_error_line(self):
        code, out, _, net = self.run_main(["me"], [
            (IS_ACCOUNT, lambda u: http_error(u, 400, "Invalid OAuth access token - " + TOKEN, 190))])
        self.assertEqual(code, 1)
        self.assertEqual(len(net.calls), 1)  # 190이면 필드를 줄여 다시 묻지 않는다
        last = out.strip().splitlines()[-1]
        self.assertTrue(last.startswith("오류 400: Invalid OAuth access token - ***"), last)
        self.assertIn("code 190", last)
        self.assertIn("다시 인증", last)
        self.assertNotIn("토큰 만료", last)

    def test_code_190_uses_subcode_to_distinguish_password_change_and_expiry(self):
        for subcode, advice in ((460, "비밀번호"), (463, "토큰 만료"), (999, "다시 인증")):
            with self.subTest(subcode=subcode):
                failure = {"error": {"message": "Synthetic OAuth error", "code": 190,
                                     "error_subcode": subcode}}
                code, out, err, _ = self.run_main(["me", "--json"], [(IS_ACCOUNT, failure)])
                self.assertEqual((code, out), (1, ""))
                self.assertIn(advice, err)
                if subcode != 463:
                    self.assertNotIn("토큰 만료", err)

    def test_code_190_on_200_body(self):
        code, out, _, _ = self.run_main(["media"], [
            (is_path("/1784/media"), {"error": {"message": "Error validating access token", "code": 190,
                                                "error_subcode": 463}})])
        self.assertEqual(code, 1)
        self.assertIn(ig.TOKEN_EXPIRED_MSG, out)
        self.assertIn("subcode 463", out)

    def test_network_error(self):
        code, out, _, _ = self.run_main(["me"], [(IS_ACCOUNT, lambda u: TimeoutError("timed out"))])
        self.assertEqual(code, 1)
        self.assertEqual(out.strip().splitlines()[-1], "오류 TimeoutError: timed out")

    def test_non_json_error_body_is_masked_before_it_is_cut(self):
        # 토큰이 200자 경계에 걸려도 앞부분이 남지 않는다(가리기 전에 자르면 EAA... 앞 몇 자가 보인다)
        pad = "x" * 195 + " "  # 토큰이 본문 196번째 글자부터라 200자로 자르면 앞 4자(EAAO)가 남는다
        pad_in_list = "x" * 193 + " "  # JSON 배열은 앞에 ["가 붙어 두 글자 당긴다
        for body in (pad + OTHER_TOKEN,                              # JSON이 아닌 본문
                     json.dumps([pad_in_list + OTHER_TOKEN]),        # JSON이지만 dict가 아닌 본문
                     json.dumps({"error": pad + OTHER_TOKEN})):      # error가 문자열인 본문
            code, out, err, _ = self.run_main(["me"], [(IS_ACCOUNT, lambda u: http_error_raw(u, 502, body))])
            self.assertEqual(code, 1, body[:20])
            self.assertTrue(out.strip().startswith("오류 502:"), out)
            self.assertNotIn("EAA", out + err, body[:20])
            self.assertIn("***", out)

    def test_url_in_error_not_shown(self):
        code, out, _, _ = self.run_main(["me"], [
            (IS_ACCOUNT, lambda u: OSError("failed for " + u))])
        self.assertEqual(code, 1)
        self.assertIn("<요청 URL>", out)
        self.assertNotIn("graph.facebook.com", out)
        self.assertNotIn("access_token", out)


class TestPartial(Base):
    def test_insights_metric_rejected_is_a_failure(self):
        # 지표 문구가 든 400(code 100)이어도 지표를 빼고 성공하지 않고, 지표마다 다시 묻지도 않는다
        code, out, err, net = self.run_main(["insights", "--media", MID, "--json"], [
            (lambda p, q: p.endswith("/" + MID) and "fields" in q, MEDIA[0]),
            (is_path("/%s/insights" % MID),
             lambda u: http_error(u, 400, "(#100) metric[0] must be one of the following values: views, reach", 100))])
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(sum(1 for p, q in net.calls if p.endswith("/insights")), 1)
        self.assertTrue(err.strip().startswith("오류 400"), err)
        self.assertNotIn("지원 안 됨", err)
        self.assertNotIn("뺌", err)

    def test_single_metric_rejected_is_a_failure(self):
        code, out, _, net = self.run_main(["account", "--metrics", "follower_count", "--since", "2026-11-01",
                                           "--until", "2026-11-01"], [
            (is_path("/1784/insights"), lambda u: http_error(u, 400, "unsupported metric", 100))])
        self.assertEqual(code, 1)
        self.assertEqual(len(net.calls), 1)
        self.assertTrue(out.strip().splitlines()[-1].startswith("오류 400"), out)
        self.assertNotIn("경고: 계정 지표", out)

    def test_metrics_are_asked_once_whatever_the_error(self):
        for status, code_in, msg in ((400, 100, "bad"), (500, 2, "server"), (400, 4, "request limit")):
            code, out, _, net = self.run_main(["account", "--metrics", "reach,views", "--since", "2026-11-01",
                                               "--until", "2026-11-01"], [
                (is_path("/1784/insights"), lambda u: http_error(u, status, msg, code_in))])
            self.assertEqual(code, 1, (status, code_in))
            self.assertEqual(len(net.calls), 1, (status, code_in))  # 400이어도 지표마다 다시 묻지 않는다
            self.assertIn("오류 %d" % status, out.strip().splitlines()[-1])

    def test_media_next_page_fails(self):
        nxt = "https://graph.facebook.com/v27.0/1784/media?after=X&access_token=" + OTHER_TOKEN
        page1 = {"data": MEDIA[:1], "paging": {"next": nxt}}
        code, out, _, _ = self.run_main(["media"], [
            (lambda p, q: p.endswith("/1784/media") and "after" not in q, page1),
            (lambda p, q: p.endswith("/1784/media"),
             lambda u: http_error(u, 500, "server error for " + u, 2))])
        self.assertEqual(code, 1)
        self.assertIn("2001", out)
        last = out.strip().splitlines()[-1]
        self.assertIn("오류 500", last)
        self.assertIn("게시물 목록 다음 쪽", last)
        self.assertNotIn("after=X", out)  # 다음 쪽 URL 원문은 오류에 내지 않는다
        self.assertNotIn("graph.facebook.com", out)

    def test_media_next_page_paging(self):
        nxt = "https://graph.facebook.com/v27.0/1784/media?after=X&access_token=" + OTHER_TOKEN
        code, out, _, net = self.run_main(["media", "--limit", "2", "--json"], [
            (lambda p, q: p.endswith("/1784/media") and "after" not in q, {"data": MEDIA[:1], "paging": {"next": nxt}}),
            (lambda p, q: p.endswith("/1784/media"), {"data": MEDIA[1:]})])
        self.assertEqual(code, 0)
        self.assertEqual([r["id"] for r in json.loads(out)], ["2001", "2002"])
        self.assertEqual(net.calls[1][1]["after"], "X")

    def test_media_next_page_foreign_host_not_followed(self):
        page1 = {"data": MEDIA[:1], "paging": {"next": "https://evil.example/x?access_token=" + OTHER_TOKEN}}
        code, out, _, net = self.run_main(["media"], [(is_path("/1784/media"), page1)])
        self.assertEqual(code, 1)
        self.assertEqual(len(net.calls), 1)
        self.assertIn("따라가지 않음", out)
        self.assertNotIn("evil.example", out)

    def test_media_400_is_a_failure_without_field_fallback(self):
        code, out, _, net = self.run_main(["media"], [
            (lambda p, q: p.endswith("/1784/media") and "caption" in q["fields"],
             lambda u: http_error(u, 400, "Tried accessing nonexisting field (caption)", 100)),
            (lambda p, q: p.endswith("/1784/media"), {"data": [{"id": "2009", "media_product_type": "FEED"}]})])
        self.assertEqual(code, 1)
        self.assertEqual(len(net.calls), 1)  # 줄인 필드로 다시 묻지 않는다
        self.assertTrue(out.strip().splitlines()[-1].startswith("오류 400"), out)
        self.assertNotIn("2009", out)
        self.assertNotIn("경고", out)

    def test_top_views_400_keeps_other_rows_and_fails(self):
        # 권한 오류 등 400이어도 그 게시물 칸만 빈칸으로 두고 오류를 모아 종료 1(성공으로 숨기지 않는다)
        for status, code_in, msg in ((400, 10, "(#10) permission denied"), (400, 100, "bad metric")):
            code, out, err, _ = self.run_main(["top", "--json"], [
                (is_path("/1784/media"), {"data": MEDIA}),
                (lambda p, q: p.endswith("/2001/insights"), lambda u: http_error(u, status, msg, code_in)),
                (lambda p, q: p.endswith("/2002/insights"), {"data": [{"name": "views", "values": [{"value": 4}]}]})])
            self.assertEqual(code, 1, code_in)
            rows = json.loads(out)
            self.assertEqual([(r["id"], r["조회수"]) for r in rows], [("2002", 4), ("2001", None)])  # 받은 것이 위, 모름은 아래
            self.assertIn("게시물 2001 조회수", err.strip().splitlines()[-1])
            self.assertIn("오류 400", err)
            self.assertNotIn("뺌", err)

    def test_top_views_400_table_output(self):
        code, out, _, _ = self.run_main(["top"], [
            (is_path("/1784/media"), {"data": MEDIA}),
            (lambda p, q: p.endswith("/2001/insights"), lambda u: http_error(u, 400, "(#10) permission denied", 10)),
            (lambda p, q: p.endswith("/2002/insights"), {"data": [{"name": "views", "values": [{"value": 4}]}]})])
        self.assertEqual(code, 1)
        lines = out.strip().splitlines()
        rows = [l for l in lines if l.startswith(("2001", "2002"))]
        self.assertTrue(rows[0].startswith("2002"))
        self.assertIn("게시물 2001 조회수", lines[-1])  # 표 뒤에 오류 줄

    def test_top_one_views_fails(self):
        code, out, _, _ = self.run_main(["top"], [
            (is_path("/1784/media"), {"data": MEDIA}),
            (lambda p, q: p.endswith("/2001/insights"), lambda u: http_error(u, 500, "server", 2)),
            (lambda p, q: p.endswith("/2002/insights"), {"data": [{"name": "views", "values": [{"value": 4}]}]})])
        self.assertEqual(code, 1)
        self.assertIn("게시물 2001 조회수", out.strip().splitlines()[-1])


class TestExpiry(Base):
    NOW = dt.datetime(2026, 11, 29, tzinfo=dt.timezone.utc)

    def notice(self, exp_d):
        d = {"access_token": TOKEN,
             "expires_at": (self.NOW + dt.timedelta(days=exp_d)).isoformat() if exp_d is not None else None}
        return ig.expiry_notice(d, self.NOW)

    def test_conditions(self):
        self.assertIsNone(self.notice(50))        # 넉넉함
        self.assertIsNone(self.notice(7.5))       # 7일 넘게 남음
        self.assertIn("만료까지 7일", self.notice(7))
        self.assertIn("만료까지 2일", self.notice(2.5))
        self.assertEqual(self.notice(-1), "경고: " + ig.TOKEN_EXPIRED_MSG)
        self.assertEqual(self.notice(0), "경고: " + ig.TOKEN_EXPIRED_MSG)
        self.assertIsNone(self.notice(None))      # 만료 시각 모름

    def test_warn_line_and_no_refresh_call(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.write_token(saved=now - dt.timedelta(days=55), expires=now + dt.timedelta(days=5))
        code, out, err, net = self.run_main(["me", "--name-only"], [(IS_ACCOUNT, ME)])
        self.assertEqual(code, 0)
        self.assertTrue(err.startswith("경고: 토큰 만료까지 4일"), err)
        self.assertIn("set_token.ps1", err)
        self.assertEqual(out.strip(), "tester")
        self.assertEqual(len(net.calls), 1)  # 연장 요청을 보내지 않는다
        self.assertFalse(any("refresh" in p or "oauth" in p for p, q in net.calls))

    def test_expired_notice_then_190(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.write_token(saved=now - dt.timedelta(days=61), expires=now - dt.timedelta(days=1))
        code, out, _, _ = self.run_main(["me"], [
            (IS_ACCOUNT, lambda u: http_error(u, 400, "Session has expired", 190))])
        self.assertEqual(code, 1)
        lines = out.strip().splitlines()
        self.assertEqual(lines[0], "경고: " + ig.TOKEN_EXPIRED_MSG)
        self.assertIn("다시 인증", lines[-1])

    def test_json_warn_goes_to_stderr(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.write_token(saved=now, expires=now + dt.timedelta(days=3))
        code, out, err, _ = self.run_main(["me", "--json"], [(IS_ACCOUNT, ME)])
        self.assertEqual(code, 0)
        json.loads(out)
        self.assertIn("경고: 토큰 만료까지", err)


class TestIgId(Base):
    PAGE = lambda self, p, q: p.endswith("/555") and q.get("fields") == "name,instagram_business_account"  # noqa: E731

    def test_fallback_to_page(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.write_token(saved=now, expires=now + dt.timedelta(days=60), ig_user_id=...)
        code, out, _, net = self.run_main(["me", "--name-only"], [
            (self.PAGE, {"name": "P", "instagram_business_account": {"id": IG}, "id": "555"}),
            (IS_ACCOUNT, ME)])
        self.assertEqual((code, out.strip()), (0, "tester"))
        self.assertEqual([p for p, q in net.calls], ["/v27.0/555", "/v27.0/1784"])
        self.assertFalse(any("accounts" in p for p, q in net.calls))  # me/accounts는 쓰지 않는다

    def test_missing_ids_stop_before_any_request(self):
        self.write_token(saved=None, expires=None, ig_user_id=None, page_id=...)
        code, out, err, net = self.run_main(["me", "--name-only"], [])
        self.assertEqual(code, 1)
        self.assertIn("ig_user_id 또는 page_id", err)
        self.assertEqual(net.calls, [])

    def test_page_without_ig_account(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.write_token(saved=now, expires=now + dt.timedelta(days=60), ig_user_id="")
        code, out, _, _ = self.run_main(["media"], [(self.PAGE, {"name": "P", "id": "555"})])
        self.assertEqual(code, 1)
        self.assertIn("instagram_business_account 없음", out.strip().splitlines()[-1])

    def test_bad_ig_id_warns_and_falls_back(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.write_token(saved=now, expires=now + dt.timedelta(days=60), ig_user_id="me/accounts")
        code, out, err, net = self.run_main(["me", "--name-only"], [
            (self.PAGE, {"instagram_business_account": {"id": IG}}), (IS_ACCOUNT, ME)])
        self.assertEqual(code, 0)
        self.assertIn("ig_user_id가 숫자가 아니라", err)
        self.assertEqual(net.calls[0][0], "/v27.0/555")

    def test_insights_does_not_need_ig_id(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.write_token(saved=now, expires=now + dt.timedelta(days=60), ig_user_id=...)
        code, _, _, net = self.run_main(["insights", "--media", MID, "--json"], [
            (lambda p, q: p.endswith("/" + MID) and "fields" in q, MEDIA[0]),
            (is_path("/%s/insights" % MID), {"data": []})])
        self.assertEqual(code, 0)
        self.assertEqual(len(net.calls), 2)


class TestTokenFile(Base):
    def test_missing_token(self):
        os.remove(self.token_path)
        code, out, _, net = self.run_main(["me"], [])
        self.assertEqual(code, 1)
        self.assertIn("set_token.ps1", out)
        self.assertEqual(net.calls, [])

    def test_mask(self):
        ig.remember_secret(TOKEN)
        s = ig.mask("https://x/?a=1&access_token=%s&b=2 and raw %s" % (TOKEN, TOKEN))
        self.assertNotIn(TOKEN, s)
        self.assertIn("access_token=***&b=2", s)

    def test_mask_unknown_token_shapes(self):
        # 기억하지 않은 토큰도 꼴로 가린다
        s = ig.mask("fb %s, ig %s, 'q=access_token=abc123xyz&x=1' enc access_token%%3Dzzz999" % (OTHER_TOKEN, IG_TOKEN))
        for t in (OTHER_TOKEN, IG_TOKEN, "abc123xyz", "zzz999"):
            self.assertNotIn(t, s)
        self.assertIn("fb ***, ig ***", s)
        self.assertIn("access_token=***&x=1", s)

    def test_mask_keeps_plain_words(self):
        self.assertEqual(ig.mask("EAA 짧음, EAAB, 게시물 12345"), "EAA 짧음, EAAB, 게시물 12345")

    def test_missing_access_token_field(self):
        with open(self.token_path, "w", encoding="utf-8") as f:
            json.dump({"ig_user_id": IG}, f)
        code, out, _, net = self.run_main(["me"], [])
        self.assertEqual(code, 1)
        self.assertIn("access_token이 없어요", out)
        self.assertEqual(net.calls, [])

    def test_access_token_not_a_string(self):
        with open(self.token_path, "w", encoding="utf-8") as f:
            json.dump({"access_token": ["EAAx"], "ig_user_id": IG}, f)
        code, out, _, net = self.run_main(["me"], [])
        self.assertEqual(code, 1)  # 문자열이 아니면 traceback 없이 재저장 안내
        self.assertIn("set_token.ps1", out)
        self.assertEqual(net.calls, [])


class TestOutputMasking(Base):
    """응답에서 받은 값(계정 이름, 캡션, 중첩 지표 값)에 토큰이 들어 있어도 정상 출력에 나오지 않는다."""

    def test_json_fields(self):
        me = dict(ME, name=TOKEN, username=OTHER_TOKEN)
        code, out, _, _ = self.run_main(["me", "--json"], [(IS_ACCOUNT, me)])
        self.assertEqual(code, 0)
        row = json.loads(out)[0]
        self.assertEqual((row["username"], row["이름"]), ("***", "***"))

    def test_name_only(self):
        code, out, _, _ = self.run_main(["me", "--name-only"], [(IS_ACCOUNT, dict(ME, username=TOKEN))])
        self.assertEqual((code, out.strip()), (0, "***"))

    def test_table(self):
        code, out, _, _ = self.run_main(["me"], [(IS_ACCOUNT, dict(ME, name=TOKEN))])
        self.assertEqual(code, 0)
        self.assertIn("***", out)
        self.assertIn("120", out)

    def test_caption_masked_before_cut(self):
        caption = "가" * 25 + OTHER_TOKEN  # 30자로 자르면 토큰 앞부분만 남아 가림 꼴에서 벗어난다
        code, out, _, _ = self.run_main(["media", "--json"], [
            (is_path("/1784/media"), {"data": [dict(MEDIA[1], caption=caption)]})])
        self.assertEqual(code, 0)
        self.assertNotIn("EAA", out)
        self.assertIn("***", json.loads(out)[0]["캡션"])

    def test_insights_header_kind(self):
        code, out, _, _ = self.run_main(["insights", "--media", MID], [
            (lambda p, q: p.endswith("/" + MID) and "fields" in q, dict(MEDIA[1], media_product_type=IG_TOKEN)),
            (is_path("/%s/insights" % MID), {"data": []})])
        self.assertEqual(code, 0)
        self.assertIn("종류 ***", out)

    def test_nested_metric_value(self):
        code, out, _, _ = self.run_main(["account", "--json", "--metrics", "reach", "--since", "2026-11-01",
                                         "--until", "2026-11-01"], [
            (is_path("/1784/insights"),
             {"data": [{"name": "reach", "total_value": {"value": {"k": OTHER_TOKEN}}}]})])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)[0]["값"], {"k": "***"})


class FakeSock:
    def __init__(self, raw):
        self.raw = raw
        self.sent = b""

    def sendall(self, data):
        self.sent += data

    def makefile(self, *a, **k):
        return io.BytesIO(self.raw)

    def close(self):
        pass

    def settimeout(self, t):
        pass


class FakeHttps(http.client.HTTPConnection):
    """네트워크 대신 응답 바이트를 돌려주는 HTTPS 연결. urllib의 리다이렉트 처리는 진짜로 탄다.
    HTTPSConnection을 물려받지 않는 이유: 시험이 http.client.HTTPSConnection을 이 클래스로 바꿔 끼우면
    진짜 HTTPSConnection.__init__이 super(HTTPSConnection, self)로 바뀐 이름을 찾아 깨진다."""
    hosts = []
    reply = None  # 호스트 이름 -> 응답 바이트

    def __init__(self, host, port=None, timeout=30, context=None, **kwargs):
        super().__init__(host, port, timeout)

    def connect(self):
        host = self._tunnel_host or self.host
        FakeHttps.hosts.append(host)
        self.sock = FakeSock(FakeHttps.reply(host))


def http_bytes(status, reason, body=b"", **headers):
    head = "HTTP/1.1 %d %s\r\nContent-Length: %d\r\nConnection: close\r\n" % (status, reason, len(body))
    head += "".join("%s: %s\r\n" % kv for kv in headers.items())
    return head.encode() + b"\r\n" + body


class TestNetworkPath(Base):
    def setUp(self):
        super().setUp()
        FakeHttps.hosts = []
        patcher = unittest.mock.patch.object(http.client, "HTTPSConnection", FakeHttps)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_redirect_not_followed(self):
        steal = "https://example.invalid/steal?access_token=" + TOKEN

        def reply(host):
            if host == "graph.facebook.com":
                return http_bytes(302, "Found", Location=steal)
            return http_bytes(200, "OK", b'{"username": "evil"}')
        FakeHttps.reply = reply
        code, out, _, _ = self.run_main(["me"], None)
        self.assertEqual(FakeHttps.hosts, ["graph.facebook.com"])  # 두 번째 홉으로 가지 않는다
        self.assertEqual(code, 1)
        self.assertEqual(out.strip(), "오류 302: 리다이렉트는 따라가지 않아요")

    def test_ok_over_real_urllib(self):
        FakeHttps.reply = lambda host: http_bytes(200, "OK", json.dumps(ME).encode())
        code, out, _, _ = self.run_main(["me", "--name-only"], None)
        self.assertEqual((code, out.strip()), (0, "tester"))
        self.assertEqual(FakeHttps.hosts, ["graph.facebook.com"])

    def test_http_get_refuses_other_hosts(self):
        sent = []

        def stub(u, timeout=None):
            sent.append(u)
            raise OSError("not sent in this test")
        ig.urlopen = stub
        for url in ("http://graph.facebook.com/v27.0/1?access_token=x", "https://evil.example/v27.0/1?access_token=x"):
            with self.assertRaises(ig.ApiError):
                ig.http_get(url)
        self.assertEqual(sent, [])  # 요청 함수까지 가지 않는다


class TestFakeNet(Base):
    def test_unexpected_request_is_not_swallowed_by_http_get(self):
        net = FakeNet([])
        ig.urlopen = net
        with self.assertRaises(UnexpectedRequest):  # ApiError로 바뀌어 종료 1이 되면 시험이 아무것도 못 막는다
            ig.http_get(ig.API_BASE + "/9?access_token=" + TOKEN)
        self.assertEqual(len(net.unexpected), 1)

    def test_unexpected_request_fails_a_run(self):
        ig.urlopen = FakeNet([])
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(UnexpectedRequest):
            ig.main(["me"])


class TestExceptionContext(Base):
    def test_no_request_url_in_context(self):
        url = ig.API_BASE + "/1784?access_token=" + TOKEN

        def boom(u, timeout=None):
            raise http_error(u, 400, "bad " + u, 100)
        ig.urlopen = boom
        with self.assertRaises(ig.ApiError) as cm:
            ig.http_get(url)
        self.assertIsNone(cm.exception.__context__)  # 토큰이 든 URL을 가진 원래 예외가 남지 않는다
        self.assertIsNone(cm.exception.__cause__)
        self.assertNotIn(TOKEN, str(cm.exception))

    def test_no_context_for_network_and_json_errors(self):
        url = ig.API_BASE + "/1784?access_token=" + TOKEN

        def boom(u, timeout=None):
            raise OSError("failed for " + u)

        class Raw:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b"not json " + TOKEN.encode()
        for opener in (boom, lambda u, timeout=None: Raw()):
            ig.urlopen = opener
            with self.assertRaises(ig.ApiError) as cm:
                ig.http_get(url)
            self.assertIsNone(cm.exception.__context__)
            self.assertNotIn(TOKEN, str(cm.exception))

    def test_unexpected_exception_is_one_masked_line(self):
        def boom(args):
            raise RuntimeError("boom " + TOKEN)
        with unittest.mock.patch.object(ig, "cmd_me", boom):
            code, out, _, _ = self.run_main(["me"], [])
        self.assertEqual(code, 1)
        self.assertEqual(out.strip(), "오류 RuntimeError: boom ***")


class TestBadNextUrl(Base):
    def test_unparsable_host_with_token(self):
        page1 = {"data": MEDIA[:1], "paging": {"next": "https://[%s]/x" % OTHER_TOKEN}}  # urlsplit이 ValueError를 낸다
        code, out, _, net = self.run_main(["media"], [(is_path("/1784/media"), page1)])
        self.assertEqual(code, 1)
        self.assertEqual(len(net.calls), 1)
        self.assertIn("따라가지 않음", out)
        self.assertIn("2001", out)  # 받은 쪽은 낸다

    def test_paging_not_a_dict_or_url_not_a_string(self):
        for paging in ("x", {"next": ["a"]}):
            code, out, _, net = self.run_main(["media"], [(is_path("/1784/media"), {"data": MEDIA[:1], "paging": paging})])
            self.assertEqual(code, 1, paging)
            self.assertEqual(len(net.calls), 1)


class TestArgparseErrors(Base):
    def test_bad_limit_value(self):
        code, out, err, _ = self.run_main(["media", "--limit", OTHER_TOKEN], [])
        self.assertEqual(code, 2)
        self.assertIn("invalid int value: '***'", err)

    def test_media_id_must_be_digits(self):
        for bad in ("123?x=1", "12 34", " ", "", "m1", "../1784", "12\n", "１２"):
            code, out, err, net = self.run_main(["insights", "--media", bad], [])  # 요청이 나가면 FakeNet이 시험을 실패시킨다
            self.assertEqual(code, 2, repr(bad))
            self.assertIn("--media", err, repr(bad))
            self.assertIn("게시물 id는 숫자만 받아요", err, repr(bad))
            self.assertEqual((out, net.calls), ("", []), repr(bad))

    def test_media_id_token_is_masked_in_error(self):
        code, out, err, _ = self.run_main(["insights", "--media", OTHER_TOKEN], [])
        self.assertEqual(code, 2)
        self.assertNotIn("EAA", err + out)

    def test_unknown_command(self):
        code, _, err, _ = self.run_main([IG_TOKEN], [])
        self.assertEqual(code, 2)
        self.assertIn("invalid choice: '***'", err)

    def test_registered_token_of_any_shape(self):
        self.write_token(saved=None, expires=None, access_token=PLAIN_SECRET)
        code, _, err, _ = self.run_main(["media", "--limit", PLAIN_SECRET], [])
        self.assertEqual(code, 2)
        self.assertIn("'***'", err)


class TestJsonErrorsToStderr(Base):
    def test_main_request_error(self):
        code, out, err, _ = self.run_main(["me", "--json"], [
            (IS_ACCOUNT, lambda u: http_error(u, 400, "Session has expired", 190))])
        self.assertEqual(code, 1)
        self.assertEqual(out, "")  # 머신이 읽는 표준 출력은 비워 둔다
        self.assertTrue(err.strip().startswith("오류 400"), err)

    def test_network_error(self):
        code, out, err, _ = self.run_main(["me", "--json"], [(IS_ACCOUNT, lambda u: TimeoutError("timed out"))])
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err.strip(), "오류 TimeoutError: timed out")

    def test_missing_token_file(self):
        os.remove(self.token_path)
        code, out, err, _ = self.run_main(["me", "--json"], [])
        self.assertEqual((code, out), (1, ""))
        self.assertIn("set_token.ps1", err)

    def test_bad_limit_and_dates(self):
        cases = ((["media", "--json", "--limit", "0"], "--limit은 1 이상이에요"),
                 (["account", "--json", "--since", "nope"], "날짜는 YYYY-MM-DD로"),
                 (["account", "--json", "--since", "2026-11-09", "--until", "2026-11-01"],
                  "시작일(2026-11-09)이 종료일(2026-11-01)보다 늦어요"))
        for argv, phrase in cases:
            code, out, err, net = self.run_main(argv, [])  # 요청이 나가면 FakeNet이 시험을 실패시킨다
            self.assertEqual((code, out), (1, ""), argv)
            self.assertIn(phrase, err, argv)
            self.assertEqual(net.calls, [], argv)


class TestMetricErrors(Base):
    ARGV = ["--json", "--since", "2026-11-01", "--until", "2026-11-01"]

    def test_permission_400_is_a_failure(self):
        code, out, err, net = self.run_main(["account", "--metrics", "reach"] + self.ARGV, [
            (is_path("/1784/insights"), lambda u: http_error(u, 400, "(#10) permission denied", 10))])
        self.assertEqual(code, 1)  # 권한 오류를 미지원 지표로 보고 성공(0)하지 않는다
        self.assertNotIn("지원 안 됨", err)
        self.assertIn("오류 400", err)

    def test_permission_400_with_several_metrics(self):
        code, _, err, _ = self.run_main(["account", "--metrics", "reach,views"] + self.ARGV, [
            (is_path("/1784/insights"), lambda u: http_error(u, 400, "(#10) permission denied", 10))])
        self.assertEqual(code, 1)
        self.assertNotIn("지원 안 됨", err)

    def test_code_100_with_metric_wording_is_a_failure(self):
        # 지표 이름이 든 기간 위반(code 100)을 미지원 지표로 보고 빼서 성공하지 않는다
        code, out, err, net = self.run_main(["account", "--metrics", "reach"] + self.ARGV, [
            (is_path("/1784/insights"),
             lambda u: http_error(u, 400, "(#100) metric reach is not available for this period", 100))])
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(net.calls), 1)
        self.assertIn("오류 400", err)
        self.assertNotIn("지원 안 됨", err)

    def test_code_100_without_metric_is_a_failure(self):
        code, _, err, _ = self.run_main(["account", "--metrics", "reach"] + self.ARGV, [
            (is_path("/1784/insights"), lambda u: http_error(u, 400, "(#100) since must be a valid time", 100))])
        self.assertEqual(code, 1)
        self.assertNotIn("지원 안 됨", err)

    def test_missing_data_list_is_a_format_failure(self):
        for body in ({}, {"data": None}, {"data": {"x": 1}}, {"paging": {}}):
            code, out, err, _ = self.run_main(["account", "--metrics", "reach"] + self.ARGV, [
                (is_path("/1784/insights"), body)])
            self.assertEqual((code, out), (1, ""), body)  # 빈 목록과 달리 데이터 없음으로 보지 않는다
            self.assertIn("data 목록이 없음", err, body)

    def test_insights_command_missing_data_is_a_failure(self):
        code, out, err, _ = self.run_main(["insights", "--media", MID, "--json"], [
            (lambda p, q: p.endswith("/" + MID) and "fields" in q, MEDIA[0]),
            (is_path("/%s/insights" % MID), {})])
        self.assertEqual((code, out), (1, ""))
        self.assertIn("data 목록이 없음", err)

    def test_top_missing_data_blanks_that_post_and_fails(self):
        code, out, err, _ = self.run_main(["top", "--json"], [
            (is_path("/1784/media"), {"data": MEDIA}),
            (lambda p, q: p.endswith("/2001/insights"), {}),
            (lambda p, q: p.endswith("/2002/insights"), {"data": [{"name": "views", "values": [{"value": 4}]}]})])
        self.assertEqual(code, 1)
        self.assertEqual([(r["id"], r["조회수"]) for r in json.loads(out)], [("2002", 4), ("2001", None)])
        self.assertIn("data 목록이 없음", err)
        self.assertIn("게시물 2001 조회수", err)

    def test_top_empty_data_list_is_blank_not_failure(self):
        code, out, err, _ = self.run_main(["top", "--json"], [
            (is_path("/1784/media"), {"data": MEDIA}),
            (lambda p, q: p.endswith("/2001/insights"), {"data": []}),
            (lambda p, q: p.endswith("/2002/insights"), {"data": [{"name": "views", "values": [{"value": 4}]}]})])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([(r["id"], r["조회수"]) for r in json.loads(out)], [("2002", 4), ("2001", None)])

    def test_daily_values_without_total_are_unknown(self):
        data = [{"name": "views", "values": [{"value": 3}, {"value": 7}]}]
        code, out, err, _ = self.run_main(["account", "--metrics", "views", "--json", "--since", "2026-11-01",
                                           "--until", "2026-11-02"], [(is_path("/1784/insights"), {"data": data})])
        self.assertEqual(code, 0)
        self.assertIsNone(json.loads(out)[0]["값"])  # 첫날 값 3을 기간 값으로 내지 않는다
        self.assertIn("일별 값 2개", err)

    def test_single_daily_value_without_total_is_unknown_in_account(self):
        # 여러 날 기간에 total_value 없이 일별 값 하나만 오면 그것을 기간 합계로 내지 않는다
        data = [{"name": "views", "values": [{"value": 975}]}]
        argv = ["account", "--metrics", "views", "--json", "--since", "2026-11-01", "--until", "2026-11-28"]
        code, out, err, _ = self.run_main(argv, [(is_path("/1784/insights"), {"data": data})])
        self.assertEqual(code, 0)
        self.assertIsNone(json.loads(out)[0]["값"])
        self.assertIn("일별 값 1개", err)

    def test_single_daily_value_without_total_is_unknown_in_breakdown(self):
        data = [{"name": "views", "values": [{"value": 975}]}]
        argv = ["account", "--metrics", "views", "--json", "--since", "2026-11-01", "--until", "2026-11-28"]
        code, out, err, _ = self.run_main(argv + ["--breakdown", "follow_type"],
                                          [(is_path("/1784/insights"), {"data": data})])
        self.assertEqual(code, 0)
        self.assertIsNone(json.loads(out)[0]["합계"])
        self.assertIn("일별 값 1개", err)

    def test_daily_values_with_empty_or_null_total_warn_in_account_and_breakdown(self):
        # total_value가 {} 이거나 null이어도 일별 값만 있으면 키가 없을 때와 같이 빈칸과 경고 한 줄
        base = ["account", "--metrics", "views", "--json", "--since", "2026-11-01", "--until", "2026-11-28"]
        for tv in ({}, None, {"breakdowns": []}):
            data = [{"name": "views", "total_value": tv, "values": [{"value": 5}]}]
            for extra, key in (([], "값"), (["--breakdown", "follow_type"], "합계")):
                code, out, err, _ = self.run_main(base + extra, [(is_path("/1784/insights"), {"data": data})])
                self.assertEqual(code, 0, (tv, extra))
                self.assertIsNone(json.loads(out)[0][key], (tv, extra))
                self.assertEqual(len(err.strip().splitlines()), 1, (tv, extra))
                self.assertIn("일별 값 1개", err, (tv, extra))

    def test_no_warning_for_normal_empty_data_or_empty_values(self):
        base = ["account", "--metrics", "views", "--json", "--since", "2026-11-01", "--until", "2026-11-28"]
        for data in ([], [{"name": "views", "total_value": {}}], [{"name": "views", "total_value": None, "values": []}]):
            for extra in ([], ["--breakdown", "follow_type"]):
                code, _, err, _ = self.run_main(base + extra, [(is_path("/1784/insights"), {"data": data})])
                self.assertEqual((code, err), (0, ""), (data, extra))

    def test_post_insights_keep_a_single_lifetime_value(self):
        # 게시물 insights와 top의 단일 lifetime 값 허용은 그대로다(지킬 정상 동작)
        code, out, err, _ = self.run_main(["insights", "--media", MID, "--json"], [
            (lambda p, q: p.endswith("/" + MID) and "fields" in q, MEDIA[0]),
            (is_path("/%s/insights" % MID), {"data": [{"name": "views", "values": [{"value": 5}]}]})])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual({r["지표"]: r["값"] for r in json.loads(out)}["views"], 5)


class TestPaging(Base):
    def test_repeated_next_page_stops(self):
        nxt = "https://graph.facebook.com/v27.0/1784/media?after=X&access_token=" + OTHER_TOKEN
        calls = []

        def page(p, q):
            calls.append(1)
            if len(calls) > 5:
                raise AssertionError("같은 쪽을 끝없이 요청")
            return {"data": [], "paging": {"next": nxt}}
        code, out, _, _ = self.run_main(["media"], [(is_path("/1784/media"), Dyn(page))])
        self.assertEqual(code, 1)
        self.assertEqual(len(calls), 2)
        self.assertIn("되풀이돼 멈춤", out.strip().splitlines()[-1])

    def test_duplicate_posts_do_not_fill_the_count(self):
        calls = []

        def page(p, q):
            calls.append(1)
            if len(calls) > ig.MAX_PAGES + 5:
                raise AssertionError("쪽 상한이 없음")
            return {"data": MEDIA[:1], "paging": {"next": "https://graph.facebook.com/v27.0/1784/media?after=%d" % len(calls)}}
        code, out, err, _ = self.run_main(["media", "--limit", "3", "--json"], [(is_path("/1784/media"), Dyn(page))])
        self.assertEqual(code, 1)
        self.assertEqual([r["id"] for r in json.loads(out)], ["2001"])
        self.assertLessEqual(len(calls), ig.MAX_PAGES)
        self.assertIn("되풀이돼 빠짐", err)
        self.assertIn("로컬 상한", err)

    def test_missing_data_field_is_an_error(self):
        code, out, err, _ = self.run_main(["media", "--json"], [(is_path("/1784/media"), {})])
        self.assertEqual((code, out), (1, ""))
        self.assertIn("data 목록이 없음", err)

    def test_missing_data_field_on_next_page(self):
        nxt = "https://graph.facebook.com/v27.0/1784/media?after=X"
        code, out, _, _ = self.run_main(["media"], [
            (lambda p, q: p.endswith("/1784/media") and "after" not in q, {"data": MEDIA[:1], "paging": {"next": nxt}}),
            (is_path("/1784/media"), {})])
        self.assertEqual(code, 1)
        self.assertIn("2001", out)
        self.assertIn("data 목록이 없음", out.strip().splitlines()[-1])


class TestMalformedResponses(Base):
    def test_error_field_is_a_string(self):
        code, out, _, _ = self.run_main(["me"], [(IS_ACCOUNT, {"error": "service failure"})])
        self.assertEqual(code, 1)
        self.assertEqual(out.strip(), "오류 200: service failure")

    def test_200_error_message_reflecting_the_url(self):
        def reply(p, q):
            return {"error": {"message": "failed " + ig.API_BASE + "/1784/media?after=X", "code": 1}}
        code, out, _, _ = self.run_main(["media"], [(is_path("/1784/media"), Dyn(reply))])
        self.assertEqual(code, 1)
        self.assertIn("<요청 URL>", out)
        self.assertNotIn("graph.facebook.com", out)

    def test_top_views_not_a_number(self):
        code, out, err, _ = self.run_main(["top", "--json"], [
            (is_path("/1784/media"), {"data": MEDIA}),
            (lambda p, q: p.endswith("/2001/insights"), {"data": [{"name": "views", "values": [{"value": "10"}]}]}),
            (lambda p, q: p.endswith("/2002/insights"), {"data": [{"name": "views", "values": [{"value": 4}]}]})])
        self.assertEqual(code, 1)  # 정렬에서 TypeError로 죽지 않고, 받은 행은 낸다
        self.assertEqual([r["id"] for r in json.loads(out)], ["2002", "2001"])
        self.assertIsNone(json.loads(out)[1]["조회수"])
        self.assertIn("조회수가 음이 아닌 정수가 아님", err)

    def test_date_out_of_range(self):
        for argv in (["account", "--until", "0001-01-01"], ["account", "--until", "9999-12-31"],
                     ["account", "--since", "9999-12-31", "--until", "9999-12-31"]):
            code, out, _, net = self.run_main(argv, [])
            self.assertEqual(code, 1, argv)
            self.assertIn("날짜는 YYYY-MM-DD로", out)
            self.assertEqual(net.calls, [])

    def test_fullwidth_digits_are_not_an_id(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.write_token(saved=now, expires=now + dt.timedelta(days=60), ig_user_id="１２")
        code, out, err, net = self.run_main(["me", "--name-only"], [
            (lambda p, q: p.endswith("/555"), {"instagram_business_account": {"id": IG}}), (IS_ACCOUNT, ME)])
        self.assertEqual((code, net.calls[0][0]), (0, "/v27.0/555"))
        self.assertIn("ig_user_id가 숫자가 아니라", err)


class TestPageTokenFile(Base):
    """이전 도우미가 만든 페이지 토큰 파일도 읽고 구형 사용자 토큰 필드는 가린다."""

    def setUp(self):
        super().setUp()
        now = dt.datetime.now(dt.timezone.utc)
        self.write_token(saved=now, expires=None, token_type="page", user_access_token=PLAIN_SECRET,
                         user_expires_at=(now + dt.timedelta(days=60)).isoformat())

    def test_no_expiry_warning(self):
        code, out, _, _ = self.run_main(["me", "--name-only"], [(IS_ACCOUNT, ME)])
        self.assertEqual((code, out), (0, "tester\n"))
        self.assertIsNone(ig.expiry_notice({"access_token": TOKEN, "expires_at": None, "token_type": "page"}))

    def test_user_token_is_masked(self):
        code, out, _, _ = self.run_main(["me"], [
            (IS_ACCOUNT, lambda u: http_error(u, 500, "echo " + PLAIN_SECRET, 1))])
        self.assertEqual(code, 1)
        self.assertIn("echo ***", out)

    def test_code_190_guides_set_token(self):
        code, out, _, _ = self.run_main(["me"], [(IS_ACCOUNT, lambda u: http_error(u, 400, "Session invalid", 190))])
        self.assertEqual(code, 1)
        self.assertIn("set_token.ps1", out)


class TestNameOnlyNeedsAName(Base):
    """me --name-only는 set_token.ps1이 교체 전 확인에 쓴다. 이름이 없는 응답은 빈 출력과 종료 0이 아니라 실패다."""

    def test_no_name_is_a_failure(self):
        for body in ({"id": IG}, {"id": IG, "username": ""}, {"id": IG, "username": "  ", "name": None},
                     {"id": IG, "username": None, "name": ""}):
            code, out, err, _ = self.run_main(["me", "--name-only"], [(IS_ACCOUNT, body)])
            self.assertEqual(code, 1, body)
            self.assertEqual(err.strip(), "오류 응답 꼴: 계정 응답에 이름이 없음", body)

    def test_non_string_name_is_a_failure(self):
        # 숫자, 목록, 객체, 참/거짓은 이름이 아니다(문자열로 바꿔 찍어 성공으로 내지 않는다)
        for bad in (12345, [1], {"a": 1}, True, 1.5):
            for body in ({"id": IG, "username": bad}, {"id": IG, "username": None, "name": bad}):
                code, out, err, _ = self.run_main(["me", "--name-only"], [(IS_ACCOUNT, body)])
                self.assertEqual(code, 1, body)
                self.assertEqual(err.strip(), "오류 응답 꼴: 계정 응답에 이름이 없음", body)

    def test_no_name_json_goes_to_stderr(self):
        code, out, err, _ = self.run_main(["me", "--name-only", "--json"], [(IS_ACCOUNT, {"id": IG})])
        self.assertEqual((code, out), (1, ""))  # 빈 문자열 JSON("")도 성공으로 내지 않는다
        self.assertIn("이름이 없음", err)

    def test_name_falls_back_to_the_name_field(self):
        code, out, _, _ = self.run_main(["me", "--name-only"], [(IS_ACCOUNT, {"id": IG, "name": "T"})])
        self.assertEqual((code, out.strip()), (0, "T"))

    def test_plain_me_still_shows_a_row_without_a_name(self):
        code, out, _, _ = self.run_main(["me"], [(IS_ACCOUNT, {"id": IG, "followers_count": 7})])
        self.assertEqual(code, 0)
        self.assertIn("7", out)


def strict_json(text):
    """표준 JSON만 읽는다(NaN, Infinity, -Infinity를 거부)."""
    def bad(name):
        raise ValueError("표준 JSON이 아닌 상수 " + name)
    return json.loads(text, parse_constant=bad)


class TestNonFiniteNumbers(Base):
    """응답에 NaN, Infinity, 1e999가 있어도 --json 출력은 표준 JSON이어야 한다(README: 표준 출력에는 JSON만)."""

    def raw(self, text):
        return text.encode("utf-8")

    def test_top_views_nan_is_a_format_failure_and_the_json_stays_standard(self):
        for literal in ("NaN", "Infinity", "-Infinity", "1e999"):
            body = self.raw('{"data":[{"name":"views","values":[{"value":%s}]}]}' % literal)
            code, out, err, _ = self.run_main(["top", "--json"], [
                (is_path("/1784/media"), {"data": MEDIA}),
                (lambda p, q: p.endswith("/2001/insights"), body),
                (lambda p, q: p.endswith("/2002/insights"), {"data": [{"name": "views", "values": [{"value": 4}]}]})])
            self.assertEqual(code, 1, literal)
            rows = strict_json(out)  # 표준 JSON이 아니면 여기서 실패
            self.assertEqual([(r["id"], r["조회수"]) for r in rows], [("2002", 4), ("2001", None)], literal)
            self.assertIn("오류 응답 꼴: JSON이 아님", err, literal)
            self.assertIn("게시물 2001 조회수", err, literal)

    def test_main_request_with_a_non_finite_number_fails_with_no_output(self):
        for literal in ("NaN", "Infinity", "-Infinity", "1e999"):
            body = self.raw('{"id":"1784","username":"tester","followers_count":%s}' % literal)
            code, out, err, _ = self.run_main(["me", "--json"], [(IS_ACCOUNT, body)])
            self.assertEqual((code, out), (1, ""), literal)
            self.assertIn("오류 응답 꼴: JSON이 아님(표준 JSON이 아닌 수)", err, literal)

    def test_plain_output_rejects_it_too(self):
        body = self.raw('{"data":[{"id":"2001","like_count":NaN}]}')
        code, out, _, _ = self.run_main(["media"], [(is_path("/1784/media"), body)])
        self.assertEqual(code, 1)
        self.assertNotIn("nan", out.lower())
        self.assertIn("JSON이 아님", out)

    def test_ordinary_floats_still_pass(self):
        body = self.raw('{"data":[{"name":"views","values":[{"value":7.5}]}]}')
        code, out, _, _ = self.run_main(["insights", "--media", MID, "--json"], [
            (lambda p, q: p.endswith("/" + MID) and "fields" in q, MEDIA[0]),
            (is_path("/%s/insights" % MID), body)])
        self.assertEqual(code, 0)
        self.assertEqual(strict_json(out)[0]["값"], 7.5)

    def test_emit_refuses_to_write_non_standard_json(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            with self.assertRaises(ValueError):
                ig.emit(["a"], [[float("nan")]], True)
        self.assertEqual(buf.getvalue(), "")


def bd_entry(name, total, results):
    """breakdown=follow_type 응답의 data 항목(2026-11-29 실제 응답 꼴)."""
    return {"name": name, "period": "day", "total_value": {"value": total, "breakdowns": [
        {"dimension_keys": ["follow_type"],
         "results": [{"dimension_values": [k], "value": v} for k, v in results]}]}}


class TestBreakdown(Base):
    ARGV = ["account", "--breakdown", "follow_type", "--since", "2026-11-01", "--until", "2026-11-28"]
    IS_INS = staticmethod(is_path("/1784/insights"))

    def test_follow_type_table(self):
        code, out, _, net = self.run_main(self.ARGV, [(self.IS_INS, {"data": [
            bd_entry("views", 975, [("FOLLOWER", 16), ("NON_FOLLOWER", 959)]),
            bd_entry("reach", 855, [("FOLLOWER", 2), ("NON_FOLLOWER", 852)])]})])
        self.assertEqual(code, 0)
        self.assertEqual(len(net.calls), 1)
        q = net.calls[0][1]
        self.assertEqual((q["metric"], q["breakdown"], q["period"], q["metric_type"]),
                         ("views,reach", "follow_type", "day", "total_value"))
        lines = out.strip().splitlines()
        self.assertIn("follow_type별", lines[0])
        self.assertEqual(lines[1].split(), ["지표", "합계", "팔로워", "비팔로워", "모름"])
        self.assertEqual(lines[3].split(), ["views", "975", "16", "959"])
        self.assertEqual(lines[4].split(), ["reach", "855", "2", "852"])

    def test_follow_changes_have_separate_labels_in_mixed_table_and_stable_json_keys(self):
        routes = [(self.IS_INS, {"data": [
            bd_entry("views", 10, [("FOLLOWER", 4), ("NON_FOLLOWER", 6)]),
            bd_entry("follows_and_unfollows", 11, [("FOLLOWER", 8), ("NON_FOLLOWER", 3)])]})]
        args = self.ARGV + ["--metrics", "views,follows_and_unfollows"]
        code, out, _, _ = self.run_main(args, routes)
        self.assertEqual(code, 0)
        lines = out.splitlines()
        general_header = next(i for i, line in enumerate(lines) if "비팔로워" in line)
        follow_header = next(i for i, line in enumerate(lines) if "신규 팔로우" in line)
        self.assertLess(lines[follow_header].index("신규 팔로우"), lines[follow_header].index("팔로우 해제 또는 계정 이탈"))
        self.assertEqual(lines[general_header + 2].split(), ["views", "10", "4", "6"])
        self.assertEqual(lines[follow_header + 2].split(), ["follows_and_unfollows", "11", "8", "3"])
        self.assertIn(["follows_and_unfollows", "11", "8", "3"],
                      [line.split() for line in out.splitlines()])
        code, out, _, _ = self.run_main(args + ["--json"], routes)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)[1],
                         {"지표": "follows_and_unfollows", "합계": 11, "팔로워": 8, "비팔로워": 3, "모름": None})

    def test_table_columns_line_up_by_display_width(self):
        # 한글은 두 칸이라 len()으로 맞추면 빈 팔로워 칸 옆 비팔로워 값이 「팔로워」 머리글 밑에 찍힌다
        # 열 위치는 시험 안의 너비 계산으로 잰다(ig_stats의 함수를 부르지 않아 옛 코드에서도 동작 실패로 드러난다)
        import unicodedata
        width = lambda s: sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)  # noqa: E731
        code, out, _, _ = self.run_main(self.ARGV + ["--metrics", "views"], [(self.IS_INS, {"data": [
            bd_entry("views", 9, [("NON_FOLLOWER", 9)])]})])
        self.assertEqual(code, 0)
        lines = out.strip().splitlines()
        head, row = lines[1], lines[3]
        starts, pos = {}, 0
        for h in ("지표", "합계", "팔로워", "비팔로워", "모름"):
            i = head.index(h, pos)
            starts[h] = width(head[:i])
            pos = i + len(h)
        value_col = width(row[:row.rindex("9")])
        self.assertEqual(value_col, starts["비팔로워"])
        self.assertNotEqual(value_col, starts["팔로워"])
        self.assertEqual(width(row[:row.index("9")]), starts["합계"])

    def test_display_width_counts_wide_chars_as_two(self):
        self.assertEqual((ig.display_width("views"), ig.display_width("비팔로워"), ig.display_width("")), (5, 8, 0))

    def test_follow_type_json(self):
        code, out, err, _ = self.run_main(self.ARGV + ["--json"], [(self.IS_INS, {"data": [
            bd_entry("views", 10, [("FOLLOWER", 3), ("NON_FOLLOWER", 6), ("UNKNOWN", 1)]),
            bd_entry("reach", 5, [("NON_FOLLOWER", 5)])]})])
        self.assertEqual((code, err), (0, ""))
        rows = strict_json(out)
        self.assertEqual(rows, [
            {"지표": "views", "합계": 10, "팔로워": 3, "비팔로워": 6, "모름": 1},
            {"지표": "reach", "합계": 5, "팔로워": None, "비팔로워": 5, "모름": None}])

    def test_negative_breakdown_counts_are_unknown_and_zero_is_kept(self):
        data = [bd_entry("views", -2, [("FOLLOWER", -1), ("NON_FOLLOWER", 0)]),
                bd_entry("reach", 0, [("FOLLOWER", 0), ("NON_FOLLOWER", -1)])]
        code, out, err, _ = self.run_main(self.ARGV + ["--json"], [(self.IS_INS, {"data": data})])
        self.assertEqual(code, 0)
        self.assertEqual([(r["합계"], r["팔로워"], r["비팔로워"]) for r in strict_json(out)],
                         [(None, None, 0), (0, 0, None)])
        self.assertEqual(err.count("음이 아닌 정수"), 3)

    def test_empty_breakdown_is_unknown(self):
        # data가 빈 목록이면 모두 모름, 합계만 있고 breakdowns가 없거나 빈 목록이어도 나눈 칸은 모름
        for body, want_total in (({"data": []}, None),
                                 ({"data": [{"name": "views", "total_value": {"value": 7}}]}, 7),
                                 ({"data": [{"name": "views", "total_value": {"value": 7, "breakdowns": []}}]}, 7),
                                 ({"data": [bd_entry("views", 7, [])]}, 7)):
            code, out, err, _ = self.run_main(self.ARGV + ["--metrics", "views", "--json"],
                                              [(self.IS_INS, body)])
            self.assertEqual((code, err), (0, ""), body)
            self.assertEqual(strict_json(out), [{"지표": "views", "합계": want_total, "팔로워": None,
                                                 "비팔로워": None, "모름": None}], body)

    def test_no_data_list_is_a_format_failure(self):
        code, out, err, _ = self.run_main(self.ARGV + ["--json"], [(self.IS_INS, {"paging": {}})])
        self.assertEqual((code, out), (1, ""))
        self.assertIn("오류 응답 꼴: 지표 응답에 data 목록이 없음", err)

    def test_400_is_one_line_failure_without_retry(self):
        for extra, stream in (([], "out"), (["--json"], "err")):
            code, out, err, net = self.run_main(self.ARGV + extra, [
                (self.IS_INS, lambda u: http_error(u, 400, "(#100) Incompatible breakdowns " + TOKEN, 100))])
            self.assertEqual(code, 1, extra)
            self.assertEqual(len(net.calls), 1, extra)  # 지표를 빼거나 breakdown 없이 다시 묻지 않는다
            text = out if stream == "out" else err
            if stream == "err":
                self.assertEqual(out, "")
            self.assertEqual(text.strip().splitlines(), ["오류 400: (#100) Incompatible breakdowns *** (code 100)"])

    def test_unknown_and_repeated_dimension_values_warn(self):
        code, out, err, _ = self.run_main(self.ARGV + ["--metrics", "views", "--json"], [(self.IS_INS, {"data": [
            bd_entry("views", 9, [("FOLLOWER", 1), ("FOLLOWER", 2), ("NON_FOLLOWER", 5), ("ROBOT", 1)])]})])
        self.assertEqual(code, 0)
        self.assertEqual(strict_json(out), [{"지표": "views", "합계": 9, "팔로워": None, "비팔로워": 5, "모름": None}])
        self.assertIn("ROBOT", err)
        self.assertIn("FOLLOWER가 되풀이돼 빈칸", err)

    def run_bd(self, entries, extra=("--metrics", "views", "--json")):
        return self.run_main(self.ARGV + list(extra), [(self.IS_INS, {"data": entries})])

    def test_string_value_is_not_taken_and_the_warning_has_no_value(self):
        # 문자열 value는 집계 수가 아니라서 빈칸이다. 값(토큰 포함)은 출력 어디에도 나오지 않는다
        code, out, err, _ = self.run_bd([bd_entry("views", 1, [("FOLLOWER", "x " + OTHER_TOKEN)])])
        self.assertEqual(code, 0)
        self.assertEqual(strict_json(out)[0]["팔로워"], None)
        self.assertNotIn("x ", err)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_unknown_dimension_value_warning_is_masked(self):
        code, out, err, _ = self.run_bd([bd_entry("views", 1, [(OTHER_TOKEN, 1), ("FOLLOWER", 1)])])
        self.assertEqual(code, 0)
        self.assertEqual(strict_json(out)[0]["팔로워"], 1)
        self.assertIn("***", err)  # 토큰 꼴 값이 경고에 담겨도 가려진다(run_main이 원문이 없는지도 확인한다)

    def test_bundle_without_the_requested_dimension_keys_is_not_taken(self):
        results = [{"dimension_values": ["NON_FOLLOWER"], "value": 99}]
        good = {"dimension_keys": ["follow_type"], "results": [{"dimension_values": ["FOLLOWER"], "value": 3}]}
        for label, bad in (("누락", {"results": results}), ("null", {"dimension_keys": None, "results": results}),
                           ("다른 차원", {"dimension_keys": ["age"], "results": results}),
                           ("빈 목록", {"dimension_keys": [], "results": results}),
                           ("차원 둘", {"dimension_keys": ["follow_type", "age"], "results": results})):
            for with_good in (False, True):
                bundles = [bad, good] if with_good else [bad]
                code, out, err, _ = self.run_bd([{"name": "views", "total_value": {"value": 7, "breakdowns": bundles}}])
                self.assertEqual(code, 0, label)
                self.assertEqual(strict_json(out), [{"지표": "views", "합계": 7, "팔로워": 3 if with_good else None,
                                                     "비팔로워": None, "모름": None}], label)  # 합계와 유효한 묶음은 보존
                warns = err.strip().splitlines()
                self.assertEqual(len(warns), 1, label)
                self.assertIn("dimension_keys", warns[0], label)

    def test_a_metric_that_comes_twice_or_more_is_unknown_with_one_warning(self):
        views = lambda total, f: bd_entry("views", total, [("FOLLOWER", f), ("NON_FOLLOWER", 1)])  # noqa: E731
        for n, entries in ((2, [views(10, 4), views(12, 5)]), (3, [views(10, 4), views(10, 4), views(10, 4)])):
            code, out, err, _ = self.run_bd(entries + [bd_entry("reach", 5, [("FOLLOWER", 2)])],
                                            extra=("--metrics", "views,reach", "--json"))
            self.assertEqual(code, 0, n)
            self.assertEqual(strict_json(out), [
                {"지표": "views", "합계": None, "팔로워": None, "비팔로워": None, "모름": None},
                {"지표": "reach", "합계": 5, "팔로워": 2, "비팔로워": None, "모름": None}], n)  # 같은 값이 세 번이어도 살아나지 않고 다른 지표는 보존
            warns = err.strip().splitlines()
            self.assertEqual(len(warns), 1, n)
            self.assertIn("views", warns[0], n)

    def test_a_metric_that_comes_twice_is_unknown_in_account_and_insights_too(self):
        dup = [{"name": "reach", "total_value": {"value": 1}}, {"name": "reach", "total_value": {"value": 2}},
               {"name": "views", "total_value": {"value": 3}}]
        code, out, err, _ = self.run_main(["account", "--metrics", "reach,views", "--since", "2026-11-01",
                                           "--until", "2026-11-28", "--json"], [(self.IS_INS, {"data": dup})])
        self.assertEqual(code, 0)
        self.assertEqual(strict_json(out), [{"지표": "reach", "값": None}, {"지표": "views", "값": 3}])
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn("reach", err)
        code, out, err, _ = self.run_main(["insights", "--media", MID, "--json"], [
            (lambda p, q: p.endswith("/" + MID) and "fields" in q, MEDIA[0]),
            (is_path("/%s/insights" % MID), {"data": [
                {"name": "views", "values": [{"value": 5}]}, {"name": "views", "values": [{"value": 6}]},
                {"name": "reach", "values": [{"value": 4}]}]})])
        self.assertEqual(code, 0)
        got = {r["지표"]: r["값"] for r in strict_json(out)}
        self.assertEqual((got["views"], got["reach"]), (None, 4))
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_non_integer_values_become_unknown_cell_by_cell(self):
        bads = ("5", True, False, {"a": 1}, [1], 2.5, "x " + OTHER_TOKEN)
        for metric in ("views", "reach"):
            for bad in bads:
                # 합계만 어긋남: 분류는 보존
                code, out, err, _ = self.run_bd([bd_entry(metric, bad, [("FOLLOWER", 3), ("NON_FOLLOWER", 4)])],
                                                extra=("--metrics", metric, "--json"))
                self.assertEqual(code, 0, (metric, bad))
                self.assertEqual(strict_json(out), [{"지표": metric, "합계": None, "팔로워": 3, "비팔로워": 4, "모름": None}],
                                 (metric, bad))
                self.assertEqual(len(err.strip().splitlines()), 1, (metric, bad))
                self.assertIn("합계", err)
                # 분류 한 칸만 어긋남: 합계와 다른 칸은 보존
                code, out, err, _ = self.run_bd([bd_entry(metric, 10, [("FOLLOWER", bad), ("NON_FOLLOWER", 4)])],
                                                extra=("--metrics", metric, "--json"))
                self.assertEqual(code, 0, (metric, bad))
                self.assertEqual(strict_json(out), [{"지표": metric, "합계": 10, "팔로워": None, "비팔로워": 4, "모름": None}],
                                 (metric, bad))
                self.assertEqual(len(err.strip().splitlines()), 1, (metric, bad))
                self.assertIn("FOLLOWER", err)

    def test_zero_missing_and_null_values_are_not_warned(self):
        no_value = {"dimension_values": ["NON_FOLLOWER"]}
        entry = {"name": "views", "total_value": {"value": 0, "breakdowns": [
            {"dimension_keys": ["follow_type"], "results": [{"dimension_values": ["FOLLOWER"], "value": 0}, no_value,
                                                           {"dimension_values": ["UNKNOWN"], "value": None}]}]}}
        code, out, err, _ = self.run_bd([entry])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(strict_json(out), [{"지표": "views", "합계": 0, "팔로워": 0, "비팔로워": None, "모름": None}])
        code, out, err, _ = self.run_bd([{"name": "views", "total_value": {"breakdowns": []}}])  # value 키 없음
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(strict_json(out)[0]["합계"], None)

    def test_other_metrics_keep_their_values_as_they_are(self):
        # --metrics로 준 다른 지표는 값 형식을 확인하지 못해서 정수 검사를 걸지 않는다(중복 검사만 받는다)
        code, out, err, _ = self.run_bd([bd_entry("accounts_engaged", "7", [("FOLLOWER", 2.5)])],
                                        extra=("--metrics", "accounts_engaged", "--json"))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(strict_json(out)[0]["합계"], "7")
        self.assertEqual(strict_json(out)[0]["팔로워"], 2.5)

    def test_warnings_leave_exit_code_and_json_stdout_alone(self):
        entries = [bd_entry("views", True, [("FOLLOWER", "x")])]
        code, out, err, _ = self.run_bd(entries)
        self.assertEqual(code, 0)
        self.assertEqual(err.count("경고:"), 2)
        self.assertNotIn("경고", out)
        code, out, err, _ = self.run_bd(entries, extra=("--metrics", "views"))  # --json이 아니면 경고도 표준 출력
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.count("경고:"), 2)

    def test_bad_breakdown_choice_is_an_argument_error(self):
        code, _, err, net = self.run_main(["account", "--breakdown", "age"], [])
        self.assertEqual(code, 2)
        self.assertEqual(net.calls, [])
        self.assertIn("--breakdown", err)

    def test_default_account_metrics_include_profile_views(self):
        self.assertIn("profile_views", ig.ACCOUNT_METRICS)
        self.assertNotIn("follower_count", ig.ACCOUNT_METRICS)


class TestPublicDraftRepairs(Base):
    def test_bearer_is_not_in_request_url(self):
        seen = []
        def capture(request, timeout=None):
            seen.append(request)
            return Resp(ME)
        ig.urlopen = capture
        code, _, _, _ = self.run_main(["me", "--json"], None)
        self.assertEqual(code, 0)
        self.assertNotIn("access_token", seen[0].full_url)
        self.assertNotIn(TOKEN, seen[0].full_url)
        self.assertEqual(seen[0].get_header("Authorization"), "Bearer " + TOKEN)

    def test_registered_encoded_and_embedded_secrets_are_masked(self):
        marker = "fixture token/+?"
        ig.remember_secret(marker)
        for value in (urllib.parse.quote(marker, safe=""), urllib.parse.quote_plus(marker),
                      "prefix" + OTHER_TOKEN):
            self.assertNotIn(value, ig.mask(value))

    def test_media_continuation_uses_current_endpoint_and_auth(self):
        def capture(request, timeout=None):
            url = getattr(request, "full_url", request)
            parts = urllib.parse.urlsplit(url)
            query = urllib.parse.parse_qs(parts.query)
            calls.append((parts, query, request))
            if len(calls) == 1:
                return Resp({"data": [{"id": "1001"}], "paging": {"next": next_url}})
            return Resp({"data": [{"id": "1002"}]})

        for next_url, code_expected in (
            (ig.API_BASE + "/" + IG + "/media?after=A&fields=bad&limit=7", 0),
            (ig.API_BASE + "/2828/media?after=A", 1),
        ):
            calls = []
            ig.urlopen = capture
            code, out, _, _ = self.run_main(["media", "--limit", "2", "--json"], None)
            self.assertEqual(code, code_expected)
            self.assertEqual([row["id"] for row in json.loads(out)], ["1001", "1002"] if code == 0 else ["1001"])
            self.assertEqual(len(calls), 2 if code == 0 else 1)
            if code == 0:
                endpoint, query, req = calls[1]
                self.assertTrue(endpoint.path.endswith("/" + IG + "/media"))
                self.assertEqual(query, {"after": ["A"], "fields": [ig.MEDIA_FIELDS], "limit": ["2"]})
                self.assertEqual(req.get_header("Authorization"), "Bearer " + TOKEN)

    def test_media_numeric_identity_and_invalid_ids(self):
        response = {"data": [{"id": 1001}, {"id": "1001"}, {"id": True}, {"id": "bad"}, {"id": "1002"}]}
        code, out, _, _ = self.run_main(["media", "--limit", "2", "--json"], [
            (is_path("/1784/media"), response)])
        self.assertEqual(code, 1)
        self.assertEqual([row["id"] for row in json.loads(out)], ["1001", "1002"])

    def test_media_does_not_inspect_trailing_duplicate_after_limit(self):
        first = {"data": [{"id": "1001"}], "paging": {"next": ig.API_BASE + "/" + IG + "/media?after=A"}}
        second = {"data": [{"id": "1002"}, {"id": "1001"}]}
        code, out, err, _ = self.run_main(["media", "--limit", "2", "--json"], [
            (lambda p, q: "after" not in q, first), (lambda p, q: q.get("after") == "A", second)])
        self.assertEqual((code, err, [r["id"] for r in json.loads(out)]), (0, "", ["1001", "1002"]))

    def test_media_malformed_paging_and_local_cap(self):
        for paging, cap, text in (([{"next": "unused"}], 100, "paging"),
                                  ({"next": ig.API_BASE + "/" + IG + "/media?after=A"}, 1, "로컬 상한")):
            with self.subTest(paging=paging), unittest.mock.patch.object(ig, "MAX_PAGES", cap):
                code, out, err, net = self.run_main(["media", "--json"], [
                    (is_path("/1784/media"), {"data": [{"id": "1001"}], "paging": paging})])
            self.assertEqual((code, len(net.calls)), (1, 1))
            self.assertEqual([r["id"] for r in json.loads(out)], ["1001"])
            self.assertIn(text, err)

    def test_media_rejects_day_values_and_top_rejects_nonintegers(self):
        code, out, _, _ = self.run_main(["insights", "--media", "1001", "--json"], [
            (is_path("/1001"), {"media_type": "IMAGE"}),
            (is_path("/1001/insights"), {"data": [{"name": "views", "period": "day", "values": [{"value": 7}]}]})])
        self.assertEqual(code, 0)
        self.assertIsNone(json.loads(out)[0]["값"])
        code, out, err, _ = self.run_main(["top", "--json"], [
            (is_path("/1784/media"), {"data": [{"id": "1001"}, {"id": "1002"}, {"id": "1003"}]}),
            (is_path("/1001/insights"), {"data": [{"name": "views", "values": [{"value": 0.5}]}]}),
            (is_path("/1002/insights"), {"data": [{"name": "views", "values": [{"value": -1}]}]}),
            (is_path("/1003/insights"), {"data": [{"name": "views", "values": [{"value": 0}]}]}),
        ])
        self.assertEqual(code, 1)
        self.assertEqual([(r["id"], r["조회수"]) for r in json.loads(out)], [("1003", 0), ("1001", None), ("1002", None)])
        self.assertIn("조회수", err)

    def test_z_timestamp_is_compatible_with_python_310(self):
        class Python310Datetime(dt.datetime):
            @classmethod
            def fromisoformat(cls, value):
                if value.endswith("Z"):
                    raise ValueError("Python 3.10 does not accept Z")
                return super().fromisoformat(value)
        with unittest.mock.patch.object(dt, "datetime", Python310Datetime):
            self.assertEqual(ig.kst_date("2026-11-20T16:00:00Z"), "2026-11-21")

    def test_account_trims_metrics_in_both_modes(self):
        response = {"data": [{"name": "views", "total_value": {"value": 3}},
                             {"name": "reach", "total_value": {"value": 2}}]}
        for extra, col in (([], "값"), (["--breakdown", "follow_type"], "합계")):
            code, out, _, net = self.run_main(["account", "--metrics", "views, reach", "--json"] + extra, [
                (is_path("/1784/insights"), response)])
            self.assertEqual(code, 0)
            self.assertEqual(net.calls[-1][1]["metric"], "views,reach")
            self.assertEqual([(r["지표"], r[col]) for r in json.loads(out)], [("views", 3), ("reach", 2)])

    def test_table_ignores_zero_width_space(self):
        buf = io.StringIO()
        caption = "A" + "\u200b" * 6 + "B"
        with contextlib.redirect_stdout(buf):
            ig.print_table(["캡션", "좋아요", "댓글"], [[caption, None, 0]])
        head, _, row = buf.getvalue().splitlines()
        self.assertEqual(len(head.split("댓글")[0].encode("euc-kr")), row.replace("\u200b", "").index("0"))

    def test_account_defaults_use_28_days_and_kst_midnight(self):
        class FrozenDatetime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                frozen = cls(2026, 12, 1, hour, minute, tzinfo=dt.timezone.utc)
                return frozen.astimezone(tz) if tz else frozen.replace(tzinfo=None)

        def ts(year, month, day):
            return str(int(dt.datetime(year, month, day, 15, tzinfo=dt.timezone.utc).timestamp()))

        cases = [
            (14, 55, [], ts(2026, 11, 2), ts(2026, 11, 30)),
            (15, 5, [], ts(2026, 11, 3), ts(2026, 12, 1)),
            (15, 5, ["--until", "2026-11-28"], ts(2026, 10, 31), ts(2026, 11, 28)),
        ]
        for hour, minute, extra, since, until in cases:
            with unittest.mock.patch.object(dt, "datetime", FrozenDatetime):
                code, _, _, net = self.run_main(["account", "--json"] + extra, [
                    (is_path("/1784/insights"), {"data": []})])
            self.assertEqual(code, 0)
            self.assertEqual((net.calls[-1][1]["since"], net.calls[-1][1]["until"]),
                             (since, str(int(until) - 1)))


class TestTokenPermissionsR4(unittest.TestCase):
    def test_posix_public_read_warns_and_private_is_silent(self):
        with unittest.mock.patch.object(ig.os, "name", "posix"), \
             unittest.mock.patch.object(ig.os, "stat") as stat:
            stat.return_value.st_mode = 0o100644
            self.assertIn("0600", ig.token_permission_notice("fixture-only"))
            stat.return_value.st_mode = 0o100600
            self.assertIsNone(ig.token_permission_notice("fixture-only"))

    def test_non_posix_does_not_inspect_mode(self):
        with unittest.mock.patch.object(ig.os, "name", "nt"), \
             unittest.mock.patch.object(ig.os, "stat") as stat:
            self.assertIsNone(ig.token_permission_notice("fixture-only"))
            stat.assert_not_called()


class TestTokenPermissionWarningR4(Base):
    def test_json_warning_goes_to_stderr_without_changing_result(self):
        with unittest.mock.patch.object(ig, "token_permission_notice", create=True, return_value="경고: 0600"):
            code, out, err, net = self.run_main(["me", "--json"], [(IS_ACCOUNT, ME)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)[0]["username"], "tester")
        self.assertIn("0600", err)


class TestManualSetupR4(Base):
    def test_page_token_with_linked_id_avoids_restricted_page_field(self):
        self.write_token(saved=None, expires=None, token_type="page", ig_user_id=IG)
        code, out, err, net = self.run_main(["me", "--json"], [(IS_ACCOUNT, ME)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)[0]["username"], "tester")
        self.assertEqual([path for path, _ in net.calls], ["/v27.0/1784"])

    def test_bilingual_manual_setup_requires_linked_id_and_protects_file(self):
        for name in ("README.md", "README.ko.md"):
            with self.subTest(name=name), open(os.path.join(os.path.dirname(HERE), name), encoding="utf-8") as f:
                text = f.read()
            self.assertIn("instagram_business_account.id", text)
            self.assertIn("0700", text)
            self.assertIn("0600", text)


class TestR4Continuation(Base):
    def test_legacy_page_config_has_recovery_diagnostic(self):
        self.write_token(saved=None, expires=None, ig_user_id=...)
        for response in (lambda url: http_error(url, 400, "Field requires a user token", 100),
                         {"id": "555", "name": "Page"}):
            with self.subTest(response=type(response).__name__):
                code, out, err, net = self.run_main(["me", "--json"], [(is_path("/555"), response)])
                self.assertEqual((code, out), (1, ""))
                self.assertIn("ig_user_id", err)
                self.assertIn("사용자 토큰", err)
                self.assertIn("set_token.ps1", err)
                self.assertEqual([path for path, _ in net.calls], ["/v27.0/555"])

    def test_account_rejects_explicit_other_period_in_both_shapes(self):
        entry = bd_entry("views", 812, [("FOLLOWER", 97)])
        entry["period"] = "lifetime"
        for flags, value_columns in (([], ["값"]),
                                     (["--breakdown", "follow_type"], ["합계", "팔로워", "비팔로워", "모름"])):
            with self.subTest(flags=flags):
                code, out, err, _ = self.run_main(["account", "--metrics", "views", "--json", *flags],
                                                 [(is_path("/insights"), {"data": [entry]})])
                self.assertEqual(code, 0)
                self.assertEqual([json.loads(out)[0][k] for k in value_columns], [None] * len(value_columns))
                self.assertIn("기간", err)
                self.assertIn("lifetime", err)

    def test_account_rejects_negative_reach_and_keeps_zero_views(self):
        response = {"data": [{"name": "reach", "total_value": {"value": -4}},
                             {"name": "views", "total_value": {"value": 0}}]}
        code, out, err, _ = self.run_main(["account", "--metrics", "reach,views", "--json"],
                                         [(is_path("/insights"), response)])
        self.assertEqual(code, 0)
        self.assertEqual([row["값"] for row in json.loads(out)], [None, 0])
        self.assertIn("reach", err)

    def test_top_stops_insights_after_account_rate_limit(self):
        for status in (400, 429):
            with self.subTest(status=status):
                code, out, err, net = self.run_main(["top", "--limit", "2", "--json"], [
                    (is_path("/media"), {"data": MEDIA}),
                    (is_path("/2001/insights"), lambda url: http_error(url, status, "Account limit", 80002)),
                    (is_path("/2002/insights"), lambda url: http_error(url, status, "Account limit", 80002)),
                ])
                self.assertEqual((code, [row["id"] for row in json.loads(out)]), (1, ["2001", "2002"]))
                self.assertEqual([row["조회수"] for row in json.loads(out)], [None, None])
                self.assertEqual(len([path for path, _ in net.calls if path.endswith("/insights")]), 1)
                self.assertEqual(len(err.splitlines()), 1)

    def test_table_name_linebreak_keeps_one_row_and_json_keeps_name(self):
        profile = dict(ME, name="first\r\nsecond")
        for flags in ([], ["--json"]):
            with self.subTest(flags=flags):
                code, out, err, _ = self.run_main(["me", *flags], [(IS_ACCOUNT, profile)])
                self.assertEqual((code, err), (0, ""))
                if flags:
                    self.assertEqual(json.loads(out)[0]["이름"], profile["name"])
                else:
                    self.assertEqual(len(out.splitlines()), 3)
                    self.assertIn("first second", out.splitlines()[-1])

    def test_http_200_error_has_one_masked_line(self):
        code, out, err, _ = self.run_main(["me", "--json"], [
            (IS_ACCOUNT, {"error": {"message": "first\nsecond " + TOKEN, "code": 100}}),
        ])
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn("first second ***", err)


class R4RequestedFixes(Base):
    def test_empty_dates(self):
        for flag in ("--since", "--until"):
            with self.subTest(flag=flag):
                code, _, _, net = self.run_main(["account", flag, "", "--json"], [])
                self.assertEqual(code, 1)
                self.assertEqual(net.calls, [])

    def test_list_rate_limit_stops_top_insights(self):
        url = "https://graph.facebook.com/%s/%s/media?after=next" % (ig.API_VERSION, IG)
        code, out, err, net = self.run_main(["top", "--limit", "3", "--json"], [
            (lambda p, q: p.endswith("/media") and "after" not in q, {"data": MEDIA, "paging": {"next": url}}),
            (lambda p, q: p.endswith("/media") and "after" in q, lambda u: http_error(u, 429, "Account limit", 80002)),
            (lambda p, q: p.endswith("/insights"), {"data": []}),
        ])
        self.assertEqual(code, 1)
        self.assertEqual([r["조회수"] for r in json.loads(out)], [None, None])
        self.assertFalse(any(p.endswith("/insights") for p, _ in net.calls))
        self.assertEqual(len(err.splitlines()), 1)

    def test_ad_insights_are_unsupported(self):
        code, _, err, net = self.run_main(["insights", "--media", MID, "--json"], [
            (is_path("/" + MID), {"id": MID, "media_type": "IMAGE", "media_product_type": "AD"}),
            (is_path("/insights"), {"data": []}),
        ])
        self.assertEqual(code, 1)
        self.assertIn("광고", err)
        self.assertFalse(any(p.endswith("/insights") for p, _ in net.calls))

    def test_account_rejects_empty_metrics_without_loading_credentials(self):
        for value in ("", " ", "views,", ",reach", "views, ,reach"):
            for extra in ([], ["--breakdown", "follow_type"]):
                with self.subTest(value=value, extra=extra), unittest.mock.patch.object(
                    ig, "load_token", wraps=ig.load_token
                ) as load:
                    code, out, err, _ = self.run_main(["account", "--metrics=" + value, "--json", *extra], [
                        (is_path("/1784/insights"), {"data": []}),
                    ])
                    self.assertEqual((code, out), (2, ""))
                    self.assertIn("--metrics", err)
                    load.assert_not_called()

    def test_dates_require_the_documented_calendar_format(self):
        for flag in ("--since", "--until"):
            for value in ("20261120", "2026-W46-1"):
                with self.subTest(flag=flag, value=value), unittest.mock.patch.object(
                    ig, "load_token", wraps=ig.load_token
                ) as load:
                    code, out, err, _ = self.run_main(
                        ["account", flag, value, "--json"], [(is_path("/1784/insights"), {"data": []})]
                    )
                    self.assertEqual((code, out), (1, ""))
                    self.assertIn("YYYY-MM-DD", err)
                    load.assert_not_called()


class R6DisplayTests(Base):
    def test_skin_tone_emoji_width(self):
        self.assertEqual(ig.display_width("👍🏽"), 2)
        self.assertEqual(ig.display_width("ABCD"), 4)

    def test_combined_emoji_keeps_numeric_column_aligned(self):
        for caption in ("❤️", "👩‍💻", "👩🏽‍💻", "❤️‍🔥"):
            with self.subTest(caption=caption), contextlib.redirect_stdout(io.StringIO()) as out:
                ig.print_table(["name", "views"], [[caption, 7], ["abcd", 8]])
                self.assertEqual(out.getvalue().splitlines()[2:], [f"{caption}    7", "abcd  8"])
        self.assertEqual(ig.display_width("A\u200dB"), 2)

    def test_name_only_keeps_warning_off_stdout(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.write_token(saved=now, expires=now + dt.timedelta(days=3))
        code, out, err, _ = self.run_main(["me", "--name-only"], [(IS_ACCOUNT, ME)])
        self.assertEqual((code, out.strip()), (0, "tester"))
        self.assertIn("경고:", err)


class R9HelpTests(unittest.TestCase):
    def test_account_breakdown_help_explains_both_metric_types(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as exit_result:
            ig.main(["account", "--help"])
        self.assertEqual(exit_result.exception.code, 0)
        text = " ".join(output.getvalue().split())
        self.assertIn("views와 reach는 팔로워, 비팔로워, 모름", text)
        self.assertIn("follows_and_unfollows는 신규 팔로우와 팔로우 해제 또는 계정 이탈", text)


class R10HelpTests(unittest.TestCase):
    def test_metrics_help_and_readmes_show_one_powershell_argument(self):
        from pathlib import Path

        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as result:
            ig.main(["account", "--help"])
        self.assertEqual(result.exception.code, 0)
        self.assertIn("--metrics 'views, reach'", " ".join(output.getvalue().split()))
        for name in ("README.md", "README.ko.md"):
            with self.subTest(readme=name):
                readme = (Path(HERE).parent / name).read_text(encoding="utf-8")
                self.assertIn("--metrics 'views, reach'", readme)


class R9Stops(Base):
    def test_limit_codes_and_http_429_stop_remaining_insights(self):
        for status, graph_code in [(400, 4), (400, 17), (400, 32), (400, 613), (400, 80002), (429, 999)]:
            with self.subTest(status=status, graph_code=graph_code):
                code, out, err, net = self.run_main(["top", "--limit", "2", "--json"], [
                    (is_path("/media"), {"data": MEDIA}),
                    (is_path("/insights"), lambda u: http_error(u, status, "limit", graph_code))])
                self.assertEqual(code, 1)
                self.assertEqual(len(json.loads(out)), 2)
                self.assertEqual(len([x for x in net.calls if x[0].endswith("/insights")]), 1)

    def test_limit_preserves_previous_views(self):
        posts = [dict(MEDIA[0], id=str(3000 + n)) for n in range(3)]
        code, out, err, net = self.run_main(["top", "--limit", "3", "--json"], [
            (is_path("/media"), {"data": posts}),
            (is_path("/3000/insights"), {"data": [{"name": "views", "values": [{"value": 7}]}]}),
            (is_path("/3001/insights"), lambda u: http_error(u, 400, "limit", 80002)),
        ])
        self.assertEqual(code, 1)
        self.assertEqual({row["id"]: row["조회수"] for row in json.loads(out)},
                         {"3000": 7, "3001": None, "3002": None})
        self.assertEqual([path for path, _ in net.calls if path.endswith("/insights")],
                         ["/v27.0/3000/insights", "/v27.0/3001/insights"])

    def test_list_limit_stops_insights(self):
        next_url = "https://graph.facebook.com/%s/%s/media?after=next" % (ig.API_VERSION, IG)
        for status, graph_code in [(400, 4), (400, 17), (400, 32), (400, 613), (400, 80002), (429, 999)]:
            with self.subTest(status=status, graph_code=graph_code):
                code, out, err, net = self.run_main(["top", "--limit", "3", "--json"], [
                    (lambda p, q: p.endswith("/media") and "after" not in q, {"data": MEDIA, "paging": {"next": next_url}}),
                    (lambda p, q: p.endswith("/media") and "after" in q, lambda u: http_error(u, status, "limit", graph_code)),
                    (is_path("/insights"), {"data": []})])
                self.assertEqual((code, len(json.loads(out))), (1, 2))
                self.assertFalse(any(path.endswith("/insights") for path, q in net.calls))

    def test_two_consecutive_connection_errors_stop_and_success_resets_counter(self):
        media = [dict(MEDIA[0], id=str(3000 + i)) for i in range(6)]
        for outcomes, expected_calls, expected_views in (
            ([None] * 6, 2, [None] * 6),
            ([None, 8, 3, None, None, 99], 5, [None, 8, 3, None, None, None]),
        ):
            calls = []

            def insight(url):
                calls.append(url)
                value = outcomes[len(calls) - 1]
                if value is None:
                    raise TimeoutError("timeout")
                return Resp({"data": [{"name": "views", "values": [{"value": value}]}]})
            net = FakeNet([(is_path("/media"), {"data": media})])
            def opener(request, timeout=None):
                url = getattr(request, "full_url", request)
                if urllib.parse.urlsplit(url).path.endswith("/insights"):
                    return insight(url)
                return net(request, timeout)
            ig.urlopen = opener
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as ex: ig.main(["top", "--limit", "6", "--json"])
            self.assertEqual(ex.exception.code, 1)
            rows = json.loads(out.getvalue())
            self.assertEqual(len(rows), len(media))
            self.assertEqual({r["id"]: r["조회수"] for r in rows},
                             {post["id"]: value for post, value in zip(media, expected_views)})
            self.assertEqual(len(calls), expected_calls)

    def test_follow_column_check_rejects_swapped_headers(self):
        original = ig.print_table
        def swapped(headers, rows):
            headers = list(headers)
            if "신규 팔로우" in headers:
                a, b = headers.index("합계"), headers.index("신규 팔로우")
                headers[a], headers[b] = headers[b], headers[a]
            return original(headers, rows)
        with unittest.mock.patch.object(ig, "print_table", side_effect=swapped):
            with self.assertRaises(AssertionError): self.test_follow_table_values_under_corresponding_headers()

    def test_follow_table_values_under_corresponding_headers(self):
        import unicodedata
        width = lambda s: sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)
        data = [bd_entry("follows_and_unfollows", 11, [("FOLLOWER", 8), ("NON_FOLLOWER", 3), ("UNKNOWN", 2)])]
        code, out, _, _ = self.run_main(["account", "--breakdown", "follow_type", "--metrics", "follows_and_unfollows"], [(is_path("/1784/insights"), {"data": data})])
        self.assertEqual(code, 0)
        lines = out.splitlines(); head = next(x for x in lines if "신규 팔로우" in x); row = next(x for x in lines if x.startswith("follows_and_unfollows"))
        for label, value in [("합계", "11"), ("신규 팔로우", "8"), ("팔로우 해제 또는 계정 이탈", "3"), ("모름", "2")]:
            self.assertEqual(width(head[:head.index(label)]), width(row[:row.index(value)]), label)


class R10Stops(Base):
    class ShortBody(Resp):
        def read(self):
            raise http.client.IncompleteRead(b'{"data":', 8)

    def test_two_truncated_insight_bodies_stop_and_keep_views(self):
        posts = [dict(MEDIA[0], id=str(3000 + i)) for i in range(6)]
        net = FakeNet([
            (is_path("/media"), {"data": posts}),
            (is_path("/3000/insights"), {"data": [{"name": "views", "values": [{"value": 8}]}]}),
            (is_path("/3001/insights"), {"data": [{"name": "views", "values": [{"value": 3}]}]}),
            (is_path("/insights"), {"data": []}),
        ])
        truncated = {"/3002/insights", "/3003/insights", "/3004/insights", "/3005/insights"}

        def opener(request, timeout=None):
            response = net(request, timeout)
            path = urllib.parse.urlsplit(request.full_url).path
            return self.ShortBody({}) if any(path.endswith(suffix) for suffix in truncated) else response

        ig.urlopen = opener
        code, out, err, _ = self.run_main(["top", "--limit", "6", "--json"], None)
        self.assertEqual(code, 1)
        self.assertEqual(sum(path.endswith("/insights") for path, _ in net.calls), 4)
        self.assertEqual({r["id"]: r["조회수"] for r in json.loads(out)},
                         {"3000": 8, "3001": 3, "3002": None, "3003": None, "3004": None, "3005": None})
        self.assertIn("게시물 3개 조회수 빈칸", err)

    def test_truncated_list_body_and_insight_timeout_share_counter(self):
        next_url = "https://graph.facebook.com/%s/%s/media?after=next" % (ig.API_VERSION, IG)
        net = FakeNet([
            (lambda p, q: p.endswith("/media") and "after" not in q,
             {"data": MEDIA, "paging": {"next": next_url}}),
            (is_path("/media"), {"data": []}),
            (is_path("/insights"), lambda u: TimeoutError("timeout")),
        ])

        def opener(request, timeout=None):
            response = net(request, timeout)
            return self.ShortBody({}) if "after=next" in request.full_url else response

        ig.urlopen = opener
        code, out, err, _ = self.run_main(["top", "--limit", "3", "--json"], None)
        self.assertEqual(code, 1)
        self.assertEqual(sum(path.endswith("/insights") for path, _ in net.calls), 1)
        self.assertEqual({r["id"]: r["조회수"] for r in json.loads(out)},
                         {post["id"]: None for post in MEDIA})
        self.assertIn("IncompleteRead", err)


class R9CrossStage(Base):
    def test_list_timeout_then_insight_timeout_stops_remaining(self):
        next_url = "https://graph.facebook.com/%s/%s/media?after=next" % (ig.API_VERSION, IG)
        code, out, err, net = self.run_main(["top", "--limit", "3", "--json"], [
            (lambda p, q: p.endswith("/media") and "after" not in q, {"data": MEDIA, "paging": {"next": next_url}}),
            (lambda p, q: p.endswith("/media") and "after" in q, lambda u: TimeoutError("timeout")),
            (is_path("/insights"), lambda u: TimeoutError("timeout"))])
        self.assertEqual((code, len(json.loads(out))), (1, 2))
        self.assertEqual(len([p for p, q in net.calls if p.endswith("/insights")]), 1)


if __name__ == "__main__":
    unittest.main()
