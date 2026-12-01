# instagram-stats

[한국어](README.ko.md)

A read-only CLI for Instagram Business and Creator accounts linked to a Facebook Page. Read the account summary, recent media, media insights, or account insights through the Facebook Graph API. The tool uses the Facebook Login flow and sends requests to `graph.facebook.com`.

## Install

Use Python 3.10 or newer. The CLI uses the standard library. Run commands from the project directory. The optional token setup script runs on Windows PowerShell and requires Python on PATH, or a Python executable supplied with `-Python`.

```sh
python ig_stats.py --help
```

## Set up Meta credentials

1. Connect your professional Instagram account to a Facebook Page you manage. Create or select a Meta developer app configured for **Instagram API with Facebook Login**. In development mode, the signing-in account must have the appropriate app role and access to the Page. External users may require app review and approved permissions.
2. In [Graph API Explorer](https://developers.facebook.com/tools/explorer/), select your app and generate a Facebook user access token with `instagram_basic`, `instagram_manage_insights`, `pages_show_list`, and `pages_read_engagement`. Use the [Access Token Debugger](https://developers.facebook.com/tools/debug/accesstoken/) to extend it to a long-lived user token.
3. Find the numeric Facebook Page ID in the Page settings or in the Graph API. If you want to supply the Instagram user ID explicitly, you can look up the Page's `instagram_business_account` field to find it.
4. In an interactive Windows PowerShell window, run the script with your Page ID and paste the **long-lived user token** at the hidden prompt. The script exchanges it for a Page token, verifies the account, and saves `token.json` under `%LOCALAPPDATA%\instagram-stats`. `-IgUserId` is optional and otherwise the CLI resolves the account from the Page.

```powershell
.\set_token.ps1 -PageId 'YOUR_PAGE_ID'
```

For manual setup, obtain the Page token from the Page's `access_token` field using the authorized long-lived user token. In the configuration directory, create a UTF-8 JSON object in `token.json` with `access_token` as the Page token and at least one of `page_id` or `ig_user_id` as a string of ASCII digits. Use `%LOCALAPPDATA%\instagram-stats` if `LOCALAPPDATA` is set, or `~/.config/instagram-stats` otherwise. Keep the file and tokens outside the repository.

## Use

```sh
python ig_stats.py me
python ig_stats.py media --limit 10 --json
python ig_stats.py insights --media YOUR_MEDIA_ID
python ig_stats.py top --limit 20
python ig_stats.py account --since 2025-01-01 --until 2025-01-28 --metrics views,reach --json
python ig_stats.py account --breakdown follow_type --json
```

Replace `YOUR_MEDIA_ID` with the numeric ID from `media`. Some output labels and diagnostic messages are in Korean.

## Limits

- Account dates use Korea Standard Time (UTC+09:00). With no dates supplied, the period is the 28 days ending yesterday. Media dates are also shown in that time zone.
- The client targets Facebook Graph API v27.0. Availability varies with permissions, media type, account eligibility, and API version. Stories do not appear in the recent media list. A rejected account metric combination can be narrowed with `--metrics`. `--breakdown follow_type` defaults to views and reach.
- The CLI does not renew tokens. If Meta revokes access or the token stops working, repeat setup. Run one token setup session at a time.
- A failed API request exits with status 1. `media` and `top` can return partial results after a secondary request fails. When using `--json`, diagnostics go to stderr.

## Offline tests

```sh
python -B -m unittest discover -s tests -v
```

The tests simulate Graph API responses. The token setup tests require Windows PowerShell and use synthetic input with a mocked API call.

MIT license. See [LICENSE](LICENSE).
