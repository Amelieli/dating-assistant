# Tinder API — Reverse-Engineered Reference

Mapped from the live Tinder **web** client bundle (`tinder.com/static/build/l/*.js`,
fetched 2026-12-26) plus our own probes. Every path/method below was read out of
the client's endpoint tables (`getOtherUserById:{path:...}` styles) — not guessed.

> Auth note: our captured token (2026-12-25) is dead (401 on `/v2/profile`) and
> `/v3/auth/login` needs the phone/email + SMS code flow. Re-capture from the
> browser network tab (see `GET_REAL_TINDER_TOKEN.md`) — don't try to mint one.

## Hosts

| Host | Purpose |
|---|---|
| `api.gotinder.com` | Data API (profile, recs, matches, likes, users) |
| `account.gotinder.com` | Auth gateway (`/v3/auth/login`) |
| `api.gotinder.com/healthcheck/auth` | Unauthenticated liveness probe → 200 |

## Request headers (the exact set the web client sends)

Built in the client's request builder (the `j(j(j({...` block in the bundle):

```
accept: application/json
accept-language: en
app-session-id: <uuid>
app-session-time-elapsed: <int seconds since app-session-id was minted>
app-version: 1074500
persistent-device-id: <uuid>
tinder-version: 7.45.0
user-session-id: <uuid>
user-session-time-elapsed: <int seconds since user-session-id was minted>
x-auth-token: <token>
x-client-session: <uuid>
platform: web
x-supported-image-formats: webp,jpeg
```

Two headers we had been **missing**: `app-session-time-elapsed` and
`user-session-time-elapsed` (integer seconds since the respective session id was
minted). The client always sends them; some endpoints tolerate their absence.
It also sends `X-Client-Trace` when a trace id exists (optional).

Every request appends `?locale=<locale>` (e.g. `locale=en`).

## Endpoints (verified from the bundle's endpoint tables)

### Self / profile
```
GET   /v2/profile                          getUserProfile
POST  /v2/profile                          setUserProfile
POST  /v2/profile/user                     setUser
POST  /v2/profile/job                      setUserJob
GET   /v2/meta                             (config/meta)
POST  /updates                             getUpdates
```

### Recommendations (the swipe deck)
```
GET   /v2/recs/core                getRecs
POST  /like/{userId}               recLike        (200 → match object if mutual)
POST  /like/{userId}/super         recSuperlike   (super like)
DELETE /like/{userId}/super        removeSuperlike
POST  /v2/like/{userId}/swipenote  recSwipeNote
POST  /pass/{userId}               recDislike     (nope)
```

### "Who likes you" (fast-match)
```
GET   /v2/fast-match                getFastMatchRecs          pages of 20, token-paged, NO cap
POST  /v2/fast-match                getFilteredFastMatchRecs
GET   /v2/fast-match/count          fastMatchCount            true total (3480 on 2026-12-26)
GET   /v2/fast-match/teaser         fastMatchTeaser
GET   /v2/fast-match/teasers        fastMatchTeasers          returns 10
```
**Live test 2026-12-26: `/v2/fast-match` returned 200 on web** (it used to 401)
and is paged by `next_page_token` — 20 results per page. Send the token back as
`&next_page_token=<token>`. `?page_token=` is wrong and returns nothing useful.
The response `data` keys are `results`, `next_page_token`, `new_count_token`.
No 2000-cap was observed on the token-paged endpoint; it will page until empty.

### Matches & messaging
```
GET   /v2/matches                      getMatches       (returns stubs)
GET   /v2/matches/{matchId}            getMatch
GET   /v2/matches/{matchId}/messages   getMatchMessages
POST  /user/matches/{matchId}          sendMessage
DELETE /user/matches/{matchId}         unmatch
POST  /v2/seen/{matchId}               setMatchSeen
POST  /v2/seen/{matchId}/{messageId}   setLastSeenMatchMessage
GET   /v1/match-expiration/archived-matches   getArchivedMatches
GET   /v2/suggestions                  getMessageSuggestions
GET   /message/{messageId}/like        likeMessage
```

### Full profile of one user (the enrichment call)
```
GET   /user/{userId}?locale=en       getOtherUserById
```
**Not** `/v2/user/{id}` — it's `/user/{userId}`. Response is
`{"status":200,"results":{...}}` — **not** `data`. Only succeeds with the full
web header set (platform: web + tinder-version + session ids). This is what
turns the ≈700 match stubs into full profiles (age, job, distance).

**Height lives in `selected_descriptors` → `id == "de_30"`** as
`measurable_selection: {"value": 183, "unit_of_measure": "cm"}`. The converter
must read **`unit_of_measure`** (we were reading `unit`, so heights came back
null — fixed 2026-12-26). Descriptors are keyed by id, *not* by `section_name`
(the `Height` section name is present but its `choice_selections` are empty).

### Auth & misc
```
POST  https://account.gotinder.com/v3/auth/login   # AuthGatewayRequest (phone/email)
GET   https://api.gotinder.com/healthcheck/auth    # unauthenticated, 200
POST  /v2/push/devices/{deviceParam}  registerDevice
GET   /ws/generate                    getWebsocketToken
```

## What we learned about the data

- `/v2/matches` returns **stubs** (ids only). Enrich via `/user/{userId}`. The
  "Unknowns" we chased earlier were a *converter* problem, not an API cap.
- `/v2/fast-match` is **capped at 2000** server-side; `/v2/fast-match/count`
  reports the true total (~3171). `/v2/recs/core` returns a few more.
- `/v2/fast-match/teasers` returns **10** profiles; teaser is the single one.
- Pace: ~2 s between fast-match pages, 3–6 s jitter between `/user/{id}` calls.
  **Abort on 401/429** — that's the ban signal.
- 401 = token dead → re-capture. Not a headers bug.

## Repo mapping

| Code | Uses |
|---|---|
| `tinder_fetcher_v2.py` | `WEB_SESSION_HEADERS`, `WEB_HEADERS`, `fetch_endpoint`, `fetch_user_profile`, `enrich_matches` |
| `hydrate_app.py` | dump → dashboard records (`_extract_interests`, `_normalise_drinking`) |
| `tinder_creds.json` | captured auth headers (gitignored — never commit) |

## Re-capturing a token (the only viable auth path today)

1. Open tinder.com in a browser, log in.
2. DevTools → Network → filter `gotinder`.
3. Click any request → Headers → copy `x-auth-token`, `x-client-session`,
   `app-session-id`, `user-session-id`, `persistent-device-id`.
4. Put them in `tinder_creds.json` (keys match `tinder_creds.example.json`).
5. Probe `GET https://api.gotinder.com/v2/profile?locale=en` → **200** = live.

## Live test log — 2026-12-26 (fresh token)

| Call | Result |
|---|---|
| `GET /v2/profile?locale=en` | 200 |
| `GET /v2/matches?count=5` | 200, `data.matches[]` stubs |
| `GET /user/{id}?locale=en` | 200, `results` (not `data`) |
| `GET /v2/fast-match/count` | 200, count **3480** (was 3171) |
| `GET /v2/fast-match` | **200** (was 401), 20/page, `next_page_token` |
| `GET /v2/fast-match/teasers` | 200, 10 profiles |
| `GET /v2/recs/core` | 200 |

Bugs found and fixed during this test:

1. **hydrate_app.py - height unit key.** descriptor `de_30` `measurable_selection` uses `unit_of_measure`, not `unit`. Heights came back `None`. Fixed; verified 183 cm.
2. **tinder_fetcher_v2.py - page token name.** `fetch_likes_you` sent `?page_token=`, API wants `&next_page_token=`. Fixed; returns {results, next_page_token, new_count_token}.
3. **tinder_fetcher_v2.py - elapsed headers.** Added app-session-time-elapsed / user-session-time-elapsed computed from `captured`.
