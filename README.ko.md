# instagram-stats

[English](README.md)

Facebook 페이지에 연결된 Instagram 프로페셔널 계정(비즈니스, 크리에이터)용 읽기 전용 명령줄 도구입니다. Facebook 로그인 방식으로 `graph.facebook.com`에 접속해 계정 현황, 최근 게시물, 게시물 지표와 계정 지표를 조회합니다.

## 설치

Python 3.10 이상을 사용합니다. CLI는 표준 라이브러리만 사용합니다. 프로젝트 폴더에서 아래 명령을 실행합니다. 선택 사항인 토큰 저장 스크립트는 Windows PowerShell에서 동작합니다. PATH에 Python이 있어야 하며, `-Python`으로 실행 파일을 지정할 수도 있습니다. Windows Python 설치 관리자를 사용한다면 `-Python`에 설치된 인터프리터의 절대 경로를 지정합니다.

```sh
python ig_stats.py --help
```

## Meta 자격 증명 준비

1. 관리 권한이 있는 Facebook 페이지에 Instagram 프로페셔널 계정을 연결합니다. Meta 개발자 앱을 만들거나 선택하고 **Facebook 로그인 방식의 Instagram API**를 설정합니다. 개발 모드에서는 로그인 계정에 앱 역할과 페이지 접근 권한이 필요합니다. 외부 사용자에게는 앱 검수와 권한 승인이 필요할 수 있습니다.
2. [Graph API 탐색기](https://developers.facebook.com/tools/explorer/)에서 앱을 선택하고 `instagram_basic`, `instagram_manage_insights`, `pages_show_list`, `pages_read_engagement` 권한으로 Facebook 사용자 토큰을 발급합니다. [액세스 토큰 디버거](https://developers.facebook.com/tools/debug/accesstoken/)에서 장기 토큰으로 연장합니다.
3. 페이지 설정이나 Graph API에서 숫자로 된 Facebook 페이지 ID를 확인합니다. Instagram 사용자 ID를 직접 지정하려면 페이지의 `instagram_business_account` 필드에서 확인할 수 있습니다.
4. 대화형 Windows PowerShell 창에서 아래 명령에 페이지 ID를 넣어 실행하고, 입력이 표시되지 않는 프롬프트에 **장기 사용자 토큰**을 붙여 넣습니다. 스크립트는 사용자 토큰을 사용해 한 요청에서 페이지 토큰과 연결된 Instagram 계정 ID를 받습니다. 해당 ID의 프로필 접근을 확인하면 계정 ID와 페이지 토큰을 `%LOCALAPPDATA%\instagram-stats`의 `token.json`에 저장합니다. Windows에서 교체를 거부하면 기존 파일은 그대로 남습니다. `-IgUserId`를 지정하면 연결된 ID와 일치해야 합니다. Insights 권한은 지표를 요청할 때 Graph API가 확인합니다.

```powershell
.\set_token.ps1 -PageId 'YOUR_PAGE_ID'
```

PowerShell이 스크립트 실행을 막으면 `Get-ExecutionPolicy`로 적용 중인 정책을 확인합니다. `Restricted`이거나 다른 정책으로 실행이 막히면 아래 수동 설정 절차를 따릅니다. 프로필 검증에 실패하면 도우미는 확인된 연결, 토큰, 권한, 임시 파일 오류에 맞는 안내를 표시합니다.

수동으로 설정하려면 권한이 있는 장기 사용자 토큰으로 페이지에 `GET /<PAGE_ID>?fields=access_token,instagram_business_account`를 요청합니다. 연결된 ID는 응답의 `instagram_business_account.id`에서 확인합니다. 설정 폴더의 `token.json`에 UTF-8 JSON 객체로 `access_token`에는 페이지 토큰을, `ig_user_id`에는 연결된 ID(ASCII 숫자 문자열)를 저장합니다. `page_id`도 함께 넣을 수 있습니다. 설정 폴더는 `LOCALAPPDATA`가 있으면 `%LOCALAPPDATA%\instagram-stats`, 없으면 `~/.config/instagram-stats`입니다. 파일과 토큰은 저장소 밖에 보관합니다. 공유 POSIX 시스템에서는 토큰 입력 전에 설정 폴더를 소유자 전용 0700, 파일을 소유자 전용 0600으로 만들고 기존 폴더와 파일의 권한도 제한합니다. 파일을 그룹이나 다른 사용자가 읽을 수 있으면 CLI가 경고합니다. 접근 제어 목록과 상위 폴더 권한도 확인합니다.

기존 페이지 토큰 설정에 `page_id`만 있다면 Windows에서 `set_token.ps1`을 다시 실행하거나 장기 사용자 토큰으로 연결 계정 ID를 확인해 `ig_user_id`를 직접 추가합니다. `access_token`에는 페이지 토큰을 그대로 둡니다.

Facebook 로그인 방식에는 [Meta의 Insights 문서](https://developers.facebook.com/documentation/instagram-platform/insights/#requirements)가 Facebook 사용자 토큰을 명시합니다. 위 페이지 토큰 설정으로 관리자의 계정에서 `insights`, `top`, `account` 실행을 확인했습니다. 다른 계정에서의 사용 가능 여부는 Meta 권한과 계정 설정에 따라 달라집니다.

## 사용

```sh
python ig_stats.py me
python ig_stats.py media --limit 10 --json
python ig_stats.py insights --media YOUR_MEDIA_ID
python ig_stats.py top --limit 20
python ig_stats.py account --metrics views,reach --json
python ig_stats.py account --breakdown follow_type --json
```

`YOUR_MEDIA_ID`에는 `media`에서 확인한 숫자 ID를 넣습니다.

캡션 열은 토큰처럼 보이는 문구를 가리고 줄바꿈과 연속 공백을 공백 하나로 정리한 뒤 앞 30자를 표와 JSON에 미리보기로 표시합니다.

Windows PowerShell 5.1에서 UTF-8 JSON을 파이프로 받기 전에 콘솔 인코딩을 설정합니다:

```powershell
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
python ig_stats.py me --json | ConvertFrom-Json
```

`account --metrics follows_and_unfollows --breakdown follow_type` 표에는 신규 팔로우와 팔로우 해제 또는 Instagram을 떠난 계정의 수를 표시합니다. 이 지표에서 기존 JSON 키 `팔로워`와 `비팔로워`는 각각 이 두 수를 뜻합니다.

## 한계

- HTTP 오류 본문이 전송 중 끊기면 `top`이 이를 연결 실패로 세지 않아 조회수 요청을 계속할 수 있습니다.
- 설정 중 일시 서비스 오류나 앱 한도가 토큰 또는 권한 문제로 안내될 수 있습니다. 일시 장애일 수 있으니 잠시 뒤 다시 실행하세요.

- 페이지에 연결된 Instagram 계정이 없고 `-IgUserId`를 지정하면 연결 누락 대신 계정 불일치로 안내할 수 있습니다.
- 숨김 속성의 이전 `stage-*` 폴더는 자동 정리에서 빠질 수 있으므로 토큰 사본을 확인해 필요한 경우 직접 정리합니다.
- Graph 오류 190/492는 사용자 페이지 역할 복구가 필요할 수 있지만 토큰 검증은 새 토큰 발급을 안내할 수 있습니다.

- 장기 사용자 토큰 대신 단기 토큰을 입력하면 기존 페이지 토큰이 단기 토큰으로 교체될 수 있습니다.
- 프로필 검증에서 호출 한도 오류는 권한 부족으로 안내될 수 있습니다.
- 프로필 응답 본문이 전송 중 끊기면 연결 재시도 안내가 표시되지 않을 수 있습니다.
- 캡션 미리보기 경계에서 국기 이모지가 잘릴 수 있습니다.
- 프로필 검증의 Graph 코드 102는 일반 오류로 표시될 수 있으므로 토큰 재발급을 확인하세요.

- 계정 조회 기간과 게시물 날짜는 한국 표준시(UTC+09:00) 기준입니다. 종료일의 23:59:59까지 포함합니다. 기간을 생략하면 어제까지 28일을 조회합니다. `--since`와 `--until`로 날짜를 지정할 때는 최근 90일 안에서 고릅니다.
- Facebook Graph API v27.0을 사용합니다. 지표는 권한, 게시물 종류, 계정 조건, API 버전에 따라 달라집니다. 스토리는 최근 게시물 목록에 표시되지 않습니다. 계정 지표 조합이 거부되면 `--metrics`로 필요한 지표를 지정합니다. PowerShell에서 목록에 공백을 넣을 때는 `--metrics 'views, reach'`처럼 목록 전체를 작은따옴표로 묶습니다. 각 지표 이름의 앞뒤 공백은 무시합니다. 목록 전체나 항목 하나가 비어 있으면 요청 전에 오류를 반환합니다. 게시물 응답에 누적 기간이 아닌 기간이 명시되면 값을 빈칸으로 둡니다. 계정 응답에 요청과 다른 기간이 명시되면 합계와 분류를 빈칸으로 두고 경고합니다. 계정의 조회수와 도달 합계가 음수여도 빈칸 또는 JSON `null`로 표시하고 경고합니다. `top`은 음이 아닌 정수로 집계된 Instagram 자연 조회수(`views`)로 순위를 매깁니다. 홍보 및 Facebook 교차 게시 조회는 제외합니다. `--breakdown follow_type`의 기본 지표는 조회수와 도달입니다. 두 분류 지표에서 잘못된 횟수는 빈칸 또는 JSON `null`로 표시합니다.
- 토큰은 자동 갱신하지 않습니다. 토큰이 만료되거나 Meta에서 접근 권한을 폐기하면 토큰을 새로 준비합니다. 첫 요청이 호출 한도나 일시적인 서비스 장애로 실패하면 잠시 뒤 설정을 다시 실행합니다. 토큰 저장 스크립트는 한 번에 한 창에서 실행합니다. 두 창에서 동시에 실행하면 나중 실행이 앞선 실행의 임시 폴더를 정리해 앞선 실행이 실패할 수 있습니다. 저장된 `token.json`은 바뀌지 않으므로, 다른 실행이 끝난 뒤 다시 실행합니다.
- API 오류는 종료 코드 1로 나타납니다. `media`와 `top`은 보조 요청 실패 시 일부 결과를 출력할 수 있습니다. Graph가 HTTP 429 또는 호출 한도 코드 4, 17, 32, 613, 80002를 알리거나 본문 전송 중 끊김을 포함한 연결 실패가 연속 두 번 발생하면 `top`은 추가 조회수 요청을 멈춥니다. 게시물 행은 유지하고 확인하지 못한 조회수는 빈칸으로 두며 종료 코드 1을 반환합니다. 최근 게시물은 최대 100쪽까지 찾습니다. 다음 쪽이 남았고 요청한 행 수를 채우지 못한 채 상한에 닿으면, 확보한 행을 출력하고 종료 코드 1을 반환합니다. `--json`을 지정하면 오류와 경고는 표준 오류로 출력됩니다.

- Business Manager를 통해 연결된 Facebook 페이지의 역할을 받았다면 Meta는 [Insights 추가 권한](https://developers.facebook.com/documentation/instagram-platform/insights/#requirements)으로 `ads_management`와 `ads_read`를 명시합니다. 2단계에서 사용자 토큰을 발급할 때 두 권한도 포함합니다.
- Windows에서 설정 폴더가 다른 계정에 상속 가능한 읽기 권한을 주면, 저장 파일의 ACL을 제한했어도 검증용 페이지 토큰 사본은 폴더의 읽기 권한을 상속할 수 있습니다. 스크립트를 실행하기 전에 설정 폴더의 접근 권한을 제한합니다.
- Windows에서 프로세스의 작업 디렉터리에 있는 다른 `python.exe`가 PATH의 Python보다 먼저 선택될 수 있습니다. 해당 환경에서는 `-Python`에 쓸 인터프리터의 절대 경로를 지정합니다.
- 최근 게시물 목록에 `AD` 항목이 들어오면 `top`은 그 항목에도 `views`를 요청합니다. Meta가 명시한 [`views` 지원 게시물 유형](https://developers.facebook.com/documentation/instagram-platform/reference/instagram-media/insights#metrics)에 `AD`는 빠져 있습니다. 요청이 거부되면 해당 조회수가 빈칸으로 남고 종료 코드 1이 나올 수 있습니다.
- EFS를 지원하는 Windows에서 기존 `token.json` 파일에만 EFS 암호화를 적용했다면 토큰 교체 뒤 암호화가 유지되지 않을 수 있습니다. Windows 11 Home에는 EFS가 없습니다.
- 토큰 저장 단계는 연결된 계정 주소에서 받은 프로필 이름으로 접근을 확인합니다. 응답의 계정 ID를 대조하지 않으므로, Graph가 다른 ID와 유효한 이름을 함께 보내면 검증이 통과할 수 있습니다.
- `Set-StrictMode -Version Latest`를 켠 PowerShell 세션에서 토큰 교환 응답의 `access_token` 값이 빈 문자열이면 복구 안내 전에 `VariableIsUndefined`로 설정이 중단될 수 있습니다. StrictMode를 끈 대화형 Windows PowerShell 창에서 설정을 실행합니다.
- 첫 요청에서 Windows가 신뢰할 수 있는 TLS 연결을 맺지 못하면 토큰과 권한 확인 안내가 표시될 수 있습니다. Windows의 인증서 신뢰와 TLS 연결을 확인한 뒤 설정을 다시 실행합니다.
- 표와 JSON의 캡션 미리보기는 토큰처럼 생긴 일반 문구도 가릴 수 있습니다. 예를 들어 `EAA` 뒤에 토큰에 쓰이는 문자가 여덟 자 이상 붙은 해시태그가 해당됩니다.
- `LOCALAPPDATA`가 설정되지 않으면 Windows 설정 도우미가 토큰 입력 전에 중단됩니다. `~/.config/instagram-stats`를 사용하는 수동 설정 절차를 따릅니다.
- 게시물 응답에서 제품 유형이 빠지고 `VIDEO`만 오면 릴스 지표를 요청합니다. 그 지표 묶음이 거부되면 공통 지표도 함께 조회되지 않습니다. 게시 시각에서 UTC 오프셋이 빠지면 PC의 현지 시각으로 해석되어 표시 날짜가 달라질 수 있습니다.
- 일반 `account` 보고서에서 Graph가 조회수나 도달 수를 `true` 또는 숫자 문자열로 보내면 그 값이 출력에 남을 수 있습니다. 프로필 이름 등에 백스페이스 같은 제어 문자가 있으면 터미널에 따라 표의 글자가 다르게 보일 수 있습니다.

- 시간 기반 미디어 다음 쪽 주소는 따라가지 않아 첫 쪽에서 오류로 멈출 수 있습니다.
- 토큰 검증 자식 프로세스가 멈추면 설정도 무기한 기다리며 임시 인증 사본은 프로세스가 끝날 때까지 남습니다.
- Windows 오류 1176 시험은 현재 교체 호출에 실패를 주입하지 않습니다.
- 토큰 갱신 오류는 Windows 도우미를 안내합니다. 다른 운영체제에서는 위 수동 설정 절차를 따르세요.

- 토큰 도우미는 자체 이름 규칙에 맞는 이전 `stage-*` 폴더를 내용과 함께 삭제합니다. 백업은 이 폴더 밖에 보관합니다.
- 값을 하나 받는 옵션을 반복하면 마지막 값만 사용합니다. 빈 `--metrics` 뒤에 유효한 값을 다시 지정해도 마지막 값만 적용됩니다. 앞선 값이 인자 파싱을 통과해야 합니다.
- `top`에서 게시물 목록을 가져온 뒤 토큰이 만료되면 남은 게시물에도 같은 토큰으로 요청할 수 있습니다. 해당 조회수는 빈칸으로 남고 종료 코드는 1입니다.
- 표 너비는 근사치입니다. 결합 이모지를 여러 글자로 표시하거나 다른 칸 너비를 쓰는 터미널에서는 열이 어긋날 수 있습니다.


## 오프라인 테스트

```sh
python -B -m unittest discover -s tests -v
```

PowerShell 실행 정책이 도우미 스크립트를 차단하면 도우미 실행 시험은 사유를 표시하고 건너뜁니다.

테스트는 가짜 Graph API 응답을 사용합니다. 토큰 저장 스크립트 테스트는 Windows PowerShell이 필요하며, 가짜 입력과 모의 API 호출을 사용합니다.

MIT 라이선스입니다. [LICENSE](LICENSE)를 참고하세요.

광고 미디어(`AD`) 지표는 지원 범위 밖입니다.
인스타그램: [@gyulbit.music](https://www.instagram.com/gyulbit.music/) · X: [@gyulbit_music](https://x.com/gyulbit_music) · 유튜브: [@gyulbit_music](https://www.youtube.com/@gyulbit_music)
