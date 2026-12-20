// Camera page: scan the QR code, allow the camera, keep the phone still beside the bike.
import { cameraConstraints, keepAwake, tuneSender } from "./camera";
import {
  importKey,
  open,
  PairingError,
  type PairingParams,
  parseFragment,
  PROTOCOL_VERSION,
  roomSocketUrl,
  seal,
} from "./pairing";
import "./style.css";

const TEXT = {
  start: "Démarrer la caméra",
  connecting: "Connexion à l'ordinateur…",
  waiting: "En attente de l'ordinateur…",
  live: "Connecté : posez le téléphone de profil, à hauteur du pédalier.",
  lockWarning: "Gardez l'écran allumé : la caméra s'arrête si le téléphone se verrouille.",
  ended: "Connexion terminée. Rescannez le QR code pour recommencer.",
  failed:
    "La connexion directe a échoué (Wi-Fi invité ou isolé ?). Filmez avec l'appareil photo puis importez la vidéo sur l'ordinateur.",
  badLink: "Lien de jumelage invalide ou incomplet : rescannez le QR code.",
  camera: "Accès à la caméra refusé : autorisez-le dans les réglages du navigateur.",
} as const;

const $ = <T extends HTMLElement>(id: string) => {
  const el = document.getElementById(id);
  if (!el) throw new Error(`#${id} missing`);
  return el as T;
};

function say(text: string, tone: "info" | "error" = "info"): void {
  const status = $("status");
  status.textContent = text;
  status.dataset.tone = tone;
}

interface RelayMessage {
  type: "relay" | "peer.joined" | "peer.left" | "error";
  data?: string;
}

async function run(): Promise<void> {
  let params: PairingParams;
  try {
    params = parseFragment(location.hash);
  } catch (e) {
    say(e instanceof PairingError ? TEXT.badLink : String(e), "error");
    return;
  }
  // Remove the key from the address bar and history as soon as it is read.
  history.replaceState(null, "", location.pathname);

  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getUserMedia(cameraConstraints());
  } catch {
    say(TEXT.camera, "error");
    return;
  }
  $<HTMLVideoElement>("preview").srcObject = stream;
  const wakeLock = await keepAwake();
  if (!wakeLock) say(TEXT.lockWarning);

  const key = await importKey(params.key);
  const room = params.room;
  const pc = new RTCPeerConnection({ iceServers: [] }); // LAN only (§12)
  for (const track of stream.getVideoTracks()) {
    await tuneSender(pc.addTrack(track, stream));
  }

  say(TEXT.connecting);
  const socket = new WebSocket(roomSocketUrl(params));
  socket.onmessage = (event) => {
    void (async () => {
      const message = JSON.parse(String(event.data)) as RelayMessage;
      if (message.type === "peer.joined") {
        const offer = await pc.createOffer();
        await pc.setLocalDescription(offer);
        await iceGatheringComplete(pc);
        const sdp = pc.localDescription?.sdp ?? "";
        socket.send(await seal(key, room, { v: PROTOCOL_VERSION, type: "offer", sdp }));
      } else if (message.type === "relay" && message.data) {
        const answer = await open(key, room, message.data);
        if (answer.type === "answer") {
          await pc.setRemoteDescription({ type: "answer", sdp: answer.sdp });
        }
      }
    })().catch(() => {
      say(TEXT.failed, "error");
    });
  };
  socket.onopen = () => {
    say(TEXT.waiting);
  };

  pc.onconnectionstatechange = () => {
    if (pc.connectionState === "connected") {
      say(TEXT.live);
      socket.close(); // signalling is over; media flows directly
    } else if (pc.connectionState === "failed") {
      say(TEXT.failed, "error");
    } else if (pc.connectionState === "closed" || pc.connectionState === "disconnected") {
      say(TEXT.ended);
      void wakeLock?.release();
    }
  };
}

/** Non-trickle ICE: send one offer with every LAN candidate (fewer relay round trips). */
function iceGatheringComplete(pc: RTCPeerConnection, timeoutMs = 3000): Promise<void> {
  if (pc.iceGatheringState === "complete") return Promise.resolve();
  return new Promise((resolve) => {
    const done = () => {
      pc.removeEventListener("icegatheringstatechange", check);
      resolve();
    };
    const check = () => {
      if (pc.iceGatheringState === "complete") done();
    };
    pc.addEventListener("icegatheringstatechange", check);
    setTimeout(done, timeoutMs);
  });
}

$("start").textContent = TEXT.start;
$("start").addEventListener("click", () => {
  $("start").hidden = true;
  void run();
});
