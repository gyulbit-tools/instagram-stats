# instagram-stats

[한국어](README.ko.md)

A read-only CLI for Instagram Business and Creator accounts linked to a Facebook Page. Read the account summary, recent media, media insights, or account insights through the Facebook Graph API. The tool uses the Facebook Login flow and sends requests to `graph.facebook.com`.

## Install

Use Python 3.10 or newer. The CLI uses the standard library. Run commands from the project directory. The optional token setup script runs on Windows PowerShell and requires Python on PATH, or a Python executable supplied with `-Python`. With Windows Python Install Manager, pass the absolute path to an installed interpreter using `-Python`.

```sh
python ig_stats.py --help
```

## Set up Meta credentials

1. Connect your professional Instagram account to a Facebook Page you manage. Create or select a Meta developer app configured for **Instagram API with Facebook Login**. In development mode, the signing-in account must have the appropriate app role and access to the Page. External users may require app review and approved permissions.
2. In [Graph API Explorer](https://developers.facebook.com/tools/explorer/), select your app and generate a Facebook user access token with `instagram_basic`, `instagram_manage_insights`, `pages_show_list`, and `pages_read_engagement`. Use the [Access Token Debugger](https://developers.facebook.com/tools/debug/accesstoken/) to extend it to a long-lived user token.
3. Find the numeric Facebook Page ID in the Page settings or in the Graph API. If you want to supply the Instagram user ID explicitly, you can look up the Page's `instagram_business_account` field to find it.
4. In an interactive Windows PowerShell window, run the script with your Page ID and paste the **long-lived user token** at the hidden prompt. The script uses the user token to retrieve the Page token and linked Instagram account ID in the same request. It checks profile access for that ID and saves the ID and Page token in `token.json` under `%LOCALAPPDATA%\instagram-stats` after successful verification. If Windows refuses the overwrite, the existing file remains in place. If supplied, `-IgUserId` must match the linked ID. Graph API checks Insights permissions when you request Insights.

```powershell
.\set_token.ps1 -PageId 'YOUR_PAGE_ID'
```

If PowerShell blocks the script, run `Get-ExecutionPolicy` to check the effective policy. If it reports `Restricted` or your policy otherwise blocks the script, follow the manual setup below. When profile verification fails, the helper gives separate guidance for connection, token, permissions, or staged file errors it recognizes.

For manual setup, use the authorized long-lived user token to send `GET /<PAGE_ID>?fields=access_token,instagram_business_account` to the Page. Read the linked ID from `instagram_business_account.id` in the response. In the configuration directory, create a UTF-8 JSON object in `token.json` with the Page token as `access_token` and the linked ID as `ig_user_id` (an ASCII-digit string); `page_id` may also be included. Use `%LOCALAPPDATA%\instagram-stats` if `LOCALAPPDATA` is set, or `~/.config/instagram-stats` otherwise. Keep the file and tokens outside the repository. On shared POSIX systems, before entering the token, create the directory with owner-only access (0700) and the file with owner-only access (0600), including restricting any existing directory and file. The CLI warns if the file is readable by group or other users; also check access-control lists and parent-directory permissions.

If an older Page-token setup has only `page_id`, rerun `set_token.ps1` on Windows or use the long-lived user token to find the linked account ID and add `ig_user_id` manually. Keep the Page token as `access_token`.

For the Facebook Login endpoints, [Meta's Insights documentation](https://developers.facebook.com/documentation/instagram-platform/insights/#requirements) specifies a Facebook User access token. The Page-token setup described above has been used successfully with `insights`, `top`, and `account` on the maintainer's account. Availability on other accounts depends on Meta's permissions and account setup.

## Use

```sh
python ig_stats.py me
python ig_stats.py media --limit 10 --json
python ig_stats.py insights --media YOUR_MEDIA_ID
python ig_stats.py top --limit 20
python ig_stats.py account --metrics views,reach --json
python ig_stats.py account --breakdown follow_type --json
```

Replace `YOUR_MEDIA_ID` with the numeric ID from `media`. Some output labels and diagnostic messages are in Korean.

The caption column previews the first 30 characters after masking token-like text and collapsing whitespace, including line breaks, to single spaces, in both the table and JSON. With `account --metrics follows_and_unfollows --breakdown follow_type`, the table labels the counts as new follows and unfollows or accounts that left Instagram. For that metric, the existing JSON keys `팔로워` and `비팔로워` mean those counts respectively.

In Windows PowerShell 5.1, set the console encoding before piping UTF-8 JSON:

```powershell
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
python ig_stats.py me --json | ConvertFrom-Json
```

## Limits

- If an HTTP error body is interrupted, `top` may not count that interruption as a connection failure and may continue requesting views.
- During setup, temporary service errors or app limits can be reported as token or permission problems; wait and retry if a temporary outage is possible.

- If the Page has no linked Instagram account and `-IgUserId` is supplied, setup can report a mismatch instead of the missing link.
- Hidden abandoned `stage-*` directories may be skipped during cleanup; inspect and remove such token copies manually when appropriate.
- Graph error 190/492 can require restoring the user's Page role even though token verification advises issuing a new token.

- Entering a short-lived user token instead of a long-lived one can replace an existing Page token with a short-lived token.
- A profile verification rate limit may be reported as a permission error.
- An interrupted profile response body may not show connection retry guidance.
- A flag emoji can be split at the caption preview boundary.
- Graph code 102 during profile verification may show a general error; check whether a new token is needed.

- Account and media dates use Korea Standard Time (UTC+09:00). The account range includes the last day through 23:59:59 and defaults to 28 days ending yesterday. For explicit `--since` and `--until` dates, choose a range within the last 90 days.
- The client targets Facebook Graph API v27.0. Availability varies with permissions, media type, account eligibility, and API version. Stories do not appear in the recent media list. A rejected account metric combination can be narrowed with `--metrics`. In PowerShell, quote the list if it contains spaces, for example `--metrics 'views, reach'`. Spaces around the individual metric names are ignored. Explicitly empty names or lists are rejected before the request. A post metric returned for an explicitly different period is blank in a lifetime report. Account totals and breakdowns are blank with a warning if the response explicitly reports another period. Negative account totals for views or reach also appear as blanks or JSON `null` with a warning. `top` ranks posts by nonnegative integer Instagram organic views (`views`), excluding promotional and Facebook cross-posted views. `--breakdown follow_type` defaults to views and reach. Invalid counts for those two breakdown metrics appear as blanks or JSON `null`.
- The CLI does not renew tokens. If the token expires or Meta revokes access, repeat setup. If the initial request hits a call limit or the service is temporarily unavailable, wait and run setup again. Run one token setup session at a time.
- A failed API request exits with status 1. `media` and `top` can return partial results after a secondary request fails. When Graph reports HTTP 429 or call limit codes 4, 17, 32, 613, or 80002, or two consecutive requests fail at the connection level (including truncated response bodies), `top` stops requesting views, keeps the post rows with blanks for unavailable counts, and exits 1. These commands scan up to 100 pages of recent posts. If more pages are available and the requested count has not been reached, hitting that cap returns the rows collected so far and exits 1. When using `--json`, diagnostics go to stderr.

- If a role on the linked Facebook Page was granted through Business Manager, Meta lists [two additional Insights permissions](https://developers.facebook.com/documentation/instagram-platform/insights/#requirements), `ads_management` and `ads_read`. Include them when obtaining the user token in step 2.
- In Windows setups where the configuration directory grants inherited read access to other accounts, the verification copy of the Page token can inherit that access even if the saved file has a restricted ACL. Restrict access on the configuration directory before running the script.
- On Windows, pass the absolute path to the intended Python interpreter with `-Python` if a different `python.exe` in the process working directory would be found before the one on PATH.
- If the recent media list includes an `AD` item, `top` still requests `views` for it. Meta's [supported media types for `views`](https://developers.facebook.com/documentation/instagram-platform/reference/instagram-media/insights#metrics) exclude `AD`. A rejected request can leave that view count blank and make the command exit with status 1.
- On Windows with EFS support, encryption applied only to an existing `token.json` may not survive token replacement. Windows 11 Home does not provide EFS.
- Token setup checks access using the profile name returned by the linked account endpoint, but does not compare the returned account ID. A response with a different ID and a valid name can pass verification.
- Under `Set-StrictMode -Version Latest`, a token exchange response containing an empty `access_token` can stop setup with `VariableIsUndefined` before the recovery guidance. Run setup in an interactive Windows PowerShell session with StrictMode disabled.
- If Windows cannot establish a trusted TLS connection on the first request, setup can show the token and permission diagnostic. Check Windows certificate trust and the TLS connection before rerunning setup.
- The table and JSON caption previews can mask ordinary text that resembles a token, such as a hashtag starting with `EAA` followed by eight or more token-shaped characters.
- If `LOCALAPPDATA` is unset, the Windows helper stops before the token prompt. Follow the manual setup using `~/.config/instagram-stats`.
- If a media response omits the product type and reports `VIDEO`, the CLI requests Reel metrics. If that bundle is rejected, common metrics are not fetched either. A timestamp without a UTC offset is interpreted as local PC time and can change the displayed date.
- In a regular `account` report, view or reach values returned as `true` or numeric strings can appear in output. Control characters such as backspace in profile names can change table display depending on the terminal.

- Time-based media pagination links are not followed; a request can stop after the first page and exit with an error.
- If the token validation subprocess hangs, token setup waits indefinitely and its temporary credential copy remains until the process exits.
- The Windows error 1176 test does not currently inject failure into the active replacement call.
- Token renewal diagnostics name the Windows helper; for manual setup on other systems, follow the manual setup instructions above.

- The token helper removes abandoned `stage-*` directories that match its staging names, including their contents. Keep backups outside those directories.
- For options that take one value, repeating the same option uses only the last value. This includes repeating `--metrics` with an empty value before a valid one. Earlier values must pass argument parsing.
- If a token expires after `top` has fetched the media list, it can retry the expired token for remaining posts, leaving their view counts blank and exiting with status 1.
- Table width is estimated. Terminals that render joined emoji as separate glyphs or use different cell widths can still show misaligned columns.
- Do not run `set_token.ps1` in two windows at once. The later run can clean up the earlier run's temporary folder, so the earlier update may fail. The saved `token.json` is left unchanged; run it again after the other one finishes.


## Offline tests

```sh
python -B -m unittest discover -s tests -v
```

If the PowerShell execution policy blocks the helper script, helper execution tests are skipped with a reason.

The tests simulate Graph API responses. The token setup tests require Windows PowerShell and use synthetic input with a mocked API call.

MIT license. See [LICENSE](LICENSE).

Advertising media (`AD`) insights are outside the supported range.
Instagram: [@gyulbit.music](https://www.instagram.com/gyulbit.music/) · X: [@gyulbit_music](https://x.com/gyulbit_music) · YouTube: [@gyulbit_music](https://www.youtube.com/@gyulbit_music)
