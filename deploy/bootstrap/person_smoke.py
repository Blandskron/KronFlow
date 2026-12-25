"""A person of KronIAM who uses the CRM of a disposable Compose project over HTTPS, as a browser would. Called by smoke.py."""

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from html.parser import HTMLParser
from urllib.parse import urlencode, urljoin, urlsplit

from gateway_smoke import CRM, IDENTITY

# What a person does with the link that KronIAM sends to their email. This project sends none.
VERIFY = """
import os, sys, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()
from accounts.models import User
from django.utils import timezone
assert User.objects.filter(email=sys.argv[1]).update(email_verified_at=timezone.now()) == 1
"""


class Forms(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.found = []
        self.feed(page)

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        if tag == "form":
            self.found.append((attributes.get("action") or "", {}))
        elif tag == "input" and self.found and attributes.get("name"):
            self.found[-1][1][attributes["name"]] = attributes.get("value") or ""


def totp(secret, counter):
    """The code of an authenticator application (RFC 6238)."""
    digest = hmac.new(base64.b32decode(secret + "=" * (-len(secret) % 8)), counter.to_bytes(8, "big"), hashlib.sha1).digest()
    start = digest[19] & 15
    return f"{(int.from_bytes(digest[start:start + 4], 'big') & 0x7FFFFFFF) % 10**6:06}"


class Person:
    def __init__(self, gateway, email):
        self.gateway, self.email, self.password = gateway, email, f"Synthetic-{secrets.token_urlsafe(24)}"
        self.jar, self.recovery = {CRM: {}, IDENTITY: {}}, []

    def request(self, host, path, method="GET", body=None, headers=None):
        origin, cookies = self.gateway.origin(host).removesuffix(":443"), self.jar[host]
        headers = {"Origin": origin, "Referer": origin + "/", **(headers or {})}
        if cookies:
            headers["Cookie"] = "; ".join(f"{name}={value}" for name, value in cookies.items())
        response, content = self.gateway.request(host, path, method, body, headers)
        for line in response.headers.get_all("Set-Cookie", []):
            name, _, value = line.split(";")[0].partition("=")
            cookies[name] = value
            if not value or "max-age=0" in line.lower():
                del cookies[name]
        return response, content

    def visit(self, address, form=None):
        """Follows the redirections between the CRM and KronIAM. Where it ends, and that page."""
        for _ in range(15):
            url = urlsplit(address)
            path = url.path + (f"?{url.query}" if url.query else "")
            if form is None:
                response, page = self.request(url.hostname, path)
            else:
                encoded = {"Content-Type": "application/x-www-form-urlencoded"}
                response, page = self.request(url.hostname, path, "POST", urlencode(form).encode(), encoded)
            page, form = page.decode(), None
            # After a form, KronIAM leaves its site with a page and not with a redirection.
            following = response.headers["Location"] or next(iter(re.findall(r'content="0;url=([^"]+)"', page)), None)
            if not following:
                assert response.status == 200, (url.hostname, url.path, response.status)
                return url, page
            address = urljoin(address, following)
        raise AssertionError("Too many redirections")

    def fill(self, url, page, **values):
        """Sends the form of the page that has those fields."""
        action, fields = next((action, fields) for action, fields in Forms(page).found if set(values) <= set(fields))
        return self.visit(urljoin(url.geturl(), action), {**fields, **values})

    def choose_password(self):
        """The only way in for the first administrator: a link that works once."""
        printed = self.gateway.docker("exec", "-T", "kroniam", "kroniam", "recover", "owner", "--email", self.email)
        link = re.search(r"https://\S+/recover/\S+", printed)[0]
        url, _ = self.fill(*self.visit(link), password=self.password, password_again=self.password)
        assert url.path == "/login/", url.path

    def verify_email(self):
        self.gateway.docker("exec", "-T", "kroniam", "python", "-c", VERIFY, self.email)

    def sign_in(self, start="/bff/login"):
        """Answers what KronIAM asks until the browser is back in the CRM."""
        url, page = self.visit(self.gateway.origin(CRM) + start)
        for _ in range(5):
            if url.hostname == CRM:
                return url.path + (f"?{url.query}" if url.query else "")
            asked = {name for _, fields in Forms(page).found for name in fields}
            known = {
                "email": self.email, "password": self.password, "confirm_password": self.password,
                # A code of the application works once, and a new one takes 30 s.
                **({"code": self.recovery[-1], "confirm_code": self.recovery[-1]} if self.recovery else {}),
            }
            if asked & {"code", "confirm_code"}:
                self.recovery.pop()
            url, page = self.fill(url, page, **{name: value for name, value in known.items() if name in asked})
        raise AssertionError("KronIAM does not let them in")

    def protect(self):
        """Configures an authenticator application in their KronIAM account."""
        url, page = self.visit(self.gateway.origin(IDENTITY) + "/account/second-factor/")
        if "confirm_password" in page:
            url, page = self.fill(url, page, confirm_password=self.password)
        secret = re.sub(r"\s", "", re.search(r'id="secret"[^>]*>([^<]+)<', page)[1])
        _, page = self.fill(url, page, code=totp(secret, int(time.time()) // 30))
        self.recovery = re.findall(r"<code>([^<]+)</code>", page)
        assert self.recovery, "The second factor was not activated"

    def session(self):
        response, body = self.request(CRM, "/bff/session")
        return json.loads(body)["data"] if response.status == 200 else None

    def headers(self):
        session = self.session()
        tenant = {"X-Tenant-ID": str(session["tenant"]["id"])} if session["tenant"] else {}
        return {"X-KronFlow-CSRF": session["csrf_token"], **tenant}

    def call(self, path, method="GET", body=None, headers=None):
        return self.request(CRM, path, method, body, {**self.headers(), **(headers or {})})

    def json(self, path, *args, **kwargs):
        response, body = self.call(path, *args, **kwargs)
        assert response.status < 300, (path, response.status, body[:300])
        data = json.loads(body)
        return data.get("data", data)
