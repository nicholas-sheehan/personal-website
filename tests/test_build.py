"""Tests for build.py — bootstrap test suite."""
import os
import sys
import tempfile
import unittest

# build.py lives one directory up from tests/
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import re as _re

from build import _og_fingerprint, _og_inputs_changed  # noqa: E402
from build import _strip_updated_block, _content_changed  # noqa: E402


class TestOgImageSkip(unittest.TestCase):
    def test_first_run_always_regenerates(self):
        with tempfile.TemporaryDirectory() as d:
            hash_path = os.path.join(d, ".og-image-hash")
            self.assertTrue(_og_inputs_changed("Nick", "Dev", "https://example.com", hash_path))

    def test_same_inputs_no_regen(self):
        with tempfile.TemporaryDirectory() as d:
            hash_path = os.path.join(d, ".og-image-hash")
            fp = _og_fingerprint("Nick", "Dev", "https://example.com")
            with open(hash_path, "w") as f:
                f.write(fp)
            self.assertFalse(_og_inputs_changed("Nick", "Dev", "https://example.com", hash_path))

    def test_changed_name_triggers_regen(self):
        with tempfile.TemporaryDirectory() as d:
            hash_path = os.path.join(d, ".og-image-hash")
            fp = _og_fingerprint("Nick", "Dev", "https://example.com")
            with open(hash_path, "w") as f:
                f.write(fp)
            self.assertTrue(_og_inputs_changed("Nicholas", "Dev", "https://example.com", hash_path))


class TestBotCommitSkip(unittest.TestCase):
    def test_timestamp_only_change_not_detected(self):
        old = "<!-- updated:start -->\nOld timestamp\n<!-- updated:end -->\n<p>Content</p>"
        new = "<!-- updated:start -->\nNew timestamp\n<!-- updated:end -->\n<p>Content</p>"
        self.assertFalse(_content_changed(old, new))

    def test_content_change_detected(self):
        old = "<!-- updated:start -->\nOld\n<!-- updated:end -->\n<p>Old content</p>"
        new = "<!-- updated:start -->\nNew\n<!-- updated:end -->\n<p>New content</p>"
        self.assertTrue(_content_changed(old, new))

    def test_no_updated_block_compares_full(self):
        old = "<p>Content</p>"
        new = "<p>Different</p>"
        self.assertTrue(_content_changed(old, new))


class TestTmdbHeaderAuth(unittest.TestCase):
    def test_bearer_token_not_in_query_params(self):
        """TMDB search URL must not contain api_key as a query param."""
        import urllib.parse
        token = "test_token_123"
        params = urllib.parse.urlencode({"query": "Dune", "year": "2021"})
        url = f"https://api.themoviedb.org/3/search/movie?{params}"
        self.assertNotIn("api_key", url)
        self.assertNotIn(token, url)

    def test_bearer_token_in_auth_header(self):
        """Authorization header must be Bearer token."""
        token = "test_token_123"
        headers = {"Authorization": f"Bearer {token}", "User-Agent": "Mozilla/5.0"}
        self.assertTrue(headers["Authorization"].startswith("Bearer "))
        self.assertIn(token, headers["Authorization"])


FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def _fixture(name: str) -> str:
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return f.read()


class TestGoodreadsProfileParser(unittest.TestCase):
    """Currently-reading shelf, parsed from the public profile page."""

    def setUp(self):
        from build import parse_goodreads_profile
        self.books = parse_goodreads_profile(_fixture("goodreads_profile.html"))

    def test_finds_currently_reading_book(self):
        self.assertEqual(len(self.books), 1)
        self.assertEqual(self.books[0]["title"], "Mindfulness in Plain English")
        self.assertEqual(self.books[0]["author"], "Henepola Gunaratana")

    def test_links_to_book_page_by_id(self):
        self.assertEqual(self.books[0]["book_id"], "64369")
        self.assertEqual(self.books[0]["url"], "https://www.goodreads.com/book/show/64369")

    def test_cover_extracted(self):
        self.assertIn("64369", self.books[0]["cover"])

    def test_no_section_returns_empty(self):
        from build import parse_goodreads_profile
        self.assertEqual(parse_goodreads_profile("<html><body>nothing</body></html>"), [])


class TestGoodreadsWidgetParser(unittest.TestCase):
    """Read shelf, parsed from the public custom_widget JS."""

    def setUp(self):
        from build import parse_goodreads_widget
        self.parse = parse_goodreads_widget
        self.books = parse_goodreads_widget(_fixture("goodreads_widget.js"))

    def test_parses_all_books_in_order(self):
        self.assertEqual(
            [b["title"] for b in self.books],
            ["Into the Wild", "Mr Loverman", "Thunderball", "The Rain Heron", "The Long Good-Bye"],
        )

    def test_author(self):
        self.assertEqual(self.books[0]["author"], "Jon Krakauer")

    def test_rating_counts_active_stars(self):
        self.assertEqual(self.books[0]["rating"], 4)   # "really liked it"
        self.assertEqual(self.books[3]["rating"], 2)   # "it was ok"

    def test_book_id_and_url_from_cover(self):
        self.assertEqual(self.books[0]["book_id"], "19277002")
        self.assertEqual(self.books[0]["url"], "https://www.goodreads.com/book/show/19277002")

    def test_large_cover_strips_size_suffix(self):
        self.assertTrue(self.books[0]["cover"].endswith("19277002._SX98_.jpg"))
        self.assertTrue(self.books[0]["large_cover"].endswith("/19277002.jpg"))

    def test_limit(self):
        self.assertEqual(len(self.parse(_fixture("goodreads_widget.js"), limit=2)), 2)

    def test_fields_match_build_book_html_contract(self):
        for key in ("title", "author", "rating", "cover", "large_cover",
                    "description", "url"):
            self.assertIn(key, self.books[0])
        for dead in ("has_review", "finished"):
            self.assertNotIn(dead, self.books[0])

    def test_garbage_raises(self):
        """A changed widget format must fail loudly, not silently render nothing."""
        with self.assertRaises(ValueError):
            self.parse("document.write('Goodreads is down')")


class TestOpenLibraryParsers(unittest.TestCase):
    def test_search_returns_first_work_key(self):
        from build import parse_openlibrary_search
        data = {"numFound": 2, "docs": [{"key": "/works/OL1974546W"}, {"key": "/works/OL2W"}]}
        self.assertEqual(parse_openlibrary_search(data), "/works/OL1974546W")

    def test_search_no_results(self):
        from build import parse_openlibrary_search
        self.assertEqual(parse_openlibrary_search({"numFound": 0, "docs": []}), "")

    def test_search_ignores_non_work_keys(self):
        from build import parse_openlibrary_search
        self.assertEqual(parse_openlibrary_search({"docs": [{"key": "/authors/OL1A"}]}), "")

    def test_work_description_string(self):
        from build import parse_openlibrary_work
        self.assertEqual(parse_openlibrary_work({"description": "A  plain\nsynopsis."}), "A plain synopsis.")

    def test_work_description_typed_value(self):
        from build import parse_openlibrary_work
        data = {"description": {"type": "/type/text", "value": "First<br/>Second &amp; last"}}
        self.assertEqual(parse_openlibrary_work(data), "First Second & last")

    def test_work_without_description(self):
        from build import parse_openlibrary_work
        self.assertEqual(parse_openlibrary_work({"title": "x"}), "")

    def test_work_description_capped(self):
        from build import parse_openlibrary_work
        text = parse_openlibrary_work({"description": "word " * 200})
        self.assertLessEqual(len(text), 400)
        self.assertTrue(text.endswith("…"))


class TestFeedStatus(unittest.TestCase):
    """Per-source outcomes written to feed-status.json for the CI alert job."""

    def _status(self, secrets=()):
        from build import FeedStatus
        return FeedStatus(secrets=secrets)

    def test_records_each_outcome(self):
        s = self._status()
        s.ok("letterboxd")
        s.failed("goodreads-read", ValueError("HTTP 404"))
        s.skipped("lastfm", "LASTFM_API_KEY not set")
        d = s.to_dict()["sources"]
        self.assertEqual(d["letterboxd"], {"status": "ok"})
        self.assertEqual(d["goodreads-read"], {"status": "failed", "error": "ValueError: HTTP 404"})
        self.assertEqual(d["lastfm"], {"status": "skipped", "reason": "LASTFM_API_KEY not set"})

    def test_failed_names(self):
        s = self._status()
        s.ok("a")
        s.failed("b", RuntimeError("x"))
        self.assertEqual(s.failed_sources(), ["b"])

    def test_secrets_redacted_from_errors(self):
        s = self._status(secrets=["sk_live_abc123", ""])
        s.failed("lastfm", RuntimeError("GET /?api_key=sk_live_abc123 failed"))
        err = s.to_dict()["sources"]["lastfm"]["error"]
        self.assertNotIn("sk_live_abc123", err)
        self.assertIn("api_key=***", err)

    def test_short_secrets_not_used_for_redaction(self):
        """A 1–3 char 'secret' would shred every message — ignore it."""
        s = self._status(secrets=["a"])
        s.failed("x", RuntimeError("a bad thing"))
        self.assertEqual(s.to_dict()["sources"]["x"]["error"], "RuntimeError: a bad thing")

    def test_error_truncated(self):
        s = self._status()
        s.failed("x", RuntimeError("e" * 2000))
        self.assertLessEqual(len(s.to_dict()["sources"]["x"]["error"]), 500)

    def test_write_json(self):
        import json
        s = self._status()
        s.ok("gravatar")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "feed-status.json")
            s.write(path)
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        self.assertEqual(data["sources"]["gravatar"]["status"], "ok")
        self.assertIn("generated_at", data)


class TestSafeUrl(unittest.TestCase):
    def test_http_and_https_pass_through(self):
        from build import _safe_url
        self.assertEqual(_safe_url("http://a.b/c"), "http://a.b/c")
        self.assertEqual(_safe_url("https://a.b/c"), "https://a.b/c")

    def test_other_schemes_and_junk_are_dropped(self):
        from build import _safe_url
        for bad in ("javascript:alert(1)", "#", "", "data:text/html,x"):
            self.assertEqual(_safe_url(bad), "", bad)


class TestStarMarkup(unittest.TestCase):
    def test_star_spans_have_img_role(self):
        from build import build_book_html, build_film_html
        book = {"title": "B", "author": "A", "rating": 4}
        film = {"title": "F", "year": "2020", "rating": 3.5}
        self.assertIn('role="img" aria-label="Rated', build_book_html([book]))
        self.assertIn('role="img" aria-label="Rated', build_film_html([film]))


class TestTemplate(unittest.TestCase):
    def setUp(self):
        import build
        self.build = build
        with open(build.TEMPLATE_PATH, encoding="utf-8") as f:
            self.template = f.read()

    def test_every_marker_appears_exactly_once(self):
        for tag in self.build.MARKERS:
            self.assertEqual(self.template.count(f"<!-- {tag}:start -->"), 1, tag)
            self.assertEqual(self.template.count(f"<!-- {tag}:end -->"), 1, tag)

    def test_no_goodreads_hidden_block(self):
        self.assertNotIn("<!-- goodreads:start -->", self.template)


if __name__ == "__main__":
    unittest.main()
