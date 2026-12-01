"""Instagram 프로페셔널 계정 통계 도구 (Facebook Graph API, Instagram Graph API). 읽기 전용 호출만 쓴다.

호스트는 graph.facebook.com, 토큰은 Facebook 페이지 토큰(EAA로 시작)이다. 페이지 토큰은 set_token.ps1이
60일 사용자 토큰으로 받아 token.json에 저장한다(예전 형식인 사용자 토큰을 그대로 저장한 파일도 읽는다).
참고 문서(Meta for Developers):
- 미디어: https://developers.facebook.com/docs/instagram-platform/reference/instagram-media
- 미디어 insights: https://developers.facebook.com/docs/instagram-platform/reference/instagram-media/insights
- 계정 insights: https://developers.facebook.com/docs/instagram-platform/api-reference/instagram-user/insights

API 오류는 모두 실패다. 오류 문구만으로는 미지원 지표와 기간, 권한 오류를 가를 수 없어서, 지표를 빼고 성공하거나
지표별로 다시 묻거나 필드를 줄여 다시 묻지 않는다. 주 요청이 실패하면 오류 한 줄과 종료 1, top은 게시물 하나의
조회수가 실패해도 성공한 행은 내고 그 칸만 빈칸으로 두며 끝에 오류 줄과 종료 1이다.

토큰 값은 어디에도 출력하지 않는다. 정상 출력, 오류 문구, 경고, 인자 오류는 mask()를 거치고, 요청 URL 원문은 오류에 넣지 않는다.
토큰은 인증 헤더로만 https://graph.facebook.com/ 에 보내고 리다이렉트는 따라가지 않는다.
응답 본문의 NaN, Infinity, 1e999는 표준 JSON이 아니라 형식 오류다(--json 출력은 표준 JSON만 낸다).

지표 응답의 꼴 검사(이 도구가 확인하는 범위): data가 목록이 아니면 형식 오류(종료 1), 빈 목록이면 요청 지표 모두 모름(빈칸).
같은 요청 지표가 data에 두 번 이상 오면 그 지표만 빈칸과 경고 한 줄(account, insights, top, --breakdown 공통).
--breakdown follow_type은 dimension_keys가 ["follow_type"]인 묶음의 분류만 받고(없거나 null이거나 다르면 경고하고 그 묶음은 받지 않음),
기본 지표 views, reach의 합계와 분류는 정수(불리언 제외)일 때만 받는다(정수가 아니면 그 칸만 빈칸과 경고, 0은 유효).
그 밖의 지표와 일반 account, insights 값의 형식은 검사하지 않는다. top의 조회수는 음이 아닌 정수여야 한다.
경고는 종료 코드를 바꾸지 않는다.
계정 기간 합계(account, account --breakdown)는 total_value.value만 합계로 받는다. 합계 값이 없고(total_value 키 없음, {}, null 포함)
일별 값만 오면(하나든 여럿이든) 합계는 빈칸과 경고 한 줄이다. 표는 터미널 표시 너비로 칸을 맞춘다(한글은 두 칸). 게시물 insights와 top은 lifetime 또는 period를 생략한 응답의 단일 값(values가 하나)도 받는다.
막는 범위는 요청 실패, 필드와 목록 누락, 위에서 검사하는 구조(follow_type 차원 키, 같은 지표 되풀이, views/reach 정수)까지다.
실제 Graph API가 보내지 않는 그 밖의 엉터리 응답 꼴은 범위 밖이다.
"""
import argparse
import datetime as dt
import http.client
import json
import math
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

API_VERSION = "v27.0"
API_HOST = "https://graph.facebook.com/"
API_BASE = API_HOST + API_VERSION
TIMEOUT = 30

CONF_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.config"), "instagram-stats"
)
TOKEN_PATH = os.path.join(CONF_DIR, "token.json")
TOKEN_MISSING_MSG = "설정 폴더에 token.json이 없어요. set_token.ps1이나 README의 수동 설정을 이용해요."
TOKEN_EXPIRED_MSG = "토큰 만료, 그래프 API 탐색기에서 새로 받아 set_token.ps1로 다시 저장해요"

EXPIRY_WARN_DAYS = 7  # 만료까지 이 날수 이하면 경고한다
MAX_PAGES = 100  # 게시물 목록에서 따라갈 쪽 수 상한(서버가 같은 쪽을 되풀이해도 끝나게 한다)

KST = dt.timezone(dt.timedelta(hours=9))

# 미디어 insights 지표. 지원 종료된 impressions, plays, video_views는 쓰지 않는다.
# 이름은 미디어 유형과 API 버전마다 다를 수 있다. 한 번에 묻고 거부되면 요청 전체가 실패한다(fetch_insights).
MEDIA_METRICS = {
    "REELS": ["views", "reach", "likes", "comments", "saved", "shares", "total_interactions",
              "ig_reels_avg_watch_time", "ig_reels_video_view_total_time"],
    "FEED": ["views", "reach", "likes", "comments", "saved", "shares", "total_interactions",
             "follows", "profile_visits"],
    "STORY": ["views", "reach", "shares", "total_interactions", "replies", "follows", "profile_visits"],
}

# 계정 insights 기본 지표(문서 표에서 period=day, metric_type=total_value를 지원하는 것).
# API가 조합을 거부하면 --metrics로 지원되는 지표를 지정한다.
# follower_count는 기본에서 뺐다(--metrics로 직접 줄 수는 있다).
ACCOUNT_METRICS = ["reach", "views", "accounts_engaged", "total_interactions", "likes", "comments",
                   "saves", "shares", "follows_and_unfollows", "profile_links_taps", "profile_views"]

BREAKDOWN_METRICS = {"follow_type": ["views", "reach"]}
# follow_type의 dimension_values와 표 머리.
FOLLOW_TYPES = [("FOLLOWER", "팔로워"), ("NON_FOLLOWER", "비팔로워"), ("UNKNOWN", "모름")]

MEDIA_FIELDS = "id,caption,media_type,media_product_type,timestamp,like_count,comments_count,permalink"
ACCOUNT_FIELDS = "id,username,name,followers_count,follows_count,media_count"

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """리다이렉트를 따라가지 않는다. 따라가면 토큰이 든 요청이 graph.facebook.com 밖으로 나갈 수 있다."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # 따라가지 않으면 urllib가 3xx를 HTTPError로 올린다


_opener = urllib.request.build_opener(_NoRedirect)


def urlopen(url, timeout=None):  # 시험이 바꿔 끼운다
    return _opener.open(url, timeout=timeout)


def die(msg, file=None):
    print(mask(msg), file=file or sys.stdout)
    sys.exit(1)


# ---- 토큰 가리기 ----

_SECRETS = set()


def remember_secret(value):
    if isinstance(value, str) and value:
        _SECRETS.add(value)


def remember_token_fields(data):
    """token.json의 토큰 값(페이지 토큰, 사용자 토큰)을 가릴 목록에 올린다."""
    if isinstance(data, dict):
        for key in ("access_token", "user_access_token"):
            remember_secret(data.get(key))


def remember_saved_tokens(path=None):
    """token.json을 읽어 토큰을 가릴 목록에 올린다. 인자 오류처럼 토큰을 읽기 전에 나는 실패용이고, 읽지 못하면 그냥 둔다."""
    try:
        with open(path or TOKEN_PATH, encoding="utf-8-sig") as f:
            remember_token_fields(json.load(f))
    except Exception:  # noqa: BLE001
        pass


_TOKEN_LIKE = re.compile(r"(?:EAA|IGAA)[A-Za-z0-9_-]{8,}")


def mask(text):
    """문자열에서 access_token 파라미터 값, 토큰 꼴(EAA..., IGAA...), 알려진 토큰 값을 가린다."""
    s = str(text)
    variants = set()
    for value in _SECRETS:
        variants.add(value)
        for encoded in (urllib.parse.quote(value, safe=""), urllib.parse.quote_plus(value)):
            variants.add(encoded)
            variants.add(re.sub(r"%[0-9A-F]{2}", lambda match: match[0].lower(), encoded))
    for value in sorted(variants, key=len, reverse=True):
        s = s.replace(value, "***")
    s = re.sub(r"(access_token(?:=|%3D))[^&\s\"']+", r"\1***", s, flags=re.I)
    s = _TOKEN_LIKE.sub("***", s)
    return s


def mask_deep(v):
    """dict, list 안의 문자열 값을 모두 mask()한 사본. 응답에서 받은 값을 출력하기 전에 쓴다."""
    if isinstance(v, str):
        return mask(v)
    if isinstance(v, dict):
        return {mask(k) if isinstance(k, str) else k: mask_deep(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [mask_deep(x) for x in v]
    return v


# ---- 실패 단위 ----

class ApiError(Exception):
    """API 요청 하나의 실패를 한 줄 문구로 바꾼 것. status는 HTTP 상태코드, code는 Graph 오류 코드(없으면 None)."""

    def __init__(self, text, status=None, code=None, connection=False):
        super().__init__(mask(text))
        self.status = status
        self.code = code
        self.connection = connection


def top_request_failure(error, consecutive_connection_failures):
    failures = consecutive_connection_failures + 1 if error.connection else 0
    stop = error.status == 429 or error.code in (4, 17, 32, 613, 80002) or failures >= 2
    return stop, failures


def _short(text, n=200):
    """공백을 한 칸으로 줄여 n자까지. 가린 뒤에 자른다(먼저 자르면 토큰이 가림 꼴에서 벗어나 앞부분이 남는다)."""
    return " ".join(mask(text).split())[:n]


def _graph_error(body):
    """Graph 오류 본문 {"error": {"message", "code", ...}}에서 (문구, 코드)."""
    try:
        obj = json.loads(body)
    except Exception:  # noqa: BLE001
        return _short(body), None
    if not isinstance(obj, dict):
        return _short(body), None
    err = obj.get("error") or {}
    if isinstance(err, str):  # {"error": "service failure"}처럼 문자열로 오는 경우
        return _short(err), None
    if not isinstance(err, dict):
        err = {}
    msg = err.get("message") or ""
    if not isinstance(msg, str):
        msg = str(msg)
    code = err.get("code")
    subcode = err.get("error_subcode")
    if code is not None:
        msg = "%s (code %s%s)" % (msg, code, ", subcode %s" % subcode if subcode else "")
    if code == 190:
        if subcode == 463:
            guidance = TOKEN_EXPIRED_MSG
        elif subcode == 460:
            guidance = "비밀번호가 변경됐어요. 다시 인증하고 set_token.ps1로 새 토큰을 저장해요"
        else:
            guidance = "다시 인증하고 그래프 API 탐색기에서 새 토큰을 받아 set_token.ps1로 저장해요"
        msg += " - " + guidance
    return msg, code


def _strip_url(text, url):
    """오류 문구에서 원본 요청 URL을 빼고 반환한다."""
    s = str(text).replace(url, "<요청 URL>")
    base = url.split("?", 1)[0]
    if base:
        s = s.replace(base, "<요청 URL>")
    return s


class _NonFiniteNumber(ValueError):
    """응답 본문에 NaN, Infinity, 1e999처럼 유한하지 않은 수가 있다(표준 JSON이 아니다)."""


def _reject_constant(name):
    raise _NonFiniteNumber(name)


def _finite_float(text):
    v = float(text)
    if not math.isfinite(v):  # 1e999는 parse_constant를 거치지 않고 inf로 읽힌다
        raise _NonFiniteNumber(text)
    return v


def http_get(url, token=None):
    """GET 하나. 본문 dict를 돌려주고, 어느 단계의 실패든 ApiError로 바꿔 올린다.
    ApiError는 except 블록 밖에서 올린다. 안에서 올리면 토큰이 든 URL을 가진 원래 예외가 __context__에 남는다."""
    if not next_page_ok(url):
        raise ApiError("오류 설정: https://graph.facebook.com/ 이 아닌 주소라 요청하지 않아요")
    # Header validation exceptions can contain an escaped copy of the credential.
    if token is not None and re.search(r"[\x00-\x1f\x7f]", token):
        raise ApiError("오류 설정: 인증 헤더에 허용되지 않는 문자가 있어요. 토큰 파일을 다시 준비해요")
    failure = None
    raw = None
    try:
        if token is None:
            request = url
        else:
            remember_secret(token)
            request = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
        with urlopen(request, timeout=TIMEOUT) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        try:
            with e:
                body = e.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            body = ""
        msg, code = _graph_error(body)
        if 300 <= e.code < 400:
            msg = "리다이렉트는 따라가지 않아요"
        text = _strip_url(" ".join((msg or str(e.reason)).split()), url)
        failure = ("오류 %s: %s" % (e.code, text), e.code, code)
    except Exception as e:  # noqa: BLE001  시간 초과, 연결 끊김 등
        text = _strip_url(" ".join(str(e).split()), url)
        connection = isinstance(e, (OSError, http.client.IncompleteRead))
        failure = ("오류 %s: %s" % (type(e).__name__, text), None, None, connection)
    if failure:
        raise ApiError(*failure)
    body = None
    bad = None
    try:
        body = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant, parse_float=_finite_float)
    except Exception as e:  # noqa: BLE001
        bad = "표준 JSON이 아닌 수" if isinstance(e, _NonFiniteNumber) else type(e).__name__
    if bad:
        raise ApiError("오류 응답 꼴: JSON이 아님(%s)" % bad)
    if not isinstance(body, dict):
        raise ApiError("오류 응답 꼴: 본문이 dict가 아님(%s)" % type(body).__name__)
    if "error" in body:  # 200인데 오류 본문이 오는 경우
        msg, code = _graph_error(json.dumps(body))
        text = " ".join(_strip_url(msg, url).split())
        raise ApiError("오류 200: %s" % text, 200, code)
    return body


def api(path, token, **params):
    url = "%s/%s?%s" % (API_BASE, path.lstrip("/"), urllib.parse.urlencode(params))
    return http_get(url, token)


def call(fn, what, errors):
    """보조 요청 하나. (응답, None) 또는 (None, 문구). 실패는 errors에 남긴다."""
    try:
        return fn(), None
    except ApiError as e:
        msg = "%s (%s)" % (e, what)
        errors.append(msg)
        return None, msg


# ---- 토큰 파일과 연장 ----

def utc_now():
    return dt.datetime.now(dt.timezone.utc)


def parse_time(s):
    if not s:
        return None
    try:
        t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def load_token(path=None, out=None, *, verify=False):
    """token.json을 읽는다. 실패 문구는 out(기본 표준 출력)에 한 줄 내고 종료 1."""
    path = path or TOKEN_PATH
    prefix = "verify-config " if verify else ""
    if not os.path.exists(path):
        die(prefix + TOKEN_MISSING_MSG, out)
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except Exception as e:  # noqa: BLE001
        die(prefix + "token.json을 읽지 못했어요(%s), set_token.ps1로 다시 저장해요" % type(e).__name__, out)
    tok = (data or {}).get("access_token") if isinstance(data, dict) else None
    if not isinstance(tok, str) or not tok.strip():
        die(prefix + "token.json에 access_token이 없어요(비어 있거나 문자열이 아니어도 같아요), set_token.ps1로 다시 저장해요", out)
    remember_token_fields(data)
    return data


def token_permission_notice(path):
    if os.name != "posix":
        return None
    try:
        mode = os.stat(path).st_mode
    except OSError:
        return None
    if mode & 0o044:
        return "경고: token.json을 다른 사용자가 읽을 수 있어요. 파일 권한을 0600으로 제한해요."
    return None


def expiry_notice(data, now=None):
    """만료 안내 문구 또는 None. expires_at을 기준으로, 지났으면 만료 안내, EXPIRY_WARN_DAYS일 이하로 남았으면 경고.
    expires_at은 예전 형식(사용자 토큰)에서는 저장 시각+60일이고, 만료 시각을 저장하지 않은 페이지 토큰은 null이다. 만료 시각을 모르면 None."""
    now = now or utc_now()
    exp = parse_time(data.get("expires_at"))
    if exp is None:
        return None
    left = exp - now
    if left <= dt.timedelta(0):
        return "경고: " + TOKEN_EXPIRED_MSG
    if left <= dt.timedelta(days=EXPIRY_WARN_DAYS):
        return "경고: 토큰 만료까지 %d일 남았어요(%s), 그래프 API 탐색기에서 새로 받아 set_token.ps1로 다시 저장해요" % (
            left.days, exp.astimezone(KST).date().isoformat())
    return None


def _is_id(v):
    return isinstance(v, str) and re.fullmatch(r"[0-9]+", v) is not None  # isdigit()은 전각 숫자도 받는다


def resolve_ig_id(data, token, warn):
    """IG 사용자 ID. token.json의 ig_user_id, 없으면 page_id가 가리키는 페이지의 instagram_business_account.
    연결된 페이지를 직접 조회한다."""
    ig = data.get("ig_user_id")
    if ig is not None and not isinstance(ig, str):
        ig = str(ig)
    if _is_id(ig):
        return ig
    if ig:
        warn("경고: token.json의 ig_user_id가 숫자가 아니라 페이지에서 찾아요")
    page = data.get("page_id")
    if page is None or page == "":
        raise ApiError("오류 설정: token.json에 ig_user_id 또는 page_id가 필요해요")
    page = str(page)
    if not _is_id(page):
        raise ApiError("오류 설정: token.json의 page_id가 숫자가 아니에요, set_token.ps1로 다시 저장해요")
    recovery = ("set_token.ps1로 다시 설정하거나 장기 사용자 토큰으로 연결 ID를 확인해 "
                "token.json에 ig_user_id를 추가해요")
    try:
        body = api(page, token, fields="name,instagram_business_account")
    except ApiError as e:
        if e.status in (200, 400, 403) and e.code in (10, 100, 200):
            raise ApiError("%s, %s" % (e, recovery), e.status, e.code) from None
        raise
    iba = body.get("instagram_business_account")
    got = iba.get("id") if isinstance(iba, dict) else None
    if not _is_id(str(got) if got is not None else None):
        raise ApiError("오류 응답 꼴: 페이지 %s에 instagram_business_account 없음, 페이지와 IG 계정 연결을 확인해요. %s" % (page, recovery))
    return str(got)


# ---- 출력 ----

# Estimate two cells for emoji-style symbols and common emoji joined with U+200D.
_EMOJI_SYMBOL = r"[\u2194-\u21ff\u2300-\u23ff\u25aa-\u27bf\u2934-\u2935\u2b00-\u2bff]"
_EMOJI_COMPONENT = rf"(?:[\U0001f300-\U0001faff]\ufe0f?|{_EMOJI_SYMBOL}\ufe0f)[\U0001f3fb-\U0001f3ff]?"
_TABLE_EMOJI = re.compile(rf"{_EMOJI_COMPONENT}(?:\u200d{_EMOJI_COMPONENT})+|{_EMOJI_SYMBOL}\ufe0f")


def display_width(text):
    """터미널 표시 너비. 한글 등 동아시아 넓은 글자는 두 칸, 결합 표시와 폭 없는 문자 형식은 0칸.
    len()으로 세면 한글 머리글 밑 칸이 어긋나 빈 칸 옆 값이 다른 머리글 밑에 보인다."""
    total = 0
    for ch in _TABLE_EMOJI.sub("  ", text):
        if unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me", "Cf") or "\U0001f3fb" <= ch <= "\U0001f3ff":
            continue
        total += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return total


def print_table(headers, rows):
    cells = [[("" if c is None else " ".join(mask(c).replace("\t", " ").splitlines())) for c in r] for r in rows]
    widths = [display_width(h) for h in headers]
    for r in cells:
        for i, c in enumerate(r):
            widths[i] = max(widths[i], display_width(c))
    pad = lambda c, w: c + " " * (w - display_width(c))
    line = lambda r: "  ".join(pad(c, widths[i]) for i, c in enumerate(r)).rstrip()
    print(line(headers))
    print(line(["-" * w for w in widths]))
    for r in cells:
        print(line(r))


def emit(headers, rows, as_json):
    if as_json:
        # allow_nan=False: 유한하지 않은 수가 들어오면 표준 JSON이 아닌 NaN, Infinity를 내지 않고 예외로 멈춘다(main이 한 줄 오류로 바꾼다)
        print(json.dumps(mask_deep([dict(zip(headers, r)) for r in rows]), ensure_ascii=False, indent=2, allow_nan=False))
    else:
        print_table(headers, rows)


def kst_date(ts):
    """API timestamp(Z 또는 숫자 오프셋)를 한국 날짜로. 못 읽으면 원문 앞 10자."""
    if not isinstance(ts, str):
        return None
    # Python 3.10의 fromisoformat은 Z 접미사와 콜론 없는 오프셋을 받지 않는다.
    s = ts[:-1] + "+00:00" if ts.endswith("Z") else re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", ts)
    try:
        return dt.datetime.fromisoformat(s).astimezone(KST).date().isoformat()
    except ValueError:
        return mask(ts)[:10]  # 자르기 전에 가린다(토큰이 잘려 가림 꼴에서 벗어나지 않게)


def short_caption(c, n=30):
    if not isinstance(c, str):
        return None
    c = " ".join(mask(c).split())  # 자르기 전에 가린다(토큰이 잘려 가림 꼴에서 벗어나지 않게)
    return c if len(c) <= n else c[:n] + "…"


def kind_of(m):
    """보여 줄 종류. media_product_type(REELS, FEED 등)이 있으면 그것, 없으면 media_type."""
    return m.get("media_product_type") or m.get("media_type")


def metric_set(m):
    pt = m.get("media_product_type")
    if pt in MEDIA_METRICS:
        return pt
    if pt is None and m.get("media_type") == "VIDEO":
        return "REELS"  # 제품 종류를 못 받은 동영상은 릴스로 보고 묻는다(거부되면 요청이 실패한다)
    return "FEED"


# ---- 요청 묶음 ----

def next_page_ok(url):
    """요청 대상이 고정 HTTPS Graph 호스트인지 검사한다."""
    return isinstance(url, str) and url.startswith(API_HOST)


def media_cursor(url, path):
    """현재 계정의 미디어 경로에서 단일 after 커서만 읽는다."""
    if not next_page_ok(url):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
        after = urllib.parse.parse_qs(parts.query, keep_blank_values=True).get("after", [])
    except ValueError:
        return None
    if (parts.scheme, parts.netloc, parts.path) != ("https", "graph.facebook.com", "/" + API_VERSION + "/" + path):
        return None
    if parts.fragment or len(after) != 1 or not after[0].strip():
        return None
    return after[0]


def list_media(token, ig, count, errors):
    """최근 게시물 count개. 첫 쪽 실패는 ApiError, 다음 쪽 실패는 errors에 남기고 확보한 행을 돌려준다.
    후속 요청은 현재 계정의 경로, 필드와 인증에 검증한 커서만 더한다."""
    limit = min(count, 50)
    path = "%s/media" % ig
    body = api(path, token, fields=MEDIA_FIELDS, limit=limit)
    items = []
    seen_ids = set()
    seen_cursors = set()
    pages = 0
    stop_requests = False
    consecutive_connection_failures = 0
    while True:
        pages += 1
        data = body.get("data")
        if not isinstance(data, list):
            if pages == 1:
                raise ApiError("오류 응답 꼴: 게시물 목록에 data 목록이 없음")
            errors.append("오류 응답 꼴: data 목록이 없음 (게시물 목록 다음 쪽, 그 뒤 게시물 빠짐)")
            break
        for i, item in enumerate(data, 1):
            raw_id = item.get("id") if isinstance(item, dict) else None
            identifier = str(raw_id) if type(raw_id) is int else raw_id
            if not _is_id(identifier):
                errors.append("오류 응답 꼴: 잘못된 id 항목 빠짐 (게시물 목록 %d쪽 #%d)" % (pages, i))
            elif identifier in seen_ids:
                errors.append("오류 응답 꼴: 같은 id %s가 되풀이돼 빠짐 (게시물 목록)" % identifier)
            else:
                seen_ids.add(identifier)
                items.append(dict(item, id=identifier))
                if len(items) == count:
                    return items, stop_requests, consecutive_connection_failures
        if "paging" not in body:
            break
        paging = body["paging"]
        if not isinstance(paging, dict):
            errors.append("오류 응답 꼴: paging이 객체가 아님 (게시물 목록, 그 뒤 게시물 빠짐)")
            break
        nxt = paging.get("next")
        if nxt is None:
            break
        remember_secret_from_url(nxt)
        after = media_cursor(nxt, path)
        if after is None:
            errors.append("오류 응답 꼴: 현재 계정의 유효한 다음 쪽 주소가 아니라 따라가지 않음 (게시물 목록, 그 뒤 게시물 빠짐)")
            break
        if after in seen_cursors:
            errors.append("오류 응답 꼴: 같은 다음 쪽 커서가 되풀이돼 멈춤 (게시물 목록, 그 뒤 게시물 빠짐)")
            break
        if pages >= MAX_PAGES:
            errors.append("오류: 게시물 목록 로컬 상한 %d쪽에 도달 (그 뒤 게시물 빠짐)" % MAX_PAGES)
            break
        seen_cursors.add(after)
        try:
            body = api(path, token, fields=MEDIA_FIELDS, limit=limit, after=after)
        except ApiError as e:
            errors.append("%s (게시물 목록 다음 쪽, 그 뒤 게시물 빠짐)" % e)
            stop_requests, consecutive_connection_failures = top_request_failure(e, consecutive_connection_failures)
            break
    return items, stop_requests, consecutive_connection_failures


def remember_secret_from_url(url):
    """URL 쿼리의 access_token 값을 가릴 목록에 올린다. 주소를 읽지 못해도(예외 문구에 값이 담길 수 있다) 예외는 올리지 않는다."""
    if not isinstance(url, str):
        return
    try:
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    except ValueError:
        q = {}
    for v in q.get("access_token", []):
        remember_secret(v)
    for v in re.findall(r"access_token=([^&#\s]+)", url):
        remember_secret(v)
        remember_secret(urllib.parse.unquote(v))


def metric_value(entry):
    """게시물 누적 지표. 명시된 기간은 lifetime이어야 하며, 합계가 없으면 단일 values 항목을 쓴다."""
    if entry.get("period") not in (None, "lifetime"):
        return None
    tv = entry.get("total_value")
    if isinstance(tv, dict) and "value" in tv:
        return tv["value"]
    vals = entry.get("values")
    if isinstance(vals, list) and len(vals) == 1 and isinstance(vals[0], dict):
        return vals[0].get("value")
    return None


def account_period_matches(entry, period, what, metric, warn):
    actual = entry.get("period")
    if period is None or actual is None or actual == period:
        return True
    warn("경고: %s 지표 %s의 응답 기간(%s)이 요청 기간(%s)과 달라 빈칸으로 둬요" % (
        what, metric, _short(actual), period))
    return False


def period_total_value(entry):
    """기간을 요청하는 계정 경로의 합계. total_value.value만 인정한다. 합계가 없으면 일별 값이 하나든 여럿이든 None(모름).
    metric_value의 「values가 한 개면 그 값」은 게시물 lifetime 지표용이라서, 여러 날 기간에 일별 값 하나만 와도
    그것을 기간 합계로 내지 않게 계정 경로는 이 함수를 쓴다."""
    tv = entry.get("total_value")
    if isinstance(tv, dict) and "value" in tv:
        return tv["value"]
    return None


def index_metrics(body, metrics, what, warn):
    """지표 응답 body의 data 목록을 {요청 지표: data 항목 또는 None(모름)}으로 묶는다(fetch_insights, fetch_breakdown 공용).
    data가 목록이 아니면 형식 실패(ApiError), 빈 목록이면 모든 요청 지표가 None(자료 없음)이다.
    같은 요청 지표가 항목 두 개 이상으로 오면 어느 쪽이 맞는지 알 수 없어서(값이 같아 보여도 세 번째가 오면 같다) 그 지표만
    None으로 두고 경고 한 줄을 낸다. 요청하지 않은 이름과 dict가 아닌 항목은 건너뛴다."""
    data = body.get("data")
    if not isinstance(data, list):
        raise ApiError("오류 응답 꼴: 지표 응답에 data 목록이 없음")
    found, count = {}, {}
    for e in data:
        name = e.get("name") if isinstance(e, dict) else None
        if name not in metrics:  # name이 목록이나 dict여도 해시하지 않고 비교만 한다
            continue
        found[name] = e
        count[name] = count.get(name, 0) + 1
    for m in dict.fromkeys(metrics):
        if count.get(m, 0) > 1:
            warn("경고: %s 지표 %s가 응답에 %d번 와서 어느 값인지 알 수 없어 빈칸으로 둬요" % (what, m, count[m]))
            found[m] = None
    return {m: found.get(m) for m in metrics}


def fetch_insights(path, token, metrics, what, warn, period_total=False, **params):
    """지표를 한 번에 묻는다. {지표: 값 또는 None(모름)}. 요청 실패(400 포함)는 ApiError로 올리고, 미지원 지표를 빼거나
    지표마다 다시 묻지 않는다(오류 문구만으로 미지원과 기간, 권한 오류를 가를 수 없다).
    data 목록 검사와 같은 지표가 여러 번 오는 경우는 index_metrics가 맡는다. 값 자체의 형식은 검사하지 않는다.
    period_total=True(계정 기간 합계)면 기간이 일치하는 total_value.value만 인정한다.
    기간이 명시적으로 다르거나 합계 없이 일별 값만 오면 빈칸과 경고다.
    False(게시물 insights, top)는 단일 lifetime 값 또는 기간이 명시되지 않은 단일 값도 받는다."""
    entries = index_metrics(api(path, token, metric=",".join(metrics), **params), metrics, what, warn)
    got = {}
    for m, e in entries.items():
        if e is None or (period_total and not account_period_matches(e, params.get("period"), what, m, warn)):
            got[m] = None
            continue
        vals = e.get("values")
        # 계정 기간 합계는 합계 값(total_value.value)이 없으면(키 없음, {}, null 모두) 일별 값이 있을 때 경고한다
        no_total = period_total_value(e) is None if period_total else "total_value" not in e
        if no_total and isinstance(vals, list) and len(vals) > (0 if period_total else 1):
            warn("경고: %s 지표 %s는 기간 합계(total_value) 없이 일별 값 %d개만 와서 빈칸으로 둬요" % (what, m, len(vals)))
        got[m] = period_total_value(e) if period_total else metric_value(e)
    return got


def breakdown_values(entry, dim, what, warn):
    """data 항목 하나의 total_value.breakdowns에서 dim 결과를 {dimension 값: 값}으로. 없으면 빈 dict(모름).
    dimension_keys가 [dim]인 묶음만 받는다(없거나 null이면 무엇으로 나눈 값인지 알 수 없다). 그 밖의 묶음은 경고하고
    그 묶음의 분류 값은 받지 않는다. 모르는 dimension 값과 같은 값이 되풀이된 것도 경고하고 내지 않는다(되풀이는 그 칸을 빈칸으로).
    값(value)의 형식은 여기서 보지 않는다(fetch_breakdown이 본다)."""
    tv = entry.get("total_value")
    bds = tv.get("breakdowns") if isinstance(tv, dict) else None
    if not isinstance(bds, list):
        return {}
    known = {k for k, _ in FOLLOW_TYPES}
    out, dup = {}, set()
    for bd in bds:
        if not isinstance(bd, dict):
            continue
        keys = bd.get("dimension_keys")
        if keys != [dim]:
            why = "없거나 null이라서" if keys is None else "[%s]이 아니라서" % dim
            warn("경고: %s 지표 %s의 breakdowns 묶음은 dimension_keys가 %s %s 값을 받지 않아요" % (
                what, entry.get("name"), why, dim))
            continue
        results = bd.get("results")
        if not isinstance(results, list):
            continue
        for r in results:
            if not isinstance(r, dict):
                continue
            dv = r.get("dimension_values")
            key = dv[0] if isinstance(dv, list) and len(dv) == 1 and isinstance(dv[0], str) else None
            if key not in known:
                warn("경고: %s 지표 %s의 %s 값 %s는 몰라서 내지 않아요" % (what, entry.get("name"), dim, key))
                continue
            if key in out:
                dup.add(key)
            out[key] = r.get("value")
    for key in dup:
        warn("경고: %s 지표 %s의 %s 값 %s가 되풀이돼 빈칸으로 둬요" % (what, entry.get("name"), dim, key))
        out[key] = None
    return out


def count_or_none(value, label, warn):
    """알려진 횟수 지표는 음이 아닌 정수(0 포함)만 받는다. 누락·null은 모름이고 그 밖의 값은 경고한다."""
    if value is None or (type(value) is int and value >= 0):
        return value
    warn("경고: %s의 값이 음이 아닌 정수가 아니라(%s) 빈칸으로 둬요" % (label, type(value).__name__))
    return None


def fetch_breakdown(path, token, metrics, dim, what, warn, **params):
    """breakdown=dim으로 지표를 한 번에 묻는다. {지표: (합계, {dimension 값: 값})}. 실패와 data 꼴, 같은 지표가 여러 번 오는
    경우는 fetch_insights와 같다(index_metrics. 요청 실패는 ApiError, 지표를 빼거나 다시 묻지 않음, data가 빈 목록이면 모두 모름).
    요청과 다른 기간이 명시되면 해당 지표의 합계와 분류를 모두 비운다.
    값 형식은 확인한 지표(BREAKDOWN_METRICS[dim])의 합계와 분류에만 음이 아닌 정수 검사를 한다.
    --metrics로 준 다른 지표는 값 형식을 확인하지 못해서 그대로 낸다."""
    entries = index_metrics(api(path, token, metric=",".join(metrics), breakdown=dim, **params), metrics, what, warn)
    out = {}
    for m, e in entries.items():
        if e is None or not account_period_matches(e, params.get("period"), what, m, warn):
            out[m] = (None, {})
            continue
        vals = e.get("values")
        if period_total_value(e) is None and isinstance(vals, list) and vals:  # total_value 키 없음, {}, null 모두
            warn("경고: %s 지표 %s는 기간 합계(total_value) 없이 일별 값 %d개만 와서 빈칸으로 둬요" % (what, m, len(vals)))
        total, parts = period_total_value(e), breakdown_values(e, dim, what, warn)
        if m in BREAKDOWN_METRICS.get(dim, ()):
            total = count_or_none(total, "%s 지표 %s의 합계" % (what, m), warn)
            parts = {k: count_or_none(v, "%s 지표 %s의 %s 값 %s" % (what, m, dim, k), warn) for k, v in parts.items()}
        out[m] = (total, parts)
    return out


# ---- 하위 명령 ----

def cmd_me(args):
    me = api(args.ig, args.token, fields=ACCOUNT_FIELDS)
    if args.name_only:
        raw = me.get("username") or me.get("name")
        # 이름이 문자열이 아니거나 공백뿐이면 성공이 아니다(set_token.ps1은 이 출력이 있어야 token.json을 교체한다. 숫자나 목록을 이름으로 찍지 않는다)
        if not isinstance(raw, str) or not raw.strip():
            raise ApiError("오류 응답 꼴: 계정 응답에 이름이 없음")
        name = mask(raw)
        print(json.dumps(name, ensure_ascii=False) if args.json else name)  # --json이면 이름을 JSON 문자열로
        return
    emit(["ig_user_id", "username", "이름", "팔로워", "팔로우", "게시물"],
         [[me.get("id") or args.ig, me.get("username"), me.get("name"),
           me.get("followers_count"), me.get("follows_count"), me.get("media_count")]], args.json)


def media_row(m):
    return [m["id"], kind_of(m), kst_date(m.get("timestamp")), short_caption(m.get("caption")),
            m.get("like_count"), m.get("comments_count")]


MEDIA_HEADERS = ["id", "종류", "올린 날(한국)", "캡션", "좋아요", "댓글"]


def cmd_media(args):
    items, _, _ = list_media(args.token, args.ig, args.limit, args.errors)
    emit(MEDIA_HEADERS, [media_row(m) for m in items], args.json)


def cmd_insights(args):
    m = api(args.media, args.token, fields="id,media_type,media_product_type,timestamp")
    if m.get("media_product_type") == "AD":
        raise ApiError("오류: 광고 게시물 지표는 지원 범위 밖이에요.")
    kind = metric_set(m)
    vals = fetch_insights("%s/insights" % args.media, args.token, MEDIA_METRICS[kind],
                          "게시물 %s" % args.media, args.warn)
    if not args.json:
        print(mask("게시물 %s, 종류 %s, 지표 묶음 %s" % (args.media, kind_of(m), kind)))
    emit(["지표", "값"], [[k, v] for k, v in vals.items()], args.json)


def cmd_top(args):
    items, stop_requests, consecutive_connection_failures = list_media(args.token, args.ig, args.limit, args.errors)
    rows = []
    for index, m in enumerate(items):
        vid = m["id"]
        views = None
        if not stop_requests:
            try:
                values = fetch_insights("%s/insights" % vid, args.token, ["views"], "게시물 %s" % vid, args.warn)
                views = values.get("views")
                consecutive_connection_failures = 0
            except ApiError as e:
                stop_requests, consecutive_connection_failures = top_request_failure(e, consecutive_connection_failures)
                if stop_requests:
                    args.errors.append("%s (호출 한도 또는 연속 연결 실패, 게시물 %d개 조회수 빈칸)" % (e, len(items) - index))
                else:
                    args.errors.append("%s (게시물 %s 조회수, 빈칸)" % (e, vid))
        if views is not None and (type(views) is not int or views < 0):
            args.errors.append("오류 응답 꼴: 조회수가 음이 아닌 정수가 아님, 빈칸 (게시물 %s 조회수)" % vid)
            views = None
        row = media_row(m)
        rows.append(row[:4] + [views] + row[4:])
    rows.sort(key=lambda r: (r[4] is None, -(r[4] or 0)))
    emit(MEDIA_HEADERS[:4] + ["조회수"] + MEDIA_HEADERS[4:], rows, args.json)


def day_start_ts(d):
    return int(dt.datetime.combine(d, dt.time(0), KST).timestamp())


def cmd_account(args):
    dim = getattr(args, "breakdown", None)
    window = dict(period="day", metric_type="total_value",
                  since=day_start_ts(args.since), until=day_start_ts(args.until + dt.timedelta(days=1)) - 1)
    metrics = args.metrics
    if metrics is None:
        metrics = BREAKDOWN_METRICS[dim] if dim else ACCOUNT_METRICS
    if dim:
        vals = fetch_breakdown("%s/insights" % args.ig, args.token, metrics, dim, "계정", args.warn, **window)
        if not args.json:
            print("기간 %s ~ %s (한국 날짜, 합계, %s별)" % (args.since.isoformat(), args.until.isoformat(), dim))
        follow_metric = "follows_and_unfollows"
        # The shared JSON keys are used by existing consumers.
        follow_changes = vals.pop(follow_metric, None) if not args.json else None
        if follow_changes is None or vals:
            emit(["지표", "합계"] + [label for _, label in FOLLOW_TYPES],
                 [[k, total] + [parts.get(key) for key, _ in FOLLOW_TYPES] for k, (total, parts) in vals.items()],
                 args.json)
        if follow_changes is not None:
            total, parts = follow_changes
            print_table(["지표", "합계", "신규 팔로우", "팔로우 해제 또는 계정 이탈", "모름"],
                        [[follow_metric, total] + [parts.get(key) for key, _ in FOLLOW_TYPES]])
        return
    vals = fetch_insights("%s/insights" % args.ig, args.token, metrics, "계정", args.warn, period_total=True, **window)
    for metric, value in vals.items():
        if metric in BREAKDOWN_METRICS["follow_type"] and type(value) in (int, float) and value < 0:
            args.warn("경고: 계정 지표 %s 합계가 음수라 빈칸으로 둬요" % metric)
            vals[metric] = None
    if not args.json:
        print("기간 %s ~ %s (한국 날짜, 합계)" % (args.since.isoformat(), args.until.isoformat()))
    emit(["지표", "값"], [[k, v] for k, v in vals.items()], args.json)


def media_id(v):
    """--media 값. ASCII 숫자만 받는다(URL 경로에 그대로 붙으므로 ?, /, 공백이 들면 다른 요청이 된다)."""
    if re.fullmatch(r"[0-9]+", v) is None:
        raise argparse.ArgumentTypeError("게시물 id는 숫자만 받아요")
    return v


class _Parser(argparse.ArgumentParser):
    """인자 오류 문구도 mask()를 거친다. argparse는 잘못된 값을 오류 문구에 그대로 인용하는데,
    토큰을 인자 자리에 잘못 붙여 넣을 수 있다. 하위 명령 파서도 이 클래스로 만들어진다."""

    def error(self, message):
        remember_saved_tokens()
        self.print_usage(sys.stderr)
        self.exit(2, "%s: error: %s\n" % (self.prog, mask(message)))


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = _Parser(description="Instagram 프로페셔널 계정 통계(읽기 전용, Facebook Graph API)",
                epilog="페이지 토큰은 연결된 ig_user_id와 함께 저장해요. 기존 설정 복구는 README를 참고해요.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--json", action="store_true", help="JSON으로 출력")
        return sp

    sp = common(sub.add_parser("me", help="계정 이름, 팔로워 수, 게시물 수"))
    sp.add_argument("--name-only", action="store_true", help="계정 이름만(set_token.ps1 확인용, --json이면 JSON 문자열, 이름이 없으면 오류)")
    sp = common(sub.add_parser("media", help="최근 게시물 목록",
                               description="캡션은 토큰 모양 문구를 가리고 줄바꿈과 연속 공백을 공백 하나로 정리한 뒤 앞 30자를 표와 JSON에 미리보기로 표시해요."))
    sp.add_argument("--limit", type=int, default=25, help="몇 개(기본 25, 목록 최대 100쪽)")
    sp = common(sub.add_parser("insights", help="게시물 하나의 지표"))
    sp.add_argument("--media", required=True, type=media_id, help="게시물 id(숫자)")
    sp = common(sub.add_parser("top", help="최근 N개를 자연 조회수순",
                               description="Instagram 자연 조회수(views)로 순위를 매겨요. 홍보·Facebook 교차 게시 조회는 제외해요. "
                                           "호출 한도나 연속 연결 실패 뒤에는 이후 조회수를 빈칸으로 둬요."))
    sp.add_argument("--limit", type=int, default=20, help="최근 몇 개를 볼지(기본 20, 목록 최대 100쪽)")
    sp = common(sub.add_parser("account", help="기간 계정 지표(합계)",
                               description="응답에 다른 기간이 명시됐거나 조회수·도달 합계가 음수면 빈칸으로 둬요."))
    sp.add_argument("--since", help="시작일 YYYY-MM-DD(기본 until-27일)")
    sp.add_argument("--until", help="종료일 YYYY-MM-DD(한국 시각 23:59:59까지, 기본 어제)")
    sp.add_argument("--metrics", help="쉼표로 지표 직접 지정. 공백을 넣을 때 PowerShell 예: --metrics 'views, reach'. "
                    "이름 앞뒤 공백은 무시하고 빈 이름은 오류로 처리해요. 기본: %s" % ", ".join(ACCOUNT_METRICS))
    sp.add_argument("--breakdown", choices=sorted(BREAKDOWN_METRICS),
                    help="views와 reach는 팔로워, 비팔로워, 모름; follows_and_unfollows는 신규 팔로우와 팔로우 해제 또는 계정 이탈(기본 지표: %s)" % ",".join(BREAKDOWN_METRICS["follow_type"]))

    args = p.parse_args(argv)
    verify = getattr(args, "name_only", False)
    out = sys.stderr if getattr(args, "json", False) or verify else sys.stdout  # JSON과 이름 전용 출력의 진단은 표준 오류
    if getattr(args, "limit", 1) < 1:
        die("--limit은 1 이상이에요", out)
    if args.cmd == "account":
        if args.metrics is not None:
            args.metrics = [name.strip() for name in args.metrics.split(",")]
            if "" in args.metrics:
                print("오류: --metrics에 쉼표로 구분한 지표 이름을 하나 이상 입력해요. 빈 이름은 사용할 수 없어요.",
                      file=sys.stderr)
                sys.exit(2)
        try:
            until = dt.date.fromisoformat(args.until) if args.until is not None else dt.datetime.now(KST).date() - dt.timedelta(days=1)
            since = dt.date.fromisoformat(args.since) if args.since is not None else until - dt.timedelta(days=27)
            if args.since not in (None, since.isoformat()) or args.until not in (None, until.isoformat()):
                raise ValueError("YYYY-MM-DD")
            until + dt.timedelta(days=1)  # cmd_account가 종료일의 마지막 초를 계산할 수 있는지 확인한다
        except (ValueError, OverflowError):
            die("날짜는 YYYY-MM-DD로, 0001~9999년 안에서 줘요(기본 시작일은 종료일 27일 전)", out)
        if since > until:
            die("시작일(%s)이 종료일(%s)보다 늦어요" % (since, until), out)
        args.since, args.until = since, until

    args.warn = lambda msg: print(mask(msg), file=out)
    args.errors = []
    data = load_token(out=out, verify=verify)
    permission_note = token_permission_notice(TOKEN_PATH)
    if permission_note:
        args.warn(permission_note)
    note = expiry_notice(data)
    if note:
        args.warn(note)  # 자동 연장은 하지 않는다(앱 시크릿 없이 FB 장기 토큰을 연장할 수 없다)
    args.token = data["access_token"]

    fn = {"me": cmd_me, "media": cmd_media, "insights": cmd_insights, "top": cmd_top, "account": cmd_account}[args.cmd]
    # 주 요청의 API 오류는 「오류 상태코드: 문구」 한 줄과 종료 1. 보조 요청(게시물 목록의 다음 쪽, top의 게시물별 조회수)의
    # 오류는 받은 것을 낸 뒤 끝에 모아 내고 종료 1. 오류 줄은 --json이면 표준 오류, 아니면 표준 출력(out).
    try:
        args.ig = None if args.cmd == "insights" else resolve_ig_id(data, args.token, args.warn)
        fn(args)
    except ApiError as e:
        prefix = ""
        if verify:
            # The helper translates only these prefixes and never shows the provider diagnostic.
            if e.connection:
                prefix = "verify-connection "
            elif e.code == 190 or e.status == 401:
                prefix = "verify-token "
            elif e.code in (10, 200) or e.status == 403:
                prefix = "verify-permissions "
        print(prefix + mask(e), file=out)
        sys.exit(1)
    except Exception as e:  # noqa: BLE001  예상 밖 예외도 traceback 대신 가린 한 줄로(예외 문구에 토큰이 담길 수 있다)
        print(mask("오류 %s: %s" % (type(e).__name__, e)), file=out)
        sys.exit(1)
    for e in args.errors:
        print(mask(e), file=out)
    if args.errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
