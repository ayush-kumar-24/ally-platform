"""Where an avatar's absolute URL comes from, and the repair for the old ones.

founders.avatar_url is written once and served forever -- it is never
re-derived on read -- so an origin that is wrong at upload time is wrong for
the life of that photo. That one-way property is what these protect.
"""

import re
from types import SimpleNamespace

from app.api.v1.profile.routes import _public_base
from app.core.config import settings
from app.core.paths import BACKEND_DIR

MIGRATION = (BACKEND_DIR / "alembic" / "versions"
             / "2026_10_12_1400-f4a1c93e72b8_https_avatar_urls.py")


def _request(base: str):
    return SimpleNamespace(base_url=base)


def test_the_configured_public_origin_wins(monkeypatch):
    """Not inferred from the request. The proxy middleware does not read
    X-Forwarded-Host, so a CDN that rewrites Host without forwarding the
    original would otherwise bake the wrong domain into the row."""
    monkeypatch.setattr(settings, "PUBLIC_API_URL", "https://api.goxlally.ai")
    assert _public_base(_request("http://origin-api.goxlally.ai/")) == "https://api.goxlally.ai"


def test_it_falls_back_to_the_request_when_unset(monkeypatch):
    """Unset is the behaviour that predates this and is correct when the API
    is reached directly -- local dev, and anyone running it without a proxy."""
    monkeypatch.setattr(settings, "PUBLIC_API_URL", "")
    assert _public_base(_request("http://localhost:8000/")) == "http://localhost:8000/"


def test_the_migration_only_rewrites_the_scheme():
    """Scheme only, and only the leading http://. Rewriting any other part of
    a stored URL would point the photo somewhere it is not."""
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "'https://' || substring(avatar_url from 8)" in sql
    assert "where avatar_url like 'http://%'" in sql


def test_the_migration_leaves_developer_databases_alone():
    """A dev row says http://localhost:8000/... which is correct there and has
    no https listener to be rewritten to."""
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "not like 'http://localhost%'" in sql
    assert "not like 'http://127.0.0.1%'" in sql


def test_the_downgrade_does_not_rewrite_anything_back():
    """A blanket https -> http would break every avatar uploaded correctly
    since the proxy-headers fix, not just the ones this repaired."""
    sql = MIGRATION.read_text(encoding="utf-8")
    body = sql.split("def downgrade()", 1)[1]
    assert "update" not in body.lower()
