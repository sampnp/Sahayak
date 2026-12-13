// The candidate's voice interview page. Plain JavaScript, no libraries.
//
// 1. Read the interview info (role, name, status, transcript) from our API.
// 2. On Start: get the microphone, ask the API for a voice session id, and connect to the
//    voice pipeline with WebRTC (audio both ways, plus a small "data channel" for events).
// 3. During the call, Pipecat sends events (who is speaking) over the data channel; we show
//    them as a status line and reload the transcript from the API when the agent speaks.
// 4. We also measure how long the candidate waited for each reply and send it to the API.

const token = decodeURIComponent(location.pathname.split("/").pop());
const $ = (id) => document.getElementById(id);

let peer = null;        // RTCPeerConnection: the WebRTC connection to the server
let microphone = null;  // MediaStream from the candidate's microphone
let pingTimer = null;   // keep-alive: the server treats a silent data channel as disconnected
let callOpen = false;
let meter = null;       // the delay measurement below: { context, buffer, mic, agent, timer }

// ---------- Talking to our API ----------
async function api(method, path, body) {
  const response = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : `Error ${response.status}`);
  }
  return data;
}

// ---------- Showing things on the page ----------
function show(id, visible) {
  $(id).hidden = !visible;
}

function showError(message) {
  $("error").textContent = message;
  show("error", true);
}

function setStatus(state, text) {
  $("status").dataset.state = state;
  $("status-text").textContent = text;
}

function renderTranscript(turns) {
  const list = $("transcript");
  list.replaceChildren();
  for (const turn of turns) {
    const item = document.createElement("li");
    item.className = turn.speaker;
    const who = document.createElement("span");
    who.className = "who";
    who.textContent = turn.speaker === "agent" ? "Interviewer" : "You";
    item.append(who, document.createTextNode(turn.text)); // textContent only: never HTML
    list.append(item);
  }
  show("transcript-box", turns.length > 0);
  list.lastElementChild?.scrollIntoView({ block: "nearest" });
}

const isFinished = (info) => info.status === "completed" || info.status === "scored";

async function loadInfo() {
  const info = await api("GET", `/interview/${encodeURIComponent(token)}`);
  $("role").textContent = info.role;
  $("greeting").textContent = `Hello ${info.candidate_name}.`;
  renderTranscript(info.transcript);
  return info;
}

// ---------- Measuring the delay the candidate feels (D67) ----------
// From the moment the candidate's microphone goes quiet to the moment the agent's voice can be
// heard. The server times its own steps, but it can't see the VAD's short wait, the network or
// the audio buffers. This number includes all of them: it is what the candidate experiences.
const LOUD = 0.02;            // microphone level (0 to 1) we count as the candidate speaking
const AUDIBLE = 0.005;        // agent audio level we count as "the reply can be heard"
let lastVoiceAt = null;       // performance.now() when the candidate was last heard
let speechStartedAt = null;   // when the server said "user started speaking"
let speechEndedAt = null;     // the candidate's last sound before the server said "stopped"
let waitingForReply = false;  // true until the agent's reply can be heard
let agentAudible = false;
let hiddenDuringWait = false; // background tabs check far less often, so skip those numbers

function startMeter() {
  const context = new AudioContext();
  context.resume().catch(() => {}); // started from the Start click, so the browser allows it
  const mic = context.createAnalyser();
  mic.fftSize = 1024; // about 20 ms of sound per check
  context.createMediaStreamSource(microphone).connect(mic);
  meter = { context, mic, agent: null, buffer: new Float32Array(mic.fftSize) };
  meter.timer = setInterval(checkLevels, 20);
}

function meterAgentAudio(stream) {
  if (!meter) return;
  meter.agent = meter.context.createAnalyser();
  meter.agent.fftSize = 1024;
  meter.context.createMediaStreamSource(stream).connect(meter.agent); // not to the speakers: the <audio> element plays it
}

function loudness(analyser) {
  analyser.getFloatTimeDomainData(meter.buffer);
  let sum = 0;
  for (const sample of meter.buffer) sum += sample * sample;
  return Math.sqrt(sum / meter.buffer.length); // RMS: the average loudness of the last ~20 ms
}

function checkLevels() {
  const now = performance.now();
  const audible = meter.agent ? loudness(meter.agent) > AUDIBLE : false;
  if (document.hidden) hiddenDuringWait = true;
  // While the agent is talking, sound on the microphone may be its own echo: ignore it.
  if (!audible && loudness(meter.mic) > LOUD) lastVoiceAt = now;
  if (audible && !agentAudible && waitingForReply) {
    waitingForReply = false;
    if (!hiddenDuringWait) reportDelay(now - speechEndedAt);
  }
  agentAudible = audible;
}

// The server's VAD events tell us a turn happened; the microphone level says exactly when the
// candidate went quiet. Sound after "stopped" (a cough, typing) doesn't move the end.
function candidateStartedSpeaking() {
  speechStartedAt = performance.now();
  waitingForReply = false;
}

function candidateStoppedSpeaking() {
  // Only use a sound heard during this turn (the start event arrives a little after the
  // speech really starts, so allow one second). Otherwise the microphone was too quiet to tell.
  const heardThisTurn = lastVoiceAt !== null && speechStartedAt !== null && lastVoiceAt > speechStartedAt - 1000;
  speechEndedAt = lastVoiceAt;
  waitingForReply = heardThisTurn;
  hiddenDuringWait = document.hidden;
}

function reportDelay(ms) {
  console.info(`Reply delay measured in the browser: ${Math.round(ms)} ms`);
  api("POST", `/voice/${encodeURIComponent(token)}/latency`, { ms: Math.round(ms) }).catch(() => {});
}

function stopMeter() {
  if (!meter) return;
  clearInterval(meter.timer);
  meter.context.close();
  meter = null;
  waitingForReply = false;
}

// ---------- The call ----------
async function startCall() {
  $("start").disabled = true;
  show("error", false);
  try {
    microphone = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch {
    $("start").disabled = false;
    showError("We couldn't use your microphone. Please allow microphone access and try again.");
    return;
  }
  try {
    startMeter();
  } catch {
    meter = null; // the measurement is optional: the interview works without it
  }

  try {
    const { session_id } = await api("POST", `/voice/${encodeURIComponent(token)}/session`);
    show("before", false);
    show("after", false);
    show("during", true);
    setStatus("connecting", "Connecting…");
    callOpen = true;

    peer = new RTCPeerConnection(); // local app: no outside (STUN/TURN) servers needed
    // Audio goes both ways: our microphone out, the agent's voice in.
    peer.addTransceiver(microphone.getAudioTracks()[0], { direction: "sendrecv" });
    peer.ontrack = (event) => {
      const stream = event.streams[0] || new MediaStream([event.track]);
      $("agent-audio").srcObject = stream;
      meterAgentAudio(stream);
    };
    peer.onconnectionstatechange = () => {
      if (["failed", "disconnected", "closed"].includes(peer?.connectionState)) endCall();
    };

    const channel = peer.createDataChannel("events", { ordered: true });
    channel.onopen = () => {
      pingTimer = setInterval(() => channel.readyState === "open" && channel.send("ping"), 1000);
    };
    channel.onmessage = (event) => handleServerMessage(event.data);

    await peer.setLocalDescription(await peer.createOffer());
    await waitForNetworkCandidates(peer);
    const answer = await api("POST", `/voice/sessions/${session_id}/offer`, {
      sdp: peer.localDescription.sdp,
      type: peer.localDescription.type,
    });
    await peer.setRemoteDescription({ sdp: answer.sdp, type: answer.type });
  } catch (error) {
    await endCall();
    showError(error.message);
  }
}

// Send the offer once the browser has listed its network addresses (fast on a local machine),
// so we don't need a second request to send them later.
function waitForNetworkCandidates(connection, timeoutMs = 3000) {
  if (connection.iceGatheringState === "complete") return Promise.resolve();
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, timeoutMs);
    connection.addEventListener("icegatheringstatechange", () => {
      if (connection.iceGatheringState === "complete") {
        clearTimeout(timer);
        resolve();
      }
    });
  });
}

// Events from the server. Pipecat sends "RTVI" messages (label "rtvi-ai") about who is
// speaking, and a "signalling" message "peerLeft" when the call ends.
function handleServerMessage(raw) {
  let message;
  try {
    message = JSON.parse(raw);
  } catch {
    return;
  }
  if (message.type === "signalling" && message.message?.type === "peerLeft") {
    endCall();
    return;
  }
  if (message.label !== "rtvi-ai") return;
  switch (message.type) {
    case "user-started-speaking":
      setStatus("listening", "Listening…");
      candidateStartedSpeaking();
      break;
    case "user-stopped-speaking":
      setStatus("thinking", "Thinking…");
      candidateStoppedSpeaking();
      break;
    case "bot-started-speaking":
      setStatus("speaking", "Interviewer is speaking…");
      loadInfo().catch(() => {}); // the agent's reply is saved before it is spoken
      break;
    case "bot-stopped-speaking":
      setStatus("your-turn", "Your turn. Speak when you're ready.");
      break;
  }
}

async function endCall() {
  if (!callOpen) return;
  callOpen = false;
  clearInterval(pingTimer);
  stopMeter();
  peer?.close();
  peer = null;
  microphone?.getTracks().forEach((track) => track.stop());
  microphone = null;
  show("during", false);

  const info = await loadInfo().catch(() => null);
  if (info && isFinished(info)) {
    $("after").textContent = "The interview is finished. Thank you! A recruiter will get back to you.";
    show("after", true);
  } else {
    $("after").textContent = "The call has ended. Your answers so far are saved. You can continue now or later from your link.";
    show("after", true);
    show("before", true);
    $("start").textContent = "Continue voice interview";
    $("start").disabled = false;
  }
}

$("start").addEventListener("click", startCall);
$("end").addEventListener("click", () => {
  if (confirm("End the call? Your answers so far are saved and you can continue later.")) endCall();
});

// ---------- First load ----------
loadInfo()
  .then((info) => {
    if (isFinished(info)) {
      $("after").textContent = "This interview is already finished. Thank you!";
      show("after", true);
    } else if (!info.consent_given) {
      showError("Please open your interview link and accept the notice first, then start the voice interview from there.");
    } else {
      show("before", true);
    }
  })
  .catch((error) => {
    $("role").textContent = "Voice interview";
    showError(error.message);
  });
