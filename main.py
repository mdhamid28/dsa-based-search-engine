"""
DSA Search Engine — Main Orchestrator
Usage:
    python main.py scrape        # scrape both platforms, save to JSON + SQLite
    python main.py scrape --cf   # only Codeforces
    python main.py scrape --lc   # only LeetCode
    python main.py search "binary search tree"
    python main.py search "graph" --platform LC --difficulty Medium
    python main.py stats
"""

import argparse
import json
import logging
import sys

from scrapers.codeforces_scraper import scrape_codeforces
from scrapers.leetcode_scraper import scrape_leetcode
from storage import (
    load_json, save_json, merge_problems,
    init_db, upsert_to_db, search_db,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ─── Scrape ───────────────────────────────────────────────────────────────────

def cmd_scrape(args):
    run_cf = args.cf or not args.lc
    run_lc = args.lc or not args.cf

    existing = load_json()
    all_new = []

    if run_cf:
        logger.info("=== Codeforces ===")
        cf_problems = scrape_codeforces(
            fetch_statements=args.statements,
            max_statements=args.max_stmt,
            statement_delay=args.delay,
        )
        all_new.extend(cf_problems)
        logger.info(f"Codeforces: {len(cf_problems)} problems scraped")

    if run_lc:
        logger.info("=== LeetCode ===")
        lc_problems = scrape_leetcode(
            max_problems=3000,  # raise this
            fetch_statements=args.statements,
            max_statements=args.max_stmt,
            statement_delay=args.delay,
            skip_paid=False,  # include paid problems (metadata only, no statements)
        )
        all_new.extend(lc_problems)
        logger.info(f"LeetCode: {len(lc_problems)} problems scraped")

    merged, new_count, updated_count = merge_problems(existing, all_new)
    logger.info(f"Merge: {new_count} new, {updated_count} updated, "
                f"{len(merged)} total in store")

    save_json(merged)

    logger.info("Writing to SQLite...")
    conn = init_db()
    upsert_to_db(conn, list(merged.values()))
    conn.close()

    logger.info("Done.")


# ─── Search ───────────────────────────────────────────────────────────────────

def cmd_search(args):
    conn = init_db()
    results = search_db(
        conn,
        query=args.query,
        platform=args.platform,
        difficulty=args.difficulty,
        limit=args.limit,
    )
    conn.close()

    if not results:
        print("No results found.")
        return

    print(f"\n{'ID':<12} {'Platform':<12} {'Difficulty':<10} {'Title':<55} {'Tags'}")
    print("-" * 120)
    for r in results:
        tags = ", ".join(r["tags"][:4])
        print(f"{r['id']:<12} {r['platform']:<12} {r['difficulty']:<10} "
              f"{r['title'][:54]:<55} {tags}")
    print(f"\n{len(results)} result(s)\n")


# ─── Stats ────────────────────────────────────────────────────────────────────

def cmd_stats(args):
    data = load_json()
    total = len(data)
    platforms = {}
    difficulties = {}
    tags_freq = {}

    for p in data.values():
        plat = p.get("platform", "Unknown")
        diff = p.get("difficulty", "Unknown")
        platforms[plat] = platforms.get(plat, 0) + 1
        difficulties[diff] = difficulties.get(diff, 0) + 1
        for t in p.get("tags", []):
            tags_freq[t] = tags_freq.get(t, 0) + 1

    print(f"\nTotal problems: {total}")
    print("\nBy platform:")
    for k, v in sorted(platforms.items()):
        print(f"  {k}: {v}")
    print("\nBy difficulty:")
    for k, v in sorted(difficulties.items()):
        print(f"  {k}: {v}")
    print("\nTop 15 tags:")
    for tag, count in sorted(tags_freq.items(), key=lambda x: -x[1])[:15]:
        print(f"  {tag}: {count}")
    print()


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="DSA Search Engine — scrape & search CF/LC problems"
    )
    sub = parser.add_subparsers(dest="cmd")

    # scrape
    sp = sub.add_parser("scrape", help="Scrape problems from platforms")
    sp.add_argument("--cf", action="store_true", help="Only Codeforces")
    sp.add_argument("--lc", action="store_true", help="Only LeetCode")
    sp.add_argument("--statements", action="store_true",
                    help="Also fetch problem statement text")
    sp.add_argument("--max-stmt", type=int, default=100,
                    help="Max statements to fetch (default 100)")
    sp.add_argument("--max-lc", type=int, default=500,
                    help="Max LeetCode problems (default 500)")
    sp.add_argument("--delay", type=float, default=2.0,
                    help="Delay (s) between statement requests (default 2)")

    # search
    srch = sub.add_parser("search", help="Search problems via FTS")
    srch.add_argument("query", help="Search query")
    srch.add_argument("--platform", choices=["Codeforces", "LeetCode"],
                      help="Filter by platform")
    srch.add_argument("--difficulty", choices=["Easy", "Medium", "Hard"],
                      help="Filter by difficulty")
    srch.add_argument("--limit", type=int, default=20, help="Max results")

    # stats
    sub.add_parser("stats", help="Show dataset statistics")

    args = parser.parse_args()

    if args.cmd == "scrape":
        cmd_scrape(args)
    elif args.cmd == "search":
        cmd_search(args)
    elif args.cmd == "stats":
        cmd_stats(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()