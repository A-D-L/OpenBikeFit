// Camera page: scan the QR code, allow the camera, keep the phone still beside the bike.
import { cameraConstraints, keepAwake, sentVideo, tuneSender } from "./camera";
import { cameraError, cameraReleaser, errorName, linkMessage } from "./link";
import { NostrChannel } from "./nostr";
import {
  allowMotion,
  type MotionAccess,
  type MotionProblem,
  SEND_PERIOD_MS,
  sendReading,
  SENSOR_CHANNEL,
  Vertical,
} from "./sensors";
import {
  importKey,
  open,
  PairingError,
  type PairingParams,
  parseFragment,
  PROTOCOL_VERSION,
  seal,
} from "./pairing";
import "./style.css";

const TEXT = {
  start: "Démarrer la caméra",
  connecting: "Connexion à l'ordinateur…",
  waiting: "En attente de l'ordinateur…",
  live: "Connecté : posez le téléphone de profil, à hauteur du pédalier.",
  lockWarning: "Gardez l'écran allumé : la caméra s'arrête si le téléphone se verrouille.",
  interrupted: "Connexion interrompue, reprise en cours… Gardez cette page ouverte.",
  lost: "La connexion avec l'ordinateur s'est arrêtée. Sur l'ordinateur, affichez un nouveau code QR et scannez-le.",
  failed:
    "La connexion directe a échoué (Wi-Fi invité ou isolé ?). Filmez avec l'appareil photo puis importez la vidéo sur l'ordinateur.",
  badLink: "Lien de jumelage invalide ou incomplet : rescannez le QR code.",
  noRelay:
    "Impossible de joindre les relais de jumelage : vérifiez la connexion Internet du téléphone, ou filmez puis importez la vidéo.",
  camera: "Accès à la caméra refusé : autorisez-le dans les réglages du navigateur.",
  cameraBusy:
    "La caméra est déjà utilisée (autre onglet ou application) : fermez-le, puis scannez à nouveau le code QR.",
  cameraOther: "Impossible d'ouvrir la caméra",
  slow: "Peu d'images par seconde : rapprochez-vous du routeur Wi-Fi et fermez les autres applications.",
  motionDenied:
    "Capteurs de mouvement refusés : l'ordinateur ne pourra pas corriger l'inclinaison du téléphone. Posez-le bien droit, ou rescannez le QR code et touchez « Autoriser ».",
  motionUnavailable:
    "Ce navigateur ne donne pas accès aux capteurs de mouvement : posez le téléphone bien droit, ou ouvrez le lien avec Chrome (Android) ou Safari (iPhone).",
} as const;

const STATS_PERIOD_MS = 2000;
const SLOW_FPS = 20; // below this the computer cannot give advice (quality gate)

function $(id: string): HTMLElement {
  const el = document.getElementById(id);
  if (!el) throw new Error(`#${id} missing`);
  return el;
}

function say(text: string, tone: "info" | "error" = "info"): void {
  const status = $("status");
  status.textContent = text;
  status.dataset.tone = tone;
}

const OFFER_RETRY_MS = 5000; // resend the offer until the computer answers
const OFFER_ATTEMPTS = 6;

async function run(motion: Promise<MotionAccess>): Promise<void> {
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
  } catch (e) {
    say(cameraText(e), "error");
    return;
  }
  ($("preview") as HTMLVideoElement).srcObject = stream;
  const wakeLock = await keepAwake();
  if (!wakeLock) say(TEXT.lockWarning);
  // Every end of the link frees the camera: a tab that keeps it makes the next scan fail.
  const release = cameraReleaser(stream, wakeLock);
  window.addEventListener("pagehide", release);

  const key = await importKey(params.key);
  const room = params.room;
  const pc = new RTCPeerConnection({ iceServers: [] }); // LAN only (§12)
  for (const track of stream.getVideoTracks()) {
    await tuneSender(pc.addTrack(track, stream));
  }
  // Created before the offer so that it is negotiated with the video.
  const sensors = pc.createDataChannel(SENSOR_CHANNEL, { ordered: false, maxRetransmits: 0 });
  startSensors(sensors, await motion);

  say(TEXT.connecting);
  const answered = { value: false }; // set from the relay callback
  const channel = new NostrChannel(params.relays, room, (content) => {
    if (answered.value) return;
    void (async () => {
      let answer;
      try {
        answer = await open(key, room, content);
      } catch {
        return; // not sealed with this QR code's key: ignore it
      }
      if (answer.type !== "answer" || answered.value) return;
      answered.value = true;
      await pc.setRemoteDescription({ type: "answer", sdp: answer.sdp });
    })().catch(() => {
      say(TEXT.failed, "error");
      release();
    });
  });
  if ((await channel.open()) === 0) {
    say(TEXT.noRelay, "error");
    release();
    return;
  }
  let wasConnected = false;
  pc.onconnectionstatechange = () => {
    const message = linkMessage(pc.connectionState, wasConnected);
    if (message === "live") {
      say(TEXT.live);
      if (!wasConnected) {
        wasConnected = true;
        channel.close(); // signalling is over; media flows directly
        showSentVideo(pc);
      }
    } else if (message === "interrupted") {
      say(TEXT.interrupted); // the camera and the wake lock are kept: it may come back
    } else if (message !== null) {
      say(message === "lost" ? TEXT.lost : TEXT.failed, "error");
      channel.close();
      release();
      pc.close();
    }
  };
  await pc.setLocalDescription(await pc.createOffer());
  await iceGatheringComplete(pc);
  const offer = await seal(key, room, {
    v: PROTOCOL_VERSION,
    type: "offer",
    sdp: pc.localDescription?.sdp ?? "",
  });
  say(TEXT.waiting);
  for (let attempt = 0; attempt < OFFER_ATTEMPTS && !answered.value; attempt++) {
    await channel.send(offer);
    await new Promise((resolve) => setTimeout(resolve, OFFER_RETRY_MS));
  }
}

function cameraText(e: unknown): string {
  switch (cameraError(e)) {
    case "busy":
      return TEXT.cameraBusy;
    case "denied":
      return TEXT.camera;
    case "other":
      return `${TEXT.cameraOther} (${errorName(e) ?? String(e)}).`;
  }
}

/** The phone's vertical, so the computer can level the measurements; says why when it cannot. */
function startSensors(channel: RTCDataChannel, access: MotionAccess): void {
  const vertical = new Vertical(access, performance.now());
  if (access === "granted") {
    window.addEventListener("devicemotion", (e) => {
      const g = e.accelerationIncludingGravity;
      vertical.push(g?.x ?? null, g?.y ?? null);
    });
  }
  let shown: MotionProblem | null = null;
  const timer = setInterval(() => {
    if (channel.readyState === "closed") {
      clearInterval(timer);
      return;
    }
    const problem = vertical.problem(performance.now());
    if (problem !== shown) {
      shown = problem;
      showMotion(problem);
    }
    // Repeated every period: the channel does not retransmit (maxRetransmits: 0).
    sendReading(vertical, channel, screen);
  }, SEND_PERIOD_MS);
}

function showMotion(problem: MotionProblem | null): void {
  const line = $("motion");
  line.textContent =
    problem === null ? "" : problem === "denied" ? TEXT.motionDenied : TEXT.motionUnavailable;
  line.dataset.tone = "warn";
}

/** What is really sent, so a slow link shows on the phone too. */
function showSentVideo(pc: RTCPeerConnection): void {
  const timer = setInterval(() => {
    // Kept through a temporary "disconnected": the link may come back.
    if (pc.connectionState === "failed" || pc.connectionState === "closed") {
      clearInterval(timer);
      $("sent").textContent = "";
      return;
    }
    void pc.getStats().then((report) => {
      const sent = sentVideo(report);
      if (!sent) return;
      const fps = Math.round(sent.fps);
      const slow = fps > 0 && fps < SLOW_FPS;
      $("sent").textContent =
        `${String(sent.width)}×${String(sent.height)} · ${String(fps)} images/s` +
        (slow ? ` — ${TEXT.slow}` : "");
      $("sent").dataset.tone = slow ? "error" : "info";
    });
  }, STATS_PERIOD_MS);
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
  // Asked within the tap itself: iOS only allows it there.
  void run(allowMotion());
});
