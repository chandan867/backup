from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse, unquote

import requests
from bs4 import BeautifulSoup


BASE = "https://ovopainting.com"
ALLOWED_HOSTS = {"ovopainting.com", "www.ovopainting.com"}
ROOT = Path(__file__).resolve().parent
SITEMAP_FILE = ROOT / "urls.txt"


session = requests.Session()
session.headers.update({"User-Agent": "Mozilla/5.0 (offline mirror)"})

url_to_local: dict[str, str] = {}
downloaded: set[str] = set()
css_queue: list[str] = []


def is_allowed(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and parsed.netloc in ALLOWED_HOSTS


def normalize(url: str, current: str | None = None) -> str | None:
    if not url:
        return None
    url = url.strip()
    if url.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
        return None
    absolute = urljoin(current or BASE, url)
    parsed = urlparse(absolute)
    if parsed.netloc not in ALLOWED_HOSTS:
        return None
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path or "/", "", parsed.query, ""))


def page_local_path(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path or "/"
    if path == "/":
        local = "index.html"
    elif path.endswith("/"):
        local = path.lstrip("/") + "index.html"
    else:
        _, ext = os.path.splitext(path)
        local = path.lstrip("/") + ("" if ext else "/index.html")
    return local


def asset_local_path(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.lstrip("/") or "index"
    root, ext = os.path.splitext(path)
    if parsed.path == "/_next/image" and parsed.query:
        digest = hashlib.sha1(parsed.query.encode("utf-8")).hexdigest()[:12]
        return f"{root}__q{digest}{ext or ''}"
    return path if ext else f"{path}.bin"


def local_path_for(url: str) -> str:
    if url not in url_to_local:
        parsed = urlparse(url)
        is_page = not parsed.path.endswith(tuple([".css", ".js", ".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif", ".ico", ".woff", ".woff2", ".ttf", ".eot", ".mp4", ".webm"])) and parsed.path != "/_next/image"
        url_to_local[url] = page_local_path(url) if is_page else asset_local_path(url)
    return url_to_local[url]


def rel_link(from_url: str, to_url: str, page: bool = False) -> str:
    target = local_path_for(to_url)
    if page:
        target = target[:-10] if target.endswith("index.html") else target
    start = ROOT / local_path_for(from_url)
    start_dir = start.parent if start.name == "index.html" else start
    rel = os.path.relpath(ROOT / target, start=start_dir)
    if page and rel == ".":
        return "./"
    if page and not rel.endswith("/"):
        rel += "/"
    return rel


def fetch(url: str) -> requests.Response:
    response = session.get(url, timeout=45)
    response.raise_for_status()
    return response


def save_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def collect_css_urls(css_text: str, base_url: str) -> list[str]:
    found: list[str] = []
    for match in re.finditer(r'url\(([^)]+)\)', css_text, re.I):
        raw = match.group(1).strip('"\' ')
        normalized = normalize(raw, base_url)
        if normalized:
            found.append(normalized)
    for match in re.finditer(r'@import\s+(?:url\()?(["\']?)([^"\')]+)\1\)?', css_text, re.I):
        normalized = normalize(match.group(2), base_url)
        if normalized:
            found.append(normalized)
    return found


def queue_asset(url: str) -> None:
    if url in downloaded:
        return
    if url not in css_queue:
        css_queue.append(url)


def rewrite_srcset(value: str, current_url: str) -> str:
    parts = []
    for item in [p.strip() for p in value.split(",") if p.strip()]:
        bits = item.split()
        asset = normalize(bits[0], current_url)
        if asset:
            bits[0] = rel_link(current_url, asset, page=False)
        parts.append(" ".join(bits))
    return ", ".join(parts)


def rewrite_html(html: str, page_url: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(True):
        for attr in ("href", "src", "poster"):
            if not tag.has_attr(attr):
                continue
            normalized = normalize(tag.get(attr), page_url)
            if not normalized:
                continue
            if attr == "href" and tag.name == "a":
                tag[attr] = rel_link(page_url, normalized, page=True)
            else:
                tag[attr] = rel_link(page_url, normalized, page=False)
        if tag.has_attr("srcset"):
            tag["srcset"] = rewrite_srcset(tag["srcset"], page_url)
    return str(soup)


def download_asset(url: str) -> None:
    local = ROOT / local_path_for(url)
    if local.exists() and url in downloaded:
        return
    response = fetch(url)
    local.parent.mkdir(parents=True, exist_ok=True)
    content_type = response.headers.get("content-type", "")
    if "text/css" in content_type or local.suffix == ".css":
        text = response.text
        save_text(local, text)
        for extra in collect_css_urls(text, url):
            queue_asset(extra)
    elif content_type.startswith("text/") or local.suffix in {".js", ".json", ".txt", ".xml", ".svg"}:
        save_text(local, response.text)
    else:
        local.write_bytes(response.content)
    downloaded.add(url)


def download_page(url: str) -> None:
    local = ROOT / local_path_for(url)
    if local.exists() and url in downloaded:
        return
    response = fetch(url)
    html = response.text
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(True):
        for attr in ("src", "href", "poster"):
            if not tag.has_attr(attr):
                continue
            normalized = normalize(tag.get(attr), url)
            if not normalized:
                continue
            if attr == "href" and tag.name == "a":
                continue
            queue_asset(normalized)
        if tag.has_attr("srcset"):
            for item in [p.strip() for p in tag["srcset"].split(",") if p.strip()]:
                normalized = normalize(item.split()[0], url)
                if normalized:
                    queue_asset(normalized)
        if tag.name == "link" and tag.get("rel") and "stylesheet" in tag.get("rel"):
            normalized = normalize(tag.get("href"), url)
            if normalized:
                queue_asset(normalized)
        if tag.name == "script" and tag.get("src"):
            normalized = normalize(tag.get("src"), url)
            if normalized:
                queue_asset(normalized)
    rewritten = rewrite_html(html, url)
    save_text(local, rewritten)
    downloaded.add(url)


def main() -> None:
    sitemap_urls = [line.strip() for line in SITEMAP_FILE.read_text().splitlines() if line.strip()]
    for url in sitemap_urls:
        if is_allowed(url):
            local_path_for(url)
    for url in sitemap_urls:
        if is_allowed(url):
            download_page(url)
    while css_queue:
        asset = css_queue.pop(0)
        if asset not in downloaded:
            download_asset(asset)

    print(f"Pages downloaded: {sum(1 for u in downloaded if local_path_for(u).endswith('index.html'))}")
    print(f"Assets downloaded: {len(downloaded) - sum(1 for u in downloaded if local_path_for(u).endswith('index.html'))}")


if __name__ == "__main__":
    main()
