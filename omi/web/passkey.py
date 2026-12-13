"""Passkeys that lock the phone page: WebAuthn with the phone's fingerprint.

Only what omi needs, kept small enough to read in one go:

- a CBOR decoder for the parts of WebAuthn that use CBOR (definite lengths only,
  nesting at most 8 deep),
- COSE public keys (ES256 on P-256 and RS256) turned into `cryptography` keys,
- checks of an assertion (unlock) and of a new credential (register); attestation is
  not verified because the page asks for "none",
- the list of paired phones in DATA_DIR/phones.json (0600, written atomically),
- Passkeys: the server-wide state (pairing codes, their limits, resume tokens).

The per-connection flow (challenges, failure count, locked or unlocked) lives in
omi.web.server.WebClient.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import os
import secrets
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any, Callable, Collection
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from omi import config

log = logging.getLogger(__name__)

ES256, RS256 = -7, -257
FLAG_UP, FLAG_UV, FLAG_AT = 0x01, 0x04, 0x40
CHALLENGE_TTL_S = 120.0
PAIR_CODE_TTL_S = 300.0
PAIR_WRONG_LIMIT = 5  # wrong codes in total before the pending code is thrown away
PAIR_RATE = (3, 600.0)  # pairing requests from all phones: at most this many per this many seconds
PAIR_RATE_DEVICE = 2  # and from any one device in that time, so one device cannot use them all up
MAX_FAILURES = 5  # failed unlock, resume, pair or register attempts before a connection is closed
MAX_CBOR_DEPTH = 8
MIN_RSA_BITS = 2048
MAX_NAME = 40


class AuthError(Exception):
    """A refused unlock, resume, pairing or registration. The text is short and safe to
    show on the phone."""


# --- base64url ---------------------------------------------------------------------


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64url(text: Any) -> bytes:
    if not isinstance(text, str) or not text:
        raise AuthError("missing field")
    if any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_=" for c in text):
        raise AuthError("bad encoding")
    try:
        return base64.urlsafe_b64decode(text.rstrip("=") + "=" * (-len(text.rstrip("=")) % 4))
    except (binascii.Error, ValueError):
        raise AuthError("bad encoding") from None


# --- CBOR --------------------------------------------------------------------------


class CBORError(ValueError):
    pass


def cbor_decode(data: bytes) -> Any:
    """One CBOR item that must fill all of data."""
    value, end = cbor_decode_prefix(data, 0)
    if end != len(data):
        raise CBORError("trailing bytes after CBOR item")
    return value


def cbor_decode_prefix(data: bytes, pos: int = 0) -> tuple[Any, int]:
    """One CBOR item starting at pos, and where it ends (authenticator data carries the
    credential key as a CBOR item followed by more bytes)."""
    return _cbor_item(bytes(data), pos, 0)


def _cbor_item(data: bytes, pos: int, depth: int) -> tuple[Any, int]:
    if depth > MAX_CBOR_DEPTH:
        raise CBORError("CBOR nested too deep")
    if pos >= len(data):
        raise CBORError("CBOR ends early")
    head = data[pos]
    major, info = head >> 5, head & 0x1F
    pos += 1
    if info < 24:
        arg = info
    elif info <= 27:
        size = 1 << (info - 24)
        if pos + size > len(data):
            raise CBORError("CBOR ends early")
        arg = int.from_bytes(data[pos:pos + size], "big")
        pos += size
    elif info == 31:
        raise CBORError("indefinite-length CBOR is not accepted")
    else:
        raise CBORError("reserved CBOR value")
    if major == 0:
        return arg, pos
    if major == 1:
        return -1 - arg, pos
    if major in (2, 3):
        if pos + arg > len(data):
            raise CBORError("CBOR ends early")
        raw = data[pos:pos + arg]
        if major == 2:
            return raw, pos + arg
        try:
            return raw.decode("utf-8"), pos + arg
        except UnicodeDecodeError:
            raise CBORError("CBOR text is not UTF-8") from None
    if major == 4:
        if arg > len(data) - pos:  # every item takes at least a byte
            raise CBORError("CBOR ends early")
        items = []
        for _ in range(arg):
            item, pos = _cbor_item(data, pos, depth + 1)
            items.append(item)
        return items, pos
    if major == 5:
        if arg * 2 > len(data) - pos:
            raise CBORError("CBOR ends early")
        out: dict[Any, Any] = {}
        for _ in range(arg):
            key, pos = _cbor_item(data, pos, depth + 1)
            if not isinstance(key, (int, str, bytes)):
                raise CBORError("CBOR map key must be a number, text or bytes")
            if key in out:
                raise CBORError("duplicate CBOR map key")
            out[key], pos = _cbor_item(data, pos, depth + 1)
        return out, pos
    if major == 7 and info < 24:
        simple = {20: False, 21: True, 22: None}
        if arg in simple:
            return simple[arg], pos
    raise CBORError("unsupported CBOR type")  # tags, floats, other simple values


# --- keys and signatures -----------------------------------------------------------


PublicKey = ec.EllipticCurvePublicKey | rsa.RSAPublicKey


def cose_to_key(cose: Any) -> tuple[int, PublicKey]:
    """(alg, public key) from a COSE_Key map; only ES256 (EC2, P-256) and RS256 (RSA)."""
    if not isinstance(cose, dict):
        raise AuthError("bad public key")
    kty, alg = cose.get(1), cose.get(3)
    try:
        if kty == 2 and alg == ES256:
            x, y = cose.get(-2), cose.get(-3)
            if cose.get(-1) != 1 or not isinstance(x, bytes) or not isinstance(y, bytes) or len(x) != 32 or len(y) != 32:
                raise AuthError("bad public key")
            nums = ec.EllipticCurvePublicNumbers(int.from_bytes(x, "big"), int.from_bytes(y, "big"), ec.SECP256R1())
            return ES256, nums.public_key()
        if kty == 3 and alg == RS256:
            n, e = cose.get(-1), cose.get(-2)
            if not isinstance(n, bytes) or not isinstance(e, bytes):
                raise AuthError("bad public key")
            key = rsa.RSAPublicNumbers(int.from_bytes(e, "big"), int.from_bytes(n, "big")).public_key()
            if key.key_size < MIN_RSA_BITS:
                raise AuthError("RSA key too small")
            return RS256, key
    except (ValueError, UnsupportedAlgorithm):
        raise AuthError("bad public key") from None
    raise AuthError("only ES256 and RS256 passkeys are supported")


def spki(key: PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def verify_signature(alg: int, spki_der: bytes, signature: bytes, data: bytes) -> bool:
    try:
        key = serialization.load_der_public_key(spki_der)
        if alg == ES256 and isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(signature, data, ec.ECDSA(hashes.SHA256()))
            return True
        if alg == RS256 and isinstance(key, rsa.RSAPublicKey):
            key.verify(signature, data, padding.PKCS1v15(), hashes.SHA256())
            return True
    except (InvalidSignature, ValueError, UnsupportedAlgorithm):
        pass
    return False


# --- WebAuthn data -----------------------------------------------------------------


@dataclass
class AuthData:
    rp_id_hash: bytes
    flags: int
    sign_count: int
    cred_id: bytes = b""
    cose_key: Any = None


def parse_auth_data(raw: bytes, *, attested: bool = False) -> AuthData:
    if len(raw) < 37:
        raise AuthError("authenticator data too short")
    ad = AuthData(raw[:32], raw[32], int.from_bytes(raw[33:37], "big"))
    if not attested:
        return ad
    if not ad.flags & FLAG_AT:
        raise AuthError("no credential in the registration")
    pos = 37 + 16  # aaguid
    if len(raw) < pos + 2:
        raise AuthError("authenticator data too short")
    n = int.from_bytes(raw[pos:pos + 2], "big")
    pos += 2
    if n == 0 or n > 1023 or len(raw) < pos + n:
        raise AuthError("bad credential id")
    ad.cred_id = raw[pos:pos + n]
    try:
        ad.cose_key, _ = cbor_decode_prefix(raw, pos + n)
    except CBORError:
        raise AuthError("bad public key") from None
    return ad


def check_client_data(raw: bytes, kind: str, challenge: bytes, origins: Collection[str], rp_id: str) -> None:
    """clientDataJSON: the right ceremony, our challenge, and one of the page's own
    origins (a fixed list, never taken from the request) on the relying party's host.
    Another port of the same host is another origin, so a page there cannot unlock."""
    try:
        cd = json.loads(raw)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise AuthError("bad client data") from None
    if not isinstance(cd, dict) or cd.get("type") != kind:
        raise AuthError("wrong ceremony")
    try:
        got = unb64url(cd.get("challenge"))
    except AuthError:
        raise AuthError("wrong challenge") from None
    if not hmac.compare_digest(got, challenge):
        raise AuthError("wrong challenge")
    if cd.get("crossOrigin") is True:
        raise AuthError("wrong origin")
    got_origin = cd.get("origin")
    if not isinstance(got_origin, str) or got_origin not in origins or not rp_id:
        raise AuthError("wrong origin")
    try:
        hostname = urlsplit(got_origin).hostname or ""
    except ValueError:
        hostname = ""
    if hostname != rp_id.lower():
        raise AuthError("wrong origin")


def check_flags(ad: AuthData, rp_id: str) -> None:
    if not hmac.compare_digest(ad.rp_id_hash, hashlib.sha256(rp_id.encode()).digest()):
        raise AuthError("wrong site")
    if not ad.flags & FLAG_UP:
        raise AuthError("no user presence")
    if not ad.flags & FLAG_UV:
        raise AuthError("fingerprint was not checked")


# --- the list of paired phones -----------------------------------------------------


def default_path() -> Path:
    return config.DATA_DIR / "phones.json"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class PhoneStore:
    """Paired phones in a small JSON file, re-read on every use."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else default_path()

    def load(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as exc:
            raise AuthError("the list of paired phones on the PC is unreadable") from exc
        phones = data.get("phones") if isinstance(data, dict) else None
        if not isinstance(phones, list):
            raise AuthError("the list of paired phones on the PC is unreadable")
        return [p for p in phones if isinstance(p, dict) and isinstance(p.get("id"), str)]

    def save(self, phones: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=f".{self.path.name}.")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"phones": phones}, fh, indent=2)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def find(self, cred_id: str, login: str) -> dict[str, Any] | None:
        return next((p for p in self.load() if p["id"] == cred_id and p.get("login") == login), None)

    def ids(self, login: str) -> list[str]:
        return [p["id"] for p in self.load() if p.get("login") == login]

    def add(self, entry: dict[str, Any]) -> None:
        phones = self.load()
        if any(p["id"] == entry["id"] for p in phones):
            raise AuthError("this passkey is already paired")
        self.save(phones + [entry])

    def used(self, cred_id: str, sign_count: int) -> None:
        phones = self.load()
        for p in phones:
            if p["id"] == cred_id:
                p["sign_count"] = sign_count
                p["last_used"] = _now_iso()
        self.save(phones)

    def match(self, target: str) -> list[dict[str, Any]]:
        """Phones whose name is target, else whose id starts with it."""
        phones = self.load()
        named = [p for p in phones if p.get("name") == target]
        return named or [p for p in phones if target and p["id"].startswith(target)]

    def remove(self, cred_id: str) -> None:
        self.save([p for p in self.load() if p["id"] != cred_id])


# --- server-wide state ---------------------------------------------------------------


@dataclass
class Token:
    login: str
    cred_id: str
    unlocked_at: float  # when the fingerprint was last checked; rotation keeps it
    holder: Any = None  # the connection using it, or None while the phone is away
    away_since: float = 0.0
    session: str = ""  # one unlock and the resumes that follow it: the same phone, reconnected


@dataclass
class PairCode:
    code: str
    expires: float
    wrong: int = 0


def show_code_on_pc(code: str, device: str) -> None:
    """A desktop notification with the code and the device that asked for it; someone
    at the PC reads it to the phone."""
    if os.environ.get("OMI_DRY_RUN") == "1":
        return
    try:
        subprocess.Popen(["notify-send", "-u", "critical", "--app-name=Omi", "Omi",
                          f"Phone pairing code for {device}: {code[:4]} {code[4:]}"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        log.error("could not show the phone pairing code: %s", exc)


@dataclass
class Passkeys:
    """What all phone connections share: paired phones, pairing codes and resume tokens.
    Tokens and codes live in memory only, so a daemon restart locks every phone.

    A pairing code belongs to the device that asked for it (its tailnet address): only
    that device can use it or use up its wrong tries, so another device on the tailnet
    cannot get in the way. A code from `omi phone pair` (device None) works on any phone.

    This guards the page, not the PC: a program running as this user can edit
    phones.json itself, so pairing only keeps out what cannot already do that."""

    rp_id: str
    lock_after_s: float
    max_unlock_s: float
    store: PhoneStore = field(default_factory=PhoneStore)
    notify: Callable[[str, str], None] = show_code_on_pc
    clock: Callable[[], float] = monotonic
    _codes: dict[str | None, PairCode] = field(default_factory=dict)  # device -> its pending code
    _requests: list[tuple[float, str]] = field(default_factory=list)  # (time, device) of phone requests
    _tokens: dict[str, Token] = field(default_factory=dict)  # sha256 hex of the token -> Token

    # pairing
    def new_code(self, device: str | None = None) -> str:
        """An 8-digit one-time code for device, replacing that device's pending one. A
        phone's request (device set) shows the code on the PC and counts against the
        rate limits; the CLI (device None) prints it instead."""
        now = self.clock()
        if device is not None:
            limit, window = PAIR_RATE
            self._requests = [(t, d) for t, d in self._requests if now - t < window]
            if len(self._requests) >= limit or sum(d == device for _, d in self._requests) >= PAIR_RATE_DEVICE:
                raise AuthError("too many pairing requests; try again in a few minutes")
            self._requests.append((now, device))
        self._codes = {d: c for d, c in self._codes.items() if now <= c.expires}
        code = f"{secrets.randbelow(10**8):08d}"
        self._codes[device] = PairCode(code, now + PAIR_CODE_TTL_S)
        log.warning("a phone pairing code was requested %s", f"by {device}" if device is not None else "on the PC")
        if device is not None:
            self.notify(code, device)
        return code

    def take_code(self, code: Any, device: str) -> None:
        """Use up the matching code: this device's own or one from `omi phone pair`, so a
        code typed from an SSH session works even after the phone asked for its own.
        A wrong code counts against every code it was tried on; 5 discard one."""
        now = self.clock()
        keys = [k for k in (device, None) if k in self._codes]
        for k in keys:
            if now > self._codes[k].expires:
                del self._codes[k]
        live = [k for k in keys if k in self._codes]
        if not live:
            raise AuthError("no pairing code is waiting; ask for a new one")
        given = code.replace(" ", "").encode() if isinstance(code, str) else b""
        matches = [k for k in live  # compare against all of them, so timing does not say which exists
                   if hmac.compare_digest(given, self._codes[k].code.encode())]
        if not matches:
            for k in live:
                pending = self._codes[k]
                pending.wrong += 1
                if pending.wrong >= PAIR_WRONG_LIMIT:
                    del self._codes[k]
                    log.warning("phone pairing code discarded after %d wrong tries from %s", pending.wrong, device)
            raise AuthError("wrong code")
        del self._codes[matches[0]]

    def pc_code_waiting(self) -> bool:
        """Whether a code from `omi phone pair` is still waiting."""
        pending = self._codes.get(None)
        return pending is not None and self.clock() <= pending.expires

    # credentials
    def credentials(self, login: str) -> list[str]:
        try:
            return self.store.ids(login)
        except AuthError as exc:
            log.error("%s", exc)
            return []

    def verify_unlock(self, req: dict[str, Any], *, login: str, origins: Collection[str], challenge: bytes) -> str:
        """Check a WebAuthn assertion; returns the credential id."""
        cred_id = b64url(unb64url(req.get("id")))
        client_data = unb64url(req.get("client_data"))
        raw_auth = unb64url(req.get("auth_data"))
        signature = unb64url(req.get("signature"))
        entry = self.store.find(cred_id, login)
        if entry is None:
            raise AuthError("unknown passkey")
        check_client_data(client_data, "webauthn.get", challenge, origins, self.rp_id)
        ad = parse_auth_data(raw_auth)
        check_flags(ad, self.rp_id)
        try:
            spki_der = unb64url(entry.get("public_key"))
            alg = int(entry.get("alg", 0))
        except (AuthError, TypeError, ValueError):
            raise AuthError("stored passkey is damaged") from None
        if not verify_signature(alg, spki_der, signature, raw_auth + hashlib.sha256(client_data).digest()):
            raise AuthError("bad signature")
        stored = int(entry.get("sign_count") or 0)
        if (ad.sign_count or stored) and ad.sign_count <= stored:
            raise AuthError("sign count went back; the passkey may be copied")
        self.store.used(cred_id, ad.sign_count)
        return cred_id

    def verify_register(self, req: dict[str, Any], *, login: str, origins: Collection[str], challenge: bytes) -> str:
        """Check a new credential and save it; returns its id."""
        cred_id = unb64url(req.get("id"))
        client_data = unb64url(req.get("client_data"))
        attestation = unb64url(req.get("attestation"))
        check_client_data(client_data, "webauthn.create", challenge, origins, self.rp_id)
        try:
            att = cbor_decode(attestation)
        except CBORError:
            raise AuthError("bad attestation") from None
        if not isinstance(att, dict) or not isinstance(att.get("authData"), bytes) or not isinstance(att.get("fmt"), str):
            raise AuthError("bad attestation")
        ad = parse_auth_data(att["authData"], attested=True)
        check_flags(ad, self.rp_id)
        if not hmac.compare_digest(ad.cred_id, cred_id):
            raise AuthError("credential id does not match")
        alg, key = cose_to_key(ad.cose_key)
        name = req.get("name")
        name = "".join(c for c in name if c.isprintable()).strip()[:MAX_NAME] if isinstance(name, str) else ""
        now = _now_iso()
        entry = {"id": b64url(cred_id), "alg": alg, "public_key": b64url(spki(key)), "sign_count": ad.sign_count,
                 "name": name or f"Phone {len(self.store.load()) + 1}", "login": login, "created": now, "last_used": now}
        self.store.add(entry)
        log.warning("paired a new phone %r for %s", entry["name"], login)
        return entry["id"]

    # resume tokens
    def issue(self, login: str, cred_id: str, holder: Any, unlocked_at: float | None = None,
              session: str = "") -> tuple[str, str]:
        """A fresh resume token held by holder: (token, its hash). A new unlock starts a
        new session; a resume passes the old one on."""
        self._prune()
        token = b64url(secrets.token_bytes(32))
        digest = hashlib.sha256(token.encode()).hexdigest()
        self._tokens[digest] = Token(login, cred_id, self.clock() if unlocked_at is None else unlocked_at, holder,
                                     session=session or b64url(secrets.token_bytes(16)))
        return token, digest

    def resume(self, token: Any, login: str, holder: Any) -> tuple[str, str, Any]:
        """Trade a valid token for a new one (single use): (token, its hash, the
        connection that held the old one, if it is not this one). That connection is
        a dead one the phone left behind (it could not hand the token on otherwise)."""
        self._prune()
        if not isinstance(token, str) or not token:
            raise AuthError("locked")
        old = self._tokens.pop(hashlib.sha256(token.encode()).hexdigest(), None)
        if old is None or old.login != login:
            raise AuthError("locked")
        if not self._known(old):
            raise AuthError("this phone was removed")
        new, digest = self.issue(login, old.cred_id, holder, unlocked_at=old.unlocked_at, session=old.session)
        return new, digest, old.holder if old.holder is not holder else None

    def session(self, digest: str | None) -> str:
        """The unlock session this token belongs to (it survives resumes), or ""."""
        tok = self._tokens.get(digest or "")
        return tok.session if tok is not None else ""

    def check(self, digest: str | None) -> str | None:
        """Why the connection holding this token must lock again (its unlock ran out, or
        its phone was removed), or None while it may stay unlocked."""
        tok = self._tokens.get(digest or "")
        if tok is None:
            return "locked"
        if self.clock() - tok.unlocked_at > self.max_unlock_s:
            self.forget(digest)
            return "unlock again"
        if not self._known(tok):
            self.forget(digest)
            return "this phone was removed"
        return None

    def _known(self, tok: Token) -> bool:
        try:
            return self.store.find(tok.cred_id, tok.login) is not None
        except AuthError:
            return False  # an unreadable list unlocks nobody

    def release(self, digest: str | None, holder: Any) -> None:
        """The connection holding this token went away: the lock_after_s clock starts."""
        tok = self._tokens.get(digest or "")
        if tok is not None and tok.holder is holder:
            tok.holder = None
            tok.away_since = self.clock()

    def forget(self, digest: str | None) -> None:
        self._tokens.pop(digest or "", None)

    def _prune(self) -> None:
        now = self.clock()
        for digest, tok in list(self._tokens.items()):
            if now - tok.unlocked_at > self.max_unlock_s or (
                    tok.holder is None and now - tok.away_since > self.lock_after_s):
                del self._tokens[digest]


def dns_name(status: dict[str, Any]) -> str:
    """This machine's MagicDNS name from `tailscale status --json`, without the final dot."""
    try:
        name = status["Self"]["DNSName"]
    except (KeyError, TypeError):
        return ""
    return name.rstrip(".").lower() if isinstance(name, str) else ""
