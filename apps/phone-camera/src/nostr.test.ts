import {
  fromHex,
  identityFrom,
  makeEvent,
  PAIRING_KIND,
  parseRelayMessage,
  publicKey,
  sign,
  toHex,
} from "./nostr";

const ROOM = "AAAAAAAAAAAAAAAAAAAAAA";

// Official BIP340 test vectors 0-3: secret key, public key, aux_rand, message, signature.
const BIP340 = [
  [
    "0000000000000000000000000000000000000000000000000000000000000003",
    "F9308A019258C31049344F85F89D5229B531C845836F99B08601F113BCE036F9",
    "0000000000000000000000000000000000000000000000000000000000000000",
    "0000000000000000000000000000000000000000000000000000000000000000",
    "E907831F80848D1069A5371B402410364BDF1C5F8307B0084C55F1CE2DCA821525F66A4A85EA8B71E482A74F382D2CE5EBEEE8FDB2172F477DF4900D310536C0",
  ],
  [
    "B7E151628AED2A6ABF7158809CF4F3C762E7160F38B4DA56A784D9045190CFEF",
    "DFF1D77F2A671C5F36183726DB2341BE58FEAE1DA2DECED843240F7B502BA659",
    "0000000000000000000000000000000000000000000000000000000000000001",
    "243F6A8885A308D313198A2E03707344A4093822299F31D0082EFA98EC4E6C89",
    "6896BD60EEAE296DB48A229FF71DFE071BDE413E6D43F917DC8DCF8C78DE33418906D11AC976ABCCB20B091292BFF4EA897EFCB639EA871CFA95F6DE339E4B0A",
  ],
  [
    "C90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B14E5C9",
    "DD308AFEC5777E13121FA72B9CC1B7CC0139715309B086C960E18FD969774EB8",
    "C87AA53824B4D7AE2EB035A2B5BBBCCC080E76CDC6D1692C4B0B62D798E6D906",
    "7E2D58D8B3BCDF1ABADEC7829054F90DDA9805AAB56C77333024B9D0A508B75C",
    "5831AAEED7B44BB74E5EAB94BA9D4294C49BCF2A60728D8B4C200F50DD313C1BAB745879A5AD954A72C45A91C3A51D3C7ADEA98D82F8481E0E1E03674A6F3FB7",
  ],
  [
    "0B432B2677937381AEF05BB02A66ECD012773062CF3FA2549E44F58ED2401710",
    "25D1DFF95105F5253C4022F628A996AD3A0D95FBF21D468A1B33F8C160D8F517",
    "FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF",
    "FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF",
    "7EB0509757E246F19449885651611CB965ECC1A187DD51B64FDA1EDC9637D5EC97582B9CB13DB3933705B32BA982AF5AF25FD78881EBB32771FC5922EFC66EA3",
  ],
] as const;

describe("BIP340 signatures", () => {
  it.each(BIP340)("vector %s", async (secret, pub, aux, message, signature) => {
    expect(toHex(publicKey(fromHex(secret))).toUpperCase()).toBe(pub);
    const sig = await sign(fromHex(secret), fromHex(message), fromHex(aux));
    expect(toHex(sig).toUpperCase()).toBe(signature);
  });
});

describe("pairing events", () => {
  it("signs the same event as the engine", async () => {
    // engine/tests/unit/test_nostr.py: secret 1..32, created_at 1766000000, aux zero.
    const identity = identityFrom(Uint8Array.from({ length: 32 }, (_, i) => i + 1));
    const ev = await makeEvent(identity, ROOM, "sealed-content", 1766000000, new Uint8Array(32));
    expect(ev.kind).toBe(PAIRING_KIND);
    expect(ev.tags).toEqual([["t", ROOM]]);
    expect(ev.id).toBe("807959708782fa12b9e361e5a591b4dbaaf8af9c91d915fc5d89f6458aedeef7");
    expect(ev.sig).toBe(
      "38eca1e241a24cb5ae09e4f41dc59be4c9a65e477a4c0714ad3b029d005fb6e2f176944e6f0ce4f7b63eaf38abbe2f515621de350dcc50ed896c6552af1bbd5d",
    );
  });

  it("keeps only this room's events from relays", async () => {
    const identity = identityFrom(Uint8Array.from({ length: 32 }, (_, i) => i + 1));
    const ev = await makeEvent(identity, ROOM, "x");
    const said = (event: unknown, sub = "obf") => JSON.stringify(["EVENT", sub, event]);
    expect(parseRelayMessage(said(ev), ROOM)?.content).toBe("x");
    expect(parseRelayMessage(said(ev), "B".repeat(22))).toBeNull();
    expect(parseRelayMessage(said(ev, "other"), ROOM)).toBeNull();
    expect(parseRelayMessage(said({ ...ev, kind: 1 }), ROOM)).toBeNull();
    expect(parseRelayMessage(JSON.stringify(["NOTICE", "hi"]), ROOM)).toBeNull();
    expect(parseRelayMessage("not json", ROOM)).toBeNull();
    expect(parseRelayMessage(said({ ...ev, content: "x".repeat(70000) }), ROOM)).toBeNull();
  });
});
