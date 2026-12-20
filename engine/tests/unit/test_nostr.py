"""Pairing over public Nostr relays: signatures, events, filters and the pairing link."""

from __future__ import annotations

import json
import urllib.parse

import pytest
from openbikefit.adapters.phone_link import nostr
from openbikefit.adapters.phone_link.relay import DEFAULT_RELAYS, PairingConfig, new_room

ROOM = "AAAAAAAAAAAAAAAAAAAAAA"

# Official BIP340 test vectors 0-3 (secret key, aux_rand, message, signature).
BIP340 = (
    (
        "0000000000000000000000000000000000000000000000000000000000000003",
        "0000000000000000000000000000000000000000000000000000000000000000",
        "0000000000000000000000000000000000000000000000000000000000000000",
        "E907831F80848D1069A5371B402410364BDF1C5F8307B0084C55F1CE2DCA8215"
        "25F66A4A85EA8B71E482A74F382D2CE5EBEEE8FDB2172F477DF4900D310536C0",
    ),
    (
        "B7E151628AED2A6ABF7158809CF4F3C762E7160F38B4DA56A784D9045190CFEF",
        "0000000000000000000000000000000000000000000000000000000000000001",
        "243F6A8885A308D313198A2E03707344A4093822299F31D0082EFA98EC4E6C89",
        "6896BD60EEAE296DB48A229FF71DFE071BDE413E6D43F917DC8DCF8C78DE3341"
        "8906D11AC976ABCCB20B091292BFF4EA897EFCB639EA871CFA95F6DE339E4B0A",
    ),
    (
        "C90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B14E5C9",
        "C87AA53824B4D7AE2EB035A2B5BBBCCC080E76CDC6D1692C4B0B62D798E6D906",
        "7E2D58D8B3BCDF1ABADEC7829054F90DDA9805AAB56C77333024B9D0A508B75C",
        "5831AAEED7B44BB74E5EAB94BA9D4294C49BCF2A60728D8B4C200F50DD313C1B"
        "AB745879A5AD954A72C45A91C3A51D3C7ADEA98D82F8481E0E1E03674A6F3FB7",
    ),
    (
        "0B432B2677937381AEF05BB02A66ECD012773062CF3FA2549E44F58ED2401710",
        "FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF",
        "FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF",
        "7EB0509757E246F19449885651611CB965ECC1A187DD51B64FDA1EDC9637D5EC"
        "97582B9CB13DB3933705B32BA982AF5AF25FD78881EBB32771FC5922EFC66EA3",
    ),
)

# Shared with apps/phone-camera/src/nostr.test.ts: both sides must sign the same event.
EVENT_SECRET = bytes(range(1, 33))
EVENT_ID = "807959708782fa12b9e361e5a591b4dbaaf8af9c91d915fc5d89f6458aedeef7"
EVENT_SIG = (
    "38eca1e241a24cb5ae09e4f41dc59be4c9a65e477a4c0714ad3b029d005fb6e2"
    "f176944e6f0ce4f7b63eaf38abbe2f515621de350dcc50ed896c6552af1bbd5d"
)


@pytest.mark.parametrize(("secret", "aux", "message", "signature"), BIP340)
def test_bip340_vectors(secret: str, aux: str, message: str, signature: str) -> None:
    sig = nostr.sign(bytes.fromhex(secret), bytes.fromhex(message), bytes.fromhex(aux))
    assert sig.hex().upper() == signature


def test_event_is_signed_and_tagged_with_the_room() -> None:
    identity = nostr.Identity.from_secret(EVENT_SECRET)
    ev = nostr.event(identity, ROOM, "sealed-content", 1766000000, bytes(32))
    assert ev["kind"] == nostr.PAIRING_KIND
    assert 20000 <= nostr.PAIRING_KIND < 30000  # ephemeral: relays do not store it
    assert ev["tags"] == [["t", ROOM]]
    assert ev["id"] == EVENT_ID
    assert ev["sig"] == EVENT_SIG


def test_identities_are_fresh() -> None:
    assert nostr.Identity.new().pubkey != nostr.Identity.new().pubkey


def _relay_says(ev: dict[str, object], sub: str = "obf") -> str:
    return json.dumps(["EVENT", sub, ev])


def test_parse_keeps_only_this_rooms_events() -> None:
    ev = nostr.event(nostr.Identity.new(), ROOM, "x")
    got = nostr.parse(_relay_says(ev), "obf", ROOM)
    assert got is not None
    assert got.content == "x"
    assert nostr.parse(_relay_says(ev), "obf", "B" * 22) is None
    assert nostr.parse(_relay_says(ev, "other"), "obf", ROOM) is None
    assert nostr.parse(_relay_says({**ev, "kind": 1}), "obf", ROOM) is None
    assert nostr.parse(json.dumps(["NOTICE", "hello"]), "obf", ROOM) is None
    assert nostr.parse("not json", "obf", ROOM) is None
    big = nostr.event(nostr.Identity.new(), ROOM, "x" * nostr.MAX_MESSAGE_BYTES)
    assert nostr.parse(_relay_says(big), "obf", ROOM) is None


def test_pairing_link_carries_room_key_and_relays_after_the_hash() -> None:
    config = PairingConfig("https://cam.example/v1/camera/", ("wss://a.example", "wss://b.example"))
    page, fragment = config.camera_link(ROOM, bytes(32)).split("#")
    assert page == "https://cam.example/v1/camera/"
    params = dict(urllib.parse.parse_qsl(fragment))
    assert params == {"room": ROOM, "key": "A" * 43, "relays": "wss://a.example,wss://b.example"}


def test_pairing_requires_encrypted_transport_off_this_computer() -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        PairingConfig("http://cam.example/")
    with pytest.raises(ValueError, match="wss"):
        PairingConfig(relays=("ws://relay.example",))
    with pytest.raises(ValueError, match="relay"):
        PairingConfig(relays=())
    PairingConfig("http://localhost:5173/v1/camera/", ("ws://127.0.0.1:7000",))


def test_defaults_need_no_configuration() -> None:
    config = PairingConfig()
    assert config.camera_page_url.startswith("https://")
    assert config.relays == DEFAULT_RELAYS
    assert len(new_room()) == len(ROOM)
    assert new_room() != new_room()
