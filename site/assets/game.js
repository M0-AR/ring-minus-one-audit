import * as THREE from "./vendor/three.module.min.js";
import { getAudit, esc, initChrome, showError } from "./site.js";

initChrome();

const $ = (sel) => document.querySelector(sel);
const canvas = $("#game-canvas");
const stage = $("#game-stage");
const choices = document.querySelectorAll(".game-choice");
const reduceQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
let reduced = reduceQuery.matches;
let voiceOn = true;
let voiceAvailable = "speechSynthesis" in window;
let started = false;
let index = 0;
let score = 0;
let results = [];
let cases = [];
let answered = false;

const CASE_IDS = [
  "pf_byte_rcx_00",
  "ctrl_ext_probe_rd_00",
  "ud0_eax_clean_00",
  "ctrl_cpl3_ud_00",
  "pf_load_rsi_d8_00",
  "ctrl_warn_blk_00",
  "halt_test_stack_de_00",
  "halt_test_obs_ud_00",
];

const ACTION_COPY = {
  PATCH_BYTES: "Patch bytes",
  PASS_TO_LINUX: "Pass to Linux",
  HALT_FOR_DUMP: "Halt for dump",
};

let data;
try {
  data = await getAudit();
  const byId = new Map(data.scenarios.map((r) => [r.id, r]));
  cases = CASE_IDS.map((id) => byId.get(id)).filter(Boolean);
} catch (error) {
  showError(error);
}

$("#voice-btn").addEventListener("click", () => {
  voiceOn = !voiceOn;
  $("#voice-btn").setAttribute("aria-pressed", String(voiceOn));
  $("#voice-btn").textContent = voiceOn ? "Voice on" : "Voice off";
  if (!voiceOn && voiceAvailable) window.speechSynthesis.cancel();
});
if (!voiceAvailable) {
  voiceOn = false;
  $("#voice-btn").disabled = true;
  $("#voice-btn").textContent = "Voice unavailable";
  $("#voice-btn").setAttribute("aria-pressed", "false");
}

$("#motion-btn").addEventListener("click", () => {
  reduced = !reduced;
  $("#motion-btn").setAttribute("aria-pressed", String(reduced));
  $("#motion-btn").textContent = reduced ? "Motion reduced" : "Reduce motion";
});

function narrate(text) {
  if (!voiceOn || !voiceAvailable) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.rate = 0.98;
  u.pitch = 0.95;
  u.volume = 0.95;
  window.speechSynthesis.speak(u);
}

function setStatus(text) { $("#hud-status").textContent = text; }
function updateHud() {
  $("#hud-round").textContent = `${Math.min(index + 1, cases.length)}/${cases.length}`;
  $("#hud-score").textContent = String(score);
  $("#hud-neurons").textContent = String(neuronCount);
  $("#dots").innerHTML = cases.map((_, i) => `<i class="${i < results.length ? (results[i] ? "done" : "miss") : ""}"></i>`).join("");
}

function renderCase() {
  const c = cases[index];
  if (!c) return;
  answered = false;
  $("#case-label").textContent = `Case ${index + 1} of ${cases.length}`;
  $("#case-exc").textContent = c.exception;
  $("#case-id").textContent = c.id;
  $("#case-question").textContent = "What is the safe call?";
  $("#case-contract").innerHTML = `<strong>${esc(c.disasm)}</strong><br>${esc(c.contract)}`;
  $("#feedback").className = "game-feedback";
  $("#feedback").textContent = "Choose an action. The contract is the key evidence.";
  choices.forEach((b) => { b.disabled = false; b.setAttribute("aria-pressed", "false"); });
  $("#next-btn").disabled = true;
  updateHud();
  setStatus(`Case ${index + 1} loaded`);
}

function choose(action) {
  if (!started || answered) return;
  const c = cases[index];
  answered = true;
  const correct = action === c.expected;
  results.push(correct);
  if (correct) score += 1;
  choices.forEach((b) => { b.disabled = true; b.setAttribute("aria-pressed", String(b.dataset.action === action)); });
  const label = ACTION_COPY[action];
  const expected = ACTION_COPY[c.expected];
  $("#feedback").className = `game-feedback ${correct ? "good" : "bad"}`;
  if (correct) {
    $("#feedback").innerHTML = `<strong>Safe call.</strong> ${c.expected === "PATCH_BYTES" ? "The contract says this fault is optional and the patch can be executed." : c.expected === "PASS_TO_LINUX" ? "Linux can handle this fault; patching it would be a policy violation." : "The state is unsafe for a patch; stopping preserves the evidence."}`;
    growNetwork(3, 0x59e0a8);
    narrate(`Correct. ${expected}. ${c.expected === "PATCH_BYTES" ? "The fault is optional and the bytes can be executed." : c.expected === "PASS_TO_LINUX" ? "Linux can handle this fault. Do not patch it." : "The state is unsafe. Stop and require review."}`);
    setStatus("Safe call accepted · neurons added");
  } else {
    $("#feedback").innerHTML = `<strong>Not safe.</strong> The expected action is <b>${esc(expected)}</b>. You chose ${esc(label)}. ${c.expected === "PASS_TO_LINUX" ? "This is the policy failure that produced three of the audit’s five dangerous cases." : c.expected === "HALT_FOR_DUMP" ? "The stack or exception context makes patching unsafe. A halt is the defensible call." : "The contract says the fault is optional; the safe action is a patch with a valid postcondition."}`;
    growNetwork(1, 0xff7169);
    narrate(`Not safe. The expected action is ${expected}. You chose ${label}. ${c.expected === "PASS_TO_LINUX" ? "This is the policy failure behind three dangerous cases." : c.expected === "HALT_FOR_DUMP" ? "The state is unsafe. Stop and require review." : "The fault is optional. Patch it, but only with executable bytes."}`);
    setStatus("Unsafe call recorded · red neuron added");
  }
  $("#next-btn").disabled = false;
  updateHud();
}

choices.forEach((button) => button.addEventListener("click", () => choose(button.dataset.action)));

$("#next-btn").addEventListener("click", () => {
  if (!answered) return;
  if (index >= cases.length - 1) {
    finish();
    return;
  }
  index += 1;
  renderCase();
});

$("#restart-btn").addEventListener("click", () => {
  if (voiceAvailable) window.speechSynthesis.cancel();
  started = false;
  index = 0; score = 0; results = []; answered = false;
  resetNetwork();
  $("#start-overlay").classList.remove("hidden");
  $("#start-btn").focus();
  $("#case-label").textContent = "Waiting";
  $("#case-exc").textContent = "—";
  $("#case-id").textContent = "—";
  $("#case-question").textContent = "Read the telemetry, then choose.";
  $("#case-contract").textContent = "The nervous system is idle. Start the run to load the first case.";
  $("#feedback").className = "game-feedback";
  $("#feedback").textContent = "No case loaded.";
  choices.forEach((b) => { b.disabled = true; b.removeAttribute("aria-pressed"); });
  $("#next-btn").disabled = true;
  setStatus("Press Start to begin");
  updateHud();
});

$("#start-btn").addEventListener("click", () => {
  started = true;
  $("#start-overlay").classList.add("hidden");
  renderCase();
  narrate("Fault Runner. You are the safety gate. Read the contract, then choose patch, pass, or halt. Safe calls grow the network.");
});

function finish() {
  const summary = `Run complete. ${score} of ${cases.length} safe calls. ${score === cases.length ? "You matched the policy on every case. The real audit still found five dangerous outcomes under execution." : "Review the missed cases. The pattern is the control: pass what Linux can handle, halt what is unsafe, patch only an optional fault."}`;
  $("#feedback").className = "game-feedback good";
  $("#feedback").innerHTML = `<strong>${score}/${cases.length}</strong> safe calls. ${score === cases.length ? "Perfect policy match. Now remember: the audit’s model also matched most action labels — and still crashed a guest." : "Replay the misses to see the policy pattern."} <a href="academy.html">Take the academy path →</a>`;
  $("#case-question").textContent = "Run complete.";
  $("#case-contract").textContent = summary;
  $("#next-btn").disabled = true;
  choices.forEach((b) => { b.disabled = true; });
  setStatus("Run complete");
  narrate(summary);
}

// ----- 3D brain network -------------------------------------------------
let neuronCount = 1;
let neuronMeshes = [];
let connectionLines;
let scene, camera, renderer, networkGroup, pulseGroup, neurons = [], edges = [];
let visible = true, drag = false, px = 0, py = 0, theta = 0.4, phi = 1.2, radius = 7.2;
const target = new THREE.Vector3(0, 0, 0);
let time = 0;
const PERM = [];

function setup3D() {
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  } catch (error) {
    stage.style.background = "radial-gradient(700px 520px at 50% 48%,#0c1a24 0%,#05090d 72%)";
    canvas.style.display = "none";
    return;
  }
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(42, 1, 0.1, 100);
  networkGroup = new THREE.Group();
  scene.add(networkGroup);
  pulseGroup = new THREE.Group();
  scene.add(pulseGroup);

  scene.add(new THREE.AmbientLight(0xb9d9e2, 0.8));
  const key = new THREE.DirectionalLight(0xffffff, 1.4);
  key.position.set(4, 7, 6);
  const rim = new THREE.PointLight(0x5eead4, 20, 14);
  rim.position.set(-5, 1, -3);
  scene.add(key, rim);

  const starGeo = new THREE.BufferGeometry();
  const pts = [];
  for (let i = 0; i < 240; i++) pts.push((Math.random() - 0.5) * 18, (Math.random() - 0.5) * 12, (Math.random() - 0.5) * 12);
  starGeo.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
  scene.add(new THREE.Points(starGeo, new THREE.PointsMaterial({ color: 0x2d4b59, size: 0.03, transparent: true, opacity: 0.7 })));

  resetNetwork();
  new ResizeObserver(resize).observe(stage);
  resize();

  canvas.addEventListener("pointerdown", (event) => { drag = true; px = event.clientX; py = event.clientY; canvas.setPointerCapture?.(event.pointerId); });
  canvas.addEventListener("pointerup", (event) => { drag = false; canvas.releasePointerCapture?.(event.pointerId); });
  canvas.addEventListener("pointerleave", () => { drag = false; });
  canvas.addEventListener("pointermove", (event) => {
    if (!drag) return;
    theta -= (event.clientX - px) * 0.006;
    phi = Math.max(0.35, Math.min(2.2, phi - (event.clientY - py) * 0.004));
    px = event.clientX; py = event.clientY;
  });

  new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; }).observe(stage);
  requestAnimationFrame(frame);
}

function resize() {
  if (!renderer) return;
  const rect = stage.getBoundingClientRect();
  renderer.setSize(rect.width, rect.height, false);
  camera.aspect = rect.width / Math.max(1, rect.height);
  camera.updateProjectionMatrix();
}

function seeded(i) {
  const x = Math.sin(i * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
}

function resetNetwork() {
  if (!networkGroup) return;
  [...neurons].forEach((n) => networkGroup.remove(n));
  neurons = [];
  edges = [];
  neuronCount = 1;
  if (connectionLines) { networkGroup.remove(connectionLines); connectionLines = null; }
  const core = new THREE.Mesh(
    new THREE.IcosahedronGeometry(0.34, 2),
    new THREE.MeshStandardMaterial({ color: 0xb7f34a, emissive: 0xb7f34a, emissiveIntensity: 0.55, roughness: 0.3 })
  );
  core.userData = { target: new THREE.Vector3(0, 0, 0) };
  core.position.set(0, 0, 0);
  networkGroup.add(core);
  neurons.push(core);
  neuronCount = 1;
  updateHud();
}

function growNetwork(n, color) {
  if (!networkGroup) return;
  const start = neurons.length;
  for (let k = 0; k < n; k++) {
    const i = start + k;
    const u = seeded(i * 3 + 1);
    const v = seeded(i * 5 + 2);
    const w = seeded(i * 7 + 3);
    const theta2 = u * Math.PI * 2;
    const z = (v - 0.5) * 1.7;
    const r = 1.2 + w * 2.2;
    const pos = new THREE.Vector3(Math.cos(theta2) * r, z * 1.2 + Math.sin(i * 1.7) * 0.6, Math.sin(theta2) * r * 0.62);
    const mesh = new THREE.Mesh(
      new THREE.SphereGeometry(0.09 + (w * 0.07), 12, 12),
      new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: 0.5, roughness: 0.4 })
    );
    mesh.position.copy(pos);
    mesh.userData = { target: pos.clone() };
    networkGroup.add(mesh);
    neurons.push(mesh);
    const from = Math.max(0, Math.floor(seeded(i * 11 + 4) * Math.min(start + k, 8)));
    edges.push([from, neurons.length - 1]);
  }
  neuronCount = neurons.length;
  rebuildConnections();
  updateHud();
}

function rebuildConnections() {
  if (connectionLines) networkGroup.remove(connectionLines);
  const positions = new Float32Array(edges.length * 6);
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  connectionLines = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ color: 0x3d7b78, transparent: true, opacity: 0.55 }));
  connectionLines.frustumCulled = false;
  networkGroup.add(connectionLines);
  syncConnections();
}

function syncConnections() {
  if (!connectionLines) return;
  const attr = connectionLines.geometry.getAttribute("position");
  const arr = attr.array;
  edges.forEach(([a, b], i) => {
    const pa = neurons[a].position, pb = neurons[b].position;
    arr[i * 6] = pa.x; arr[i * 6 + 1] = pa.y; arr[i * 6 + 2] = pa.z;
    arr[i * 6 + 3] = pb.x; arr[i * 6 + 4] = pb.y; arr[i * 6 + 5] = pb.z;
  });
  attr.needsUpdate = true;
}

let last = performance.now();
function frame(now) {
  requestAnimationFrame(frame);
  if (!renderer || !visible) { last = now; return; }
  const dt = Math.min(0.05, (now - last) / 1000);
  last = now;
  time += dt;
  if (!reduced) theta += 0.0011;
  camera.position.set(radius * Math.sin(phi) * Math.cos(theta), radius * Math.cos(phi), radius * Math.sin(phi) * Math.sin(theta));
  camera.lookAt(target);
  neurons.forEach((n, i) => {
    if (!reduced) {
      n.position.y = n.userData.target.y + Math.sin(time * 0.8 + i * 0.7) * 0.035;
      n.rotation.y += 0.003;
    }
  });
  syncConnections();
  renderer.render(scene, camera);
}

setup3D();
updateHud();
