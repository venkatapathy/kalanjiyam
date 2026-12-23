"""Local domain glossaries, organised by language pair.

The glossaries live outside the repository in ``GLOSSARY_DIR`` (config/env)::

    GLOSSARY_DIR/index.json                {"version": 1, "glossaries": [...]}
    GLOSSARY_DIR/<src>-<tgt>/<name>.csv    columns: source,target

Each index entry has ``name``, ``display_name``, ``source_language_code``,
``target_language_code``, ``filename`` and ``entries``. A ``target`` cell may hold
alternatives separated by "; ". Every glossary is also offered in the reverse
direction (e.g. an en->hi glossary serves hi->en).

``find_terms`` picks the glossary entries that occur in a text, so translation
engines receive only the handful of terms that matter instead of a whole file.
"""

from __future__ import annotations

import csv
import json
import logging
import os
import re
import threading
from collections import OrderedDict
from typing import Iterable

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_index_cache: dict[str, tuple[float, list[dict]]] = {}
_terms_cache: "OrderedDict[tuple[str, bool], dict]" = OrderedDict()
_TERMS_CACHE_SIZE = 48
_MAX_NGRAM = 6

_TOKEN_RE = re.compile(r"[^\s.,;:!?\"“”‘’'()\[\]{}<>/\\|।॥꯫]+")
_PAREN_RE = re.compile(r"\s*\([^)]*\)")
_WS_RE = re.compile(r"\s+")
# Very common English words that general dictionaries contain but that only add noise.
_STOPWORDS = frozenset(
    "a an the of in on at to for from by with and or but not is are was were be been "
    "it its this that these those as if so do does did has have had i you he she we they "
    "me him her us them my your his our their who what which when where why how all any "
    "can will would shall should may might must no yes".split()
)


def _glossary_dir() -> str:
    try:
        from flask import current_app

        value = current_app.config.get("GLOSSARY_DIR") or ""
    except RuntimeError:  # outside an app context
        value = ""
    return value or os.environ.get("GLOSSARY_DIR", "")


def _load_index(root: str) -> list[dict]:
    path = os.path.join(root, "index.json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return []
    with _lock:
        cached = _index_cache.get(root)
        if cached and cached[0] == mtime:
            return cached[1]
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        entries = data.get("glossaries", data) if isinstance(data, dict) else data
        entries = [e for e in entries if isinstance(e, dict) and e.get("name") and e.get("filename")]
    except (OSError, ValueError) as e:
        logger.error("Could not read glossary index %s: %s", path, e)
        return []
    with _lock:
        _index_cache[root] = (mtime, entries)
        _terms_cache.clear()  # files may have been rebuilt too
    return entries


def list_glossaries(source_lang: str | None = None, target_lang: str | None = None) -> list[dict]:
    """Glossaries available locally, both directions, optionally for one pair."""
    root = _glossary_dir()
    if not root:
        return []
    out = []
    for e in _load_index(root):
        src, tgt = e.get("source_language_code"), e.get("target_language_code")
        common = {
            "name": e["name"],
            "display_name": e.get("display_name") or e["name"].replace("-", " ").title(),
            "filename": e["filename"],
            "entries": e.get("entries"),
            "local": True,
        }
        out.append({**common, "source_language_code": src, "target_language_code": tgt, "reverse": False})
        out.append({**common, "source_language_code": tgt, "target_language_code": src, "reverse": True})
    if source_lang:
        out = [g for g in out if g["source_language_code"] == source_lang]
    if target_lang:
        out = [g for g in out if g["target_language_code"] == target_lang]
    return out


def _norm_key(term: str) -> str:
    term = _PAREN_RE.sub("", term)
    term = _WS_RE.sub(" ", term).strip(" -.,;:").lower()
    return term


def _load_terms(root: str, filename: str, reverse: bool) -> dict[str, tuple[str, str]]:
    """Map normalised source term -> (source as written, target)."""
    key = (os.path.join(root, filename), reverse)
    with _lock:
        if key in _terms_cache:
            _terms_cache.move_to_end(key)
            return _terms_cache[key]
    path = os.path.realpath(os.path.join(root, filename))
    if not path.startswith(os.path.realpath(root) + os.sep):
        logger.warning("Glossary path escapes GLOSSARY_DIR: %s", filename)
        return {}
    terms: dict[str, tuple[str, str]] = {}
    try:
        with open(path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                src, tgt = (row.get("source") or "").strip(), (row.get("target") or "").strip()
                if not src or not tgt:
                    continue
                if reverse:
                    for alt in tgt.split("; "):
                        k = _norm_key(alt)
                        if k and k not in terms:
                            terms[k] = (alt, src.split("; ")[0])
                else:
                    k = _norm_key(src)
                    if k and k not in terms:
                        terms[k] = (src, tgt)
    except OSError as e:
        logger.error("Could not read glossary %s: %s", path, e)
        return {}
    with _lock:
        _terms_cache[key] = terms
        while len(_terms_cache) > _TERMS_CACHE_SIZE:
            _terms_cache.popitem(last=False)
    return terms


def parse_selection(glossary: str | Iterable[str] | None) -> list[str]:
    """'all' / 'a, b' / ['a', 'b'] -> list of names ('all' kept as a marker)."""
    if not glossary:
        return []
    names = glossary.split(",") if isinstance(glossary, str) else list(glossary)
    return [n.strip() for n in names if n and n.strip()]


def split_selection(
    glossary: str | Iterable[str] | None, source_lang: str, target_lang: str
) -> tuple[list[dict], list[str]]:
    """Split a selection into (local glossaries for this pair, names left for the remote service)."""
    names = parse_selection(glossary)
    if not names:
        return [], []
    available = list_glossaries(source_lang, target_lang)
    if "all" in names:
        return available, ["all"]
    by_name = {g["name"]: g for g in available}
    local = [by_name[n] for n in names if n in by_name]
    remote = [n for n in names if n not in by_name]
    return local, remote


def _variants(word: str) -> list[str]:
    out = [word]
    if len(word) > 4 and word.endswith("ies"):
        out.append(word[:-3] + "y")
    if len(word) > 4 and word.endswith("es"):
        out.append(word[:-2])
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        out.append(word[:-1])
    return out


def find_terms(
    text: str,
    source_lang: str,
    target_lang: str,
    glossaries: Iterable[dict] | str | None,
    limit: int = 40,
) -> list[tuple[str, str]]:
    """Glossary (source, target) pairs whose source term occurs in ``text``.

    Longest phrases win and matches don't overlap. When several glossaries are
    selected, the first one that has a term decides its translation.
    ``glossaries`` is a list from ``split_selection``/``list_glossaries`` or a
    selection string such as ``"all"`` or ``"chemistry, physics"``.
    """
    if not text or limit <= 0:
        return []
    if glossaries is None or isinstance(glossaries, str):
        glossaries, _ = split_selection(glossaries, source_lang, target_lang)
    glossaries = list(glossaries)
    root = _glossary_dir()
    if not glossaries or not root:
        return []
    tables = [_load_terms(root, g["filename"], bool(g.get("reverse"))) for g in glossaries]
    tables = [t for t in tables if t]
    if not tables:
        return []

    tokens = [t.lower() for t in _TOKEN_RE.findall(text)]
    found: "OrderedDict[str, tuple[str, str]]" = OrderedDict()
    i = 0
    while i < len(tokens) and len(found) < limit:
        matched = 0
        for n in range(min(_MAX_NGRAM, len(tokens) - i), 0, -1):
            words = tokens[i : i + n]
            if n == 1 and (words[0] in _STOPWORDS or len(words[0]) < 3):
                break
            head = " ".join(words[:-1])
            for last in _variants(words[-1]):
                phrase = f"{head} {last}" if head else last
                hit = next((t[phrase] for t in tables if phrase in t), None)
                if hit:
                    found.setdefault(phrase, hit)
                    matched = n
                    break
            if matched:
                break
        i += matched or 1
    return list(found.values())


def format_terms_for_prompt(terms: list[tuple[str, str]]) -> str:
    """Glossary block for LLM prompts; empty string when there are no terms."""
    if not terms:
        return ""
    lines = "\n".join(f"- {src} → {tgt}" for src, tgt in terms)
    return (
        "Use these glossary translations for the terms below wherever they occur "
        "(when several are given, pick the one that fits the context):\n" + lines
    )
