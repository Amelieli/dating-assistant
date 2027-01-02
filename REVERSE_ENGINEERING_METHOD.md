# How We Reverse-Engineered the Tinder Web API (and how Hinge differs)

A record of the method, for reference. The endpoint details live in
`TINDER_API_REVERSE_ENGINEERED.md`; this file is the *how*.

---

## Tinder: the web-bundle method

### Step 1: Find the JavaScript bundle

```bash
curl https://tinder.com/
```

The homepage is HTML containing `<script src="/static/build/l/*.js">` tags
(main, tinderapp, vendor, runtime, and a numbered chunk). Download them into
`/tmp/tinder_re/`.

Why this works: Tinder's web app is a **webpack SPA** (single-page app built
with webpack). The HTML is nearly empty, and the bundles contain all the
code the browser runs, including every API call the app can make. The code is
minified, but the strings (paths, header names) survive as plain text.

### Step 2: Extract the route table

The bundle stores routes in one consistent shape:

```js
getOtherUserById: { path: "/user/{userId}", method: "GET" }
```

Regex over the raw text:

```python
rw = r'(\w+):\{path:"([^"]+)"(?:,method:"(\w+)")?'
```

Result: 212 routes. Every path we use is taken from this table, not guessed.
Guessing gave wrong paths (e.g. `/v2/user/{id}` instead of `/user/{userId}`).

### Step 3: Read the request-header builder

The same bundle has the function that assembles outgoing headers. It shows
the exact set the web client sends, including the two `*-session-time-elapsed`
headers that were initially missing. Those are integer seconds since the
matching session id was minted.

### Step 4: Capture auth from your own browser

DevTools → Network → any `gotinder` request → copy `x-auth-token`,
`x-client-session`, `app-session-id`, `user-session-id`, and
`persistent-device-id` into `tinder_creds.json`.

No login flow, no SMS bypass, no token minting. A dead token returns 401, and
the fix is to re-capture.

### Step 5: Probe each candidate with one GET at a time

For each path in the table, make one request and read the JSON. This is how
the response shapes were confirmed:

- `GET /user/{id}` returns `results`, not `data`.
- `/v2/fast-match` returns 20 per page with `next_page_token`.
- `/v2/fast-match/count` gave the true total, so the "2000 cap" was not real.
- Header set must match the token: `platform: web` with a web token. The iOS
  header set returns 401 against a web token.

### Guard rails

- GET only. No likes, messages, or any account-side action during discovery.
- Only paths the bundle names. No invented URLs.
- Paced: about 2s between pages, 3–6s jittered between profile lookups.
- Abort on 401 or 429.
- Stop any sweep that looks robotic. A 175-page fast-match run at 1 req/s was
  stopped for this reason.

---

## Hinge: the mobile-traffic method

Hinge has no usable web client, so the method was different (see
`HINGE_FIREBASE_EXTRACTION.md` and `MITMPROXY_GUIDE.md`):

1. Route the phone through a proxy (**Charles** or **mitmproxy**) on the same
   Wi-Fi, and install the proxy's root certificate on the phone so HTTPS can
   be read.
2. Use the app normally and capture the traffic flows.
3. Extract the Firebase key from the app and captured requests.
4. Hydrate the app from the captured data with `hydrate_hinge.py`, which
   reads mitmproxy flows and posts them to the local API.

## Comparison

| | Tinder | Hinge |
|---|---|---|
| Source of truth | JS bundle from the public website | Traffic from the mobile app |
| Discovery | Regex over the bundle's route table | Watching live flows through a proxy |
| Needs phone | No | Yes (proxy + certificate) |
| Needs app-level key | No (token from browser) | Yes (Firebase key) |
| Risk of guessing paths | Low, the table is in the code | Higher, paths come from observed traffic |

**Same idea, different source.** In both cases we read what the client itself
sends rather than guessing, then pull data with the smallest number of paced
requests. The difference is where the client's behavior is visible: Tinder
exposes it in the web code, and Hinge only exposes it on the wire from a phone.
