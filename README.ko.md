# instagram-stats

[English](README.md)

Facebook 페이지에 연결된 Instagram 프로페셔널 계정(비즈니스, 크리에이터)용 읽기 전용 명령줄 도구입니다. Facebook 로그인 방식으로 `graph.facebook.com`에 접속해 계정 현황, 최근 게시물, 게시물 지표와 계정 지표를 조회합니다.

## 설치

Python 3.10 이상을 사용합니다. CLI는 표준 라이브러리만 사용합니다. 프로젝트 폴더에서 아래 명령을 실행합니다. 선택 사항인 토큰 저장 스크립트는 Windows PowerShell에서 동작합니다. PATH에 Python이 있어야 하며, `-Python`으로 실행 파일을 지정할 수도 있습니다.

```sh
python ig_stats.py --help
```

## Meta 자격 증명 준비

1. 관리 권한이 있는 Facebook 페이지에 Instagram 프로페셔널 계정을 연결합니다. Meta 개발자 앱을 만들거나 선택하고 **Facebook 로그인 방식의 Instagram API**를 설정합니다. 개발 모드에서는 로그인 계정에 앱 역할과 페이지 접근 권한이 필요합니다. 외부 사용자에게는 앱 검수와 권한 승인이 필요할 수 있습니다.
2. [Graph API 탐색기](https://developers.facebook.com/tools/explorer/)에서 앱을 선택하고 `instagram_basic`, `instagram_manage_insights`, `pages_show_list`, `pages_read_engagement` 권한으로 Facebook 사용자 토큰을 발급합니다. [액세스 토큰 디버거](https://developers.facebook.com/tools/debug/accesstoken/)에서 장기 토큰으로 연장합니다.
3. 페이지 설정이나 Graph API에서 숫자로 된 Facebook 페이지 ID를 확인합니다. Instagram 사용자 ID를 직접 지정하려면 페이지의 `instagram_business_account` 필드에서 확인할 수 있습니다.
4. 대화형 Windows PowerShell 창에서 아래 명령에 페이지 ID를 넣어 실행하고, 입력이 표시되지 않는 프롬프트에 **장기 사용자 토큰**을 붙여 넣습니다. 스크립트가 페이지 토큰을 받고 계정을 확인한 뒤 `%LOCALAPPDATA%\instagram-stats`에 `token.json`을 저장합니다. `-IgUserId`를 생략하면 CLI가 페이지에서 Instagram 계정을 찾습니다.

```powershell
.\set_token.ps1 -PageId 'YOUR_PAGE_ID'
```

수동으로 설정하려면 권한이 있는 장기 사용자 토큰으로 페이지의 `access_token` 필드를 조회해 페이지 토큰을 받습니다. 설정 폴더의 `token.json`에 UTF-8 JSON 객체로 `access_token`(페이지 토큰)과 `page_id` 또는 `ig_user_id` 중 하나 이상(ASCII 숫자 문자열)을 저장합니다. 설정 폴더는 `LOCALAPPDATA`가 있으면 `%LOCALAPPDATA%\instagram-stats`, 없으면 `~/.config/instagram-stats`입니다. 파일과 토큰은 저장소 밖에 보관합니다.

## 사용

```sh
python ig_stats.py me
python ig_stats.py media --limit 10 --json
python ig_stats.py insights --media YOUR_MEDIA_ID
python ig_stats.py top --limit 20
python ig_stats.py account --since 2025-01-01 --until 2025-01-28 --metrics views,reach --json
python ig_stats.py account --breakdown follow_type --json
```

`YOUR_MEDIA_ID`에는 `media`에서 확인한 숫자 ID를 넣습니다.

## 한계

- 계정 조회 기간과 게시물 날짜는 한국 표준시(UTC+09:00) 기준입니다. 기간을 생략하면 어제까지 28일을 조회합니다.
- Facebook Graph API v27.0을 사용합니다. 지표는 권한, 게시물 종류, 계정 조건, API 버전에 따라 달라집니다. 스토리는 최근 게시물 목록에 표시되지 않습니다. 계정 지표 조합이 거부되면 `--metrics`로 필요한 지표를 지정합니다. `--breakdown follow_type`의 기본 지표는 조회수와 도달입니다.
- 토큰은 자동 갱신하지 않습니다. Meta의 접근 권한이 만료되거나 토큰 호출이 실패하면 토큰을 새로 준비합니다. 토큰 저장 스크립트는 한 번에 한 창에서 실행합니다.
- API 오류는 종료 코드 1로 나타납니다. `media`와 `top`은 보조 요청 실패 시 일부 결과를 출력할 수 있습니다. `--json`을 지정하면 오류와 경고는 표준 오류로 출력됩니다.

## 오프라인 테스트

```sh
python -B -m unittest discover -s tests -v
```

테스트는 가짜 Graph API 응답을 사용합니다. 토큰 저장 스크립트 테스트는 Windows PowerShell이 필요하며, 가짜 입력과 모의 API 호출을 사용합니다.

MIT 라이선스입니다. [LICENSE](LICENSE)를 참고하세요.
