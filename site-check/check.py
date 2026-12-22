"""Check a website you own and write a short report: python check.py https://example.com

Finds broken links, missing titles and descriptions, images without alternative text, slow pages and unencrypted links.
Read only, one request at a time, follows robots.txt. Python 3.10+, no dependency.
"""
import argparse
import html
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from html.parser import HTMLParser
from pathlib import Path

AGENT = "site-check/1.0"
SLOW = 2.0


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.title, self.description, self.no_alt, self.lang, self._in_title = [], "", "", 0, "", False

    def handle_starttag(self, tag, attributes):
        a = dict(attributes)
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        elif tag == "title" and not self.title:
            self._in_title = True
        elif tag == "meta" and (a.get("name") or "").lower() == "description":
            self.description = (a.get("content") or "").strip()
        elif tag == "img" and "alt" not in a:  # alt="" is correct for a decorative image
            self.no_alt += 1
        elif tag == "html":
            self.lang = a.get("lang") or ""

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def fetch(url):
    """Return (status, seconds, html or '', final url). Status 0 means no answer."""
    start = time.monotonic()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=15) as answer:
            is_page = answer.headers.get_content_type() == "text/html"
            body = answer.read(2_000_000).decode(answer.headers.get_content_charset() or "utf-8", "replace") if is_page else ""
            return answer.status, time.monotonic() - start, body, answer.url
    except urllib.error.HTTPError as e:
        e.close()
        return e.code, time.monotonic() - start, "", url
    except (OSError, ValueError, LookupError):
        return 0, time.monotonic() - start, "", url


def normal(base, link):
    try:
        u = urllib.parse.urlsplit(urllib.parse.urljoin(base, link.strip()))
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or not u.netloc:
        return None
    return urllib.parse.urlunsplit((u.scheme, u.netloc.lower(), urllib.parse.quote(u.path or "/", safe="/%:@!$&'()*+,;=~-._"), u.query, ""))


def crawl(start, limit=50, pause=0.2, get=fetch, robots=None):
    """Return (pages read, issues). An issue is (importance, page, sentence); importance 1 is the most urgent."""
    start = normal(start, "")
    if start is None:
        raise ValueError("Give a full address, such as https://example.com")
    site = urllib.parse.urlsplit(start).netloc
    queue, seen, sources, issues, titles, pages = [start], {start}, {}, [], {}, 0
    while queue and len(seen) <= limit * 10:
        url = queue.pop(0)
        internal = urllib.parse.urlsplit(url).netloc == site
        if robots and internal and not robots.can_fetch(AGENT, url) or internal and pages >= limit:
            continue
        status, seconds, body, final = get(url)
        time.sleep(pause)
        source = sources.get(url, url)
        if status == 0 or status in (404, 410) or status >= 500:
            issues.append((1, source, f"Broken link to {url} ({status or 'no answer'})"))
            continue
        if not internal or not body or urllib.parse.urlsplit(final).netloc.lower() != site:
            continue  # other sites are only tested, never read
        pages += 1
        page = Page()
        page.feed(body)
        title = " ".join(page.title.split())
        if not title:
            issues.append((1, url, "No title: search engines show a poor result"))
        elif title in titles:
            issues.append((3, url, f"Same title as {titles[title]}"))
        else:
            titles[title] = url
        if not page.description:
            issues.append((2, url, "No description for search engines"))
        if page.no_alt:
            issues.append((2, url, f"{page.no_alt} image(s) without alternative text, unreadable for blind visitors"))
        if not page.lang:
            issues.append((3, url, "Language of the page not declared"))
        if seconds > SLOW:
            issues.append((2, url, f"Slow answer: {seconds:.1f} s"))
        for link in dict.fromkeys(page.links):
            target = normal(final, link)
            if target is None:
                continue
            if url.startswith("https:") and target.startswith("http:"):
                issues.append((2, url, f"Unencrypted link to {target}"))
            if target not in seen:
                seen.add(target)
                sources[target] = url
                queue.append(target)
    return pages, sorted(issues)


def report(start, pages, issues):
    names = {1: "Fix first", 2: "Worth fixing", 3: "Minor"}
    parts = []
    for level, name in names.items():
        rows = "".join(f"<li>{html.escape(text)}<br><small>{html.escape(page)}</small></li>" for n, page, text in issues if n == level)
        if rows:
            parts.append(f"<h2>{name}</h2><ul>{rows}</ul>")
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Report for {html.escape(start)}</title>
<style>body{{font:17px/1.5 system-ui,sans-serif;max-width:44rem;margin:2rem auto;padding:0 1rem;color:#1b1f24}}li{{margin:.7rem 0;overflow-wrap:anywhere}}small{{color:#59636e}}</style>
<h1>{html.escape(start)}</h1><p>{pages} page(s) read, {len(issues)} point(s) found.</p>{''.join(parts) or '<p>Nothing to fix among the points checked.</p>'}</html>
"""


def main():
    parser = argparse.ArgumentParser(description="Check a website you own.")
    parser.add_argument("url")
    parser.add_argument("--pages", type=int, default=50, help="maximum number of pages to read")
    parser.add_argument("--out", type=Path, default=Path("report.html"))
    args = parser.parse_args()
    robots = urllib.robotparser.RobotFileParser()
    status, _, _, _ = fetch(urllib.parse.urljoin(args.url, "/robots.txt"))
    if status == 200:
        with urllib.request.urlopen(urllib.request.Request(urllib.parse.urljoin(args.url, "/robots.txt"), headers={"User-Agent": AGENT}), timeout=15) as f:
            robots.parse(f.read(500_000).decode("utf-8", "replace").splitlines())
    else:
        robots.allow_all = True
    try:
        pages, issues = crawl(args.url, args.pages, robots=robots)
    except ValueError as e:
        parser.error(str(e))
    if not pages:
        parser.exit(1, f"No page could be read at {args.url}\n")
    args.out.write_text(report(args.url, pages, issues), encoding="utf-8")
    print(f"{pages} page(s) read, {len(issues)} point(s) found: {args.out}")


if __name__ == "__main__":
    main()
