"""
LeetCode Problem Scraper
Uses LeetCode's public GraphQL API for metadata + problem content.
BeautifulSoup cleans the HTML content field.
"""

import requests
import time
import logging
from bs4 import BeautifulSoup
from typing import Optional
from fake_useragent import UserAgent

logger = logging.getLogger(__name__)

LC_GRAPHQL = "https://leetcode.com/graphql"
LC_BASE = "https://leetcode.com"

ua = UserAgent()

DIFFICULTY_MAP = {"Easy": "Easy", "Medium": "Medium", "Hard": "Hard"}

# GraphQL query: paginated problem list
PROBLEMSET_QUERY = """
query problemsetQuestionList($categorySlug: String, $limit: Int, $skip: Int, $filters: QuestionListFilterInput) {
  problemsetQuestionList: questionList(
    categorySlug: $categorySlug
    limit: $limit
    skip: $skip
    filters: $filters
  ) {
    total: totalNum
    questions: data {
      acRate
      difficulty
      freqBar
      frontendQuestionId: questionFrontendId
      isFavor
      paidOnly: isPaidOnly
      status
      title
      titleSlug
      topicTags {
        name
        id
        slug
      }
      hasSolution
      hasVideoSolution
    }
  }
}
"""

# GraphQL query: single problem content
PROBLEM_DETAIL_QUERY = """
query questionContent($titleSlug: String!) {
  question(titleSlug: $titleSlug) {
    content
    mysqlSchemas
    dataSchemas
  }
}
"""


def get_headers(with_referer: bool = False) -> dict:
    headers = {
        "User-Agent": ua.random,
        "Content-Type": "application/json",
        "Accept": "application/json",
        "x-csrftoken": "dummy",  # Required by LC but not validated for public queries
    }
    if with_referer:
        headers["Referer"] = "https://leetcode.com/problemset/"
    return headers


def fetch_lc_problem_list(limit: int = 50, skip: int = 0) -> dict:
    payload = {
        "query": PROBLEMSET_QUERY,
        "variables": {
            "categorySlug": "",
            "skip": skip,
            "limit": limit,
            "filters": {},
        },
    }
    resp = requests.post(LC_GRAPHQL, json=payload,
                         headers=get_headers(with_referer=True), timeout=30)
    resp.raise_for_status()
    return resp.json()["data"]["problemsetQuestionList"]


def parse_lc_problem(raw: dict) -> dict:
    slug = raw.get("titleSlug", "")
    qid = raw.get("frontendQuestionId", "")
    tags = [t["name"] for t in raw.get("topicTags", [])]
    ac_rate = raw.get("acRate", 0)

    return {
        "id": f"LC-{qid}",
        "platform": "LeetCode",
        "title": raw.get("title", ""),
        "url": f"{LC_BASE}/problems/{slug}/",
        "difficulty": DIFFICULTY_MAP.get(raw.get("difficulty", ""), "Unknown"),
        "rating": None,
        "tags": tags,
        "solved_count": None,
        "ac_rate": round(ac_rate, 1),
        "slug": slug,
        "paid_only": raw.get("paidOnly", False),
        "statement": None,
    }


def fetch_lc_statement(slug: str, delay: float = 1.5) -> Optional[str]:
    """
    Fetch and clean a LeetCode problem's HTML statement via GraphQL.
    """
    time.sleep(delay)
    payload = {
        "query": PROBLEM_DETAIL_QUERY,
        "variables": {"titleSlug": slug},
    }
    try:
        resp = requests.post(LC_GRAPHQL, json=payload,
                             headers=get_headers(with_referer=True), timeout=20)
        if resp.status_code == 429:
            logger.warning("Rate limited by LeetCode. Sleeping 30s...")
            time.sleep(30)
            return None
        resp.raise_for_status()
        data = resp.json()
        html = data.get("data", {}).get("question", {}).get("content") or ""
        if not html:
            return None
        soup = BeautifulSoup(html, "html.parser")
        return soup.get_text(separator="\n", strip=True)
    except Exception as e:
        logger.error(f"Failed to fetch LC statement for {slug}: {e}")
        return None


def scrape_leetcode(max_problems: int = 500,
                    fetch_statements: bool = False,
                    max_statements: int = 100,
                    statement_delay: float = 1.5,
                    batch_size: int = 50,
                    batch_delay: float = 2.0,
                    skip_paid: bool = True) -> list[dict]:
    """
    Full LeetCode scrape pipeline.

    Args:
        max_problems:     Max number of problems to retrieve metadata for.
        fetch_statements: Whether to also fetch full problem statements.
        max_statements:   Max statements to fetch (if fetch_statements=True).
        statement_delay:  Seconds between statement requests.
        batch_size:       Problems per paginated API call.
        batch_delay:      Seconds between paginated API calls.
        skip_paid:        Skip premium/paid-only problems.

    Returns:
        List of normalized problem dicts.
    """
    all_problems = []
    skip = 0
    total = None

    logger.info("Fetching LeetCode problem list via GraphQL...")

    while True:
        if total is not None and skip >= min(total, max_problems):
            break

        current_limit = min(batch_size, max_problems - skip)
        if current_limit <= 0:
            break

        try:
            result = fetch_lc_problem_list(limit=current_limit, skip=skip)
        except Exception as e:
            logger.error(f"LC batch failed at skip={skip}: {e}")
            break

        if total is None:
            total = result.get("total", 0)
            logger.info(f"  Total problems on LeetCode: {total}")

        questions = result.get("questions", [])
        if not questions:
            break

        for raw in questions:
            parsed = parse_lc_problem(raw)
            if skip_paid and parsed["paid_only"]:
                continue
            all_problems.append(parsed)

        logger.info(f"  Fetched {len(all_problems)} problems so far (skip={skip})")
        skip += len(questions)

        if skip < min(total, max_problems):
            time.sleep(batch_delay)

    logger.info(f"  Total LeetCode problems parsed: {len(all_problems)}")

    if fetch_statements:
        logger.info(f"  Fetching up to {max_statements} LeetCode statements...")
        count = 0
        for p in all_problems:
            if count >= max_statements:
                break
            if not p["paid_only"]:
                stmt = fetch_lc_statement(p["slug"], delay=statement_delay)
                p["statement"] = stmt
                count += 1
                logger.info(f"  [{count}/{max_statements}] {p['id']} — {p['title']}")

    return all_problems