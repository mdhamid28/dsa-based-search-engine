"""
TF-IDF Search & Similarity Engine
Builds a TF-IDF matrix over problem titles + tags (+ statement if available).
Supports:
  - keyword search ranked by TF-IDF score
  - similarity search: find N problems most similar to a given problem ID
"""

import json
import pickle
import logging
import numpy as np
from pathlib import Path
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).parent / "data"
INDEX_PATH = DATA_DIR / "tfidf_index.pkl"


def _build_corpus(problems: list[dict]) -> tuple[list[str], list[str]]:
    """
    Build a text corpus from problems.
    Each document = title + tags + (statement snippet if available).
    Returns (ids, documents).
    """
    ids, docs = [], []
    for p in problems:
        title = p.get("title", "")
        tags = " ".join(p.get("tags", []))
        stmt = (p.get("statement") or "")[:500]   # first 500 chars only
        doc = f"{title} {title} {tags} {stmt}"    # title twice = higher weight
        ids.append(p["id"])
        docs.append(doc)
    return ids, docs


def build_tfidf_index(problems: list[dict], save: bool = True) -> dict:
    """
    Build and optionally persist the TF-IDF index.
    Returns index dict with vectorizer, matrix, and ids.
    """
    logger.info(f"Building TF-IDF index over {len(problems)} problems...")
    ids, docs = _build_corpus(problems)

    vectorizer = TfidfVectorizer(
        analyzer="word",
        token_pattern=r"[a-zA-Z0-9\-]+",
        ngram_range=(1, 2),       # unigrams + bigrams
        min_df=2,                 # ignore terms appearing in <2 docs
        max_df=0.95,              # ignore terms in >95% of docs
        sublinear_tf=True,        # log(1+tf) instead of raw tf
    )

    matrix = vectorizer.fit_transform(docs)
    logger.info(f"  Matrix shape: {matrix.shape}")

    index = {
        "ids": ids,
        "id_to_pos": {pid: i for i, pid in enumerate(ids)},
        "vectorizer": vectorizer,
        "matrix": matrix,
    }

    if save:
        DATA_DIR.mkdir(exist_ok=True)
        with open(INDEX_PATH, "wb") as f:
            pickle.dump(index, f)
        logger.info(f"  Index saved to {INDEX_PATH}")

    return index


def load_tfidf_index() -> dict | None:
    if not INDEX_PATH.exists():
        return None
    with open(INDEX_PATH, "rb") as f:
        return pickle.load(f)


def tfidf_search(index: dict, query: str, top_k: int = 20) -> list[tuple[str, float]]:
    """
    Search problems by query string.
    Returns list of (problem_id, score) sorted by relevance.
    """
    vec = index["vectorizer"].transform([query])
    scores = cosine_similarity(vec, index["matrix"]).flatten()
    top_indices = np.argsort(scores)[::-1][:top_k]
    results = []
    for i in top_indices:
        if scores[i] > 0:
            results.append((index["ids"][i], float(scores[i])))
    return results


def similar_problems(index: dict, problem_id: str,
                     top_k: int = 10) -> list[tuple[str, float]]:
    """
    Find top_k problems most similar to a given problem ID.
    Returns list of (problem_id, similarity_score).
    """
    pos = index["id_to_pos"].get(problem_id)
    if pos is None:
        logger.warning(f"Problem ID {problem_id} not found in index.")
        return []

    query_vec = index["matrix"][pos]
    scores = cosine_similarity(query_vec, index["matrix"]).flatten()
    # Exclude the problem itself
    scores[pos] = -1
    top_indices = np.argsort(scores)[::-1][:top_k]
    return [(index["ids"][i], float(scores[i])) for i in top_indices if scores[i] > 0]