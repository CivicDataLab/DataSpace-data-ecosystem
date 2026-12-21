"""Read-only client for the DataKeep Django admin.

Signs in once (the only POST), then refuses every method but GET. Credentials come from `.env`
(`django_user`, `django_pass`) at runtime and are never printed or logged.
"""

from __future__ import annotations

import re
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

import httpx
from dotenv import dotenv_values

BASE = "https://api.datakeep.civicdays.in"
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
PAUSE_SECONDS = 0.5


class ReadOnlyAdmin:
    def __init__(self, base: str = BASE) -> None:
        self.base = base
        self._signed_in = False
        self._last = 0.0
        self.http = httpx.Client(
            base_url=base,
            headers={"User-Agent": "cdl-title-audit/0.1"},
            follow_redirects=True,
            timeout=60,
        )

    def _pace(self) -> None:
        wait = PAUSE_SECONDS - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def get(self, path: str, **params: str) -> httpx.Response:
        self._pace()
        response = self.http.get(path, params=params or None)
        response.raise_for_status()
        if "/admin/login/" in str(response.url) and self._signed_in:
            raise RuntimeError("session lost: redirected to the admin login page")
        return response

    def request(self, *args: object, **kwargs: object) -> None:
        raise RuntimeError("read-only audit: only GET is allowed")

    def sign_in(self) -> None:
        if self._signed_in:
            return
        env = dotenv_values(ENV_FILE)
        user, password = env.get("django_user"), env.get("django_pass")
        if not user or not password:
            raise RuntimeError("django_user / django_pass missing from .env")
        page = self.get("/admin/login/", next="/admin/")
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.text)
        if not token:
            raise RuntimeError("no CSRF token on the login page")
        self._pace()
        response = self.http.post(
            "/admin/login/?next=/admin/",
            data={
                "csrfmiddlewaretoken": token.group(1),
                "username": user,
                "password": password,
                "next": "/admin/",
            },
            headers={"Referer": urljoin(self.base, "/admin/login/")},
        )
        del user, password, env
        if "/admin/login/" in str(response.url) or 'id="login-form"' in response.text:
            raise RuntimeError(f"sign-in refused (HTTP {response.status_code})")
        self._signed_in = True


class LinkParser(HTMLParser):
    """Collects (href, text) of every <a>."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._text).split())))
            self._href = None


def links(html: str) -> list[tuple[str, str]]:
    parser = LinkParser()
    parser.feed(html)
    return parser.links
