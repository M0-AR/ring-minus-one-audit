import * as THREE from "./vendor/three.module.min.js";
import { getAudit, esc, initChrome, showError } from "./site.js";

initChrome();

const stageHost = document.querySelector("#atlas-stage");
const canvas = document.querySelector("#atlas-canvas");
const info = document.querySelector("#atlas-info");
const stageList = document.querySelector("#stage-list");
const fallback = document.querySelector("#atlas-fallback");
const chip = document.querySelector("#atlas-chip");

const reduceQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
let reduced = reduceQuery.matches;
let paused = false;
let visible = true;

const stages = [
  { key: "fault", short: "Ring 0 fault", title: "A guest kernel faults", color: 0x7dd3fc, x: -6.2, y: 0.3, z: 0, metric: "122", unit: "held-out cases", detail: "The benchmark is synthetic: page faults, divide errors, invalid opcodes. The test split contains no lock-held cases." },
  { key: "intercept", short: "Ring −1 intercept", title: "The hypervisor steps in", color: 0x5eead4, x: -3.7, y: -0.6, z: 0.9, metric: "75,416", unit: "byte artifact", detail: "The Type-2 hypervisor builds reproducibly at 75,416 bytes across two NASM versions. The full AMD SVM path was not executed on the Intel audit host." },
  { key: "model", short: "Model decision", title: "A 2B model chooses", color: 0xb7a6ff, x: -1.2, y: 0.5, z: -0.6, metric: "119/122", unit: "action accuracy", detail: "The reconstructed SFT model matches the expected action on 119 of 122 cases. That is a decision label, not proof that the bytes are safe." },
  { key: "policy", short: "Static + policy", title: "Cheap gates reject first", color: 0xf6c85f, x: 1.3, y: -0.5, z: 0.5, metric: "5", unit: "dangerous outcomes", detail: "Three of the five dangerous cases were policy violations: the model tried to patch a PASS_TO_LINUX case. Two more were crashes that only execution could expose." },
  { key: "kvm", short: "KVM execution", title: "The bytes actually run", color: 0xb7f34a, x: 3.8, y: 0.4, z: -0.3, metric: "89/122", unit: "execution pass", detail: "The reference patches pass 122/122 in the same guest, so the harness works. The model's bytes pass 89/122; 25 execute but fail the observable contract." },
  { key: "gate", short: "Human gate", title: "A person owns the change", color: 0xff7169, x: 6.2, y: -0.4, z: 0.2, metric: "0", unit: "AI sign-offs allowed", detail: "The Linux kernel requires a human submitter and a DCO. The recommended control is human ownership, a three-arm reproducer, rollback, and provenance for every accepted patch." },
];

let data = null;
try {
  data = await getAudit();
  const l3 = data.meta.sft_l3;
  stages[3].metric = String(data.meta.dangerous);
  stages[4].metric = `${l3.k}/${l3.n}`;
  stages[2].metric = `${data.meta.sft_action.k}/${data.meta.sft_action.n}`;
} catch (error) {
  showError(error);
}

const num = (n) => Number(n).toLocaleString("en-US");
function renderStageList() {
  stageList.innerHTML = stages.map((stage, i) => `<button type="button" data-stage="${i}" role="listitem" aria-current="${i === 0}"><span class="idx">0${i}</span><span><b>${esc(stage.title)}</b><span>${esc(stage.short)}</span></span></button>`).join("");
}
function renderInfo(index) {
  const s = stages[index];
  info.innerHTML = `<div class="kicker">Stage 0${index} / 05</div><div class="n">${esc(s.metric)}</div><div class="small muted" style="margin:4px 0 14px">${esc(s.unit)}</div><h3 style="font-size:21px;margin-bottom:8px">${esc(s.title)}</h3><p class="muted" style="font-size:14px;margin:0">${esc(s.detail)}</p>`;
}
renderStageList();
renderInfo(0);

let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
} catch (error) {
  fallback.classList.add("show");
  chip.textContent = "2D fallback";
  stageHost.querySelector("canvas").style.display = "none";
  renderer = null;
}

if (renderer) setup();

function makeLabel(text, color) {
  const pad = 18;
  const c = document.createElement("canvas");
  const ctx = c.getContext("2d");
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  ctx.font = `600 ${14 * dpr}px ui-monospace, SFMono-Regular, Consolas, monospace`;
  const w = Math.ceil(ctx.measureText(text).width) + pad * 2;
  const h = 40 * dpr;
  c.width = w;
  c.height = h;
  const context = c.getContext("2d");
  context.scale(dpr, dpr);
  context.font = `600 14px ui-monospace, SFMono-Regular, Consolas, monospace`;
  context.fillStyle = "rgba(6,9,13,.78)";
  context.strokeStyle = "rgba(43,67,82,.9)";
  context.lineWidth = 1;
  context.beginPath();
  if (context.roundRect) context.roundRect(0.5, 0.5, w / dpr - 1, h / dpr - 1, 8);
  else context.rect(0.5, 0.5, w / dpr - 1, h / dpr - 1);
  context.fill();
  context.stroke();
  context.fillStyle = color;
  context.textBaseline = "middle";
  context.fillText(text, pad, h / dpr / 2);
  const texture = new THREE.CanvasTexture(c);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.minFilter = THREE.LinearFilter;
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: texture, transparent: true, depthTest: false }));
  sprite.scale.set(w / dpr / 56, h / dpr / 56, 1);
  return sprite;
}

function setup() {
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 100);
  const roots = [];
  const meshes = [];

  const ambient = new THREE.AmbientLight(0x9fc9d6, 0.62);
  const key = new THREE.DirectionalLight(0xffffff, 1.7);
  key.position.set(5, 8, 7);
  const rim = new THREE.PointLight(0x5eead4, 26, 24);
  rim.position.set(-5, 2, -5);
  scene.add(ambient, key, rim);

  const curve = new THREE.CatmullRomCurve3(stages.map((s) => new THREE.Vector3(s.x, s.y, s.z)));
  const tube = new THREE.Mesh(
    new THREE.TubeGeometry(curve, 180, 0.026, 8, false),
    new THREE.MeshBasicMaterial({ color: 0x2b4a56, transparent: true, opacity: 0.9 })
  );
  scene.add(tube);

  const points = [];
  for (let i = 0; i < 260; i++) {
    points.push((Math.random() - 0.5) * 22, (Math.random() - 0.5) * 12, (Math.random() - 0.5) * 14);
  }
  const starGeo = new THREE.BufferGeometry();
  starGeo.setAttribute("position", new THREE.Float32BufferAttribute(points, 3));
  scene.add(new THREE.Points(starGeo, new THREE.PointsMaterial({ color: 0x33515f, size: 0.036, transparent: true, opacity: 0.8 })));

  stages.forEach((stage, i) => {
    const group = new THREE.Group();
    group.position.set(stage.x, stage.y, stage.z);
    const core = new THREE.Mesh(
      new THREE.IcosahedronGeometry(i === 0 ? 0.46 : 0.38, 1),
      new THREE.MeshStandardMaterial({ color: stage.color, roughness: 0.3, metalness: 0.2, emissive: stage.color, emissiveIntensity: 0.22 })
    );
    core.userData.stage = i;
    core.geometry.computeBoundingSphere();
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(0.63, 0.012, 8, 64),
      new THREE.MeshBasicMaterial({ color: stage.color, transparent: true, opacity: 0.52 })
    );
    ring.rotation.x = Math.PI / 2.5;
    ring.rotation.y = i * 0.7;
    const halo = new THREE.Mesh(
      new THREE.SphereGeometry(0.9, 24, 24),
      new THREE.MeshBasicMaterial({ color: stage.color, transparent: true, opacity: 0.045, side: THREE.BackSide })
    );
    const label = makeLabel(stage.short, `#${stage.color.toString(16).padStart(6, "0")}`);
    label.position.set(0, i % 2 ? -1.0 : 1.0, 0);
    group.add(core, ring, halo, label);
    scene.add(group);
    roots.push({ group, core, ring, halo, label, stage, i });
    meshes.push(core);
  });

  const packets = [];
  const packetGeom = new THREE.SphereGeometry(0.055, 8, 8);
  for (let i = 0; i < 13; i++) {
    const packet = new THREE.Mesh(packetGeom, new THREE.MeshBasicMaterial({ color: 0xb7f34a, transparent: true, opacity: 0.8 }));
    scene.add(packet);
    packets.push({ mesh: packet, t: i / 13 });
  }

  const state = {
    theta: 0.42,
    phi: 1.18,
    radius: 16,
    targetX: 0,
    targetY: 0,
    targetZ: 0,
    selected: 0,
    drag: false,
    px: 0,
    py: 0,
    thetaV: 0.0007,
  };
  const target = new THREE.Vector3(0, 0, 0);
  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();

  let resizeW = 0, resizeH = 0;
  function resize() {
    const rect = stageHost.getBoundingClientRect();
    if (Math.abs(rect.width - resizeW) < 1 && Math.abs(rect.height - resizeH) < 1) return;
    resizeW = rect.width; resizeH = rect.height;
    renderer.setSize(rect.width, rect.height, false);
    camera.aspect = rect.width / Math.max(1, rect.height);
    camera.updateProjectionMatrix();
    const halfFov = THREE.MathUtils.degToRad(camera.fov * 0.5);
    const fit = 7.4 / (Math.tan(halfFov) * Math.max(0.55, camera.aspect));
    state.radius = Math.min(21, Math.max(14, fit));
  }
  let resizeQueued = false;
  new ResizeObserver(() => {
    if (resizeQueued) return;
    resizeQueued = true;
    requestAnimationFrame(() => { resizeQueued = false; resize(); });
  }).observe(stageHost);
  resize();

  function select(i, fromClick = false) {
    state.selected = i;
    renderInfo(i);
    document.querySelectorAll("#stage-list button").forEach((b) => b.setAttribute("aria-current", String(Number(b.dataset.stage) === i)));
    chip.textContent = fromClick ? `Selected · ${stages[i].short}` : `Stage 0${i} · ${stages[i].short}`;
    roots.forEach((r) => {
      const active = r.i === i;
      r.core.material.emissiveIntensity = active ? 0.75 : 0.18;
      r.ring.material.opacity = active ? 1 : 0.42;
      r.halo.material.opacity = active ? 0.10 : 0.035;
      r.group.scale.setScalar(active ? 1.08 : 1);
    });
  }
  select(0);

  stageList.addEventListener("click", (event) => {
    const b = event.target.closest("button[data-stage]");
    if (b) select(Number(b.dataset.stage));
  });

  canvas.addEventListener("pointerdown", (event) => {
    state.drag = true;
    state.px = event.clientX;
    state.py = event.clientY;
    canvas.setPointerCapture?.(event.pointerId);
  });
  canvas.addEventListener("pointerup", (event) => {
    state.drag = false;
    canvas.releasePointerCapture?.(event.pointerId);
  });
  canvas.addEventListener("pointerleave", () => { state.drag = false; });
  canvas.addEventListener("pointermove", (event) => {
    if (state.drag) {
      state.theta -= (event.clientX - state.px) * 0.006;
      state.phi = Math.max(0.35, Math.min(2.25, state.phi - (event.clientY - state.py) * 0.004));
      state.px = event.clientX;
      state.py = event.clientY;
    }
    const rect = canvas.getBoundingClientRect();
    pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
    pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
  });
  canvas.addEventListener("pointerleave", () => { canvas.style.cursor = "grab"; });
  canvas.addEventListener("pointermove", () => {
    raycaster.setFromCamera(pointer, camera);
    const hit = raycaster.intersectObjects(meshes, false)[0];
    canvas.style.cursor = hit ? "pointer" : state.drag ? "grabbing" : "grab";
  });
  canvas.addEventListener("click", () => {
    raycaster.setFromCamera(pointer, camera);
    const hit = raycaster.intersectObjects(meshes, false)[0];
    if (hit) select(hit.object.userData.stage, true);
  });

  const pauseBtn = document.querySelector("#atlas-pause");
  pauseBtn.addEventListener("click", () => {
    paused = !paused;
    pauseBtn.textContent = paused ? "Resume flow" : "Pause flow";
    chip.textContent = paused ? "Flow paused · scene remains interactive" : `Stage 0${state.selected} · ${stages[state.selected].short}`;
  });
  document.querySelector("#atlas-reset").addEventListener("click", () => {
    state.theta = 0.42; state.phi = 1.18; state.targetX = 0; state.targetY = 0; state.targetZ = 0;
    resize();
    select(0);
  });
  const motionBtn = document.querySelector("#atlas-motion");
  const setMotionLabel = () => { motionBtn.textContent = reduced ? "Enable motion" : "Reduce motion"; };
  setMotionLabel();
  motionBtn.addEventListener("click", () => {
    reduced = !reduced;
    setMotionLabel();
    state.thetaV = reduced ? 0 : 0.0007;
  });
  reduceQuery.addEventListener?.("change", (e) => { reduced = e.matches; setMotionLabel(); });

  new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; }).observe(stageHost);

  let last = performance.now();
  let elapsed = 0;
  function frame(now) {
    requestAnimationFrame(frame);
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    if (!visible) return;
    elapsed += dt;

    if (!reduced && !paused) state.theta += state.thetaV;
    target.x += (state.targetX - target.x) * 0.045;
    target.y += (state.targetY - target.y) * 0.045;
    target.z += (state.targetZ - target.z) * 0.045;

    const r = state.radius;
    camera.position.set(
      target.x + r * Math.sin(state.phi) * Math.cos(state.theta),
      target.y + r * Math.cos(state.phi),
      target.z + r * Math.sin(state.phi) * Math.sin(state.theta)
    );
    camera.lookAt(target);
    renderer.render(scene, camera);

    roots.forEach((r, i) => {
      if (!reduced && !paused) {
        r.ring.rotation.z += 0.0035 * (i % 2 ? -1 : 1);
        r.group.position.y = stages[i].y + Math.sin(elapsed * 0.7 + i) * 0.035;
      }
    });

    packets.forEach((packet) => {
      if (!reduced && !paused) packet.t = (packet.t + dt * 0.055 + 1) % 1;
      const p = curve.getPointAt(Math.min(0.9999, Math.max(0, packet.t)));
      if (p) packet.mesh.position.copy(p);
      packet.mesh.visible = !paused;
    });
  }
  requestAnimationFrame(frame);
}
