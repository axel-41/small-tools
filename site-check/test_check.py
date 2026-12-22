import functools
import http.server
import tempfile
import threading
import unittest
from pathlib import Path

import check

GOOD = '<html lang="en"><title>{t}</title><meta name="description" content="d">{b}</html>'
SITE = {
    "https://shop.test/": (200, .1, GOOD.format(t="Home", b='<a href="/a#x">A</a><a href="gone">x</a><a href="mailto:a@b.c">m</a><a href="http://other.test/">o</a><a href="http://[bad">b</a>')),
    "https://shop.test/a": (200, 3, '<title> </title><img src="1.png"><img src="2.png" alt=""><a href="/">home</a><a href="/private">p</a>'),
    "http://other.test/": (200, .1, '<a href="/never-read">z</a>'),
}


def get(url):
    status, seconds, body = SITE.get(url, (404, .1, ""))
    return status, seconds, body, url


class CheckTest(unittest.TestCase):
    def test_issues(self):
        asked = []
        pages, issues = check.crawl("https://shop.test", pause=0, get=lambda u: asked.append(u) or get(u))
        texts = [t for _, _, t in issues]
        self.assertEqual(pages, 2)
        for expected in ("Broken link to https://shop.test/gone (404)", "No title: search engines show a poor result", "Slow answer: 3.0 s",
                         "Unencrypted link to http://other.test/"):
            self.assertIn(expected, texts)
        self.assertTrue(any(t.startswith("1 image(s)") for t in texts))
        self.assertNotIn("http://other.test/never-read", asked)
        self.assertEqual(len(asked), len(set(asked)))

    def test_robots_and_limit(self):
        robots = check.urllib.robotparser.RobotFileParser()
        robots.parse(["User-agent: *", "Disallow: /private"])
        asked = []
        check.crawl("https://shop.test/", pause=0, get=lambda u: asked.append(u) or get(u), robots=robots)
        self.assertNotIn("https://shop.test/private", asked)
        self.assertEqual(check.crawl("https://shop.test/", limit=1, pause=0, get=get)[0], 1)

    def test_report_escapes_the_site_text(self):
        self.assertNotIn("<script>", check.report("https://shop.test", 1, [(1, "p", "<script>")]))

    def test_real_server(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "index.html").write_text(GOOD.format(t="Hi", b='<a href="missing.html">m</a>'), encoding="utf-8")

            class Quiet(http.server.SimpleHTTPRequestHandler):
                def log_message(self, *args):
                    pass

            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=folder))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            pages, issues = check.crawl(f"http://127.0.0.1:{server.server_port}", pause=0)
            server.shutdown()
            server.server_close()
        self.assertEqual((pages, len(issues)), (1, 1))
        self.assertIn("missing.html (404)", issues[0][2])


if __name__ == "__main__":
    unittest.main()
