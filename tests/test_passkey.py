"""The passkey lock on the phone page: pairing, unlocking with a real WebAuthn signature,
resume tokens, and that nothing reaches a locked phone. The phone's authenticator is a
real ES256 or RS256 key (tests.fakes.FakeAuthenticator)."""

import asyncio
import json
import os
import stat

import pytest

from omi import cli
from omi.web import passkey as pk
from omi.web.server import WebClient
from omi.events import TextDelta, TurnDone
from tests.fakes import FakeAuthenticator, cbor_encode
from tests.test_web import ME, PHONE_IP, Phone, make, mic_frames

OTHER_IP = "100.101.102.104"  # another device on the tailnet


@pytest.fixture
async def d(sock_dir):
    daemon = make(sock_dir, passkey=True)
    daemon.codes = []  # pairing codes "shown on the PC"
    daemon.devices = []  # who asked for each, as the notification names them
    daemon.web.passkeys.notify = lambda code, device: (daemon.codes.append(code), daemon.devices.append(device))
    daemon.now = [1000.0]
    daemon.web.passkeys.clock = lambda: daemon.now[0]
    await daemon.start()
    yield daemon
    await daemon.close()


def phones_subscribed(d):
    return [c for c in d._subs if isinstance(c, WebClient)]


def origin(d):
    return f"https://127.0.0.1:{d.web.port}"


async def nth(phone, kind, n=0, timeout=3.0):
    """The n-th event of this kind (0-based), waiting for it."""
    await phone.wait(lambda e: len(phone.kinds(kind)) > n, timeout)
    return phone.kinds(kind)[n]


async def closed(phone, timeout=3.0):
    try:
        await asyncio.wait_for(asyncio.shield(phone._task), timeout)
    except TimeoutError:
        return False
    return True


async def unlocked(d, auth, **kw):
    """A phone unlocked with auth's fingerprint: (phone, resume token)."""
    phone = await Phone.open(d, **kw)
    ev = await nth(phone, "auth")
    await phone.send(auth.assertion(ev["challenge"], origin(d)))
    ok = await nth(phone, "unlocked")
    await nth(phone, "hello")
    return phone, ok["token"]


def paired(d, alg=-7):
    auth = FakeAuthenticator(alg)
    d.web.passkeys.store.add(auth.entry(ME))
    return auth


# --- pairing -------------------------------------------------------------------------


@pytest.mark.parametrize("alg", [-7, -257])
async def test_pair_a_phone_then_unlock_it_with_the_fingerprint(d, alg):
    phone = await Phone.open(d)
    ev = await nth(phone, "auth")
    assert ev["need"] == "pair" and ev["credentials"] == [] and ev["rp_id"] == "127.0.0.1"
    assert len(pk.unb64url(ev["challenge"])) == 32
    await phone.send({"cmd": "pair_request"})
    assert (await nth(phone, "pair"))["phase"] == "code_sent"
    assert len(d.codes) == 1 and len(d.codes[0]) == 8 and d.codes[0].isdigit()
    await phone.send({"cmd": "pair", "code": d.codes[0]})
    reg = await nth(phone, "pair", 1)
    assert reg["phase"] == "register" and reg["rp_id"] == "127.0.0.1" and reg["user_name"] == ME
    assert len(pk.unb64url(reg["user_id"])) == 16 and reg["exclude"] == []
    auth = FakeAuthenticator(alg)
    await phone.send(auth.register(reg["challenge"], origin(d), name="Pixel 9"))
    ok = await nth(phone, "unlocked")
    assert ok["token"] and ok["lock_after_s"] == 300
    hello = await nth(phone, "hello")
    assert hello["name"] == "Omi" and len(phones_subscribed(d)) == 1
    store = d.web.passkeys.store
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600
    [entry] = store.load()
    assert entry["id"] == auth.id and entry["alg"] == alg and entry["name"] == "Pixel 9" and entry["login"] == ME
    assert set(entry) == {"id", "alg", "public_key", "sign_count", "name", "login", "created", "last_used"}
    await phone.send({"cmd": "say", "text": "hi"})  # unlocked: turns work
    assert (await nth(phone, "done"))["ok"]
    await phone.close()

    second, token = await unlocked(d, auth)  # later: the fingerprint opens it
    assert token != ok["token"]
    first = second.kinds("auth")[0]
    assert first["need"] == "unlock" and first["credentials"] == [auth.id]
    assert store.load()[0]["sign_count"] == 1
    await second.close()


async def test_the_pairing_code_is_single_use(d):
    phone = await Phone.open(d)
    await nth(phone, "auth")
    await phone.send({"cmd": "pair_request"})
    await nth(phone, "pair")
    await phone.send({"cmd": "pair", "code": d.codes[0]})
    await nth(phone, "pair", 1)
    await phone.send({"cmd": "pair", "code": d.codes[0]})
    err = await nth(phone, "auth", 1)
    assert "no pairing code" in err["error"]
    await phone.close()


async def test_register_needs_a_code_first(d):
    phone = await Phone.open(d)
    ev = await nth(phone, "auth")
    await phone.send(FakeAuthenticator().register(ev["challenge"], origin(d)))
    assert "pairing code" in (await nth(phone, "auth", 1))["error"]
    assert d.web.passkeys.store.load() == []
    await phone.close()


@pytest.mark.parametrize(("change", "why"), [
    ({"kind": "webauthn.get"}, "wrong ceremony"),
    ({"rp_id": "evil.example"}, "wrong site"),
    ({"flags": FakeAuthenticator.UP | FakeAuthenticator.AT}, "fingerprint"),
    ({"flags": FakeAuthenticator.UP | FakeAuthenticator.UV}, "no credential"),
    ({"cose": {1: 2, 3: -8, -1: 6, -2: b"x" * 32}}, "only ES256 and RS256"),
])
async def test_bad_registrations_are_refused(d, change, why):
    phone = await Phone.open(d)
    await nth(phone, "auth")
    await phone.send({"cmd": "pair_request"})
    await phone.send({"cmd": "pair", "code": (await nth(phone, "pair")) and d.codes[0]})
    reg = await nth(phone, "pair", 1)
    await phone.send(FakeAuthenticator().register(reg["challenge"], origin(d), **change))
    err = await nth(phone, "auth", 1)
    assert why in err["error"] and not phone.kinds("unlocked")
    assert d.web.passkeys.store.load() == []
    await phone.close()


async def test_five_wrong_codes_throw_the_code_away(d):
    a = await Phone.open(d)
    await nth(a, "auth")
    await a.send({"cmd": "pair_request"})
    await nth(a, "pair")
    code = d.codes[0]
    wrong = f"{(int(code) + 1) % 10**8:08d}"
    for i in range(3):
        await a.send({"cmd": "pair", "code": wrong})
        assert (await nth(a, "auth", i + 1))["error"] == "wrong code"
    b = await Phone.open(d)  # the same device on a new connection: its tries still count
    await nth(b, "auth")
    for i in range(2):
        await b.send({"cmd": "pair", "code": wrong})
        await nth(b, "auth", i + 1)
    await b.send({"cmd": "pair", "code": code})
    assert "no pairing code" in (await nth(b, "auth", 3))["error"]
    assert not b.kinds("pair")
    await a.close()
    await b.close()


async def test_another_device_cannot_use_or_burn_a_phones_code(d):
    mine = await Phone.open(d)
    await nth(mine, "auth")
    await mine.send({"cmd": "pair_request"})
    await nth(mine, "pair")
    assert d.devices == [PHONE_IP]  # the PC's notification says who asked
    code = d.codes[0]
    wrong = f"{(int(code) + 1) % 10**8:08d}"
    other = await Phone.open(d, ip=OTHER_IP)
    await nth(other, "auth")
    for i in range(5):  # guesses from elsewhere never reach this phone's code
        await other.send({"cmd": "pair", "code": wrong})
        assert "no pairing code" in (await nth(other, "auth", i + 1))["error"]
    await other.close()
    other = await Phone.open(d, ip=OTHER_IP)
    await nth(other, "auth")
    await other.send({"cmd": "pair", "code": code})  # nor the right code
    assert "no pairing code" in (await nth(other, "auth", 1))["error"]
    await other.send({"cmd": "pair_request"})  # its own request does not replace this one
    await nth(other, "pair")
    await mine.send({"cmd": "pair", "code": code})
    assert (await nth(mine, "pair", 1))["phase"] == "register"
    await mine.close()
    await other.close()


async def test_pairing_requests_are_rate_limited(d):
    phone = await Phone.open(d)
    await nth(phone, "auth")
    for i in range(2):
        await phone.send({"cmd": "pair_request"})
        await nth(phone, "pair", i)
    await phone.send({"cmd": "pair_request"})  # one device: 2 per 10 minutes
    err = await nth(phone, "auth", 1)
    assert "too many" in err["error"] and len(d.codes) == 2
    other = await Phone.open(d, ip=OTHER_IP)  # all devices together: 3
    await nth(other, "auth")
    await other.send({"cmd": "pair_request"})
    await nth(other, "pair")
    third = await Phone.open(d, ip="100.101.102.105")
    await nth(third, "auth")
    await third.send({"cmd": "pair_request"})
    assert "too many" in (await nth(third, "auth", 1))["error"] and len(d.codes) == 3
    d.now[0] += 601
    await phone.send({"cmd": "pair_request"})
    await nth(phone, "pair", 2)
    assert len(d.codes) == 4
    await phone.send({"cmd": "pair", "code": d.codes[1]})  # a newer code replaces the device's older one
    assert (await nth(phone, "auth", 2))["error"] == "wrong code"
    for p in (phone, other, third):
        await p.close()


async def test_the_pairing_code_expires(d):
    phone = await Phone.open(d)
    await nth(phone, "auth")
    await phone.send({"cmd": "pair_request"})
    await nth(phone, "pair")
    d.now[0] += pk.PAIR_CODE_TTL_S + 1
    await phone.send({"cmd": "pair", "code": d.codes[0]})
    assert "no pairing code" in (await nth(phone, "auth", 1))["error"]
    await phone.close()


# --- unlocking -------------------------------------------------------------------------


@pytest.mark.parametrize("alg", [-7, -257])
async def test_unlock_with_the_fingerprint(d, alg):
    auth = paired(d, alg)
    phone, token = await unlocked(d, auth)
    assert token and len(phones_subscribed(d)) == 1
    await phone.close()


def _bad(auth, ch, org):
    return {
        "wrong challenge": auth.assertion(pk.b64url(os.urandom(32)), org),
        "wrong origin": auth.assertion(ch, "https://evil.example"),
        "wrong site": auth.assertion(ch, org, rp_id="evil.example"),
        "fingerprint was not checked": auth.assertion(ch, org, flags=FakeAuthenticator.UP),
        "no user presence": auth.assertion(ch, org, flags=FakeAuthenticator.UV),
        "bad signature": auth.assertion(ch, org, bad_signature=True),
        "unknown passkey": FakeAuthenticator().assertion(ch, org),
        "wrong ceremony": auth.assertion(ch, org, kind="webauthn.create"),
    }


@pytest.mark.parametrize("case", list(_bad(FakeAuthenticator(), "x", "y")))
async def test_bad_assertions_are_refused(d, case):
    auth = paired(d)
    phone = await Phone.open(d)
    ev = await nth(phone, "auth")
    await phone.send(_bad(auth, ev["challenge"], origin(d))[case])
    err = await nth(phone, "auth", 1)
    assert err["error"] == case or case in err["error"]
    assert err["challenge"] != ev["challenge"] and not phone.kinds("unlocked") and not phone.kinds("hello")
    await phone.send(auth.assertion(err["challenge"], origin(d)))  # the fresh challenge still works
    await nth(phone, "unlocked")
    await phone.close()


async def test_a_challenge_works_once(d):
    auth = paired(d)
    phone = await Phone.open(d)
    ev = await nth(phone, "auth")
    first = auth.assertion(ev["challenge"], origin(d), bad_signature=True)
    await phone.send(first)
    await nth(phone, "auth", 1)
    await phone.send(auth.assertion(ev["challenge"], origin(d)))  # a good signature over the used one
    assert (await nth(phone, "auth", 2))["error"] == "wrong challenge"
    await phone.close()


async def test_a_recorded_unlock_cannot_be_replayed(d):
    auth = paired(d)
    phone = await Phone.open(d)
    ev = await nth(phone, "auth")
    good = auth.assertion(ev["challenge"], origin(d))
    await phone.send(good)
    await nth(phone, "unlocked")
    await phone.close()
    again = await Phone.open(d)
    await nth(again, "auth")
    await again.send(good)
    assert (await nth(again, "auth", 1))["error"] == "wrong challenge"
    await again.close()


async def test_challenges_expire(d):
    auth = paired(d)
    phone = await Phone.open(d)
    ev = await nth(phone, "auth")
    d.now[0] += pk.CHALLENGE_TTL_S + 1
    await phone.send(auth.assertion(ev["challenge"], origin(d)))
    assert (await nth(phone, "auth", 1))["error"] == "challenge expired"
    await phone.close()


async def test_sign_count_must_go_up(d):
    auth = paired(d)
    phone, _ = await unlocked(d, auth)  # count 1
    await phone.close()
    again = await Phone.open(d)
    ev = await nth(again, "auth")
    await again.send(auth.assertion(ev["challenge"], origin(d), count=1))
    assert "sign count" in (await nth(again, "auth", 1))["error"]
    await again.close()


async def test_zero_sign_counts_are_allowed(d):
    auth = paired(d)  # some authenticators always report 0
    for _ in range(2):
        phone = await Phone.open(d)
        ev = await nth(phone, "auth")
        await phone.send(auth.assertion(ev["challenge"], origin(d), count=0))
        await nth(phone, "unlocked")
        await phone.close()


async def test_a_passkey_of_another_login_does_not_unlock(d):
    auth = FakeAuthenticator()
    d.web.passkeys.store.add(auth.entry("someone@else.com"))
    phone = await Phone.open(d)
    ev = await nth(phone, "auth")
    assert ev["need"] == "pair" and ev["credentials"] == []
    await phone.send(auth.assertion(ev["challenge"], origin(d)))
    assert (await nth(phone, "auth", 1))["error"] == "unknown passkey"
    await phone.close()


async def test_five_failures_close_the_connection(d):
    auth = paired(d)
    phone = await Phone.open(d)
    for i in range(5):
        ev = await nth(phone, "auth", i)
        await phone.send(auth.assertion(ev["challenge"], origin(d), bad_signature=True))
    last = await nth(phone, "auth", 5)
    assert last["error"] == "bad signature"
    assert await closed(phone)


async def test_a_passkey_used_on_another_port_does_not_unlock(d):
    # A page on another port of the PC (a dev server) is another origin, even when the
    # connection itself claimed to be the page.
    auth = paired(d)
    phone = await Phone.open(d)
    ev = await nth(phone, "auth")
    await phone.send(auth.assertion(ev["challenge"], "https://127.0.0.1:5173"))
    assert (await nth(phone, "auth", 1))["error"] == "wrong origin"
    reg_phone = await Phone.open(d)
    await nth(reg_phone, "auth")
    code = d.web.passkeys.new_code()
    await reg_phone.send({"cmd": "pair", "code": code})
    reg = await nth(reg_phone, "pair")
    await reg_phone.send(FakeAuthenticator().register(reg["challenge"], "https://127.0.0.1:5173"))
    assert (await nth(reg_phone, "auth", 1))["error"] == "wrong origin"
    assert len(d.web.passkeys.store.load()) == 1
    await phone.close()
    await reg_phone.close()


def test_client_data_origin_must_be_one_of_the_pages():
    ch = os.urandom(32)

    def cd(origin, kind="webauthn.get"):
        return json.dumps({"type": kind, "challenge": pk.b64url(ch), "origin": origin}).encode()

    page = {"https://pc.tail0.ts.net:8446", "http://localhost:8000"}
    pk.check_client_data(cd("https://pc.tail0.ts.net:8446"), "webauthn.get", ch, page, "pc.tail0.ts.net")
    pk.check_client_data(cd("http://localhost:8000"), "webauthn.get", ch, page, "localhost")  # a local test page
    for origin, rp in (("https://pc.tail0.ts.net:5173", "pc.tail0.ts.net"), ("https://pc.tail0.ts.net", "pc.tail0.ts.net"),
                       ("http://localhost:8000", "pc.tail0.ts.net"), (None, "pc.tail0.ts.net")):
        with pytest.raises(pk.AuthError, match="wrong origin"):
            pk.check_client_data(cd(origin), "webauthn.get", ch, page, rp)
    with pytest.raises(pk.AuthError, match="bad client data"):  # nested too deep for json
        pk.check_client_data(b"[" * 100000, "webauthn.get", ch, page, "localhost")


# --- nothing before unlock -------------------------------------------------------------


async def test_commands_and_audio_before_unlock_are_refused(d):
    paired(d)
    phone = await Phone.open(d)
    await nth(phone, "auth")
    for cmd in ({"cmd": "ptt_start"}, {"cmd": "say", "text": "hi"}, {"cmd": "stop"}, {"cmd": "lock"},
                {"cmd": "confirm", "answer": True, "id": "x"}, {"cmd": "played", "seq": 1}, {"cmd": "nope"}):
        await phone.send(cmd)
        err = await phone.wait(lambda e, c=cmd["cmd"]: e["event"] == "error" and e.get("cmd") == c)
        assert err["text"] == "locked"
    for f in mic_frames(0.2):
        await phone.send(f)
    await asyncio.sleep(0.2)
    assert d.session._utt is None and d.session.state.value == "idle" and d.session.brain.turns == []
    assert {e["event"] for e in phone.events} == {"auth", "error"} and not phone.frames
    assert not (await closed(phone, 0.1))  # refused commands are not failed unlocks
    await phone.close()


async def test_no_events_reach_a_locked_phone(d):
    paired(d)
    phone = await Phone.open(d)
    await nth(phone, "auth")
    assert phones_subscribed(d) == [] and len(d.web.clients) == 1
    res = await d.session.run_turn("hello")
    assert res.reply
    await d.broadcast({"event": "progress", "text": "secret worker news"})
    await asyncio.sleep(0.2)
    assert [e["event"] for e in phone.events] == ["auth"] and not phone.frames
    await phone.close()


# --- resume tokens --------------------------------------------------------------------


async def test_resume_token_is_single_use(d):
    auth = paired(d)
    phone, token = await unlocked(d, auth)
    await phone.close()
    again = await Phone.open(d)
    await nth(again, "auth")
    await again.send({"cmd": "resume", "token": token})
    ok = await nth(again, "unlocked")
    assert ok["token"] != token
    await nth(again, "hello")
    await again.close()
    third = await Phone.open(d)
    await nth(third, "auth")
    await third.send({"cmd": "resume", "token": token})  # the old one was used up
    assert (await nth(third, "auth", 1))["error"] == "locked"
    await third.send({"cmd": "resume", "token": ok["token"]})  # the rotated one works
    await nth(third, "unlocked")
    await third.close()


async def test_resume_fails_after_the_phone_was_away_too_long(d):
    auth = paired(d)
    phone, token = await unlocked(d, auth)
    await phone.close()
    await asyncio.sleep(0.1)  # the server notices the phone left
    d.now[0] += d.web.cfg.lock_after_s + 1
    again = await Phone.open(d)
    await nth(again, "auth")
    await again.send({"cmd": "resume", "token": token})
    assert (await nth(again, "auth", 1))["error"] == "locked"
    await again.close()


async def test_resume_works_after_a_short_drop(d):
    auth = paired(d)
    phone, token = await unlocked(d, auth)
    d.now[0] += 3600  # connected the whole time: being away is what counts
    await phone.close()
    await asyncio.sleep(0.1)
    d.now[0] += d.web.cfg.lock_after_s - 10
    again = await Phone.open(d)
    await nth(again, "auth")
    await again.send({"cmd": "resume", "token": token})
    await nth(again, "unlocked")
    await again.close()


async def test_resume_fails_after_max_unlock(d):
    auth = paired(d)
    phone, token = await unlocked(d, auth)
    d.now[0] += d.web.cfg.max_unlock_s + 1  # held all along, but the fingerprint is too old
    again = await Phone.open(d)
    await nth(again, "auth")
    await again.send({"cmd": "resume", "token": token})
    assert (await nth(again, "auth", 1))["error"] == "locked"
    await again.close()
    await phone.close()


async def test_rotation_keeps_the_original_unlock_time(d):
    auth = paired(d)
    phone, token = await unlocked(d, auth)
    for _ in range(3):
        d.now[0] += d.web.cfg.max_unlock_s / 3 - 1
        await phone.close()
        phone = await Phone.open(d)
        await nth(phone, "auth")
        await phone.send({"cmd": "resume", "token": token})
        token = (await nth(phone, "unlocked"))["token"]
    d.now[0] += 10
    await phone.close()
    phone = await Phone.open(d)
    await nth(phone, "auth")
    await phone.send({"cmd": "resume", "token": token})
    assert (await nth(phone, "auth", 1))["error"] == "locked"
    await phone.close()


async def test_resume_needs_the_same_login(d):
    auth = paired(d)
    d.web.logins.add("other@example.com")
    phone, token = await unlocked(d, auth)
    await phone.close()
    other = await Phone.open(d, login="other@example.com")
    await nth(other, "auth")
    await other.send({"cmd": "resume", "token": token})
    assert (await nth(other, "auth", 1))["error"] == "locked"
    await other.close()


async def test_a_removed_phone_cannot_resume(d):
    auth = paired(d)
    phone, token = await unlocked(d, auth)
    await phone.close()
    d.web.passkeys.store.remove(auth.id)
    again = await Phone.open(d)
    await nth(again, "auth")
    await again.send({"cmd": "resume", "token": token})
    assert "removed" in (await nth(again, "auth", 1))["error"]
    await again.close()


async def test_lock_command_locks_and_forgets_the_token(d):
    auth = paired(d)
    phone, token = await unlocked(d, auth)
    await phone.send({"cmd": "lock"})
    ev = await nth(phone, "auth", 1)
    assert ev["need"] == "unlock" and "error" not in ev
    await phone.send({"cmd": "say", "text": "hi"})
    assert (await phone.wait(lambda e: e["event"] == "error"))["text"] == "locked"
    n = len(phone.events)
    await d.session.run_turn("hello")
    await asyncio.sleep(0.1)
    assert all(e["event"] in ("auth", "error") for e in phone.events[n:])
    await phone.send({"cmd": "resume", "token": token})
    assert (await nth(phone, "auth", 2))["error"] == "locked"
    await phone.send(auth.assertion((await nth(phone, "auth", 2))["challenge"], origin(d)))
    await nth(phone, "unlocked", 1)
    await phone.close()


async def test_deeply_nested_json_is_only_a_bad_message(d):
    paired(d)
    phone = await Phone.open(d)
    await nth(phone, "auth")
    await phone.send("[" * 10000)  # json gives up with RecursionError
    assert (await phone.wait(lambda e: e["event"] == "error"))["text"] == "malformed JSON"
    await phone.send("[" * 20000)  # a locked phone never needs to send this much
    assert (await phone.wait(lambda e: e.get("text") == "message too large"))
    assert not (await closed(phone, 0.1))
    for _ in range(4):
        await phone.send("[" * 20000)
    assert await closed(phone)  # and it counts as a failed attempt


async def test_a_removed_phone_is_locked_at_once(d):
    auth, other = paired(d), paired(d)
    phone, token = await unlocked(d, auth)
    keep, _ = await unlocked(d, other)
    await phone.send({"cmd": "voice_start"})
    await phone.wait(lambda e: e["event"] == "voice")
    d.web.passkeys.store.remove(auth.id)
    await d.web.recheck()  # `omi phone remove` asks the daemon for this
    ev = await nth(phone, "auth", 1)
    assert ev["error"] == "this phone was removed" and ev["credentials"] == [other.id]
    assert phones_subscribed(d) == [c for c in d.web.clients if c.unlocked] and len(phones_subscribed(d)) == 1
    assert d.web.voice.holder is None
    n = len(phone.events)
    await d.broadcast({"event": "progress", "text": "after removal"})
    await keep.wait(lambda e: e.get("text") == "after removal")  # the other phone stays open
    await asyncio.sleep(0.1)
    assert all(e["event"] in ("auth", "error") for e in phone.events[n:])
    await phone.send({"cmd": "sync", "after": 0})
    assert (await phone.wait(lambda e: e["event"] == "error"))["text"] == "locked"
    await phone.send({"cmd": "resume", "token": token})
    assert (await nth(phone, "auth", 2))["error"] == "locked"
    await phone.close()
    await keep.close()


async def test_a_long_open_unlock_runs_out(d):
    auth = paired(d)
    phone, _ = await unlocked(d, auth)
    d.now[0] += d.web.cfg.max_unlock_s - 10
    await d.web.recheck()
    assert len(phones_subscribed(d)) == 1
    d.now[0] += 11  # connected all along, but the fingerprint is too old now
    await d.web.recheck()
    assert (await nth(phone, "auth", 1))["error"] == "unlock again" and phones_subscribed(d) == []
    await phone.close()


async def test_the_daemon_sweeps_on_its_own(d, monkeypatch):
    from omi.web import server as web

    monkeypatch.setattr(web, "SWEEP_S", 0.05)
    await d.web.close()  # restart the page so the sweep uses the short interval
    await d.web.start()
    auth = paired(d)
    phone, _ = await unlocked(d, auth)
    d.web.passkeys.store.remove(auth.id)
    assert (await nth(phone, "auth", 1))["error"] == "this phone was removed"
    await phone.close()


async def test_omi_phone_remove_locks_an_open_phone(d):
    auth = paired(d)
    phone, _ = await unlocked(d, auth)
    rc = await asyncio.to_thread(cli.main, ["phone", "remove", "Test phone", "--socket", str(d.socket_path)])
    assert rc == 0 and d.web.passkeys.store.load() == []
    assert (await nth(phone, "auth", 1))["error"] == "this phone was removed"
    await phone.close()


async def test_a_phone_back_on_a_new_connection_drops_its_old_one(d):
    auth = paired(d)
    old, token = await unlocked(d, auth)
    await old.send({"cmd": "voice_start"})
    await old.wait(lambda e: e["event"] == "voice" and e["phase"] == "on")
    old._task.cancel()  # its network changed: the old connection never closes on our side
    phone = await Phone.open(d)
    await nth(phone, "auth")
    await phone.send({"cmd": "resume", "token": token})
    await nth(phone, "hello")
    for _ in range(100):
        if len(d.web.clients) == 1:
            break
        await asyncio.sleep(0.02)
    assert len(d.web.clients) == 1 and len(phones_subscribed(d)) == 1
    await phone.send({"cmd": "voice_start"})  # voice mode is free for it again
    on = await phone.wait(lambda e: e["event"] == "voice")
    assert on["phase"] == "on"
    await phone.close()
    await old.ws.close()


async def test_locking_while_a_reply_plays_ends_it_at_once(d):
    long_reply = " ".join(["word"] * 200)  # 10 s of audio from the fake voice
    d.session.brain.script = [(0.0, TextDelta(long_reply)), (0.0, TurnDone())]
    auth = paired(d)
    phone, _ = await unlocked(d, auth)
    phone.ack = False  # it never says the reply finished playing
    await phone.send({"cmd": "say", "text": "read me something long"})
    await phone.wait(lambda e: e.get("event") == "audio" and e["phase"] == "end")
    assert d.session.state.value == "speaking"
    await phone.send({"cmd": "lock"})
    t0 = asyncio.get_running_loop().time()
    while d.session.state.value != "idle":
        await asyncio.sleep(0.02)
        assert asyncio.get_running_loop().time() - t0 < 1.0, "still 'speaking' for a locked phone"
    await phone.close()


async def test_unlocked_phone_cannot_run_auth_commands(d):
    auth = paired(d)
    phone, token = await unlocked(d, auth)
    await phone.send({"cmd": "resume", "token": token})
    assert (await phone.wait(lambda e: e["event"] == "error"))["text"] == "already unlocked"
    await phone.close()


# --- passkey off -------------------------------------------------------------------------


async def test_passkey_off_keeps_the_old_behaviour(sock_dir):
    daemon = make(sock_dir, passkey=False)
    await daemon.start()
    try:
        assert daemon.web.passkeys is None
        phone = await Phone.open(daemon)
        hello = await nth(phone, "hello")
        assert hello["event"] == "hello" and phone.events[0]["event"] == "hello"
        await phone.send({"cmd": "unlock"})
        assert (await phone.wait(lambda e: e["event"] == "error"))["text"] == "passkeys are off"
        await phone.send({"cmd": "say", "text": "hi"})
        assert (await nth(phone, "done"))["ok"]
        await phone.close()
    finally:
        await daemon.close()


async def test_unknown_rp_id_is_reported(sock_dir, monkeypatch):
    from omi.web import server as web

    daemon = make(sock_dir, passkey=True)
    daemon.web.passkeys.rp_id = ""

    async def no_name():
        return {"Self": {"TailscaleIPs": ["100.66.1.1"]}}

    monkeypatch.setattr(web, "tailnet_status", no_name)
    await daemon.start()
    try:
        assert "Tailscale name" in daemon.status()["errors"]["web"]
    finally:
        await daemon.close()


async def test_rp_id_comes_from_the_tailnet_name(sock_dir, monkeypatch):
    from omi.web import server as web

    daemon = make(sock_dir, passkey=True)
    daemon.web.passkeys.rp_id = ""

    async def named():
        return {"Self": {"DNSName": "omarchy-pc.tail0.ts.net.", "TailscaleIPs": ["100.66.1.1"]}}

    monkeypatch.setattr(web, "tailnet_status", named)
    await daemon.start()
    try:
        assert daemon.web.passkeys.rp_id == "omarchy-pc.tail0.ts.net" and "web" not in daemon.status()["errors"]
    finally:
        await daemon.close()


# --- the PC side: omi phone ---------------------------------------------------------------


async def test_phone_pair_over_the_socket_prints_a_code_that_works(d):
    reader, writer = await asyncio.open_unix_connection(str(d.socket_path))
    writer.write(b'{"cmd": "phone_pair"}\n')
    reply = json.loads(await reader.readline())
    writer.close()
    assert reply["ok"] and len(reply["code"]) == 8 and reply["expires_s"] == 300
    assert d.codes == []  # printed by the CLI, not a notification
    phone = await Phone.open(d)
    await nth(phone, "auth")
    await phone.send({"cmd": "pair", "code": reply["code"]})
    assert (await nth(phone, "pair"))["phase"] == "register"
    await phone.close()


async def test_a_terminal_code_works_after_the_phone_asked_for_its_own(d):
    # Away from the PC: the phone taps Pair (a code pops up on the PC, unseen), and the
    # user runs `omi phone pair` over SSH and types that code instead.
    terminal = d.web.passkeys.new_code()
    phone = await Phone.open(d)
    await nth(phone, "auth")
    for _ in range(4):  # past the rate limit, the phone still gets the code field
        await phone.send({"cmd": "pair_request"})
    await nth(phone, "pair", 3)
    assert [e["phase"] for e in phone.kinds("pair")] == ["code_sent"] * 4
    assert len(d.codes) == 2  # the per-device limit stopped the rest
    await phone.send({"cmd": "pair", "code": terminal[:4] + " " + terminal[4:]})
    assert (await nth(phone, "pair", 4))["phase"] == "register"
    assert not d.web.passkeys.pc_code_waiting()
    await phone.close()


def test_a_wrong_code_counts_against_both_waiting_codes():
    keys = pk.Passkeys(rp_id="localhost", lock_after_s=300, max_unlock_s=3600, notify=lambda c, dev: None)
    terminal = keys.new_code()
    own = keys.new_code("100.1.1.1")
    for _ in range(4):
        with pytest.raises(pk.AuthError, match="wrong code"):
            keys.take_code("00000000" if "00000000" not in (terminal, own) else "11111111", "100.1.1.1")
    keys.take_code(own, "100.1.1.1")  # 4 wrong tries left both alive
    with pytest.raises(pk.AuthError, match="wrong code"):
        keys.take_code("x", "100.1.1.1")  # the 5th discards the terminal code
    with pytest.raises(pk.AuthError, match="no pairing code"):
        keys.take_code(terminal, "100.1.1.1")


def test_omi_phone_list_and_remove(tmp_path, capsys):
    store = pk.PhoneStore()
    a, b = FakeAuthenticator(), FakeAuthenticator()
    store.add(a.entry(ME, "Pixel"))
    store.add(b.entry(ME, "Tablet"))
    assert cli.main(["phone", "list"]) == 0
    out = capsys.readouterr().out
    assert "Pixel" in out and "Tablet" in out and a.id[:10] in out
    assert cli.main(["phone", "remove", "Nope"]) == cli.EXIT_ERROR
    assert cli.main(["phone", "remove", "Pixel"]) == 0
    assert [p["name"] for p in store.load()] == ["Tablet"]
    assert cli.main(["phone", "remove", b.id[:6]]) == 0
    assert store.load() == []
    assert cli.main(["phone", "list"]) == 0
    assert "No phones" in capsys.readouterr().out


def test_a_process_inside_the_daemons_service_is_not_the_user(tmp_path):
    from omi import daemon as dmn

    def proc(pid, path):
        (tmp_path / str(pid)).mkdir(exist_ok=True)
        (tmp_path / str(pid) / "cgroup").write_text(f"0::{path}\n")

    service = "/user.slice/user-1000.slice/user@1000.service/app.slice/omi.service"
    proc("self", service)
    proc(10, service)  # a shell Claude ran that detached with setsid: same cgroup
    proc(11, service + "/sub")
    proc(12, "/user.slice/user-1000.slice/user@1000.service/app.slice/app-foot-1.scope")  # a terminal
    assert dmn.in_own_service(10, tmp_path) and dmn.in_own_service(11, tmp_path)
    assert dmn.in_own_service(99, tmp_path)  # unreadable: assume the worst
    assert not dmn.in_own_service(12, tmp_path)
    proc("self", "/user.slice/user-1000.slice/user@1000.service/app.slice/app-foot-1.scope")
    assert not dmn.in_own_service(12, tmp_path)  # a daemon started from a terminal: no such check
    proc("self", "/user.slice/user-1000.slice/user@1000.service")
    assert not dmn.in_own_service(12, tmp_path)


def test_omi_phone_pair_without_a_daemon(tmp_path, capsys):
    assert cli.main(["phone", "pair", "--socket", str(tmp_path / "none.sock")]) == cli.EXIT_NOT_RUNNING


# --- pieces ---------------------------------------------------------------------------------


def test_cbor_decodes_what_webauthn_uses():
    value = {"fmt": "none", "attStmt": {}, "authData": b"\x01\x02", 1: -7, -1: [True, False, None, 2**40]}
    assert pk.cbor_decode(cbor_encode(value)) == value


@pytest.mark.parametrize("raw", [
    b"\x9f\x01\xff",  # indefinite array
    b"\x5f\x41\x00\xff",  # indefinite bytes
    b"\xbf\x01\x02\xff",  # indefinite map
    b"\x7f\x61a\xff",  # indefinite text
])
def test_cbor_refuses_indefinite_lengths(raw):
    with pytest.raises(pk.CBORError, match="indefinite"):
        pk.cbor_decode(raw)


def test_cbor_refuses_deep_nesting():
    assert pk.cbor_decode(b"\x81" * 8 + b"\x00") == [[[[[[[[0]]]]]]]]
    with pytest.raises(pk.CBORError, match="deep"):
        pk.cbor_decode(b"\x81" * 9 + b"\x00")
    with pytest.raises(pk.CBORError, match="deep"):
        pk.cbor_decode(b"\xa1\x01" * 20 + b"\x00")


@pytest.mark.parametrize("raw", [b"", b"\x82\x01", b"\x5a\xff\xff\xff\xff", b"\x9b" + b"\xff" * 8,
                                 b"\xc1\x00", b"\xfb" + b"\x00" * 8, b"\x01\x02", b"\xa2\x01\x01\x01\x02"])
def test_cbor_refuses_bad_input(raw):
    with pytest.raises(pk.CBORError):
        pk.cbor_decode(raw)


def test_phone_list_is_written_privately_and_atomically(tmp_path):
    store = pk.PhoneStore(tmp_path / "sub" / "phones.json")
    store.add(FakeAuthenticator().entry(ME))
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600
    assert [p.name for p in store.path.parent.iterdir()] == ["phones.json"]  # no temp files left
    store.path.write_text("{broken")
    with pytest.raises(pk.AuthError, match="unreadable"):
        store.load()


def test_phone_list_defaults_to_the_data_dir():
    from omi import config

    assert pk.PhoneStore().path == config.DATA_DIR / "phones.json"


def test_rsa_keys_must_be_big_enough():
    from cryptography.hazmat.primitives.asymmetric import rsa

    small = rsa.generate_private_key(public_exponent=65537, key_size=1024).public_key().public_numbers()
    with pytest.raises(pk.AuthError, match="too small"):
        pk.cose_to_key({1: 3, 3: -257, -1: small.n.to_bytes(128, "big"), -2: small.e.to_bytes(3, "big")})


def test_ec_points_off_the_curve_are_refused():
    with pytest.raises(pk.AuthError, match="bad public key"):
        pk.cose_to_key({1: 2, 3: -7, -1: 1, -2: b"\x01" * 32, -3: b"\x02" * 32})
