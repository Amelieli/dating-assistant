#!/usr/bin/env python3
"""
Fetch fresh data from the live Tinder API and save a timestamped dump.

Unlike `tinder_fetcher_v2.py` (which is a demo script with a hardcoded result
shape), this one is safe to re-run: pagination is bounded, likes are deduped by
user id, and any transient HTTP error ends the crawl instead of writing junk.

Usage:
    python fetch_live_tinder.py [--max-like-pages 60]
"""

import argparse
import sys
import time

import tinder_fetcher_v2 as tinder


def paginate(fetch_page, extract, key_of, max_pages, pause=1.5, label=""):
    """Walk a paginated Tinder endpoint, yielding deduped unique items.

    The API reuses the same `next_page_token` string across pages (its cursor is
    stateful server-side), so a repeated token is NOT a stop signal. We stop on:
    no results, no next token, or a page that contributes nothing new.
    """
    items, seen, token = [], set(), None

    for page in range(1, max_pages + 1):
        payload = fetch_page(token)
        if "error" in payload:
            print(f"  {label} page {page}: API error {payload['error']}, stopping", flush=True)
            break

        rows = extract(payload.get("data", {}))
        if not rows:
            print(f"  {label} page {page}: empty, stopping", flush=True)
            break

        fresh = 0
        for row in rows:
            key = key_of(row)
            if key and key not in seen:
                seen.add(key)
                items.append(row)
                fresh += 1

        print(f"  {label} page {page}: {len(rows)} rows, {fresh} new, {len(items)} unique", flush=True)

        # Nothing new means the cursor wrapped; stop rather than accrue duplicates.
        if fresh == 0 and page > 1:
            print(f"  {label}: no new records, stopping", flush=True)
            break

        token = payload.get("data", {}).get("next_page_token")
        if not token:
            break
        time.sleep(pause)

    return items


def fetch_all_likes(max_pages):
    return paginate(
        fetch_page=tinder.fetch_likes_you,
        extract=lambda data: data.get("results", []),
        key_of=lambda row: (row.get("user") or row).get("_id"),
        max_pages=max_pages,
        label="likes",
    )


def fetch_all_matches(max_pages=10):
    return paginate(
        fetch_page=tinder.fetch_matches,
        extract=lambda data: data.get("matches", []),
        key_of=lambda row: row.get("_id") or (row.get("person") or {}).get("_id"),
        max_pages=max_pages,
        label="matches",
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--max-like-pages",
        type=int,
        default=None,
        help="Safety ceiling; defaults to enough pages to cover the reported like count.",
    )
    args = parser.parse_args()

    print("=== LIVE TINDER FETCH ===", flush=True)

    print("\n[1/4] own profile", flush=True)
    profile = tinder.fetch_profile()

    print("\n[2/4] likes count", flush=True)
    count = tinder.fetch_fast_match_count()
    reported = count.get("data", {}).get("count")
    print(f"  -> {reported} likes reported", flush=True)

    # Page size is 20. Size the crawl off the reported count (plus slack for
    # accounts joining/leaving mid-crawl) rather than a hand-picked ceiling,
    # so a bigger inbox can't silently get truncated.
    if args.max_like_pages is not None:
        max_pages = args.max_like_pages
    elif isinstance(reported, int) and reported > 0:
        max_pages = -(-reported // 20) + 10  # ceil division + slack
    else:
        max_pages = 200
    print(f"  -> crawling up to {max_pages} pages", flush=True)

    print("\n[3/4] likes (paginated, deduped)", flush=True)
    likes = fetch_all_likes(max_pages)
    print(f"  UNIQUE LIKES: {len(likes)}", flush=True)
    if isinstance(reported, int) and reported and len(likes) < reported * 0.95:
        print(f"  WARNING: harvested {len(likes)} of {reported} reported likes", flush=True)

    print("\n[4/4] matches", flush=True)
    matches = fetch_all_matches()
    print(f"  MATCHES: {len(matches)}", flush=True)
    enriched = tinder.enrich_matches(matches)
    print(f"  ENRICHED: {enriched}/{len(matches)}", flush=True)

    print("\n[bonus] recommendations", flush=True)
    recs = tinder.fetch_recommendations()

    path = tinder.save_data(
        {
            "my_profile": profile,
            "likes_count": count,
            "likes_you": likes,
            "matches": matches,
            "recommendations": recs,
        },
        "tinder_LIVE",
    )

    print(f"\nDONE -> {path}", flush=True)
    print(f"  likes={len(likes)} matches={len(matches)}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
