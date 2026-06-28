"""
Codeforces Problem Scraper
Uses the official Codeforces API (no BeautifulSoup needed for problem list)
Falls back to HTML scraping for problem statement bodies.
"""

import requests
import time
import json
import logging
from bs4 import BeautifulSoup
from typing import Optional
from fake_useragent import UserAgent

logger = logging.getLogger(__name__)

CF_API_BASE = "https://codeforces.com/api"
CF_BASE = "https://codeforces.com"

ua = UserAgent()


def get_headers() -> dict:
    return {
        "User-Agent": ua.random,
        "Accept-Language": "en-US,en;q=0.9",
    }


def fetch_all_cf_problems() -> list[dict]:
    """
    Fetch all Codeforces problems via the official API.
    Returns list of raw problem dicts.
    """
    url = f"{CF_API_BASE}/problemset.problems"
    logger.info("Fetching Codeforces problem list from API...")
    resp = requests.get(url, headers=get_headers(), timeout=30)
    resp.raise_for_status()
    data = resp.json()

    if data["status"] != "OK":
        raise RuntimeError(f"CF API error: {data.get('comment', 'Unknown')}")

    problems = data["result"]["problems"]
    stats = {s["contestId"]: s["solvedCount"]
             for s in data["result"]["problemStatistics"]
             if "contestId" in s}
    logger.info(f"  Retrieved {len(problems)} problems from Codeforces API")
    return problems, stats


def parse_cf_problem(raw: dict, stats: dict) -> dict:
    """
    Normalize a raw CF problem dict into the unified schema.
    """
    contest_id = raw.get("contestId", "")
    index = raw.get("index", "")
    problem_id = f"CF-{contest_id}{index}" if contest_id else f"CF-{index}"

    tags = raw.get("tags", [])
    rating = raw.get("rating")
    solved = stats.get(contest_id, 0)

    # Map CF rating to difficulty label
    if rating is None:
        difficulty = "Unknown"
    elif rating <= 1200:
        difficulty = "Easy"
    elif rating <= 1800:
        difficulty = "Medium"
    else:
        difficulty = "Hard"

    url = f"{CF_BASE}/problemset/problem/{contest_id}/{index}"

    return {
        "id": problem_id,
        "platform": "Codeforces",
        "title": raw.get("name", ""),
        "url": url,
        "difficulty": difficulty,
        "rating": rating,
        "tags": tags,
        "solved_count": solved,
        "contest_id": contest_id,
        "index": index,
        "statement": None,  # fetched separately if needed
    }


def fetch_cf_problem_statement(contest_id: int, index: str,
                               delay: float = 2.0) -> Optional[str]:
    """
    Scrape the problem statement HTML from Codeforces.
    Respects a delay to avoid rate limiting.
    """
    url = f"{CF_BASE}/problemset/problem/{contest_id}/{index}"
    time.sleep(delay)
    try:
        resp = requests.get(url, headers=get_headers(), timeout=20)
        if resp.status_code == 429:
            logger.warning("Rate limited by Codeforces. Sleeping 60s...")
            time.sleep(60)
            return None
        resp.raise_for_status()
    except requests.RequestException as e:
        logger.error(f"Failed to fetch CF {contest_id}{index}: {e}")
        return None

    soup = BeautifulSoup(resp.text, "html.parser")
    statement_div = soup.select_one("div.problem-statement")
    if not statement_div:
        return None

    # Extract just the text content
    for tag in statement_div.select("script, style"):
        tag.decompose()

    return statement_div.get_text(separator="\n", strip=True)


def scrape_codeforces(fetch_statements: bool = False,
                      max_statements: int = 100,
                      statement_delay: float = 2.0) -> list[dict]:
    """
    Full Codeforces scrape pipeline.

    Args:
        fetch_statements: Whether to also scrape problem statement text.
        max_statements:   Max number of statement bodies to fetch (API list is always full).
        statement_delay:  Seconds to wait between statement requests.

    Returns:
        List of normalized problem dicts.
    """
    raw_problems, stats = fetch_all_cf_problems()
    problems = [parse_cf_problem(r, stats) for r in raw_problems]
    logger.info(f"  Parsed {len(problems)} Codeforces problems")

    if fetch_statements:
        logger.info(f"  Fetching up to {max_statements} problem statements...")
        count = 0
        for p in problems:
            if count >= max_statements:
                break
            if p["contest_id"]:
                stmt = fetch_cf_problem_statement(
                    p["contest_id"], p["index"], delay=statement_delay
                )
                p["statement"] = stmt
                count += 1
                logger.info(f"  [{count}/{max_statements}] {p['id']}")

    return problems