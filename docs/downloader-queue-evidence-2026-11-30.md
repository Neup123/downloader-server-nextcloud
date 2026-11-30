# Downloader review queue evidence — 2026-11-30

This is a point-in-time evidence record, not a declaration that the repository backlog is empty. It records the next bounded review decisions after the Dashboard and Arabic numeric browser acceptance on PR #262.

## Verified PR #262 state

- Repository: `Neup123/downloader-server-nextcloud`.
- PR: [#262](https://github.com/Neup123/downloader-server-nextcloud/pull/262), title: `review(i18n): combined settings, Activity and search localization (#190)`.
- GitHub issue/PR state at inspection: **open**.
- Review branch: `review/190-all-localization-slices`; declared target: `integration` (not `main`).
- Last corrective commit independently retrieved: [`5c7d8255ea7dfde305f4550496f1be7e4c96730a`](https://github.com/Neup123/downloader-server-nextcloud/commit/5c7d8255ea7dfde305f4550496f1be7e4c96730a).
- Corrective file: [`tests/native_browser_acceptance.py`](https://github.com/Neup123/downloader-server-nextcloud/blob/5c7d8255ea7dfde305f4550496f1be7e4c96730a/tests/native_browser_acceptance.py), blob `f6a1c41f65d2a818ce23969597c7cbd86348d618`.

### Fresh acceptance evidence

[Disposable AppAPI browser workflow #46416082163](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46416082163), job `141838999101`, completed with conclusion `success`.

The retrieved raw job log contains these runtime observations:

- Before test setup: `layout=['recommendations','spreed','mail','calendar']`, `listed=True`, `registrationAPI='function'`, `mounted=False`.
- After enabling the synthetic user's Downloader widget preference and reloading: layout includes `downloader_bridge`, `listed=True`, `registrationAPI='function'`, `mounted=True`.
- The explicit `Dashboard runtime callback mounted` observation also reports `mounted=True`.

The same job reports actual Chromium Dashboard progress rendering PASS for:
- English / `en_US`: `Downloading 62% · 3.0 MB/s`.
- Hebrew app language / `en_US`: `בהורדה 62% · 3.0 מ״ב לשנייה`.
- English / `de_DE`: `Downloading 62 % · 3,0 MB/s`.
- English app language / `ar_EG`: `Downloading ٦٢٪؜ · ٣٫٠ MB/s`.

The log also reports the aggregate four-locale Library/byte/picker acceptance PASS, Arabic RTL/dark theme PASS, controlled proxy failure correlation PASS, and disposable cleanup. The browser test uses synthetic GET fixtures for job/library data and torrent manifest; this does not prove a real external provider download.

Arabic numeric acceptance was separately recorded on commit [`4076e5afe3cb2556380c744fce7caedb52078081`](https://github.com/Neup123/downloader-server-nextcloud/commit/4076e5afe3cb2556380c744fce7caedb52078081), workflow [#46368225225](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46368225225), job `141678781542`, with explicit `Real native numeric rendering: en ar_EG ... PASS` and the four-locale aggregate PASS.

### What the Dashboard failure proved

The earlier failing browser job [#46377130791](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46377130791) failed because `.downloader-dashboard-content` was not visible. The subsequent fresh run proves the synthetic user's initial Dashboard layout omitted `downloader_bridge`; the widget was listed and the Dashboard registration API existed. After adding the widget to the synthetic user's layout, the component mounted and its numeric assertions passed.

This establishes the cause of that **test fixture visibility failure** as disabled/absent user layout configuration. It does not establish a general production registration defect.

## Remaining open queue and gates

| Item | Current evidence | Honest status / next gate |
|---|---|---|
| #190 native localization | PR #262 has the fresh Dashboard and Arabic regional browser acceptance above. | Broader issue remains open; stock Hebrew shell activation is explicitly deferred by owner decision. Keep that slice untouched. |
| #191 directory-backed admin entitlement selector | Prototype #238 exists; signed backend validation #255 is landed. | Native administrator interface remains gated on owner approval and prototype review. Do not implement or bypass the gate. |
| #136 Wikimedia Commons delivery | Core PR #225 merged; disposable one-JPEG delivery and authenticated Nextcloud SHA-256 readback passed. | Original QA-rig reproduction and reported category/other URL coverage remain unproven. Do not use the running production app as a test target. |
| #170 torrent selector UI | PRs #244 and #249 merged; Chromium behavior and desktop/mobile geometry tests passed. | Final owner visual acceptance remains outstanding; no claim of owner sign-off. |
| #155 gated-engine UI | Core issue #155 remains open; provider-specific recognition, active-engine precedence, activation/revocation and exact settings links are not certified. | Dependent on Core provider/auth work; no speculative UI hint. |
| #156 background-engine opt-in UI | Depends on Core background-service and administrator provisioning behavior. | Not independently closable until those contracts exist and are verified. |
| #158 captcha-waiting UI | Depends on Core captcha-waiting state, notification and solve behavior. | Not independently closable until backend behavior exists. |
| #159 captcha settings UI | Depends on Core captcha-solving implementation and user/admin credential precedence. | Not independently closable until backend contract exists. |
| #195 branch protection | PR #250 merged and CI enforcement workflow work recorded. | Administrative ruleset enforcement and trusted-sync rehearsal remain unproven; previous administration API returned HTTP 403. |

Issues #19, #24 and #153 remain outside this evidence/documentation slice and must remain read-only as instructed.

## Scope and exclusions

- No production application or live user data was used for acceptance.
- No merge, deployment, release, or branch-protection change is performed by this document.
- No change to the deferred stock Hebrew shell.
- No implementation of the #191 gated native admin interface.
- This record does not close #190, #191, #136, #170, #155, #156, #158, #159, #195 or any other issue.
- It does not claim that the historical intermittent HTTP 500 incident's root cause is known. The controlled proxy failure experiment proves the diagnostic correlation path, not the historical incident's cause.

## Verification method

Evidence was retrieved from the linked repository's GitHub issue/PR records, commit metadata, exact source file blobs, workflow job summaries and raw job logs on 2026-11-30. This document preserves the distinction between observed test output, merged implementation, open approval gates and unproven acceptance.


## New HTTP 500 cache-provenance observation — 2026-11-30

The first live run of the new Chromium CDP cache collector is [workflow #46422306143, job 141860309938](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46422306143/job/141860309938). The full job failed in the probe's event-join assertion before its controlled outage stage. Exact failure:

```text
tests/appapi_transport_probe.py line 86, in await_finished
KeyError: 'phase'
Process completed with exit code 1.
```

This was a test-harness defect: the newly added CDP cache-provenance metadata rows intentionally do not carry the Playwright terminal-event `phase` field, while the join comprehension indexed it unconditionally. The fix is committed on the review branch at [`cc29d8b9272ef2862df98707f352ec87e9d95596`](https://github.com/Neup123/downloader-server-nextcloud/commit/cc29d8b9272ef2862df98707f352ec87e9d95596); it uses defensive `.get()` for optional metadata fields. Exact-head full CI is still in progress at [AppAPI run #46424645156](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46424645156).

Despite the harness failure, the raw CDP events were emitted before the failing join. Independent parsing of the raw job log found:

- 14 completed browser observations for `jobs` with HTTP 500.
- All 14 terminal Playwright observations shared hashed request identity `d7f4dd4c18afc05a`.
- 14 CDP cache-provenance observations for the same route/status; 13 reported `fromDiskCache=true`, zero reported service-worker or prefetch-cache use.
- The response headers on all 14 were `Cache-Control: private, max-age=3600, must-revalidate`, with `Date: Mon, 30 Nov 2026 12:53:32 GMT` and `Expires: Mon, 30 Nov 2026 13:53:32 GMT`.
- The first event reported `fromDiskCache=false`; the subsequent 13 were disk-cache hits. Browser terminal rows repeated the same request hash and returned in approximately 1 ms in the repeated observations.

This establishes that in this disposable run a single cacheable HTTP 500 response was replayed from Chromium's disk cache. It explains the repeated browser-visible 500 observations in that run; they are not 14 independent confirmed server failures. It does not establish why the first server response was 500, nor prove that the historical production incident had the same cause.

The diagnostic is not yet a closed root-cause investigation. No runtime/cache mitigation is applied. No production system is used.


### Follow-up rerun and harness correction

The exact-head rerun on commit `cc29d8b9272ef2862df98707f352ec87e9d95596` reached the same disposable Chromium scenario and reproduced the cache evidence. It then failed later at the abort-control selector because that second selector also indexed `row["phase"]` on CDP metadata rows. Exact terminal failure from [job 141868361137](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46424645156):

```text
tests/appapi_transport_probe.py line 168
KeyError: 'phase'
Process completed with exit code 1.
```

The second failure was corrected at [commit `ee04e97803ac32e8e5c964b1e0f58d0480af5ecd`](https://github.com/Neup123/downloader-server-nextcloud/commit/ee04e97803ac32e8e5c964b1e0f58d0480af5ecd). Both event-selection sites now use `.get("phase")`, so cache metadata rows without a phase are safely ignored by the Playwright terminal-event selectors.

A third exact-head run is now queued/in progress: [AppAPI deployment acceptance #46425618676](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46425618676). Its terminal probe result and disposable cleanup are not yet available. The first two failures are retained; neither is represented as a successful diagnostic run.

The second raw run independently reproduced the same cache behavior: the first `jobs` HTTP 500 response carried `private, max-age=3600`; subsequent repeated observations were disk-cache hits, not service-worker or prefetch-cache responses. This reinforces the disposable-run cache-replay finding but still does not identify the originating exception for the first 500 or establish the historical production incident's cause.


## Third exact-head AppAPI diagnostic — terminal success

The corrected third run completed successfully: [workflow #46425618676](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46425618676), job `141871683664`.

Terminal job steps:
- Chromium native UI acceptance: success.
- AppAPI transport probe and controlled failure correlation: success.
- Sanitized browser evidence and diagnostic summary: success.
- ExApp disable/unregister: success.
- Disposable Nextcloud/AppAPI containers, volumes and network cleanup: success.

Raw terminal output:
```text
Normal proxy bursts: 32/32 real GETs passed without retry
Controlled proxy failure: 4/4 actual 500s, matching routes/request hashes, 4/4 recovery GETs PASS
APPAPI_DIAGNOSTIC_SUMMARY matched=4 malformed=0
```

The controlled outage correlated each of the four routes with an actual Nextcloud AppAPI warning and `GuzzleHttp\\Exception\\ConnectException`, cURL 6:
- cookies: request hash `b20a2849f0e39dda`
- me: `a0186ca785b81d82`
- settings: `22f6916189803c04`
- jobs: `33ddf7e1bb6ca1b9`

The four one-shot recovery GETs returned HTTP 200 with valid JSON. The probe did not retry measured requests. Disposable cleanup completed successfully.

### Cache provenance in the same run

The raw CDP log contains 15 `jobs` HTTP 500 cache-provenance events. Thirteen report `fromDiskCache=true`; zero report service-worker or prefetch-cache use. The repeated cached response carries `Cache-Control: private, max-age=3600, must-revalidate`, with a fixed Date of 13:13:09 GMT and Expires of 14:13:10 GMT. The cache observations are consistent with one cacheable jobs 500 being replayed; they are not 15 distinct confirmed server failures.

Normal baseline traffic independently passed 32/32 requests across the four routes. The controlled stop independently produced the expected four real 500s and four successful recovery GETs.

**Conclusion boundary:** the disposable experiment now proves the browser can replay a cached HTTP 500 for the jobs route, and the controlled outage diagnostic can correlate real server-side connection failures to route and hashed request ID. It does not prove that the historical production incident began with the same first 500, nor identify the original exception that generated that first cacheable response. No production cache policy or runtime code was changed. The historical incident remains open.


## Terminal verification of the third cache-provenance run

The corrected third run is terminal-successful: [AppAPI deployment acceptance #46425618676](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46425618676), job `141871683664`.

All job steps relevant to this bounded diagnostic completed successfully:
- Disposable Nextcloud 35 startup and AppAPI Deploy Daemon registration.
- ExApp build/deploy, native PHP bridge install, signing and authenticated proxy checks.
- Native unified search and Chromium UI acceptance.
- Four-route transport probe and controlled failure correlation.
- Sanitized browser evidence and diagnostic summary.
- ExApp disable/unregister and disposable container/volume/network cleanup.

Exact raw output:
```text
Normal proxy bursts: 32/32 real GETs passed without retry
Controlled proxy failure: 4/4 actual 500s, matching routes/request hashes, 4/4 recovery GETs PASS
APPAPI_DIAGNOSTIC_SUMMARY matched=4 malformed=0
```

The controlled outage produced four distinct request hashes, each correlated to the correct route and a Nextcloud AppAPI warning with `GuzzleHttp\\Exception\\ConnectException`, cURL 6:
- cookies: `b20a2849f0e39dda`
- me: `a0186ca785b81d82`
- settings: `22f6916189803c04`
- jobs: `33ddf7e1bb6ca1b9`

The four single recovery GETs returned HTTP 200 with valid JSON. The measured requests were not retried. Cleanup completed successfully.

In the same run, the raw CDP events show 15 jobs HTTP 500 cache-provenance events. Thirteen were disk-cache hits; none came from service-worker or prefetch cache. They carried `Cache-Control: private, max-age=3600, must-revalidate`, Date `13:13:09 GMT`, Expires `14:13:10 GMT`. This is direct evidence of replay of a cacheable jobs 500 response within the disposable browser run.

The experiment proves the cache-replay mechanism and the controlled transport diagnostic independently. It does **not** prove the originating cause of the first cacheable 500 or that the historical production incident shared this mechanism. No runtime/cache mitigation is applied; production is untouched.


## Upstream AppAPI cache-policy source audit — 2026-11-30

The disposable workflow reports installed AppAPI version `35.0.0`. I retrieved the matching upstream source file from the `nextcloud/app_api` repository at tag `v35.0.0`:

[`lib/Controller/ExAppProxyController.php`](https://github.com/nextcloud/app_api/blob/v35.0.0/lib/Controller/ExAppProxyController.php), blob `be13b33305bdb82afefa5cbe102cd5ed6966d58e`.

Its `createProxyResponse()` copies upstream response headers, then applies this cache rule when the response is non-HTML, has no `cache-control` header, is not a redirect, and its Content-Type is not exactly `application/json` or `application/x-tar`:

```php
if ($cache && !$isHTML && empty($response->getHeader('cache-control'))
    && !in_array($response->getStatusCode(), [301, 302, 303, 307, 308], true)
    && $response->getHeader('Content-Type') !== 'application/json'
    && $response->getHeader('Content-Type') !== 'application/x-tar') {
    $proxyResponse->cacheFor(3600);
}
```

This is the exact code path capable of producing the observed `private, max-age=3600, must-revalidate` header. The matching Nextcloud `Response::cacheFor()` implementation documents that this form is emitted for a positive cache lifetime.

The fresh disposable browser evidence already confirms a jobs HTTP 500 response with that exact one-hour cache header and subsequent Chromium disk-cache replay. The source audit therefore identifies the upstream mechanism that generated the cache policy in the installed AppAPI version. The additional content-type provenance instrumentation has been committed at `9a909b2ec006bf1f8cbdb1c40221f9ab7fc4e873`; its fresh exact-head disposable run is [#46430104813](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46430104813), currently in progress.

**Limit:** until the new run records the first response's Content-Type, we cannot say which specific condition made AppAPI apply the rule to that first response. More importantly, this does not identify the upstream ExApp/transport exception that caused the first 500 in the historical production incident, nor prove that the historical response had the same headers. No upstream or runtime change is made from this evidence alone.


### Source-level distinction: proxied upstream 500 versus AppAPI transport exception

The same AppAPI 35.0.0 controller shows a second important branch in `ExAppGet()`: when `requestToExApp2()` returns an array (the AppAPI error path), the controller returns a fresh `Response` with status 500 directly. That response does not pass through `createProxyResponse()` and therefore does not receive its one-hour cache policy.

By contrast, when `requestToExApp2()` returns an HTTP response object with status 500, the controller calls `createProxyResponse()`; its cache condition can add `private, max-age=3600` to that 500.

Therefore, the one-hour cache header observed on the disposable jobs 500 is evidence that this response took the proxied-response branch, not the controller's array/transport-exception branch. It was an upstream HTTP 500 response returned through AppAPI, then made cacheable by AppAPI's proxy cache rule. This narrows the disposable-run source path substantially.

It still does not identify which ExApp handler or dependency generated that upstream 500, and does not establish that the historical production /me or /settings 500s followed the same branch. The current fresh run that additionally records Content-Type is still in progress; the originating production incident remains unproven.


## Next-item selection audit — fresh repository evidence (2026-11-30)

The next independent implementation candidate was re-evaluated from current GitHub issue state rather than inferred from the previous queue summary.

### #138 link-first dialog

- Prerequisite issue [#137](https://github.com/Neup123/downloader-server-nextcloud/issues/137), "Remove the presets concept entirely", is **closed** with state_reason `completed` (closed 2026-11-10).
- The #138 body explicitly says it depends on #137; that prerequisite is therefore satisfied.
- However, #138 cannot be completed without [Core gap issue #153](https://github.com/Neup123/downloader-server-nextcloud/issues/153), which remains **open** and explicitly documents missing extractor metadata, pagination, gallery-dl preview, CBZ packaging, torrent manifests and direct-file HEAD metadata. It also documents that seeding must be disabled at Core startup, not only on the signed Nextcloud submission path.
- Owner's standing instruction for this drive keeps #153 read-only. Consequently #138 is not an unblocked end-to-end implementation item. Do not invent placeholder metadata or bypass the Core API gap.

### Other remaining candidates

- #191: prototype review/owner approval is still a prerequisite for native directory-backed administrator UI. Do not implement the gated surface.
- #136: its acceptance requires the original QA-rig reproduction; the only known running standalone app is not an approved disposable test target. Do not test against it.
- #170: final owner visual acceptance is still required; no owner sign-off is inferred from geometry tests.
- #155/#156/#158/#159: require unfinished Core provider, background-service or captcha contracts; UI-only changes would invent behavior.
- #195: branch-ruleset administrative enforcement still requires GitHub administration capability; previous administration API attempt returned HTTP 403. Do not claim enforcement from workflow checks alone.
- #190: the verified combined localization candidate has its completed slices documented in PR #262; the explicitly deferred stock Hebrew shell activation is not available as an implementation item under the owner's instruction. No additional unverified slice was selected merely to manufacture a PR.

### Decision

At this inspection point, no remaining end-to-end code item is proven unblocked under the active restrictions (no production tests, no use of the running standalone app as a test target, #153/#19/#24 read-only, #191 approval gate preserved, and stock Hebrew shell deferred). The concrete next dependency in the #138 chain is Core issue #153, but it is explicitly excluded from implementation in this drive. This is a verified queue blocker, not a claim that the Downloader backlog is complete.

No source/runtime change, merge, deployment, production request or issue closure was performed by this audit.


## Fresh next-unblocked-item audit — 2026-11-30

I re-fetched the current GitHub issue records for #136, #138, #137, #153, #155, #156, #158, #159, #170, #191 and #195. The following is the evidence-based disposition under the current no-production, no-QA-rig-substitution, read-only and approval-gate constraints.

| Item | Fresh repository evidence | Disposition |
|---|---|---|
| #137 presets removal | Closed, state_reason `completed`, 2026-11-10. | Completed prerequisite; no further work. |
| #138 link-first dialog | Still open. Its explicit prerequisite #137 is complete, but Core dependency #153 remains open. | Blocked by #153; #153 is read-only. |
| #153 Core extractor gaps | Still open, updated 2026-11-25; explicitly lists missing gallery metadata/paging, gallery-dl preview, CBZ/page-range, torrent manifest, direct-file HEAD metadata and instance-wide aria2 startup `seed-time=0`. | Read-only by owner instruction; do not implement or fabricate API responses. |
| #136 Wikimedia Commons delivery | Still open, updated 2026-11-24. Issue evidence reports HTTP 429 for one file, zero output for another and no results for a category; the unresolved question is QA-rig egress/rate limit versus engine integration. | Requires original QA-rig reproduction. The running standalone app is not an approved substitute. |
| #170 torrent selector visual fixes | Still open, updated 2026-11-25. Acceptance explicitly requires a retest screenshot evaluated against owner design principles. | Owner visual acceptance remains necessary; prior geometry checks do not substitute for it. |
| #155 gated-engine hint | Still open; acceptance depends on Core gated-engine recognition/provisioning semantics. | Cannot implement independently without inventing Core behavior. |
| #156 background-engine settings | Still open; requires Core background-service state, RAM/benefit contract and admin-covered identity precedence. | Core contract dependency. |
| #158 captcha waiting | Still open; requires Core captcha-waiting state, notification, solve and resume behavior. | Core contract dependency. |
| #159 captcha solver settings | Still open; depends on Core solver implementation and paid-provider credential precedence. | Core contract dependency. |
| #191 directory picker | Still open, updated 2026-11-30. Its prototype #238 requires owner visual review before native interface implementation. | Approval gate preserved; do not implement the gated interface. |
| #195 branch protection | Still open, updated 2026-11-25. Its own acceptance requires a GitHub ruleset plus verified trusted Core-sync bypass/PR flow and both positive/negative rehearsals. | Requires repository administration capability and coordinated sync rehearsal; CI-only documentation cannot close it. |

### Decision

No remaining end-to-end code item is demonstrated to be unblocked under the active restrictions. #138 is the nearest implementation candidate, but it is dependent on read-only #153. #136, #170, #191 and #195 each have explicit non-code acceptance or administrative gates. #155/#156/#158/#159 depend on Core behavior not yet established by their own open issue definitions.

This is an evidence-backed queue disposition only. It does not close any issue or claim that the Downloader backlog is complete. No production target was tested, no owner approval was inferred, no stock Hebrew shell was activated, and no change was made to #19, #24 or #153.


## Content-Type provenance and exact AppAPI cache branch — fresh run #46430104813

The exact-head disposable workflow [#46430104813](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46430104813), job `141887284487`, is now terminal-successful. All steps passed, including Chromium, transport probe, diagnostic summary, ExApp disable/unregister and disposable cleanup.

The new CDP content-type instrumentation records the first jobs 500 response as:

```json
{
  "route": "jobs",
  "status": 500,
  "mime_type": "text/plain",
  "from_disk_cache": false,
  "cache_headers": {
    "cache-control": "private, max-age=3600, must-revalidate",
    "content-type": "text/plain; charset=utf-8",
    "date": "Mon, 30 Nov 2026 13:39:40 GMT",
    "expires": "Mon, 30 Nov 2026 14:39:40 GMT"
  }
}
```

Subsequent identical route/status events report `from_disk_cache=true`. No event reports service-worker or prefetch-cache use.

This now identifies the specific cache-rule condition in the pinned AppAPI 35.0.0 source: the response Content-Type is `text/plain; charset=utf-8`, whereas `ExAppProxyController::createProxyResponse()` excludes only the exact header value `application/json` (and `application/x-tar`). It is non-HTML, has no upstream cache-control header before proxy policy, and is not a redirect; AppAPI consequently applies its one-hour cache policy to the 500. Chromium then replays that cached error.

This closes the **disposable-run cache provenance** question: an upstream text/plain HTTP 500 was made cacheable by the AppAPI 35 proxy policy and then replayed by Chromium. It does not identify which Downloader ExApp handler or dependency emitted the initial text/plain 500, and it does not prove that the historical production incident's original /me or /settings errors had the same Content-Type or cause.

The same successful job reports:
```text
Normal proxy bursts: 32/32 real GETs passed without retry
Controlled proxy failure: 4/4 actual 500s, matching routes/request hashes, 4/4 recovery GETs PASS
APPAPI_DIAGNOSTIC_SUMMARY matched=4 malformed=0
```
All four controlled failures correlated with Nextcloud AppAPI `GuzzleHttp\\Exception\\ConnectException`, cURL 6; all four one-shot recovery GETs returned HTTP 200. Cleanup succeeded.

No runtime or upstream AppAPI policy change was made. A production fix is not justified until the historical first-response source and intended caching semantics are established.


## Additional #190 localization slice — preview dates (2026-11-30)

Repository inspection found one independent user-visible localization omission in the already implemented link-first preview: `previewMeta()` rendered extractor `upload_date` as fixed ISO `YYYY-MM-DD` and timestamps via `toISOString().slice(0,10)`, ignoring the user's Nextcloud regional locale. This does not depend on Core issue #153: the existing preview already supplies either an eight-digit date or a Unix timestamp; this change only formats that supplied date and does not change ordering or metadata availability.

On `review/190-all-localization-slices`, commits:
- `226943001113b1bddb643128344ac3865550aa5e`: adds `localizedPreviewDate()` using `OC.getLocale()` and `Intl.DateTimeFormat`, with UTC-stable date-only formatting, strict invalid-date rejection and English fallback.
- `36727f0c0d72e3851fcded8cbf166c43f75dba74`: adds locale unit assertions.
- `2918f5181a25c82ba0aa3625a429411bf17f40b6`: corrects the strict YYYYMMDD regex after the first CI run showed it was over-escaped.
- `ecfb709fce52e3a1904123830172200011a030d7`: updates the existing ISO expectation to the new localized English rendering.

Fresh unit/build evidence on the corrected branch head:
- [Bridge build workflow #46437020549](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46437020549) completed success.
- Raw output: `tests 172`, `pass 170`, `fail 0` (two pre-existing skips).
- [Preflight workflow #46437020730](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46437020730) completed success.
- [ExApp build/security workflow #46437020558](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46437020558) completed success.
- The first exact-head bridge run #46436581899 exposed the over-escaped date regex and unrelated browser measurement/focus test failures. The regex and date expectation were corrected in subsequent commits; that failed run is retained, not represented as green.

The final disposable AppAPI browser run [#46437020537](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46437020537) has passed deployment, bridge install, signing and authenticated proxy steps and reached native Chromium acceptance, but its job is still `in_progress`. A log retrieval attempt returned HTTP 404 `BlobNotFound` while the job was running. Therefore live browser rendering of the localized preview date and disposable cleanup are not yet certified; do not close this slice as full browser acceptance until that run reaches a terminal result.

Unit tests exercise en-US (`Oct 27, 2024`), de-DE (`27.10.2024`), he-IL, timestamps, strict invalid calendar dates and malformed strings. They prove locale formatting behavior in Node; they are not a substitute for the pending live Chromium rendering.

No changes to Core issue #153, #191, the deferred stock Hebrew shell, #19 or #24. No production changes or merges.


## Preview-date localization follow-up — corrected unit acceptance and live browser status

The localized preview-date formatter and its tests are committed on the existing #190 review branch:
- implementation: `226943001113b1bddb643128344ac3865550aa5e`
- unit assertions: `36727f0c0d72e3851fcded8cbf166c43f75dba74`
- strict YYYYMMDD regex correction: `2918f5181a25c82ba0aa3625a429411bf17f40b6`
- corrected English expected label: `ecfb709fce52e3a1904123830172200011a030d7`
- live browser assertion addition: `5decedab967b67281cee72cf6744f5928f3be65b`

The live browser assertion uses a synthetic media-preview response for a single dated entry, reads the actual Nextcloud `OC.getLocale()`, derives the expected medium date with browser `Intl.DateTimeFormat`, and compares it with the native dialog's rendered `<small>` metadata. It does not spoof the locale or alter the real user's settings.

The first live run after adding the formatter, [#46436581899](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46436581899), failed because the strict YYYYMMDD regex was over-escaped; the failure was `'' !== 'Oct 27, 2024'`. The regex was corrected and the old fixed-ISO expectation updated. The corrected bridge workflow [#46439138057](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46439138057) completed success. Its raw output shows:
```text
✔ Core thumbnail, duration, dates and Live metadata survive without invented fields
tests 172
pass 170
fail 0
```
(two pre-existing skips).

Preflight [#46439137950](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46439137950) and ExApp build/security [#46439138492](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46439138492) also completed success.

The new exact-head disposable AppAPI browser workflow [#46439138024](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46439138024) is still in progress at the time of this record. It has passed initial disposable Nextcloud setup, AppAPI daemon registration and Docker lifecycle, but has not yet reached/finished the native browser assertion step. Therefore the browser-rendered preview date assertion and final disposable cleanup are not certified yet. Unit/build acceptance is green; live browser acceptance remains pending.


## Preview-date localization — live Chromium acceptance terminal result

The exact-head disposable browser workflow for the preview-date localization slice has now completed successfully: [workflow #46439138024](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46439138024), job `141919109959`.

The raw Chromium output includes the exact new assertion:

```text
Real Chromium localized preview date: Oct 27, 2024 PASS
```

The test uses the real disposable Nextcloud regional locale from `OC.getLocale()`, formats the known UTC date `2024-10-27` with browser `Intl.DateTimeFormat`, and compares it with the date metadata rendered in the actual native link-first dialog. Only the media-preview fixture is synthetic; the Nextcloud page, locale, browser and dialog are real disposable runtime components. No user locale was changed.

The same job also passed:
- English and Hebrew native settings error/reconciliation flows.
- Hebrew Library and Link dialog catalog rendering.
- Four Dashboard and native numeric locale combinations, including Arabic-Indic digits and byte totals.
- Arabic RTL and dark theme.
- Normal proxy bursts: 32/32 real GETs without retry.
- Controlled proxy failure: 4/4 HTTP 500s correlated to route/request hashes and 4/4 one-shot recovery GETs passed.
- `APPAPI_DIAGNOSTIC_SUMMARY matched=4 malformed=0`.
- ExApp disable/unregister.
- Removal of all disposable containers, volumes and network.

All job steps concluded success; the disposable cleanup step explicitly concluded success. This closes live browser acceptance for the preview-date localization slice. It does not activate the stock Hebrew shell, which remains deferred.


## Preview-date invalid-source fallback — 2026-11-30

A further edge case was found in the newly localized preview-date formatter: Core may supply both `upload_date` and a Unix `timestamp`. The normalized date string can match the eight-digit shape but still be an impossible calendar date (for example `20240230`). Previously, a truthy but invalid upload_date prevented the valid timestamp from being used.

The review branch now formats the upload date first and falls back to the timestamp when that date fails strict calendar validation:
- Source commit: `dc7af79e62692ebe13ac89ab86bb9f5edb4980f4`.
- Test commit: `b37383f57ecfb7cb3540b783e3f02c765874a48b`.
- Source: `bridge/src/link-first-dialog.mjs`, blob `516bdb8dae7ecaa52621814745c0bf670b777ba7`.
- Test: `bridge/tests/files-dialog.test.mjs`, blob `bc96af227e7d669541b794175ba825acb52d3822`.

The regression fixture includes `upload_date: '20240230'` and a valid timestamp for 2024-10-27; the expected preview metadata is `Oct 27, 2024`. Existing locale assertions for en-US, de-DE and he-IL, malformed values and valid upload dates remain in the same test.

Fresh exact-head bridge workflow [#46443063442](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46443063442), job `141933003717`, completed success. Raw output:
```text
✔ Core thumbnail, duration, dates and Live metadata survive without invented fields
tests 172
pass 170
fail 0
```
(two skips). Fresh preflight [#46443063441](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46443063441), ExApp build/security [#46443063477](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46443063477), and disposable Nextcloud preflight [#46443063460](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46443063460) also completed success.

The new full disposable AppAPI run [#46443063476](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46443063476) is still running its ExApp deploy step at the time of this update. The previous full browser run already passed the preview-date rendering assertion; the new invalid-date fallback itself is currently proven by the unit/build workflow, not yet by a dedicated live browser fixture. Do not claim that additional live browser case has been exercised.

No Core API behavior is changed. No changes to #153, #191, #19, #24 or stock Hebrew shell activation.


## Invalid upload-date timestamp fallback — exact-head rerun status

The previous full disposable AppAPI run [#46443063476](https://github.com/Neup123/downloader-server-nextcloud/actions/runs/46443063476), job `141933005946`, is now terminal-successful. All steps passed, including native Chromium, controlled transport probe, ExApp disable/unregister and disposable cleanup. It logs `Real Chromium localized preview date: Oct 27, 2024 PASS`. That run used the valid upload-date fixture; it does not exercise the newly added invalid-upload-date fallback.

For the additional fallback-specific browser case, the current branch head is `16602d87a0bce34df9a9683af1c347344a98116c`. Its fresh workflows:
- Preflight #46444913977: success.
- Live disposable preflight #46444913879: success.
- ExApp build/security #46444914045: still running at last retrieval.
- Full disposable AppAPI #46444913996: still running at last retrieval.
- Bridge build #46444913890: failed on unrelated browser measurement/focus tests:
  - `Browser did not produce computed layout measurements`
  - `Missing browser focus measurements`
  - `Browser did not report focus state`

The preview-date unit test itself passed in the prior bridge build at commit `b37383f57ecfb7cb3540b783e3f02c765874a48b`: `Core thumbnail, duration, dates and Live metadata survive without invented fields`, 172 tests, 170 pass, 0 fail, two skips. The current head's browser fallback assertion has not yet produced a terminal browser result. Do not mark the invalid-date fallback live browser acceptance complete until the full AppAPI run #46444913996 completes and its raw Chromium log explicitly prints the fallback result. The failed bridge run is not evidence that the date assertion failed; it failed in three separate browser measurement/focus tests.

No production, #153, #191, #19, #24 or deferred stock Hebrew changes.


## Follow-on RTL source audit — native bridge surfaces (2026-11-30)

After closing the preview-date fallback browser acceptance, I checked the next independent #190 requirement: direction-sensitive CSS in the active native bridge. I fetched each of these files fresh from `review/190-all-localization-slices` and scanned declarations for physical `left`, `right`, `margin-left/right`, `padding-left/right`, `border-left/right` and `float` properties:

- `bridge/src/bridge.ts`
- `bridge/src/library.ts`
- `bridge/src/dashboard.ts`
- `bridge/src/settings.ts`
- `bridge/src/link-first-dialog.mjs`
- `bridge/src/files-live.mjs`
- `bridge/src/folder-picker-pages.mjs`
- `bridge/src/cookie-vault.ts`

The exact declaration scan found zero matching physical-direction declarations in all eight files. The inspected torrent expander uses `border-right` as a chevron drawing primitive and explicitly reverses its transform with `:dir(rtl)`; the nested torrent tree uses `margin-inline-start`, `padding-inline-start` and `border-inline-start`. That is intentional directional geometry, not an unhandled physical layout offset.

This is a bounded source audit of the eight listed active native surfaces only. It does not claim that every CSS file, generated stylesheet, third-party Nextcloud stylesheet, or every visual viewport combination has been audited. Existing live Chromium acceptance already passed Arabic RTL/dark-theme across pages in workflow #46444913996, but this audit adds no new visual test. No CSS code change was necessary or made, so no new code PR was created for this audit. The result is recorded here to avoid an unnecessary no-op PR.

The invalid-date fallback's dedicated browser acceptance is independently complete in the same full workflow #46444913996: the raw log prints `Real Chromium localized preview date: Oct 27, 2024 PASS`; all job steps, including Chromium, transport probe, ExApp disable/unregister and disposable cleanup, concluded success. The test fixture used invalid `upload_date=20240230` plus valid timestamp `1730000000`, so the rendered date demonstrates timestamp fallback, not merely valid upload-date formatting.


## Follow-on native UI literal audit — fresh source readback (2026-11-30)

After the preview-date fallback browser acceptance, I performed a bounded follow-on audit of user-visible literal construction in the active native surfaces, fetching each file fresh from the localization review branch:

- `bridge/src/link-first-dialog.mjs`
- `bridge/src/library.ts`
- `bridge/src/settings.ts`
- `bridge/src/dashboard.ts`
- `bridge/src/cookie-vault.ts`

I inspected assignments to `textContent`, `innerText`, `aria-label`, `title`, and `placeholder`, and direct element construction with capitalized literal child text. The narrow direct-element scan found zero static capitalized UI labels constructed directly in those five files. Dynamic text assignments route through existing label/notification helpers or values supplied by the catalog-backed UI.

The remaining literal placeholders observed are examples or data-format guidance rather than translatable prose:
- Dashboard URL example: `https://example.org/file`.
- Cookie site example: `example.com`.
- Netscape cookie-file format marker: `# Netscape HTTP Cookie File`.

Other assignments are dynamic text, translated status/tooltip values, or DOM plumbing (for example assigning a precomputed value to `textContent`). They were not changed solely to satisfy a text-pattern scan.

This is a bounded source audit of the five named files and the inspected construction patterns; it is not a formal proof that every runtime string in every native or PHP surface is translated. Existing real Nextcloud catalog parity from workflow #46444913996 reports 368 Hebrew catalog keys with placeholder parity and extraction of 366 unique referenced keys; the native browser job passed Hebrew Library/Link dialog rendering. The exact-head invalid-date fallback run #46444913996 also passed `Real Chromium localized preview date: Oct 27, 2024 PASS`, with cleanup success.

No code change was justified by this narrow audit, so no no-op code PR was created. This audit is recorded in the existing open draft documentation PR #264, targeting `integration`. Issue #190 remains open pending broader owner acceptance and the deferred stock Hebrew shell remains deferred.


## RTL regression guard added — execution blocked by runner DNS (2026-11-30)

The five-file native UI audit is now backed by a regression test at `bridge/tests/rtl-logical-css.test.mjs` on PR #262. It checks eight active native JS/TS surfaces for physical layout properties (`left/right`, physical inset, margin and padding) and includes positive/negative regex fixtures. Logical inset properties are deliberately excluded from the forbidden list; an initial draft incorrectly included `inset-inline-start/end`, and that test defect was corrected before the final commit.

Commits:
- Initial test: `dd79064ab0fe7bdc1840ae311e2e4edf055d47a1`.
- Corrected physical/logical distinction: `969ed799f69fa64eac0bc15a00e551207f1af686`.
- Final test file blob: `6a67edc3149bd226cb076281bbe37649da709113`.

The test has not been executed. Attempt to obtain the repository and run the bridge suite locally:
```sh
git clone --depth 1 --branch review/190-all-localization-slices https://github.com/Neup123/downloader-server-nextcloud.git /tmp/downloader-review
```
Exact terminal error:
```text
fatal: unable to access 'https://github.com/Neup123/downloader-server-nextcloud.git/': Could not resolve host: github.com
```
The command stopped before checkout, `npm ci`, or `npm test`. GitHub connector readback confirms PR #262's head is `969ed799f69fa64eac0bc15a00e551207f1af686`, base `integration`, open draft, mergeable. At the time of recording, commit workflow lookup returned no runs for that exact head, so there is no remote execution result to substitute for the failed local attempt.

This creates a useful RTL regression guard but it is **not closed as a tested item** until the bridge-package CI job or an equivalent test run executes it. Existing evidence from workflow #46444913996 still certifies the prior live Arabic RTL/dark-theme browser scenario, and the source scan still records zero physical layout declarations in the eight audited files. The new guard's execution is unverified.

No issue closure, merge, production change, #191 implementation, #153/#19/#24 modification, or stock Hebrew shell activation.


## RTL logical-CSS guard — fresh commit and execution status (2026-11-30)

The RTL source audit is now represented by a repeatable Node test committed to PR #262:
- File: `bridge/tests/rtl-logical-css.test.mjs`.
- Initial guard commit: `dd79064ab0fe7bdc1840ae311e2e4edf055d47a1`.
- Quoted CSS declaration fixtures: `dde5492c9334a3699c0e9790f5767ccb2b78e92f`.
- Latest file blob: `b89be88d6facfa480dc6233903739434175c8d84`.

The test covers eight native JS/TS surfaces and distinguishes physical directional layout properties from logical properties. It also explicitly tests quoted CSS declaration strings, so it covers the style-string representation used in the bridge source. The existing torrent chevron's `border-right` glyph is intentionally not forbidden because its transform is explicitly mirrored by `:dir(rtl)`.

Fresh GitHub readback confirms PR #262 remains open, draft, mergeable, and targets `integration`; its current head is `dde5492c9334a3699c0e9790f5767ccb2b78e92f`. However, commit workflow lookup for that exact head returned no workflow runs and the combined commit status endpoint returned an empty statuses array. The connected builder previously failed checkout with the exact error `Could not resolve host: github.com`; there is no evidence that the new guard has run. It is committed but not test-certified.

The evidence document is updated here rather than creating a duplicate PR for the same queue record. This is a completed documentation update, not a claim that the RTL guard's test execution passed. No source/runtime production behavior changed.
