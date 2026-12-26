"""OpenID Connect relying party for the browser session. No token leaves the server."""

import base64
import hashlib
import json
import secrets
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import quote_plus, urlencode, urlsplit

import jwt

from app.transport import BEARER_TOKEN, MAX_RESPONSE_BYTES, TRANSPORT_ERRORS, opener

ALGORITHMS = {"RS256", "PS256", "ES256", "EdDSA"}
# Those the browser opens and those this service calls.
BROWSER_ENDPOINTS = ("authorization_endpoint", "end_session_endpoint")
SERVER_ENDPOINTS = ("token_endpoint", "jwks_uri", "revocation_endpoint", "introspection_endpoint")
CACHE_SECONDS = 3600


class Rejected(Exception):
    """The provider, or the validation of its answer, refused the operation."""


class Unavailable(Exception):
    """There is no reliable answer. The caller must not decide anything from it."""


@dataclass(frozen=True)
class Client:
    id: str
    secret: str = field(repr=False)
    resource: str


def digest(value: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(value.encode()).digest()).rstrip(b"=").decode()


def request(url, data=None, headers=None, seconds=5):
    """Return (status, JSON or None). Redirects and proxies are disabled in the opener."""
    call = urllib.request.Request(url, data=data, headers={"Accept": "application/json", **(headers or {})})
    try:
        with opener.open(call, timeout=seconds) as response:
            raw, deadline = b"", time.monotonic() + seconds
            # The timeout above is for each read: this one is for all of them.
            while chunk := response.read1(65_536):
                raw += chunk
                if len(raw) > MAX_RESPONSE_BYTES or time.monotonic() > deadline:
                    raise Unavailable
            return response.status, json.loads(raw) if raw.strip() else None
    except urllib.error.HTTPError as exc:
        # Why Operational refused. Nobody reads the body of any other error.
        try:
            return exc.code, json.loads(exc.read(65_536))
        except TRANSPORT_ERRORS:
            return exc.code, None
        finally:
            exc.close()
    except TRANSPORT_ERRORS:
        raise Unavailable from None


class Provider:
    def __init__(self, issuer: str, organization: str, clients: dict[str, Client], callback: str, send=request, internal: str = ""):
        self.issuer, self.organization = issuer, organization
        self.clients, self.callback, self.send = clients, callback, send
        self.internal = internal or issuer
        self._metadata = self._keys = None
        self._metadata_until = 0.0

    def metadata(self):
        if self._metadata is None or time.monotonic() > self._metadata_until:
            status, data = self.send(self.internal + "/.well-known/openid-configuration")
            if status != 200 or not isinstance(data, dict) or data.get("issuer") != self.issuer:
                raise Unavailable
            for base, names in ((self.issuer, BROWSER_ENDPOINTS), (self.internal, SERVER_ENDPOINTS)):
                if any(urlsplit(str(data.get(name)))[:2] != urlsplit(base)[:2] for name in names):
                    raise Unavailable
            if "S256" not in (data.get("code_challenge_methods_supported") or ()):
                raise Unavailable
            self._metadata, self._metadata_until = data, time.monotonic() + CACHE_SECONDS
        return self._metadata

    def authorization_url(self, api, state, nonce, verifier, prompt=""):
        """`login` makes the person prove who they are, even with an open session in the provider. `create` opens
        its registration page, when it has one: otherwise it is a normal sign-in."""
        client, metadata = self.clients[api], self.metadata()
        if prompt == "create" and "create" not in (metadata.get("prompt_values_supported") or []):
            prompt = ""
        return metadata["authorization_endpoint"] + "?" + urlencode({
            "response_type": "code", "client_id": client.id, "redirect_uri": self.callback,
            "scope": "openid profile email", "resource": client.resource, "state": state, "nonce": nonce,
            "code_challenge": digest(verifier), "code_challenge_method": "S256",
            **({"prompt": prompt} if prompt else {}),
        })

    def _post(self, api, endpoint, **data):
        client = self.clients[api]
        pair = f"{quote_plus(client.id)}:{quote_plus(client.secret)}"
        status, body = self.send(
            self.metadata()[endpoint], urlencode(data).encode(),
            {
                "Authorization": "Basic " + base64.b64encode(pair.encode()).decode(),
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        if status == 429 or status >= 500:
            raise Unavailable
        if status != 200:
            raise Rejected
        return body

    @staticmethod
    def _tokens(body):
        if not isinstance(body, dict) or str(body.get("token_type")).lower() != "bearer":
            raise Rejected
        access, refresh, seconds = body.get("access_token"), body.get("refresh_token"), body.get("expires_in")
        if not all(isinstance(token, str) and BEARER_TOKEN.fullmatch(token) for token in (access, refresh)):
            raise Rejected
        if type(seconds) is not int or not 0 < seconds <= 3600:
            raise Rejected
        return {"access": access, "refresh": refresh, "exp": time.time() + seconds}

    def exchange(self, api, code, verifier, nonce):
        body = self._post(
            api, "token_endpoint", grant_type="authorization_code", code=code, code_verifier=verifier,
            redirect_uri=self.callback, resource=self.clients[api].resource,
        )
        tokens = self._tokens(body)
        return tokens, self.verify(api, body.get("id_token"), nonce, tokens["access"])

    def refresh(self, api, token):
        return self._tokens(self._post(
            api, "token_endpoint", grant_type="refresh_token", refresh_token=token,
            resource=self.clients[api].resource,
        ))

    def is_active(self, api, access):
        """What the provider says now of a token, which it withdraws on a suspension."""
        try:
            body = self._post(api, "introspection_endpoint", token=access, token_type_hint="access_token")
        except Rejected:
            # It refused this client: that says nothing about the token.
            raise Unavailable from None
        if not isinstance(body, dict) or not isinstance(body.get("active"), bool):
            raise Unavailable
        return body["active"]

    def revoke(self, api, tokens):
        """Best effort: the local session is already closed when this runs."""
        done = True
        for kind in ("refresh", "access"):
            try:
                self._post(api, "revocation_endpoint", token=tokens[kind], token_type_hint=kind + "_token")
            except (Rejected, Unavailable):
                done = False
        return done

    def end_session_url(self, return_url):
        return self.metadata()["end_session_endpoint"] + "?" + urlencode(
            {"client_id": self.clients["operational"].id, "post_logout_redirect_uri": return_url}
        )

    def _key(self, kid):
        for fresh in (False, True):
            if self._keys is None or fresh:
                status, data = self.send(self.metadata()["jwks_uri"])
                if status != 200 or not isinstance(data, dict):
                    raise Unavailable
                self._keys = [key for key in data.get("keys", ()) if isinstance(key, dict)]
            for key in self._keys:
                if key.get("kid") == kid and key.get("use", "sig") == "sig" and key.get("kty") != "oct":
                    return jwt.PyJWK(key)
        raise Rejected

    def verify(self, api, token, nonce, access):
        client = self.clients[api]
        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") not in ALGORITHMS or not header.get("kid"):
                raise Rejected
            key = self._key(header["kid"])
            if key.algorithm_name != header["alg"]:
                raise Rejected
            claims = jwt.decode(
                token, key, algorithms=[header["alg"]], audience=client.id, issuer=self.issuer, leeway=30,
                options={"require": ["iss", "aud", "sub", "exp", "iat", "nonce"]},
            )
        except jwt.PyJWTError:
            raise Rejected from None
        audience = claims["aud"]
        if isinstance(audience, list) and len(audience) > 1 and claims.get("azp") != client.id:
            raise Rejected
        if claims.get("azp", client.id) != client.id or not 0 < len(claims["sub"]) <= 255:
            raise Rejected
        if claims.get("organization") != self.organization:
            raise Rejected
        if not secrets.compare_digest(str(claims["nonce"]).encode(), nonce.encode()):
            raise Rejected
        if "at_hash" in claims and header["alg"].endswith("256"):
            half = hashlib.sha256(access.encode()).digest()[:16]
            if claims["at_hash"] != base64.urlsafe_b64encode(half).rstrip(b"=").decode():
                raise Rejected
        return claims
