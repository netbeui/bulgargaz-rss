#!/usr/bin/env python3
"""Generate an RSS 2.0 feed from Bulgargaz press releases."""

from __future__ import annotations

import os
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime
from email.utils import format_datetime
from pathlib import Path
from typing import Iterable
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

SOURCE_URL = os.getenv(
    "SOURCE_URL", "https://www.bulgargaz.bg/bg/news/press_message"
)
OUTPUT_FILE = Path(os.getenv("OUTPUT_FILE", "docs/feed.xml"))
MAX_ITEMS = max(1, int(os.getenv("MAX_ITEMS", "20")))
INDEX_PAGES = max(1, int(os.getenv("INDEX_PAGES", "3")))
TIMEOUT = int(os.getenv("HTTP_TIMEOUT", "25"))

FEED_TITLE = os.getenv("FEED_TITLE", "Булгаргаз – Прессъобщения")
FEED_DESCRIPTION = os.getenv(
    "FEED_DESCRIPTION", "Последни прессъобщения и новини от Булгаргаз ЕАД"
)
USER_AGENT = os.getenv(
    "USER_AGENT",
    "Mozilla/5.0 (compatible; BulgargazRSS/1.0; +https://github.com/)",
)

ARTICLE_PATH_RE = re.compile(r"^/bg/news/(\d+)/?$")
BG_DATE_RE = re.compile(
    r"\b(\d{1,2})\s+"
    r"(януари|февруари|март|април|май|юни|юли|август|септември|октомври|ноември|декември)\s+"
    r"(\d{4})\b",
    re.IGNORECASE,
)
BG_MONTHS = {
    "януари": 1,
    "февруари": 2,
    "март": 3,
    "април": 4,
    "май": 5,
    "юни": 6,
    "юли": 7,
    "август": 8,
    "септември": 9,
    "октомври": 10,
    "ноември": 11,
    "декември": 12,
}
SOFIA = ZoneInfo("Europe/Sofia")


@dataclass(frozen=True)
class Article:
    title: str
    url: str
    published: datetime
    description: str = ""


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def make_session() -> requests.Session:
    retry = Retry(
        total=4,
        connect=4,
        read=4,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        respect_retry_after_header=True,
    )
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "bg,en;q=0.8"})
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.mount("http://", HTTPAdapter(max_retries=retry))
    return session


def fetch(session: requests.Session, url: str) -> str:
    response = session.get(url, timeout=TIMEOUT)
    response.raise_for_status()
    if not response.encoding or response.encoding.lower() == "iso-8859-1":
        response.encoding = response.apparent_encoding or "utf-8"
    return response.text


def with_page(url: str, page: int) -> str:
    if page <= 1:
        return url
    parsed = urlparse(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query["page"] = str(page)
    return urlunparse(parsed._replace(query=urlencode(query)))


def extract_article_links(html: str, base_url: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    links: list[str] = []
    seen: set[str] = set()

    for anchor in soup.find_all("a", href=True):
        absolute = urljoin(base_url, anchor.get("href", ""))
        parsed = urlparse(absolute)
        if parsed.netloc != urlparse(base_url).netloc:
            continue
        if not ARTICLE_PATH_RE.match(parsed.path):
            continue
        normalized = urlunparse(parsed._replace(query="", fragment=""))
        if normalized not in seen:
            seen.add(normalized)
            links.append(normalized)
    return links


def parse_bg_date(text: str) -> datetime | None:
    match = BG_DATE_RE.search(text)
    if not match:
        return None
    day, month_name, year = match.groups()
    return datetime(
        int(year), BG_MONTHS[month_name.lower()], int(day), 12, 0, tzinfo=SOFIA
    )


def first_useful_paragraph(soup: BeautifulSoup, h1) -> str:
    # Prefer a standard metadata description when the site provides one.
    for attrs in (
        {"name": "description"},
        {"property": "og:description"},
        {"name": "twitter:description"},
    ):
        meta = soup.find("meta", attrs=attrs)
        if meta and meta.get("content"):
            text = clean_text(meta["content"])
            if len(text) >= 40 and text.lower() not in {"булгаргаз", "bulgargaz"}:
                return text[:1200]

    boilerplate = (
        "всички права запазени",
        "модул доставки",
        "зона за клиенти",
        "профил на купувача",
        "изработено от",
        "изработeно от",
    )

    # On Bulgargaz article pages, the article body follows the H1. Collect a
    # few meaningful paragraphs/list items and avoid footer/navigation text.
    if h1 is not None:
        chunks: list[str] = []
        for node in h1.find_all_next(["p", "li"], limit=30):
            text = clean_text(node.get_text(" ", strip=True))
            lowered = text.lower()
            if not text or len(text) < 25:
                continue
            if any(marker in lowered for marker in boilerplate):
                continue
            if BG_DATE_RE.fullmatch(text):
                continue
            chunks.append(text)
            if len(" ".join(chunks)) >= 700 or len(chunks) >= 3:
                break
        if chunks:
            return " ".join(chunks)[:1200]

    return ""


def parse_article(html: str, url: str) -> Article:
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.find("h1")
    title = clean_text(h1.get_text(" ", strip=True)) if h1 else ""
    if not title:
        title_tag = soup.find("title")
        title = clean_text(title_tag.get_text(" ", strip=True)) if title_tag else ""
        title = re.sub(r"\s*\|\s*Булгаргаз\s*$", "", title, flags=re.I)
    if not title:
        raise ValueError(f"Could not find article title: {url}")

    page_text = clean_text(soup.get_text(" ", strip=True))
    published = parse_bg_date(page_text)
    if published is None:
        raise ValueError(f"Could not find Bulgarian publication date: {url}")

    return Article(
        title=title,
        url=url,
        published=published,
        description=first_useful_paragraph(soup, h1),
    )


def collect_articles(session: requests.Session) -> list[Article]:
    article_urls: list[str] = []
    seen: set[str] = set()

    for page in range(1, INDEX_PAGES + 1):
        page_url = with_page(SOURCE_URL, page)
        html = fetch(session, page_url)
        for url in extract_article_links(html, SOURCE_URL):
            if url not in seen:
                seen.add(url)
                article_urls.append(url)
            if len(article_urls) >= MAX_ITEMS:
                break
        if len(article_urls) >= MAX_ITEMS:
            break

    if not article_urls:
        raise RuntimeError("No article links were found on the Bulgargaz news page.")

    articles: list[Article] = []
    for url in article_urls[:MAX_ITEMS]:
        try:
            articles.append(parse_article(fetch(session, url), url))
        except Exception as exc:  # keep the feed usable if one item is malformed
            print(f"WARNING: skipping {url}: {exc}", file=sys.stderr)

    if not articles:
        raise RuntimeError("Article links were found, but no article could be parsed.")

    def article_id(article: Article) -> int:
        match = ARTICLE_PATH_RE.match(urlparse(article.url).path)
        return int(match.group(1)) if match else 0

    articles.sort(key=lambda a: (a.published, article_id(a)), reverse=True)
    return articles[:MAX_ITEMS]


def indent_xml(element: ET.Element, level: int = 0) -> None:
    indent = "\n" + level * "  "
    if len(element):
        if not element.text or not element.text.strip():
            element.text = indent + "  "
        for child in element:
            indent_xml(child, level + 1)
        if not child.tail or not child.tail.strip():
            child.tail = indent
    if level and (not element.tail or not element.tail.strip()):
        element.tail = indent


def build_rss(articles: Iterable[Article]) -> bytes:
    articles = list(articles)
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = FEED_TITLE
    ET.SubElement(channel, "link").text = SOURCE_URL
    ET.SubElement(channel, "description").text = FEED_DESCRIPTION
    ET.SubElement(channel, "language").text = "bg"
    ET.SubElement(channel, "generator").text = "BulgargazRSS"

    if articles:
        ET.SubElement(channel, "lastBuildDate").text = format_datetime(articles[0].published)

    for article in articles:
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = article.title
        ET.SubElement(item, "link").text = article.url
        guid = ET.SubElement(item, "guid", {"isPermaLink": "true"})
        guid.text = article.url
        ET.SubElement(item, "pubDate").text = format_datetime(article.published)
        if article.description:
            ET.SubElement(item, "description").text = article.description

    indent_xml(rss)
    return ET.tostring(rss, encoding="utf-8", xml_declaration=True)


def atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="wb", dir=path.parent, prefix=path.name + ".", delete=False
    ) as tmp:
        tmp.write(content)
        temp_name = tmp.name
    Path(temp_name).replace(path)


def main() -> int:
    session = make_session()
    articles = collect_articles(session)
    rss = build_rss(articles)
    atomic_write(OUTPUT_FILE, rss)
    print(f"Wrote {len(articles)} items to {OUTPUT_FILE}")
    print(f"Newest: {articles[0].published.date()} — {articles[0].title}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
