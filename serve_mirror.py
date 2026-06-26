from __future__ import annotations

import hashlib
import mimetypes
import os
from functools import lru_cache
from http import HTTPStatus
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import requests


ROOT = Path(__file__).resolve().parent
ORIGIN = "https://ovopainting.com"


@lru_cache(maxsize=256)
def origin_fetch(path: str, query: str = "") -> bytes:
    url = f"{ORIGIN}{path}"
    if query:
        url += f"?{query}"
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    return response.content


class MirrorHandler(SimpleHTTPRequestHandler):
    def translate_path(self, path: str) -> str:
        parsed = urlparse(path)
        route = parsed.path
        if route == "/":
            return str(ROOT / "index.html")
        if route.endswith("/"):
            return str((ROOT / route.lstrip("/") / "index.html"))
        return str(ROOT / route.lstrip("/"))

    def log_message(self, format: str, *args) -> None:
        pass

    def send_bytes(self, data: bytes, path: str, ctype: str | None = None) -> None:
        self.send_response(HTTPStatus.OK)
        ctype = ctype or mimetypes.guess_type(path)[0] or "application/octet-stream"
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        if self.path.startswith("/api/issues/report"):
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_GET(self):
        parsed = urlparse(self.path)
        route = parsed.path

        if route == "/_next/image":
            params = parse_qs(parsed.query)
            image_url = params.get("url", [""])[0]
            if image_url:
                image_path = unquote(image_url)
                # Absolute http(s) URL: fetch directly, cache with upstream Content-Type.
                if image_path.startswith(("http://", "https://")):
                    cache_key = hashlib.sha256(image_path.encode()).hexdigest()
                    cache_dir = ROOT / ".next_img_cache"
                    cache_file = cache_dir / cache_key
                    mime_file = cache_dir / f"{cache_key}.mime"
                    if cache_file.exists() and mime_file.exists():
                        data = cache_file.read_bytes()
                        ctype = mime_file.read_text()
                    else:
                        resp = requests.get(image_path, timeout=30)
                        resp.raise_for_status()
                        data = resp.content
                        ctype = resp.headers.get("Content-Type", "") or mimetypes.guess_type(image_path)[0] or "application/octet-stream"
                        cache_dir.mkdir(parents=True, exist_ok=True)
                        cache_file.write_bytes(data)
                        mime_file.write_text(ctype)
                    self.send_bytes(data, image_path, ctype=ctype)
                    return
                local = ROOT / image_path.lstrip("/")
                if local.exists():
                    self.send_bytes(local.read_bytes(), image_path)
                    return
                try:
                    data = origin_fetch(image_path)
                    local.parent.mkdir(parents=True, exist_ok=True)
                    local.write_bytes(data)
                    self.send_bytes(data, image_path)
                    return
                except Exception:
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        clean_route = route
        if clean_route.startswith("/_next/static/"):
            clean_route = clean_route.split("?", 1)[0]

        local = Path(self.translate_path(clean_route))
        if local.is_dir():
            local = local / "index.html"

        if local.exists():
            data = local.read_bytes()
            self.send_bytes(data, str(local))
            return

        # Same-site fallback: fetch the missing asset/page once, cache it, serve it.
        try:
            data = origin_fetch(clean_route, parsed.query)
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_bytes(data)
            self.send_bytes(data, str(local))
            return
        except Exception:
            self.send_error(HTTPStatus.NOT_FOUND)


def main() -> None:
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("127.0.0.1", port), MirrorHandler)
    print(f"Serving mirrored site on http://127.0.0.1:{port}/")
    server.serve_forever()


if __name__ == "__main__":
    main()
