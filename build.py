#!/usr/bin/env python3
"""
Build script for nicsheehan.com

Fetches data from eight sources and writes them into index.html:
  1. site.toml — site metadata, analytics, and data source config
  2. Gravatar profile (via REST API — GRAVATAR_API_KEY env var for full data)
  3. Goodreads "currently reading" and "read" shelves (public profile page + shelf widget — no auth needed)
  4. Letterboxd recently watched films (via RSS — no auth needed)
  5. Instapaper starred/liked articles (via API — OAuth 1.0a)
  6. Last.fm top tracks this month (via REST API — LASTFM_API_KEY env var)
  7. TMDB (via REST API — TMDB_READ_ACCESS_TOKEN env var; for film poster/director data; graceful fallback if unset)
  8. Open Library (via REST API — no auth needed; synopses for Goodreads read-shelf books)

Usage:
    python build.py              # full build
    python build.py auth         # one-time: exchange Instapaper credentials for OAuth tokens
    python build.py favicons     # one-time: generate favicon.png, favicon-192.png and favicon.ico

Setup — site.toml:
    Edit site.toml to set title, description, URL, analytics ID, and data source IDs / feed URLs.
    This file is the single source of truth for all configuration.

Setup — Gravatar:
    Set sources.gravatar.username in site.toml to your Gravatar profile slug.
    Pulls display_name, job_title, company, location, and description.
    Set GRAVATAR_API_KEY env var for links and contact info (unauthenticated gives basic profile only).

Setup — Goodreads:
    Set sources.goodreads.user_id in site.toml (the number in your profile URL,
    goodreads.com/user/show/<user_id>). Goodreads retired shelf RSS in Oct 2026;
    the build reads the public profile page and shelf widget instead.

Setup — Letterboxd:
    Set sources.letterboxd.rss in site.toml.
    Find it at: letterboxd.com → your profile → RSS link

Setup — Instapaper:
    1. Request API credentials at https://www.instapaper.com/main/request_oauth_consumer_token
    2. Set INSTAPAPER_CONSUMER_KEY and INSTAPAPER_CONSUMER_SECRET as env vars
    3. Run:  python build.py auth
       This exchanges your username/password for OAuth tokens (stored in .instapaper_tokens)
       You only need to do this once.
    For CI, set all four INSTAPAPER_* values as environment variables/secrets.

Setup — Last.fm:
    Set sources.lastfm.username in site.toml to your Last.fm username.
    Set LASTFM_API_KEY env var (get one at last.fm/api/account/create).

Setup — TMDB:
    Create a free account at themoviedb.org and get credentials at themoviedb.org/settings/api.
    Set TMDB_READ_ACCESS_TOKEN env var (API Read Access Token, v4).
    Falls back gracefully if unset — film modals show Letterboxd data only.
"""

import base64
from datetime import datetime, timedelta, timezone
from email.utils import parsedate
import hashlib
import hmac
import html
from html.parser import HTMLParser
import json
import os
import re
import sys
import shutil
import time
from typing import Any, Callable, Optional
try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib  # pip install tomli (for Python < 3.11)
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET

# ── Config (from site.toml) ───────────────────────────────────────

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_CONFIG_PATH = os.path.join(_SCRIPT_DIR, "site.toml")

with open(_CONFIG_PATH, "rb") as _f:
    CONFIG = tomllib.load(_f)

SITE_URL = CONFIG["site"]["url"]

GOODREADS_USER_ID = str(CONFIG["sources"]["goodreads"]["user_id"])
GOODREADS_READ_LIMIT = CONFIG["sources"]["goodreads"]["read_limit"]

LETTERBOXD_RSS = CONFIG["sources"]["letterboxd"]["rss"]
LETTERBOXD_LIMIT = CONFIG["sources"]["letterboxd"]["limit"]

GRAVATAR_USERNAME = CONFIG["sources"]["gravatar"]["username"]
GRAVATAR_API_KEY = os.environ.get("GRAVATAR_API_KEY", "")

INSTAPAPER_CONSUMER_KEY = os.environ.get("INSTAPAPER_CONSUMER_KEY", "YOUR_CONSUMER_KEY")
INSTAPAPER_CONSUMER_SECRET = os.environ.get("INSTAPAPER_CONSUMER_SECRET", "YOUR_CONSUMER_SECRET")
INSTAPAPER_TOKEN_FILE = ".instapaper_tokens"
INSTAPAPER_LIMIT = CONFIG["sources"]["instapaper"]["limit"]
LASTFM_USERNAME = CONFIG["sources"]["lastfm"]["username"]
LASTFM_API_KEY = os.environ.get("LASTFM_API_KEY", "")
LASTFM_LIMIT = CONFIG["sources"]["lastfm"]["limit"]

TMDB_TOKEN = os.environ.get("TMDB_READ_ACCESS_TOKEN", "")  # v4 API Read Access Token (sent as a Bearer token)
TMDB_API = "https://api.themoviedb.org/3"
TMDB_IMG = "https://image.tmdb.org/t/p/w300"

INDEX_PATH = "index.html"
OG_HASH_PATH = ".og-image-hash"

# ── Paths (absolute, so the build works from any working directory) ──
TEMPLATE_PATH = os.path.join(_SCRIPT_DIR, "templates", "index.html")
STATIC_DIR = os.path.join(_SCRIPT_DIR, "static")     # copied verbatim into SITE_DIR
SITE_DIR = os.path.join(_SCRIPT_DIR, "_site")        # build output; gitignored, deployed by CI
STYLE_PATH = os.path.join(_SCRIPT_DIR, "style.css")  # inlined into the page
ASSETS_DIR = os.path.join(_SCRIPT_DIR, "assets")     # fonts for Pillow; not deployed
FEED_STATUS_PATH = os.path.join(_SCRIPT_DIR, "feed-status.json")
FAVICON_ICO_PATH = os.path.join(STATIC_DIR, "favicon.ico")
FAVICON_PNG_PATH = os.path.join(STATIC_DIR, "favicon.png")
FAVICON_192_PATH = os.path.join(STATIC_DIR, "favicon-192.png")

# Every <!-- tag:start --> / <!-- tag:end --> pair in the template, each filled by the build.
MARKERS = (
    "meta", "style", "gravatar-avatar", "gravatar-name", "gravatar-tagline",
    "gravatar-links", "gravatar-bio", "goodreads-now", "goodreads-read", "music",
    "letterboxd", "instapaper", "updated", "jsonld", "analytics",
)
PLACEHOLDER = "<!-- build -->"  # the one line a marker block holds in the template


# ══════════════════════════════════════════════════════════════════
#  Goodreads (public pages)
# ══════════════════════════════════════════════════════════════════
#
#  Goodreads retired shelf RSS (/review/list_rss/…) for every user around
#  2026-10-28, and shelf pages now require sign-in. Three public pages are
#  still served without a login:
#    • /user/show/{id}             profile — "Currently Reading" section
#    • /review/custom_widget/{id}  embeddable widget — read shelf, newest first
#  Synopses come from Open Library (see below). Full-size covers come from
#  stripping the size suffix off the widget's cover URL.
#  Lost vs. RSS: finished date and the user's own review text (both private now).

GOODREADS_BASE = "https://www.goodreads.com"
_GOODREADS_UA = "Mozilla/5.0 (compatible; nicsheehan.com build)"
_GOODREADS_COVER_ID = re.compile(r"/(\d+)(?:\.[^/]*)?\.(?:jpg|png)$")
_GOODREADS_SIZE_SUFFIX = re.compile(r"\._[A-Z]{2}\d+_(?=\.(?:jpg|png)$)")
_GOODREADS_DESCRIPTION_LIMIT = 400


def _goodreads_get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": _GOODREADS_UA})
    with urllib.request.urlopen(req, timeout=15) as resp:
        # Goodreads' bot challenge answers 202 with an empty body — treat as failure
        if resp.status != 200:
            raise ValueError(f"HTTP {resp.status} (likely a bot challenge)")
        return resp.read().decode("utf-8", errors="replace")


def _goodreads_book(title: str, author: str, cover: str, book_id: str, rating: int = 0) -> dict:
    """Build the dict shape that build_book_html() / build_now_reading_html() expect."""
    return {
        "title": title, "author": author or "Unknown", "rating": rating,
        "cover": cover, "large_cover": _GOODREADS_SIZE_SUFFIX.sub("", cover),
        "description": "",
        "book_id": book_id,
        "url": f"{GOODREADS_BASE}/book/show/{book_id}" if book_id else "",
    }


class _ProfileCurrentlyReadingParser(HTMLParser):
    """Collect books inside <div id="currentlyReadingReviews"> on a profile page.

    Each book is an <div class="Updates"> holding a cover <img>, an
    <a class="bookTitle" href="/book/show/{id}.Slug"> and an <a class="authorName">.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.books: list[dict] = []
        self._depth = 0          # div nesting depth inside the section (0 = outside)
        self._capture = None     # "title" | "author" while inside that <a>
        self._cur = None         # book dict being filled

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "div":
            if self._depth:
                self._depth += 1
                if "Updates" in classes:
                    self._cur = {"title": "", "author": "", "cover": "", "book_id": ""}
                    self.books.append(self._cur)
            elif a.get("id") == "currentlyReadingReviews":
                self._depth = 1
        elif self._depth and self._cur is not None:
            if tag == "img" and not self._cur["cover"]:
                self._cur["cover"] = a.get("src", "")
            elif tag == "a" and "bookTitle" in classes:
                m = re.match(r"/book/show/(\d+)", a.get("href", ""))
                self._cur["book_id"] = m.group(1) if m else ""
                self._capture = "title"
            elif tag == "a" and "authorName" in classes:
                self._capture = "author"

    def handle_endtag(self, tag):
        if tag == "a":
            self._capture = None
        elif tag == "div" and self._depth:
            self._depth -= 1

    def handle_data(self, data):
        if self._capture and self._cur is not None:
            self._cur[self._capture] += data


def parse_goodreads_profile(page: str) -> list[dict]:
    """Return currently-reading books from a Goodreads profile page (may be empty)."""
    p = _ProfileCurrentlyReadingParser()
    p.feed(page)
    return [
        _goodreads_book(b["title"].strip(), b["author"].strip(), b["cover"], b["book_id"])
        for b in p.books if b["title"].strip()
    ]


class _WidgetParser(HTMLParser):
    """Collect books from the custom_widget markup.

    Each book is a <div class="gr_custom_each_container_"> holding a cover <img>,
    star <img>s (src ending "_active.png" for filled stars), and title/author <a>s
    inside <div class="gr_custom_title_"> / <div class="gr_custom_author_">.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.books: list[dict] = []
        self._section = None     # which gr_custom_* div we're inside
        self._in_link = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag == "div":
            if "gr_custom_each_container_" in cls:
                self.books.append({"title": "", "author": "", "cover": "", "rating": 0})
                self._section = None
            elif cls.startswith("gr_custom_") and self.books:
                self._section = cls.strip()
        elif not self.books:
            return
        elif tag == "img":
            src = a.get("src", "")
            if self._section == "gr_custom_book_container_":
                self.books[-1]["cover"] = src
            elif self._section == "gr_custom_rating_" and src.endswith("_active.png"):
                self.books[-1]["rating"] += 1
        elif tag == "a":
            self._in_link = True

    def handle_endtag(self, tag):
        if tag == "a":
            self._in_link = False
        elif tag == "div":
            self._section = None

    def handle_data(self, data):
        if not (self._in_link and self.books):
            return
        if self._section == "gr_custom_title_":
            self.books[-1]["title"] += data
        elif self._section == "gr_custom_author_":
            self.books[-1]["author"] += data


def parse_goodreads_widget(js: str, limit: int = 0) -> list[dict]:
    """Return read-shelf books from the custom_widget JS response.

    Raises ValueError if the response doesn't look like a widget at all, so a
    format change surfaces as a fetch failure instead of an empty panel.
    """
    m = re.search(r"var widget_code = '(.*?)';?\s*\n", js, re.S)
    if not m:
        raise ValueError("Goodreads widget response has no widget_code")
    # Undo JS string escaping (\" \/ \n \')
    markup = re.sub(r"\\(.)", lambda e: "\n" if e.group(1) == "n" else e.group(1), m.group(1))
    p = _WidgetParser()
    p.feed(markup)
    books = []
    for b in p.books:
        title = b["title"].strip()
        if not title:
            continue
        cid = _GOODREADS_COVER_ID.search(b["cover"])
        books.append(_goodreads_book(title, b["author"].strip(), b["cover"],
                                     cid.group(1) if cid else "", min(b["rating"], 5)))
        if limit and len(books) >= limit:
            break
    return books


def fetch_goodreads_currently_reading(user_id: str) -> list[dict]:
    page = _goodreads_get(f"{GOODREADS_BASE}/user/show/{user_id}")
    if f"/user/show/{user_id}" not in page:
        raise ValueError("response doesn't look like the Goodreads profile page")
    return parse_goodreads_profile(page)


def fetch_goodreads_read(user_id: str, limit: int) -> list[dict]:
    params = urllib.parse.urlencode({
        "shelf": "read", "sort": "date_read", "order": "d", "num_books": limit,
        "show_cover": 1, "show_rating": 1, "show_author": 1, "show_title": 1,
        "cover_size": "medium",
    })
    return parse_goodreads_widget(
        _goodreads_get(f"{GOODREADS_BASE}/review/custom_widget/{user_id}?{params}"), limit
    )


# ── Open Library (synopses for Goodreads books) ──
#  Goodreads book pages sit behind an AWS WAF bot challenge (HTTP 202, empty body)
#  so synopses come from Open Library instead: free, no key, build-time only.

OPENLIBRARY_BASE = "https://openlibrary.org"
_OPENLIBRARY_UA = "nicsheehan.com build (+https://www.nicsheehan.com)"


def _openlibrary_get_json(path: str) -> dict:
    req = urllib.request.Request(f"{OPENLIBRARY_BASE}{path}", headers={"User-Agent": _OPENLIBRARY_UA})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_openlibrary_search(data: dict) -> str:
    """Return the first work key (e.g. "/works/OL1974546W") from search.json, or ""."""
    docs = data.get("docs") or []
    key = docs[0].get("key", "") if docs and isinstance(docs[0], dict) else ""
    return key if key.startswith("/works/") else ""


def parse_openlibrary_work(data: dict) -> str:
    """Return a work's description as plain text, capped for the modal ("" if none).

    Open Library stores description as either a string or {"type": ..., "value": str}.
    """
    desc = data.get("description") or ""
    if isinstance(desc, dict):
        desc = desc.get("value") or ""
    if not isinstance(desc, str):
        return ""
    text = _strip_html(re.sub(r"<br\s*/?>", " ", desc, flags=re.I))
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > _GOODREADS_DESCRIPTION_LIMIT:
        text = text[:_GOODREADS_DESCRIPTION_LIMIT - 3] + "…"
    return text


def fetch_openlibrary_description(title: str, author: str) -> str:
    q = urllib.parse.urlencode({"title": title, "author": author, "limit": 1, "fields": "key"})
    key = parse_openlibrary_search(_openlibrary_get_json(f"/search.json?{q}"))
    return parse_openlibrary_work(_openlibrary_get_json(f"{key}.json")) if key else ""


def enrich_goodreads_books(books: list[dict], feeds: "FeedStatus") -> None:
    """Add an Open Library synopsis to each book that still lacks one (in place).

    Records status "openlibrary": failed only when every lookup raised.
    """
    todo = [b for b in books if not b.get("description")]
    errors = []
    for book in todo:
        try:
            book["description"] = fetch_openlibrary_description(book["title"], book["author"])
        except Exception as e:
            errors.append(e)
            print(f"  ⚠  Open Library synopsis for “{book['title']}” failed: {e}")
    _record_enrichment(feeds, "openlibrary", len(todo), errors)


def _record_enrichment(feeds: "FeedStatus", name: str, attempted: int, errors: list) -> None:
    """ok if at least one lookup completed; failed if every one raised; nothing if none ran."""
    if not attempted:
        return
    if len(errors) == attempted:
        feeds.failed(name, errors[-1])
    else:
        feeds.ok(name)


def build_book_html(books: list[dict]) -> str:
    """Turn a list of books into panel-row divs."""
    if not books:
        return '                <div class="panel-row"><div class="row-content">Nothing at the moment — check back soon.</div></div>'
    lines = []
    for i, book in enumerate(books):
        t = html.escape(book["title"])
        a = html.escape(book["author"])
        rating = book.get("rating", 0)
        idx = f"{i + 1:02d}"

        # Data attrs for modal
        dt = html.escape(book["title"], quote=True)
        da = html.escape(book["author"], quote=True)
        data = (
            f' role="button" tabindex="0"'
            f' data-modal-type="book"'
            f' data-title="{dt}"'
            f' data-author="{da}"'
        )
        if rating:
            data += f' data-stars="{"★" * rating}"'
        cover_src = book.get("large_cover") or book.get("cover", "")
        if cover_src:
            data += f' data-cover="{html.escape(cover_src, quote=True)}"'
        if book.get("description"):
            data += f' data-description="{html.escape(book["description"], quote=True)}"'
        if book.get("url"):
            data += f' data-url="{html.escape(book["url"], quote=True)}"'

        if rating:
            aria = f' role="img" aria-label="Rated {rating} out of 5"'
            stars_html = f'\n                  <span class="row-meta book-stars"{aria}>{"★" * rating}</span>'
        else:
            stars_html = ""
        lines.append(
            f'                <div class="panel-row"{data}>\n'
            f'                  <span class="row-index">{idx}</span>\n'
            f'                  <div class="row-content">\n'
            f'                    <div class="book-title">{t}</div>\n'
            f'                    <div class="book-author">{a}</div>\n'
            f'                  </div>{stars_html}\n'
            f'                </div>'
        )
    return "\n".join(lines)


def build_now_reading_html(books: list[dict]) -> str:
    """Generate status strip HTML for currently-reading shelf.

    0 books  → placeholder comment (section invisible)
    1 book   → "<a class="status-strip-title">Title</a> <span class="status-strip-name">Author</span>"
    2+ books → "<a class="status-strip-title">Title 1</a>, ..." (titles only)
    """
    if not books:
        return "            <!-- no books currently reading -->"

    def _title_link(b: dict) -> str:
        t = html.escape(b["title"])
        u = html.escape(b.get("url", ""), quote=True)
        if u:
            return f'<a class="status-strip-title" href="{u}" target="_blank" rel="noopener noreferrer">{t}</a>'
        return f'<span class="status-strip-title">{t}</span>'

    if len(books) == 1:
        a = html.escape(books[0]["author"])
        text = f'{_title_link(books[0])} <span class="status-strip-name">{a}</span>'
    else:
        text = ", ".join(_title_link(b) for b in books)
    return (
        '            <div class="status-strip">\n'
        '              <span class="status-strip-label">Now reading</span>\n'
        '              <span class="status-strip-sep">›</span>\n'
        f'              <span class="status-strip-text">{text}</span>\n'
        '            </div>'
    )


# ══════════════════════════════════════════════════════════════════
#  Letterboxd (RSS)
# ══════════════════════════════════════════════════════════════════

LETTERBOXD_NS = {"letterboxd": "https://letterboxd.com"}


def fetch_letterboxd(rss_url: str, limit: int) -> list[dict]:
    """Return a list of {title, year, rating, url, watched} dicts from the RSS feed."""
    req = urllib.request.Request(rss_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        tree = ET.parse(resp)

    films = []
    for item in tree.findall(".//item"):
        # Skip non-film entries (e.g. list updates)
        film_title = item.find("letterboxd:filmTitle", LETTERBOXD_NS)
        if film_title is None or film_title.text is None:
            continue

        title = film_title.text.strip()

        year_el = item.find("letterboxd:filmYear", LETTERBOXD_NS)
        year = year_el.text.strip() if year_el is not None and year_el.text else ""

        rating_el = item.find("letterboxd:memberRating", LETTERBOXD_NS)
        rating = float(rating_el.text) if rating_el is not None and rating_el.text else None

        link_el = item.find("link")
        url = _safe_url(link_el.text.strip()) if link_el is not None and link_el.text else ""

        # Watched date from pubDate (RFC 2822)
        watched = ""
        pub_el = item.find("pubDate")
        if pub_el is not None and pub_el.text:
            parsed = parsedate(pub_el.text.strip())
            if parsed:
                try:
                    watched = datetime(parsed[0], parsed[1], parsed[2]).strftime("Watched %B %Y")
                except Exception:
                    pass

        films.append({"title": title, "year": year, "rating": rating, "url": url, "watched": watched})

        if len(films) >= limit:
            break

    return films


def _safe_url(url: str) -> str:
    """Return url unchanged if its scheme is http or https, otherwise "" (blocks javascript:, data:, etc.)."""
    if urllib.parse.urlparse(url or "").scheme in ("http", "https"):
        return url
    return ""


def _strip_html(text: str) -> str:
    """Strip HTML tags and decode entities from a string."""
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).strip()


def _star_rating(rating: float) -> str:
    """Convert a numeric rating (0.5–5.0) to star characters."""
    if rating is None:
        return ""
    full = int(rating)
    half = rating % 1 >= 0.5
    return "★" * full + ("½" if half else "")


def fetch_tmdb_data(title: str, year: str, api_key: str) -> dict:
    """Fetch poster, director, and synopsis from TMDB. Returns {} on failure or missing key."""
    if not api_key:
        return {}
    params = urllib.parse.urlencode({"query": title, "year": year})
    req = urllib.request.Request(
        f"{TMDB_API}/search/movie?{params}",
        headers={"Authorization": f"Bearer {api_key}", "User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode())
    results = data.get("results", [])
    if not results:
        return {}
    movie = results[0]
    movie_id = movie.get("id")
    poster_path = movie.get("poster_path", "")
    overview = movie.get("overview", "")
    if len(overview) > 400:
        overview = overview[:397] + "…"

    director = ""
    if movie_id:
        req2 = urllib.request.Request(
            f"{TMDB_API}/movie/{movie_id}/credits",
            headers={"Authorization": f"Bearer {api_key}", "User-Agent": "Mozilla/5.0"},
        )
        with urllib.request.urlopen(req2, timeout=10) as resp2:
            credits = json.loads(resp2.read().decode())
        for crew_member in credits.get("crew", []):
            if crew_member.get("job") == "Director":
                director = crew_member.get("name", "")
                break

    return {
        "poster": f"{TMDB_IMG}{poster_path}" if poster_path else "",
        "director": director,
        "synopsis": overview,
    }


TMDB_FIELDS = ("poster", "director", "synopsis")


def enrich_films_with_tmdb(films: list[dict], api_key: str, feeds: "FeedStatus") -> list[dict]:
    """Add poster/director/synopsis via TMDB to films that have none of them yet (in place).

    Records status "tmdb": skipped without a token, failed only when every lookup raised.
    """
    if not api_key:
        print("  ⚠  TMDB_READ_ACCESS_TOKEN not set — film modals keep last-good or Letterboxd data only.")
        feeds.skipped("tmdb", "TMDB_READ_ACCESS_TOKEN not set")
        return films
    todo = [f for f in films if not any(f.get(k) for k in TMDB_FIELDS)]
    errors = []
    for film in todo:
        try:
            tmdb = fetch_tmdb_data(film["title"], film.get("year", ""), api_key)
            film.update(tmdb)
            if tmdb.get("director"):
                print(f"    TMDB: {film['title']} → dir. {tmdb['director']}")
        except Exception as e:
            errors.append(e)
            print(f"  ⚠  TMDB lookup failed for {film['title']!r}: {e}")
    _record_enrichment(feeds, "tmdb", len(todo), errors)
    return films


def build_film_html(films: list[dict]) -> str:
    """Turn a list of films into panel-row divs."""
    if not films:
        return '                <div class="panel-row"><div class="row-content">Nothing at the moment — check back soon.</div></div>'
    lines = []
    for i, film in enumerate(films):
        t = html.escape(film["title"])
        y = html.escape(film["year"]) if film.get("year") else ""
        stars = _star_rating(film["rating"])
        idx = f"{i + 1:02d}"

        # Data attrs for modal
        dt = html.escape(film["title"], quote=True)
        data = (
            f' role="button" tabindex="0"'
            f' data-modal-type="film"'
            f' data-title="{dt}"'
        )
        if film.get("year"):
            data += f' data-year="{html.escape(film["year"], quote=True)}"'
        if stars:
            data += f' data-stars="{html.escape(stars, quote=True)}"'
        if film.get("url"):
            data += f' data-url="{html.escape(film["url"], quote=True)}"'
        if film.get("poster"):
            data += f' data-poster="{html.escape(film["poster"], quote=True)}"'
        if film.get("director"):
            data += f' data-director="{html.escape(film["director"], quote=True)}"'
        if film.get("synopsis"):
            data += f' data-synopsis="{html.escape(film["synopsis"], quote=True)}"'
        if film.get("watched"):
            data += f' data-watched="{html.escape(film["watched"], quote=True)}"'

        if stars:
            aria = f' role="img" aria-label="Rated {film["rating"]} out of 5"'
            stars_html = f'\n                  <span class="row-meta film-stars"{aria}>{stars}</span>'
        else:
            stars_html = ""
        lines.append(
            f'                <div class="panel-row"{data}>\n'
            f'                  <span class="row-index">{idx}</span>\n'
            f'                  <div class="row-content">\n'
            f'                    <div class="film-title">{t}</div>\n'
            f'                    <div class="film-year">{y}</div>\n'
            f'                  </div>{stars_html}\n'
            f'                </div>'
        )
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════
#  Gravatar (REST API)
# ══════════════════════════════════════════════════════════════════

def fetch_gravatar(username: str, api_key: str = "") -> dict:
    """Fetch profile data from Gravatar API."""
    url = f"https://api.gravatar.com/v3/profiles/{username}"
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())


def build_gravatar_tagline(profile: dict) -> str:
    """Build a tagline from job_title, company, and location."""
    parts = []
    if profile.get("job_title"):
        title = profile["job_title"]
        if profile.get("company"):
            title += f' at {profile["company"]}'
        parts.append(title)
    if profile.get("location"):
        parts.append(profile["location"])
    return " · ".join(parts) if parts else ""


def _norm_url(url: str) -> str:
    """Normalise a URL for deduplication by stripping trailing slashes."""
    return url.rstrip("/")


def build_jsonld(profile: dict, site_url: str) -> str:
    """Build a JSON-LD Person schema from Gravatar profile data."""
    data = {
        "@context": "https://schema.org",
        "@type": "Person",
        "name": profile.get("display_name", ""),
        "url": site_url,
    }
    if profile.get("job_title"):
        data["jobTitle"] = profile["job_title"]
    if profile.get("company"):
        data["worksFor"] = {"@type": "Organization", "name": profile["company"]}
    if profile.get("location"):
        data["homeLocation"] = {"@type": "Place", "name": profile["location"]}
    if profile.get("description"):
        data["description"] = profile["description"]
    if profile.get("avatar_url"):
        data["image"] = profile["avatar_url"]
    seen: set[str] = set()
    same_as: list[str] = []

    def _add(url: str) -> None:
        key = _norm_url(url)
        if key not in seen:
            seen.add(key)
            same_as.append(url)

    _add(profile["profile_url"])
    for link in profile.get("links", []):
        if link.get("url"):
            _add(link["url"])
    for acct in profile.get("verified_accounts", []):
        if acct.get("url"):
            _add(acct["url"])
    data["sameAs"] = same_as
    return json.dumps(data, indent=2)


def generate_og_image(profile: dict, output_path: str):
    """Generate a 1200x630 OG image with avatar, name, and tagline."""
    try:
        from PIL import Image, ImageDraw, ImageFont
        import io
    except ImportError:
        print("  ⚠  Pillow not installed — skipping OG image generation.")
        return False

    WIDTH, HEIGHT = 1200, 630
    BG_COLOR = (5, 10, 20)            # #050a14
    TEXT_PRIMARY = (226, 232, 240)    # #e2e8f0
    TEXT_SECONDARY = (100, 116, 139)  # #64748b
    ACCENT = (59, 130, 246)           # #3b82f6

    img = Image.new("RGB", (WIDTH, HEIGHT), BG_COLOR)
    draw = ImageDraw.Draw(img)

    # Borders — 2px top, 4px left (panel accent)
    draw.rectangle([(0, 0), (WIDTH, 1)], fill=ACCENT)
    draw.rectangle([(0, 0), (3, HEIGHT)], fill=ACCENT)

    # Load fonts — assets/ first, fall back to system mono
    def load_font(size, bold=False):
        weight = "Bold" if bold else "Regular"
        asset = os.path.join(ASSETS_DIR, f"JetBrainsMono-{weight}.ttf")
        fallbacks = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf" if bold
            else "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            "/System/Library/Fonts/Courier.ttc",
        ]
        if os.path.exists(asset):
            try:
                return ImageFont.truetype(asset, size)
            except (OSError, IOError):
                pass
        for p in fallbacks:
            try:
                return ImageFont.truetype(p, size)
            except (OSError, IOError):
                continue
        return ImageFont.load_default()

    font_name = load_font(54, bold=True)
    font_tagline = load_font(24)
    font_url = load_font(20)

    # Download and composite avatar
    avatar_url = profile.get("avatar_url", "")
    avatar_size = 180
    avatar_x, avatar_y = 100, (HEIGHT - avatar_size) // 2

    if avatar_url:
        try:
            req = urllib.request.Request(f"{avatar_url}?s=400",
                                         headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                avatar_data = resp.read()
            avatar = Image.open(io.BytesIO(avatar_data)).resize(
                (avatar_size, avatar_size), Image.LANCZOS
            )
            # Circular mask
            mask = Image.new("L", (avatar_size, avatar_size), 0)
            mask_draw = ImageDraw.Draw(mask)
            mask_draw.ellipse((0, 0, avatar_size, avatar_size), fill=255)
            # Blue ring
            ring_pad = 4
            ring_r = avatar_size // 2 + ring_pad
            cx = avatar_x + avatar_size // 2
            cy = avatar_y + avatar_size // 2
            draw.ellipse(
                (cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
                outline=ACCENT, width=3,
            )
            img.paste(avatar, (avatar_x, avatar_y), mask)
        except Exception as e:
            print(f"  ⚠  Could not download avatar: {e}")

    # Name and tagline
    text_x = avatar_x + avatar_size + 60
    name = profile.get("display_name", "")
    tagline = build_gravatar_tagline(profile)

    name_y = HEIGHT // 2 - 45
    draw.text((text_x, name_y), name, fill=TEXT_PRIMARY, font=font_name)

    if tagline:
        draw.text((text_x, name_y + 72), tagline, fill=TEXT_SECONDARY, font=font_tagline)

    # URL label — bottom right
    url_text = "nicsheehan.com"
    bbox = draw.textbbox((0, 0), url_text, font=font_url)
    url_w = bbox[2] - bbox[0]
    draw.text((WIDTH - url_w - 60, HEIGHT - 56), url_text, fill=ACCENT, font=font_url)

    img.save(output_path, "PNG", optimize=True)
    return True


def _og_fingerprint(name: str, tagline: str, avatar_url: str) -> str:
    """Compute SHA-256 fingerprint of OG image inputs."""
    content = f"{name}|{tagline}|{avatar_url}"
    return hashlib.sha256(content.encode()).hexdigest()


def _og_inputs_changed(name: str, tagline: str, avatar_url: str, hash_path: str) -> bool:
    """Return True if OG image inputs differ from the stored hash."""
    new_hash = _og_fingerprint(name, tagline, avatar_url)
    try:
        with open(hash_path, "r") as f:
            old_hash = f.read().strip()
    except FileNotFoundError:
        return True
    return new_hash != old_hash


def _save_og_hash(name: str, tagline: str, avatar_url: str, hash_path: str) -> None:
    """Write current OG fingerprint to disk."""
    with open(hash_path, "w") as f:
        f.write(_og_fingerprint(name, tagline, avatar_url))


_NAV_EXCLUDED_DOMAINS = frozenset({"goodreads.com", "letterboxd.com"})


def build_gravatar_links_html(profile: dict, email: str = "") -> str:
    """Build nav link buttons from Gravatar links + optional email.
    Excludes Goodreads and Letterboxd — they have contextual panel footer links instead.
    """
    links = profile.get("links", [])
    lines = []
    for link in links:
        url = _safe_url(link.get("url", ""))
        if not url:
            continue
        domain = urllib.parse.urlparse(url).hostname or ""
        domain = domain.removeprefix("www.")
        if domain in _NAV_EXCLUDED_DOMAINS:
            continue
        label = html.escape(link["label"])
        url_esc = html.escape(url)
        lines.append(
            f'                <a href="{url_esc}" class="system-nav-link" target="_blank" rel="noopener noreferrer">{label}</a>'
        )
    if email:
        lines.append(
            f'                <a href="mailto:{html.escape(email)}" class="system-nav-link">Email</a>'
        )
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════
#  Instapaper (OAuth 1.0a / xAuth)
# ══════════════════════════════════════════════════════════════════

INSTAPAPER_API = "https://www.instapaper.com"


def _oauth_sign(method: str, url: str, params: dict,
                consumer_secret: str, token_secret: str = "") -> str:
    """Generate an OAuth 1.0a HMAC-SHA1 signature."""
    sorted_params = urllib.parse.urlencode(sorted(params.items()))
    base_string = "&".join([
        method.upper(),
        urllib.parse.quote(url, safe=""),
        urllib.parse.quote(sorted_params, safe=""),
    ])
    signing_key = f"{urllib.parse.quote(consumer_secret, safe='')}&{urllib.parse.quote(token_secret, safe='')}"
    sig = hmac.new(signing_key.encode(), base_string.encode(), hashlib.sha1)
    return base64.b64encode(sig.digest()).decode()


def _oauth_headers(url: str, consumer_key: str, consumer_secret: str,
                   token: str = "", token_secret: str = "",
                   extra_params: dict = None) -> dict:
    """Build an Authorization header for an OAuth 1.0a request."""
    oauth_params = {
        "oauth_consumer_key": consumer_key,
        "oauth_nonce": uuid.uuid4().hex,
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(int(time.time())),
        "oauth_version": "1.0",
    }
    if token:
        oauth_params["oauth_token"] = token

    all_params = {**oauth_params, **(extra_params or {})}
    signature = _oauth_sign("POST", url, all_params, consumer_secret, token_secret)
    oauth_params["oauth_signature"] = signature

    auth_str = ", ".join(
        f'{urllib.parse.quote(k, safe="")}="{urllib.parse.quote(v, safe="")}"'
        for k, v in sorted(oauth_params.items())
    )
    return {"Authorization": f"OAuth {auth_str}"}


def instapaper_auth(username: str, password: str) -> dict:
    """Exchange username/password for OAuth tokens via xAuth."""
    url = f"{INSTAPAPER_API}/api/1.1/oauth/access_token"
    body_params = {
        "x_auth_username": username,
        "x_auth_password": password,
        "x_auth_mode": "client_auth",
    }
    headers = _oauth_headers(
        url, INSTAPAPER_CONSUMER_KEY, INSTAPAPER_CONSUMER_SECRET,
        extra_params=body_params,
    )
    body = urllib.parse.urlencode(body_params).encode()
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        result = urllib.parse.parse_qs(resp.read().decode())

    tokens = {
        "oauth_token": result["oauth_token"][0],
        "oauth_token_secret": result["oauth_token_secret"][0],
    }
    return tokens


def save_tokens(tokens: dict):
    """Save OAuth tokens to a local file."""
    with open(INSTAPAPER_TOKEN_FILE, "w") as f:
        json.dump(tokens, f)
    print(f"  Tokens saved to {INSTAPAPER_TOKEN_FILE}")


def load_tokens() -> dict:
    """Load OAuth tokens from env vars (CI) or local file."""
    env_token = os.environ.get("INSTAPAPER_OAUTH_TOKEN")
    env_secret = os.environ.get("INSTAPAPER_OAUTH_TOKEN_SECRET")
    if env_token and env_secret:
        return {"oauth_token": env_token, "oauth_token_secret": env_secret}
    if not os.path.exists(INSTAPAPER_TOKEN_FILE):
        return None
    with open(INSTAPAPER_TOKEN_FILE, "r") as f:
        return json.load(f)

_TRACKING_PARAMS = frozenset({
    "utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "utm_id",
    "fbclid", "gclid", "mc_cid", "mc_eid",
})


def _strip_tracking_params(url: str) -> str:
    """Remove common URL tracking parameters from a URL."""
    parsed = urllib.parse.urlparse(url)
    if not parsed.scheme:
        return url
    qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    clean_qs = {k: v for k, v in qs.items() if k.lower() not in _TRACKING_PARAMS}
    clean_query = urllib.parse.urlencode(clean_qs, doseq=True)
    return urllib.parse.urlunparse(parsed._replace(query=clean_query))



def fetch_instapaper_starred(tokens: dict) -> list[dict]:
    """Fetch starred bookmarks from Instapaper. Returns list of {title, url, description} dicts."""
    url = f"{INSTAPAPER_API}/api/1.1/bookmarks/list"
    body_params = {
        "folder_id": "starred",
        "limit": str(INSTAPAPER_LIMIT),
    }
    headers = _oauth_headers(
        url, INSTAPAPER_CONSUMER_KEY, INSTAPAPER_CONSUMER_SECRET,
        token=tokens["oauth_token"], token_secret=tokens["oauth_token_secret"],
        extra_params=body_params,
    )
    body = urllib.parse.urlencode(body_params).encode()
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode())

    bookmarks = data.get("bookmarks", data) if isinstance(data, dict) else data
    articles = []
    for item in bookmarks:
        if not isinstance(item, dict) or item.get("type") != "bookmark":
            continue
        articles.append({
            "title": item.get("title", "Untitled"),
            "url": _safe_url(_strip_tracking_params(item.get("url", ""))),
            "description": item.get("description", ""),
        })
    return articles


def build_article_html(articles: list[dict]) -> str:
    """Turn a list of articles into panel-row divs (modal-triggered, no direct links)."""
    if not articles:
        return '                <div class="panel-row"><div class="row-content">Nothing yet — check back soon.</div></div>'
    lines = []
    for i, article in enumerate(articles):
        t = html.escape(article["title"])
        u = html.escape(article["url"], quote=True)
        domain = urllib.parse.urlparse(article["url"]).hostname or ""
        domain = domain.removeprefix("www.")
        source_html = f'\n                    <div class="article-source">{html.escape(domain)}</div>' if domain else ""
        idx = f"{i + 1:02d}"

        # Data attrs for modal
        dt = html.escape(article["title"], quote=True)
        data = (
            f' role="button" tabindex="0"'
            f' data-modal-type="article"'
            f' data-title="{dt}"'
        )
        if u:
            data += f' data-url="{u}"'
        if domain:
            data += f' data-source="{html.escape(domain, quote=True)}"'
        desc = article.get("description", "")
        if len(desc) > 400:
            desc = desc[:397] + "…"
        if desc:
            data += f' data-description="{html.escape(desc, quote=True)}"'

        lines.append(
            f'                <div class="panel-row"{data}>\n'
            f'                  <span class="row-index">{idx}</span>\n'
            f'                  <div class="row-content">\n'
            f'                    <div class="article-title">{t}</div>{source_html}\n'
            f'                  </div>\n'
            f'                </div>'
        )
    return "\n".join(lines)



# ══════════════════════════════════════════════════════════════════
#  Last.fm (REST API)
# ══════════════════════════════════════════════════════════════════

LASTFM_API = "https://ws.audioscrobbler.com/2.0/"


def fetch_lastfm_top_tracks(username: str, api_key: str, limit: int) -> list[dict]:
    """Return a list of {title, artist, plays, url} dicts from Last.fm top tracks."""
    params = urllib.parse.urlencode({
        "method": "user.getTopTracks",
        "user": username,
        "period": "1month",
        "limit": str(limit),
        "api_key": api_key,
        "format": "json",
    })
    url = f"{LASTFM_API}?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode())

    tracks = []
    for track in data.get("toptracks", {}).get("track", []):
        tracks.append({
            "title": track.get("name", ""),
            "artist": track.get("artist", {}).get("name", ""),
            "plays": int(track.get("playcount", 0) or 0),
            "url": _safe_url(track.get("url", "")),
        })
    return tracks


def fetch_lastfm_track_info(title: str, artist: str, api_key: str) -> dict:
    """Return {album} dict from Last.fm track.getInfo. Raises on network/JSON error."""
    params = urllib.parse.urlencode({
        "method": "track.getInfo",
        "track": title,
        "artist": artist,
        "api_key": api_key,
        "format": "json",
    })
    req = urllib.request.Request(f"{LASTFM_API}?{params}", headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode())
    album = data.get("track", {}).get("album", {}).get("title", "")
    return {"album": album}


def fetch_lastfm_artist_info(artist: str, api_key: str) -> dict:
    """Return {bio} dict from Last.fm artist.getInfo. Raises on network/JSON error."""
    params = urllib.parse.urlencode({
        "method": "artist.getInfo",
        "artist": artist,
        "api_key": api_key,
        "format": "json",
    })
    req = urllib.request.Request(f"{LASTFM_API}?{params}", headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode())
    bio_raw = data.get("artist", {}).get("bio", {}).get("summary", "")
    bio = _strip_html(bio_raw)
    bio = re.sub(r"\s*Read more on Last\.fm\b.*$", "", bio, flags=re.IGNORECASE).strip()
    if len(bio) > 300:
        bio = bio[:297] + "…"
    return {"bio": bio}


def enrich_tracks_with_lastfm(tracks: list[dict], api_key: str) -> list[dict]:
    """Add album and artist bio via Last.fm to tracks that have neither yet. Failures are skipped."""
    if not api_key:
        return tracks
    artist_bios: dict[str, str] = {}
    for track in tracks:
        if track.get("album") or track.get("bio"):
            continue
        artist = track["artist"]
        try:
            info = fetch_lastfm_track_info(track["title"], artist, api_key)
            track.update(info)
        except Exception as e:
            print(f"  ⚠  Last.fm track.getInfo failed for {track['title']!r}: {e}")
        if artist not in artist_bios and artist:
            try:
                a_info = fetch_lastfm_artist_info(artist, api_key)
                artist_bios[artist] = a_info.get("bio", "")
            except Exception as e:
                print(f"  ⚠  Last.fm artist.getInfo failed for {artist!r}: {e}")
                artist_bios[artist] = ""
        track["bio"] = artist_bios.get(artist, "")
    return tracks


def build_music_html(tracks: list[dict]) -> str:
    """Turn a list of tracks into panel-row divs."""
    if not tracks:
        return '                <div class="panel-row"><div class="row-content">Nothing at the moment — check back soon.</div></div>'
    lines = []
    for i, track in enumerate(tracks):
        t = html.escape(track["title"])
        a = html.escape(track["artist"])
        p = track["plays"]
        play_word = "play" if p == 1 else "plays"
        idx = f"{i + 1:02d}"

        # Data attrs for modal
        dt = html.escape(track["title"], quote=True)
        da = html.escape(track["artist"], quote=True)
        data = (
            f' role="button" tabindex="0"'
            f' data-modal-type="music"'
            f' data-title="{dt}"'
            f' data-artist="{da}"'
            f' data-plays="{html.escape(str(p), quote=True)}"'
        )
        if track.get("url"):
            data += f' data-url="{html.escape(track["url"], quote=True)}"'
        if track.get("album"):
            data += f' data-album="{html.escape(track["album"], quote=True)}"'
        if track.get("bio"):
            data += f' data-bio="{html.escape(track["bio"], quote=True)}"'

        lines.append(
            f'                <div class="panel-row"{data}>\n'
            f'                  <span class="row-index">{idx}</span>\n'
            f'                  <div class="row-content">\n'
            f'                    <div class="track-title">{t}</div>\n'
            f'                    <div class="track-artist">{a}</div>\n'
            f'                  </div>\n'
            f'                  <span class="row-meta"><span class="play-count">{p} {play_word}</span></span>\n'
            f'                </div>'
        )
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════
#  Meta & analytics (from TOML config)
# ══════════════════════════════════════════════════════════════════

def build_meta_html(config: dict) -> str:
    """Generate meta tags block from TOML config."""
    site = config["site"]
    social = config["social"]
    url = site["url"]
    og_image = f"{url}/og-image.png"
    lines = [
        f'  <title>{html.escape(site["title"])}</title>',
        f'  <meta name="description" content="{html.escape(site["description"])}">',
        f'  <link rel="canonical" href="{html.escape(url)}/">',
        f'  <meta property="og:title" content="{html.escape(site["title"])}">',
        f'  <meta property="og:description" content="{html.escape(site["description"])}">',
        f'  <meta property="og:image" content="{html.escape(og_image)}">',
        f'  <meta property="og:type" content="{html.escape(social["og_type"])}">',
        f'  <meta property="og:url" content="{html.escape(url)}/">',
    ]
    return "\n".join(lines)


def build_analytics_html(config: dict) -> str:
    """Generate analytics script tag from TOML config."""
    gc = html.escape(config["analytics"]["goatcounter"])
    return f'  <script data-goatcounter="https://{gc}.goatcounter.com/count" async src="//gc.zgo.at/count.js"></script>'


# ══════════════════════════════════════════════════════════════════
#  HTML injection
# ══════════════════════════════════════════════════════════════════

def _strip_updated_block(src: str) -> str:
    """Remove <!-- updated:start/end --> block for content-change comparison."""
    return re.sub(
        r'<!-- updated:start -->.*?<!-- updated:end -->',
        '',
        src,
        flags=re.DOTALL,
    )


def _content_changed(old_src: str, new_src: str) -> bool:
    """Return True if src changed beyond the updated timestamp block."""
    return _strip_updated_block(old_src) != _strip_updated_block(new_src)


def _make_pattern(tag: str) -> re.Pattern:
    return re.compile(
        rf"(<!-- {tag}:start -->)\n.*?\n(\s*<!-- {tag}:end -->)",
        re.DOTALL,
    )

META_PATTERN = _make_pattern("meta")
ANALYTICS_PATTERN = _make_pattern("analytics")
JSONLD_PATTERN = _make_pattern("jsonld")
GRAVATAR_LINKS_PATTERN = _make_pattern("gravatar-links")
GRAVATAR_AVATAR_PATTERN = _make_pattern("gravatar-avatar")
GRAVATAR_NAME_PATTERN = _make_pattern("gravatar-name")
GRAVATAR_TAGLINE_PATTERN = _make_pattern("gravatar-tagline")
GRAVATAR_BIO_PATTERN = _make_pattern("gravatar-bio")
GOODREADS_NOW_PATTERN = _make_pattern("goodreads-now")
GOODREADS_READ_PATTERN = _make_pattern("goodreads-read")
LETTERBOXD_PATTERN = _make_pattern("letterboxd")
INSTAPAPER_PATTERN = _make_pattern("instapaper")
MUSIC_PATTERN = _make_pattern("music")
UPDATED_PATTERN = _make_pattern("updated")
STYLE_PATTERN = _make_pattern("style")


def inject(html_src: str, pattern: re.Pattern, new_content: str, label: str) -> str:
    """Replace content between start/end markers."""
    replacement = rf"\1\n{new_content}\n\2"
    result, count = pattern.subn(replacement, html_src)
    if count == 0:
        print(f"WARNING: Could not find <!-- {label}:start/end --> markers in index.html")
    return result


def update_sitemap(path: str, last_mod: datetime) -> None:
    """Write lastmod date into sitemap.xml."""
    lastmod_str = last_mod.strftime("%Y-%m-%d")
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        '  <url>\n'
        f'    <loc>{SITE_URL}/</loc>\n'
        f'    <lastmod>{lastmod_str}</lastmod>\n'
        '    <changefreq>daily</changefreq>\n'
        '  </url>\n'
        '</urlset>\n'
    )
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"  Updated {path} with lastmod {lastmod_str}")


# ══════════════════════════════════════════════════════════════════
#  CLI
# ══════════════════════════════════════════════════════════════════

def _next_build_utc(now: datetime) -> datetime:
    """Return the next scheduled 22:00 UTC build time strictly after now."""
    today_build = now.replace(hour=22, minute=0, second=0, microsecond=0)
    if now < today_build:
        return today_build
    return today_build + timedelta(days=1)


def cmd_auth():
    """Interactive: exchange Instapaper credentials for tokens."""
    if INSTAPAPER_CONSUMER_KEY == "YOUR_CONSUMER_KEY":
        print("⚠  Set the INSTAPAPER_CONSUMER_KEY and INSTAPAPER_CONSUMER_SECRET env vars first.")
        sys.exit(1)

    import getpass
    print("Instapaper authentication (xAuth)")
    print("Your password is sent directly to Instapaper over HTTPS")
    print("and is NOT stored — only the resulting tokens are saved.\n")
    username = input("Instapaper email: ")
    password = getpass.getpass("Instapaper password (blank if none): ")

    print("Exchanging credentials…")
    tokens = instapaper_auth(username, password)
    save_tokens(tokens)
    print("Done ✓")


# ══════════════════════════════════════════════════════════════════
#  Last-good store (feeds.json)
# ══════════════════════════════════════════════════════════════════
#
#  Every deploy publishes the data it rendered as /feeds.json. The next build
#  reads it first, so a source that fails (or is skipped for lack of a secret)
#  keeps its previous content instead of emptying its panel.

FEEDS_SCHEMA = 1
SOURCES = ("gravatar", "goodreads-currently-reading", "goodreads-read",
           "letterboxd", "instapaper", "lastfm")
# Sources where zero items means the fetch broke (markup change), not real life.
# Currently-reading is excluded: finishing every book is normal.
EMPTY_IS_SUSPICIOUS = frozenset({"goodreads-read", "letterboxd", "instapaper", "lastfm"})
LAST_GOOD_URL = os.environ.get("LAST_GOOD_URL") or CONFIG["build"]["last_good_url"]
_LAST_GOOD_UA = "nicsheehan.com build (+https://www.nicsheehan.com)"

# The authenticated Gravatar response includes private contact and payment
# fields; only these reach the public feeds.json.
_GRAVATAR_FIELDS = ("display_name", "job_title", "company", "location",
                    "description", "avatar_url", "profile_url")


def load_last_good(location: str) -> dict:
    """Return the "sources" object of a feeds.json at a URL or local path, or {}.

    Never raises: a network error, non-200, HTML body (the site's catch-all
    before feeds.json existed), bad JSON or wrong schema all mean "no data".
    """
    try:
        if location.startswith("http"):
            req = urllib.request.Request(location, headers={"User-Agent": _LAST_GOOD_UA})
            with urllib.request.urlopen(req, timeout=15) as resp:
                if resp.status != 200:
                    raise ValueError(f"HTTP {resp.status}")
                body = resp.read().decode("utf-8")
        else:
            with open(location, encoding="utf-8") as f:
                body = f.read()
        data = json.loads(body)
        if not isinstance(data, dict) or data.get("schema") != FEEDS_SCHEMA:
            raise ValueError(f"not a schema-{FEEDS_SCHEMA} feeds.json")
        sources = data.get("sources")
        if not isinstance(sources, dict):
            raise ValueError("no sources object")
    except Exception as e:
        print(f"  ⚠  No last-good data from {location}: {type(e).__name__}: {e}")
        return {}
    print(f"  Loaded last-good data for {len(sources)} source(s) from {location}")
    return sources


def slim_gravatar(profile: dict) -> dict:
    """Reduce a Gravatar profile to the whitelisted fields the page uses."""
    slim = {k: profile.get(k) or "" for k in _GRAVATAR_FIELDS}
    slim["links"] = [{"label": l.get("label", ""), "url": l.get("url", "")}
                     for l in profile.get("links") or [] if isinstance(l, dict)]
    slim["verified_accounts"] = [{"url": a.get("url", "")}
                                 for a in profile.get("verified_accounts") or [] if isinstance(a, dict)]
    slim["email"] = (profile.get("contact_info") or {}).get("email") or ""
    return slim


def resolve_source(name: str, fetch: Optional[Callable[[], Any]], last_good: dict,
                   feeds: "FeedStatus", skip_reason: str = "") -> Any:
    """Fetch one source, falling back to its last-good value; record the outcome.

    Returns None only when the source has neither fresh nor last-good data.
    """
    previous = last_good.get(name)
    if fetch is None:
        feeds.skipped(name, skip_reason)
        print(f"  ⚠  Skipping {name} ({skip_reason}) — using last-good data")
        return previous
    try:
        result = fetch()
    except Exception as e:
        feeds.failed(name, e)
        print(f"  ⚠  {name} failed: {e} — using last-good data")
        return previous
    if not result and name in EMPTY_IS_SUSPICIOUS and previous:
        feeds.failed(name, ValueError(f"returned 0 items; last good build had {len(previous)}"))
        print(f"  ⚠  {name} returned 0 items — keeping {len(previous)} last-good item(s)")
        return previous
    feeds.ok(name)
    return result


def reuse_enrichment(items: list, previous: Optional[list], key: str, fields: tuple) -> None:
    """Copy empty enrichment fields from the last-good item with the same key (in place)."""
    if not previous:
        return
    by_key = {p.get(key): p for p in previous if isinstance(p, dict) and p.get(key)}
    for item in items:
        old = by_key.get(item.get(key))
        if not old:
            continue
        for field in fields:
            if not item.get(field) and old.get(field):
                item[field] = old[field]


def write_feeds(path: str, sources: dict) -> None:
    """Write the data this build rendered, for the next build's fallback."""
    data = {
        "schema": FEEDS_SCHEMA,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sources": {k: v for k, v in sources.items() if v is not None},
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")


# ══════════════════════════════════════════════════════════════════
#  Feed status (read by the CI feed-alerts job)
# ══════════════════════════════════════════════════════════════════
#
#  Every source falls back to existing content on failure, so the site keeps
#  working — but that also hid a month-long Goodreads outage behind a green CI.
#  The build now records each source's outcome in feed-status.json; the
#  feed-alerts job in build.yml opens/updates/closes GitHub issues from it.

_SECRET_ENV_VARS = (
    "GRAVATAR_API_KEY", "LASTFM_API_KEY", "TMDB_READ_ACCESS_TOKEN",
    "INSTAPAPER_CONSUMER_KEY", "INSTAPAPER_CONSUMER_SECRET",
    "INSTAPAPER_OAUTH_TOKEN", "INSTAPAPER_OAUTH_TOKEN_SECRET",
)
_FEED_ERROR_LIMIT = 500
_MIN_SECRET_LEN = 4  # shorter values would redact ordinary words


class FeedStatus:
    """Per-source build outcomes: ok / failed (with redacted error) / skipped."""

    def __init__(self, secrets=()):
        # Longest first so a secret containing another secret is fully masked
        self._secrets = sorted({x for x in secrets if x and len(x) >= _MIN_SECRET_LEN},
                               key=len, reverse=True)
        self.sources: dict = {}

    def _redact(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text

    def ok(self, name: str) -> None:
        self.sources[name] = {"status": "ok"}

    def failed(self, name: str, error: BaseException) -> None:
        text = self._redact(f"{type(error).__name__}: {error}")
        if len(text) > _FEED_ERROR_LIMIT:
            text = text[:_FEED_ERROR_LIMIT - 1] + "…"
        self.sources[name] = {"status": "failed", "error": text}

    def skipped(self, name: str, reason: str) -> None:
        self.sources[name] = {"status": "skipped", "reason": reason}

    def failed_sources(self) -> list:
        return [n for n, v in self.sources.items() if v["status"] == "failed"]

    def to_dict(self) -> dict:
        return {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sources": self.sources,
        }

    def write(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2)
            f.write("\n")


def cmd_build():
    """Main build: fetch every source, update index.html and write feed-status.json."""
    with open(INDEX_PATH, "r", encoding="utf-8") as f:
        src = f.read()

    tokens = load_tokens()
    feeds = FeedStatus(secrets=[os.environ.get(v, "") for v in _SECRET_ENV_VARS]
                       + list((tokens or {}).values()))

    # ── <html lang> (from site.toml) ──
    lang = CONFIG["site"].get("lang", "en")
    src = re.sub(r'<html\b[^>]*>', f'<html lang="{html.escape(lang)}">', src, count=1)
    print(f"  Injecting lang={lang}\u2026")

    # ── Meta tags (from site.toml) ──
    print("Injecting meta tags from site.toml…")
    src = inject(src, META_PATTERN, build_meta_html(CONFIG), "meta")

    # ── Analytics (from site.toml) ──
    print("Injecting analytics from site.toml…")
    src = inject(src, ANALYTICS_PATTERN, build_analytics_html(CONFIG), "analytics")

    # ── Gravatar ──
    print("Fetching Gravatar profile…")
    try:
        profile = fetch_gravatar(GRAVATAR_USERNAME, GRAVATAR_API_KEY)
        name = html.escape(profile.get("display_name", ""))
        tagline = html.escape(build_gravatar_tagline(profile))
        bio = profile.get("description", "")
        avatar_url = profile.get("avatar_url", "")
        if avatar_url:
            avatar_html = f'        <img class="avatar" src="{html.escape(avatar_url)}?s=192" alt="{name}" width="72" height="72">'
            src = inject(src, GRAVATAR_AVATAR_PATTERN, avatar_html, "gravatar-avatar")
        if name:
            src = inject(src, GRAVATAR_NAME_PATTERN, f"        {name}", "gravatar-name")
        if tagline:
            src = inject(src, GRAVATAR_TAGLINE_PATTERN, f"        {tagline}", "gravatar-tagline")
        if bio:
            bio_html = f"        <p>{html.escape(bio)}</p>"
            src = inject(src, GRAVATAR_BIO_PATTERN, bio_html, "gravatar-bio")
        contact_email = profile.get("contact_info", {}).get("email", "")
        links_html = build_gravatar_links_html(profile, email=contact_email)
        if links_html:
            src = inject(src, GRAVATAR_LINKS_PATTERN, links_html, "gravatar-links")
        jsonld = build_jsonld(profile, SITE_URL)
        src = inject(src, JSONLD_PATTERN, f"    <script type=\"application/ld+json\">\n{jsonld}\n    </script>", "jsonld")
        print(f"  Name: {name}, tagline: {tagline}, links: {len(profile.get('links', []))}")

        # ── OG image ──
        _name = profile.get("display_name", "")
        _tagline = build_gravatar_tagline(profile)
        _avatar = profile.get("avatar_url", "")
        if _og_inputs_changed(_name, _tagline, _avatar, OG_HASH_PATH):
            print("Generating OG image…")
            if generate_og_image(profile, OG_IMAGE_PATH):
                _save_og_hash(_name, _tagline, _avatar, OG_HASH_PATH)
                print(f"  Saved {OG_IMAGE_PATH}")
        else:
            print("OG image inputs unchanged — skipping regeneration.")
        feeds.ok("gravatar")
    except Exception as e:
        feeds.failed("gravatar", e)
        print(f"  ⚠  Gravatar fetch failed: {e} — keeping existing content")

    # ── Goodreads ──
    # Each shelf is fetched independently so one failing doesn't freeze the other.
    print("Fetching Goodreads currently-reading (profile page)…")
    try:
        books = fetch_goodreads_currently_reading(GOODREADS_USER_ID)
        print(f"  Found {len(books)} book(s) on currently-reading shelf.")
        src = inject(src, GOODREADS_PATTERN, build_book_html(books), "goodreads")
        src = inject(src, GOODREADS_NOW_PATTERN, build_now_reading_html(books), "goodreads-now")
        feeds.ok("goodreads-currently-reading")
    except Exception as e:
        feeds.failed("goodreads-currently-reading", e)
        print(f"  ⚠  Goodreads currently-reading fetch failed: {e} — keeping existing content")

    print("Fetching Goodreads read shelf (widget)…")
    try:
        read_books = fetch_goodreads_read(GOODREADS_USER_ID, GOODREADS_READ_LIMIT)
        print(f"  Found {len(read_books)} book(s) on read shelf.")
        enrich_goodreads_books(read_books)
        src = inject(src, GOODREADS_READ_PATTERN, build_book_html(read_books), "goodreads-read")
        feeds.ok("goodreads-read")
    except Exception as e:
        feeds.failed("goodreads-read", e)
        print(f"  ⚠  Goodreads read shelf fetch failed: {e} — keeping existing content")

    # ── Letterboxd ──
    if "YOUR_USERNAME" in LETTERBOXD_RSS:
        print("⚠  Skipping Letterboxd — update sources.letterboxd in site.toml first.")
        feeds.skipped("letterboxd", "sources.letterboxd not configured")
    else:
        print("Fetching Letterboxd RSS…")
        try:
            films = fetch_letterboxd(LETTERBOXD_RSS, LETTERBOXD_LIMIT)
            print(f"  Found {len(films)} recent film(s).")
            print("Enriching films via TMDB…")
            films = enrich_films_with_tmdb(films, TMDB_TOKEN)
            src = inject(src, LETTERBOXD_PATTERN, build_film_html(films), "letterboxd")
            feeds.ok("letterboxd")
        except Exception as e:
            feeds.failed("letterboxd", e)
            print(f"  ⚠  Letterboxd fetch failed: {e} — keeping existing content")

    # ── Instapaper ──
    if INSTAPAPER_CONSUMER_KEY == "YOUR_CONSUMER_KEY":
        print("⚠  Skipping Instapaper — set INSTAPAPER_CONSUMER_KEY env var first.")
        feeds.skipped("instapaper", "INSTAPAPER_CONSUMER_KEY not set")
    elif tokens is None:
        print("⚠  Skipping Instapaper — run 'python build.py auth' first.")
        feeds.skipped("instapaper", "no OAuth tokens")
    else:
        print("Fetching Instapaper starred articles…")
        try:
            articles = fetch_instapaper_starred(tokens)
            print(f"  Found {len(articles)} starred article(s).")
            src = inject(src, INSTAPAPER_PATTERN, build_article_html(articles), "instapaper")
            feeds.ok("instapaper")
        except Exception as e:
            feeds.failed("instapaper", e)
            print(f"  ⚠  Instapaper fetch failed: {e} — keeping existing content")

    # ── Last.fm ──
    if not LASTFM_API_KEY:
        print("⚠  Skipping Last.fm — set LASTFM_API_KEY env var first.")
        feeds.skipped("lastfm", "LASTFM_API_KEY not set")
    else:
        print("Fetching Last.fm top tracks…")
        try:
            tracks = fetch_lastfm_top_tracks(LASTFM_USERNAME, LASTFM_API_KEY, LASTFM_LIMIT)
            print(f"  Found {len(tracks)} top track(s).")
            print("Enriching tracks via Last.fm…")
            tracks = enrich_tracks_with_lastfm(tracks, LASTFM_API_KEY)
            src = inject(src, MUSIC_PATTERN, build_music_html(tracks), "music")
            feeds.ok("lastfm")
        except Exception as e:
            feeds.failed("lastfm", e)
            print(f"  ⚠  Last.fm fetch failed: {e} — keeping existing content")

    # ── Inline CSS ──
    if os.path.exists(STYLE_PATH):
        print("Inlining style.css…")
        with open(STYLE_PATH, "r", encoding="utf-8") as f:
            css = f.read()
        style_html = f"  <style>\n{css}  </style>"
        src = inject(src, STYLE_PATTERN, style_html, "style")

    # ── Last build timestamp + countdown ──
    now = datetime.now(timezone.utc)
    next_build = _next_build_utc(now)
    next_iso = next_build.strftime("%Y-%m-%dT%H:%M:%SZ")
    built_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    updated_str = now.strftime("%-d %b %Y at %H:%M UTC")
    updated_html = (
        f'            <p class="colophon-timestamp">'
        f'<span class="pulse-dot" aria-hidden="true"></span>'
        f' Last build: <span class="colophon-buildtime" data-built="{built_iso}">{updated_str}</span>'
        f'<span class="next-update" data-next="{next_iso}"></span>'
        f'</p>'
    )
    src = inject(src, UPDATED_PATTERN, updated_html, "updated")
    print(f"  Timestamp: {updated_str} · next build: {next_iso}")

    # ── Sitemap ──
    update_sitemap(SITEMAP_PATH, now)

    # ── Write ──
    try:
        with open(INDEX_PATH, "r", encoding="utf-8") as f:
            old_src = f.read()
    except FileNotFoundError:
        old_src = ""

    if _content_changed(old_src, src):
        with open(INDEX_PATH, "w", encoding="utf-8") as f:
            f.write(src)
        print(f"Updated {INDEX_PATH} ✓")
    else:
        print(f"No feed content changed — skipping {INDEX_PATH} write (timestamp preserved).")

    # ── Feed status (for the CI feed-alerts job) ──
    feeds.write(FEED_STATUS_PATH)
    failed = feeds.failed_sources()
    print(f"Wrote {FEED_STATUS_PATH} — "
          + (f"⚠  failed: {', '.join(failed)}" if failed else "all configured sources OK"))


def _draw_favicon(size: int) -> "Image.Image":
    """Render a single favicon image at the given square pixel size."""
    from PIL import Image, ImageDraw, ImageFont
    BG = (5, 10, 20)        # #050a14
    ACCENT = (59, 130, 246)  # #3b82f6

    img = Image.new("RGB", (size, size), BG)
    draw = ImageDraw.Draw(img)

    font_path = os.path.join(ASSETS_DIR, "JetBrainsMono-Bold.ttf")
    font_size = int(size * 0.65)
    try:
        font = ImageFont.truetype(font_path, font_size)
    except (OSError, IOError):
        font = ImageFont.load_default()

    # Centre "N" precisely
    bbox = draw.textbbox((0, 0), "N", font=font)
    w = bbox[2] - bbox[0]
    h = bbox[3] - bbox[1]
    x = (size - w) // 2 - bbox[0]
    y = (size - h) // 2 - bbox[1]
    draw.text((x, y), "N", fill=ACCENT, font=font)

    return img


def cmd_favicons():
    """Generate favicon.png (48px), favicon-192.png, and favicon.ico (multi-res)."""
    try:
        from PIL import Image
    except ImportError:
        print("⚠  Pillow not installed — run: pip install Pillow")
        return

    font_path = os.path.join(ASSETS_DIR, "JetBrainsMono-Bold.ttf")
    if not os.path.exists(font_path):
        print(f"⚠  Font not found at {font_path} — the bundled JetBrains Mono font is missing from assets/.")
        return

    print("Generating favicons…")

    img_192 = _draw_favicon(192)
    img_192.save(FAVICON_192_PATH, "PNG", optimize=True)
    print(f"  Saved {FAVICON_192_PATH}")

    img_48 = _draw_favicon(48)
    img_48.save(FAVICON_PNG_PATH, "PNG", optimize=True)
    print(f"  Saved {FAVICON_PNG_PATH}")

    # Multi-res ICO: pre-render each size for reliable multi-frame output
    ico_48 = _draw_favicon(48)
    ico_32 = _draw_favicon(32)
    ico_16 = _draw_favicon(16)
    ico_48.save(
        FAVICON_ICO_PATH,
        format="ICO",
        append_images=[ico_32, ico_16],
        sizes=[(48, 48), (32, 32), (16, 16)],
    )
    print(f"  Saved {FAVICON_ICO_PATH}")

    print("Favicons generated ✓")


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "auth":
        cmd_auth()
    elif len(sys.argv) > 1 and sys.argv[1] == "favicons":
        cmd_favicons()
    else:
        cmd_build()


if __name__ == "__main__":
    main()
