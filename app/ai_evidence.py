"""Corroborate quoted web evidence against the body of an opened public page."""
import http.client
import ipaddress
import re
import socket
import ssl
import unicodedata
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

MAX_BODY = 1_500_000
TLS = ssl.create_default_context()


class PageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignored = []
        self.block = {"article", "div", "footer", "h1", "h2", "h3", "li", "main", "nav", "p", "section", "td", "br"}

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "template", "svg"}:
            self.ignored.append(tag)
        elif tag in self.block and not self.ignored:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if self.ignored and tag == self.ignored[-1]:
            self.ignored.pop()
        elif tag in self.block and not self.ignored:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def normalized(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = text.translate(str.maketrans("‘’“”", "''\"\""))
    return re.sub(r"\s+", " ", text).strip()


def public_https(url):
    if not isinstance(url, str) or len(url) > 2048 or any(c.isspace() or ord(c) < 32 for c in url):
        return False
    try:
        parsed = urlsplit(url)
        return bool(parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password
                    and not parsed.fragment and parsed.port in (None, 443))
    except ValueError:
        return False


def read_public_page(url):
    for _attempt in range(3):
        if not public_https(url):
            return None
        parsed = urlsplit(url)
        host = parsed.hostname.encode("idna").decode()
        addresses = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
            return None
        address = addresses[0][4][0]
        connection = http.client.HTTPSConnection(host, timeout=5, context=TLS)
        connection._create_connection = lambda _remote, timeout, source: socket.create_connection((address, 443), timeout)
        try:
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            connection.request("GET", path, headers={"Accept": "text/html,text/plain", "User-Agent": "KnowledgeLibrary/1.0"})
            response = connection.getresponse()
            if response.status in {301, 302, 303, 307, 308} and response.getheader("Location"):
                url = urljoin(url, response.getheader("Location"))
                continue
            if response.status != 200:
                return None
            kind = response.headers.get_content_type()
            if kind not in {"text/html", "text/plain", "application/xhtml+xml"}:
                return None
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                return None
            raw = response.read(MAX_BODY + 1)
            if len(raw) > MAX_BODY:
                return None
            decoded = raw.decode(response.headers.get_content_charset("utf-8"), errors="replace")
            if kind == "text/plain":
                return normalized(decoded), url
            parser = PageText()
            parser.feed(decoded)
            parser.close()
            return normalized("".join(parser.parts)), url
        finally:
            connection.close()
    return None


def corroborate(candidates, opened):
    citations = {}
    for source in candidates[:3]:
        if not isinstance(source, dict):
            continue
        url = source.get("url")
        quote = source.get("excerpt")
        if not public_https(url) or url not in opened or not isinstance(quote, str):
            continue
        quote = quote.strip()
        if not 20 <= len(quote) <= 180:
            continue
        try:
            page = read_public_page(url)
        except (OSError, http.client.HTTPException, UnicodeError, LookupError, ValueError):
            page = None
        if not page or normalized(quote) not in page[0]:
            continue
        citations[url] = {
            "url": page[1], "title": opened[url] or urlsplit(url).hostname,
            "excerpt": quote, "checked_at": datetime.now(timezone.utc).isoformat(), "state": "verified",
        }
    return citations
