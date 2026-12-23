"""Short-lived claims on project slugs that are still being created.

A project row only appears once its upload has been processed, which can take
minutes. Until then a database lookup cannot see it, so a second upload with the
same title would share its storage keys and collide on its pages. A claim covers
that window: the upload view takes it, and the Celery task releases it.

Claims fail open: if Redis is unavailable, uploads proceed without them.
"""

import logging
from collections.abc import Iterable
from contextlib import contextmanager

from flask import g

from kalanjiyam.utils.ocr_cache import get_redis_client

LOG = logging.getLogger(__name__)

#: Backstop for claims whose task died without releasing them.
CLAIM_TTL_SECONDS = 3600


def _key(slug: str) -> str:
    return f"proofing:project_slug_claim:{slug}"


def claim_slug(slug: str) -> bool:
    """Atomically claim `slug`. Return False iff another upload holds it."""
    try:
        client = get_redis_client()
        if client is None:
            return True
        return bool(client.set(_key(slug), "1", nx=True, ex=CLAIM_TTL_SECONDS))
    except Exception:
        LOG.warning("Could not claim project slug %s", slug, exc_info=True)
        return True


def release_slugs(slugs: Iterable[str]) -> None:
    """Release claims on the given slugs, if any."""
    keys = [_key(s) for s in slugs if s]
    if not keys:
        return
    try:
        client = get_redis_client()
        if client is not None:
            client.delete(*keys)
    except Exception:
        LOG.warning("Could not release project slugs", exc_info=True)


def claim_slug_for_request(slug: str) -> bool:
    """Claim `slug`, releasing it at the end of the view unless handed off."""
    claimed = g.setdefault("claimed_project_slugs", [])
    if slug in claimed:
        return True
    if not claim_slug(slug):
        return False
    claimed.append(slug)
    return True


def hand_off_claims() -> None:
    """Leave this request's claims for the queued task to release."""
    g.pop("claimed_project_slugs", None)


@contextmanager
def release_unused_claims():
    """Release claims if a view exits before queueing its task."""
    try:
        yield
    finally:
        release_slugs(g.pop("claimed_project_slugs", []))
