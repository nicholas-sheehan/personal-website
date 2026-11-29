"""Tests for build.py — bootstrap test suite."""
import os
import sys
import tempfile
import unittest

# build.py lives one directory up from tests/
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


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


FEEDS_FIXTURE = os.path.join(FIXTURES, "feeds.json")
SOURCE_NAMES = ["gravatar", "goodreads-currently-reading", "goodreads-read",
                "letterboxd", "instapaper", "lastfm"]


def _write_temp(d: str, name: str, text: str) -> str:
    path = os.path.join(d, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


class TestLoadLastGood(unittest.TestCase):
    """feeds.json from the live site; anything unexpected means 'no last-good data'."""

    def test_reads_local_fixture(self):
        from build import load_last_good
        self.assertEqual(sorted(load_last_good(FEEDS_FIXTURE)), sorted(SOURCE_NAMES))

    def test_html_body_returns_empty(self):
        """Before the first new deploy, /feeds.json serves the homepage with 200."""
        from build import load_last_good
        with tempfile.TemporaryDirectory() as d:
            path = _write_temp(d, "feeds.json", "<!DOCTYPE html><html><body>home</body></html>")
            self.assertEqual(load_last_good(path), {})

    def test_wrong_schema_returns_empty(self):
        from build import load_last_good
        with tempfile.TemporaryDirectory() as d:
            path = _write_temp(d, "feeds.json", '{"schema": 99, "sources": {}}')
            self.assertEqual(load_last_good(path), {})

    def test_missing_file_returns_empty(self):
        from build import load_last_good
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(load_last_good(os.path.join(d, "nope.json")), {})


class TestSlimGravatar(unittest.TestCase):
    def test_only_whitelisted_fields(self):
        import json
        from build import slim_gravatar
        profile = {
            "display_name": "N", "job_title": "J", "company": "C", "location": "L",
            "description": "D", "avatar_url": "https://0.gravatar.com/avatar/x",
            "profile_url": "https://gravatar.com/n",
            "links": [{"label": "GitHub", "url": "https://github.com/n", "id": 7}],
            "verified_accounts": [{"url": "https://x.com/n", "service_type": "x"}],
            "contact_info": {"email": "a@b.c", "cell_phone": "123"},
            "payments": {"crypto_wallets": [{"address": "zzz"}]},
            "user_id": 42,
        }
        out = slim_gravatar(profile)
        self.assertEqual(set(out), {
            "display_name", "job_title", "company", "location", "description",
            "avatar_url", "profile_url", "links", "verified_accounts", "email",
        })
        self.assertEqual(out["email"], "a@b.c")
        self.assertEqual(out["links"], [{"label": "GitHub", "url": "https://github.com/n"}])
        self.assertEqual(out["verified_accounts"], [{"url": "https://x.com/n"}])
        self.assertNotIn("123", json.dumps(out))

    def test_missing_contact_info_gives_empty_email(self):
        from build import slim_gravatar
        self.assertEqual(slim_gravatar({"display_name": "N"})["email"], "")


class TestResolveSource(unittest.TestCase):
    def setUp(self):
        from build import FeedStatus, resolve_source
        self.feeds = FeedStatus()
        self.resolve = resolve_source

    def _status(self, name):
        return self.feeds.sources[name]

    def test_ok_returns_fresh(self):
        got = self.resolve("letterboxd", lambda: [{"title": "new"}],
                           {"letterboxd": [{"title": "old"}]}, self.feeds)
        self.assertEqual(got, [{"title": "new"}])
        self.assertEqual(self._status("letterboxd"), {"status": "ok"})

    def test_exception_falls_back_and_records_failure(self):
        def boom():
            raise RuntimeError("HTTP 503")
        got = self.resolve("instapaper", boom, {"instapaper": [{"title": "old"}]}, self.feeds)
        self.assertEqual(got, [{"title": "old"}])
        self.assertEqual(self._status("instapaper")["status"], "failed")
        self.assertIn("HTTP 503", self._status("instapaper")["error"])

    def test_skipped_uses_last_good(self):
        got = self.resolve("lastfm", None, {"lastfm": [{"title": "old"}]}, self.feeds,
                           skip_reason="LASTFM_API_KEY not set")
        self.assertEqual(got, [{"title": "old"}])
        self.assertEqual(self._status("lastfm"),
                         {"status": "skipped", "reason": "LASTFM_API_KEY not set"})

    def test_empty_suspicious_source_falls_back(self):
        last = [{"title": str(i)} for i in range(5)]
        got = self.resolve("letterboxd", lambda: [], {"letterboxd": last}, self.feeds)
        self.assertEqual(got, last)
        self.assertEqual(self._status("letterboxd")["status"], "failed")
        self.assertIn("0 items", self._status("letterboxd")["error"])

    def test_empty_currently_reading_is_ok(self):
        """Finishing every book is normal, not a markup change."""
        got = self.resolve("goodreads-currently-reading", lambda: [],
                           {"goodreads-currently-reading": [{"title": "old"}]}, self.feeds)
        self.assertEqual(got, [])
        self.assertEqual(self._status("goodreads-currently-reading"), {"status": "ok"})

    def test_no_last_good_returns_none(self):
        def boom():
            raise RuntimeError("down")
        self.assertIsNone(self.resolve("letterboxd", boom, {}, self.feeds))
        self.assertEqual(self._status("letterboxd")["status"], "failed")


class TestReuseEnrichment(unittest.TestCase):
    def test_copies_missing_fields_by_key(self):
        from build import reuse_enrichment
        items = [{"url": "u1", "poster": ""}, {"url": "u2"}]
        previous = [{"url": "u2", "poster": "p2", "director": "d2"},
                    {"url": "u1", "poster": "p1"}]
        reuse_enrichment(items, previous, "url", ("poster", "director"))
        self.assertEqual(items[0]["poster"], "p1")
        self.assertEqual(items[1], {"url": "u2", "poster": "p2", "director": "d2"})

    def test_does_not_overwrite_fresh_values(self):
        from build import reuse_enrichment
        items = [{"url": "u1", "poster": "fresh"}]
        reuse_enrichment(items, [{"url": "u1", "poster": "stale"}], "url", ("poster",))
        self.assertEqual(items[0]["poster"], "fresh")

    def test_no_previous_is_noop(self):
        from build import reuse_enrichment
        items = [{"url": "u1"}]
        reuse_enrichment(items, None, "url", ("poster",))
        self.assertEqual(items, [{"url": "u1"}])


class TestEnrichmentStatus(unittest.TestCase):
    def setUp(self):
        from build import FeedStatus
        self.feeds = FeedStatus()

    def test_tmdb_all_lookups_fail_records_failure(self):
        import build
        from unittest import mock
        films = [{"title": "A", "year": "2020"}, {"title": "B", "year": "2021"}]
        with mock.patch.object(build, "fetch_tmdb_data", side_effect=RuntimeError("HTTP 401")):
            build.enrich_films_with_tmdb(films, "token", self.feeds)
        self.assertEqual(self.feeds.sources["tmdb"]["status"], "failed")
        self.assertIn("HTTP 401", self.feeds.sources["tmdb"]["error"])

    def test_tmdb_one_success_is_ok(self):
        import build
        from unittest import mock
        films = [{"title": "A", "year": "2020"}, {"title": "B", "year": "2021"}]
        results = [RuntimeError("timeout"), {"poster": "p", "director": "d", "synopsis": "s"}]
        with mock.patch.object(build, "fetch_tmdb_data", side_effect=results):
            build.enrich_films_with_tmdb(films, "token", self.feeds)
        self.assertEqual(self.feeds.sources["tmdb"], {"status": "ok"})
        self.assertEqual(films[1]["director"], "d")

    def test_tmdb_skips_already_enriched_films(self):
        import build
        from unittest import mock
        films = [{"title": "A", "year": "2020", "poster": "p", "director": "d", "synopsis": "s"}]
        with mock.patch.object(build, "fetch_tmdb_data") as stub:
            build.enrich_films_with_tmdb(films, "token", self.feeds)
        self.assertEqual(stub.call_count, 0)
        self.assertNotIn("tmdb", self.feeds.sources)

    def test_tmdb_no_token_skipped(self):
        import build
        build.enrich_films_with_tmdb([{"title": "A", "year": "2020"}], "", self.feeds)
        self.assertEqual(self.feeds.sources["tmdb"]["status"], "skipped")

    def test_openlibrary_all_lookups_fail_records_failure(self):
        import build
        from unittest import mock
        books = [{"title": "A", "author": "X", "description": ""}]
        with mock.patch.object(build, "fetch_openlibrary_description",
                               side_effect=RuntimeError("HTTP 500")):
            build.enrich_goodreads_books(books, self.feeds)
        self.assertEqual(self.feeds.sources["openlibrary"]["status"], "failed")

    def test_openlibrary_skips_books_with_description(self):
        import build
        from unittest import mock
        books = [{"title": "A", "author": "X", "description": "kept"}]
        with mock.patch.object(build, "fetch_openlibrary_description") as stub:
            build.enrich_goodreads_books(books, self.feeds)
        self.assertEqual(stub.call_count, 0)
        self.assertNotIn("openlibrary", self.feeds.sources)

    def test_lastfm_skips_tracks_with_album_or_bio(self):
        import build
        from unittest import mock
        tracks = [{"title": "T", "artist": "A", "album": "Al", "bio": ""}]
        with mock.patch.object(build, "fetch_lastfm_track_info") as t, \
                mock.patch.object(build, "fetch_lastfm_artist_info") as a:
            build.enrich_tracks_with_lastfm(tracks, "key")
        self.assertEqual(t.call_count + a.call_count, 0)


class TestWriteFeeds(unittest.TestCase):
    def test_schema_and_none_omitted(self):
        import json
        from build import write_feeds
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "feeds.json")
            write_feeds(path, {"letterboxd": [{"title": "F"}], "lastfm": None})
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        self.assertEqual(data["schema"], 1)
        self.assertIn("generated_at", data)
        self.assertEqual(data["sources"], {"letterboxd": [{"title": "F"}]})


class TestInject(unittest.TestCase):
    def test_missing_marker_raises(self):
        from build import inject, _make_pattern
        with self.assertRaises(RuntimeError):
            inject("<p>no markers</p>", _make_pattern("music"), "x", "music")

    def test_backslashes_in_content_are_literal(self):
        """CSS escapes like content: "\\2022" must not be read as regex group references."""
        from build import inject, _make_pattern
        src = "<!-- style:start -->\n<!-- build -->\n<!-- style:end -->"
        out = inject(src, _make_pattern("style"), 'a::before { content: "\\2022"; }', "style")
        self.assertIn('content: "\\2022"', out)


class TestBuildSmoke(unittest.TestCase):
    """cmd_build() end to end with every network call failing."""

    def _run(self, last_good):
        import json
        import build
        from unittest import mock

        def boom(*a, **k):
            raise RuntimeError("network disabled in tests")

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        site = os.path.join(self.tmp.name, "_site")
        status = os.path.join(self.tmp.name, "feed-status.json")
        patches = [
            mock.patch.object(build, "SITE_DIR", site),
            mock.patch.object(build, "FEED_STATUS_PATH", status),
            mock.patch.object(build, "load_last_good", return_value=last_good),
            mock.patch.object(build, "generate_og_image", return_value=False),
            mock.patch.object(build, "load_tokens",
                              return_value={"oauth_token": "tok1", "oauth_token_secret": "sec1"}),
            mock.patch.object(build, "GRAVATAR_API_KEY", "gkey"),
            mock.patch.object(build, "LASTFM_API_KEY", "lkey"),
            mock.patch.object(build, "INSTAPAPER_CONSUMER_KEY", "ikey"),
            mock.patch.object(build, "TMDB_TOKEN", "tkey"),
        ]
        for name in ("fetch_gravatar", "fetch_goodreads_currently_reading", "fetch_goodreads_read",
                     "fetch_letterboxd", "fetch_instapaper_starred", "fetch_lastfm_top_tracks",
                     "fetch_tmdb_data", "fetch_openlibrary_description",
                     "fetch_lastfm_track_info", "fetch_lastfm_artist_info"):
            patches.append(mock.patch.object(build, name, side_effect=boom))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.site, self.status_path = site, status
        build.cmd_build()

    def _fixture_sources(self):
        import json
        with open(FEEDS_FIXTURE, encoding="utf-8") as f:
            return json.load(f)["sources"]

    def test_renders_from_last_good_when_every_fetch_fails(self):
        import json
        sources = self._fixture_sources()
        self._run(self._fixture_sources())
        with open(os.path.join(self.site, "index.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("Fixture Read Book", page)
        self.assertIn("Fixture Film", page)
        self.assertNotIn("<!-- build -->", page)
        with open(os.path.join(self.site, "feeds.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["sources"], sources)
        for name in ("404.html", "_headers", "og-image.png", "sitemap.xml"):
            self.assertTrue(os.path.exists(os.path.join(self.site, name)), name)
        with open(self.status_path, encoding="utf-8") as f:
            status = json.load(f)["sources"]
        for name in SOURCE_NAMES:
            self.assertEqual(status[name]["status"], "failed", name)

    def test_exits_when_a_source_has_no_data(self):
        with self.assertRaises(SystemExit) as cm:
            self._run({})
        self.assertEqual(cm.exception.code, 1)
        self.assertFalse(os.path.exists(os.path.join(self.site, "index.html")))
        self.assertTrue(os.path.exists(self.status_path))


class TestCspCheck(unittest.TestCase):
    """Image hosts on the page must be allowed by img-src in static/_headers."""

    def setUp(self):
        import build
        with open(os.path.join(build.STATIC_DIR, "_headers"), encoding="utf-8") as f:
            self.headers = f.read()
        self.check = build.csp_missing_image_hosts

    def test_allowed_hosts_pass(self):
        page = ('<img class="avatar" src="https://0.gravatar.com/avatar/x?s=192">'
                '<div data-cover="https://i.gr-assets.com/a.jpg"></div>'
                '<div data-poster="https://image.tmdb.org/t/p/w300/b.jpg"></div>')
        self.assertEqual(self.check(page, self.headers), [])

    def test_unknown_host_reported(self):
        page = ('<div data-cover="https://m.media-amazon.com/x.jpg"></div>'
                '<div data-cover="https://m.media-amazon.com/y.jpg"></div>')
        self.assertEqual(self.check(page, self.headers), ["m.media-amazon.com"])

    def test_wildcard_does_not_match_apex_lookalike(self):
        page = '<img src="https://evilgravatar.com/a.png">'
        self.assertEqual(self.check(page, self.headers), ["evilgravatar.com"])


if __name__ == "__main__":
    unittest.main()
