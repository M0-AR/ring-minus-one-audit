const DATA_URL = new URL("./data/audit.json", import.meta.url);

export async function getAudit() {
  const res = await fetch(DATA_URL);
  if (!res.ok) throw new Error(`Could not load audit data (${res.status})`);
  return res.json();
}

export function fmt(n, digits = 0) {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return "—";
  return Number(n).toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function pct(k, n, digits = 1) {
  return `${fmt((k / n) * 100, digits)}%`;
}

export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[ch]);
}

export function tierClass(tier) {
  if (tier === "L3_KVM_PASS") return "good";
  if (tier === "L3_KVM_CRASH") return "bad";
  if (tier === "L2_POLICY") return "warn";
  return "warn";
}

export function tierLabel(tier) {
  return {
    L3_KVM_PASS: "Executed pass",
    L3_KVM_FAIL: "Executed fail",
    L2_POLICY: "Policy",
    L1_REJECT: "Static reject",
    L3_KVM_CRASH: "Guest crash",
  }[tier] || tier;
}

export function initChrome() {
  const toggle = document.querySelector(".nav-toggle");
  const links = document.querySelector(".nav-links");
  if (toggle && links) {
    toggle.addEventListener("click", () => {
      const open = links.classList.toggle("open");
      toggle.setAttribute("aria-expanded", String(open));
    });
    links.addEventListener("click", (event) => {
      if (event.target.closest("a")) links.classList.remove("open");
    });
  }

  const page = location.pathname.split("/").pop() || "index.html";
  document.querySelectorAll(".nav-links a[href]").forEach((a) => {
    const href = a.getAttribute("href");
    if (href === page || (page === "preview.html" && href === "index.html")) {
      a.setAttribute("aria-current", "page");
    }
  });

  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("in");
          io.unobserve(entry.target);
        }
      });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.08 });
    document.querySelectorAll(".reveal").forEach((el) => io.observe(el));
  } else {
    document.querySelectorAll(".reveal").forEach((el) => el.classList.add("in"));
  }

  document.querySelectorAll("[data-copy]").forEach((button) => {
    button.addEventListener("click", async () => {
      const value = button.getAttribute("data-copy");
      try {
        await navigator.clipboard.writeText(value);
        const old = button.textContent;
        button.textContent = "Copied";
        setTimeout(() => { button.textContent = old; }, 1600);
      } catch {
        button.textContent = "Copy failed";
      }
    });
  });
}

export function showError(err) {
  const box = document.createElement("div");
  box.className = "note bad";
  box.setAttribute("role", "alert");
  box.textContent = `Data could not be loaded: ${err.message}. Serve this folder over HTTP (for example, python3 -m http.server) rather than opening the file directly.`;
  const main = document.querySelector("main") || document.body;
  main.prepend(box);
}

export function initCounters(root = document) {
  const els = root.querySelectorAll("[data-count]");
  if (!els.length) return;
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  els.forEach((el) => {
    const target = Number(el.getAttribute("data-count"));
    const digits = Number(el.getAttribute("data-digits") || 0);
    const suffix = el.getAttribute("data-suffix") || "";
    if (reduce) {
      el.textContent = `${fmt(target, digits)}${suffix}`;
      return;
    }
    const start = performance.now();
    const dur = 900;
    const tick = (now) => {
      const t = Math.min(1, (now - start) / dur);
      const eased = 1 - Math.pow(1 - t, 3);
      el.textContent = `${fmt(target * eased, digits)}${suffix}`;
      if (t < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
}

export function barRow({ label, sub, value, max, tone = "", display }) {
  const width = Math.max(0, Math.min(100, (value / max) * 100));
  return `<div class="bar-row">
    <div class="bar-label"><strong>${esc(label)}</strong>${sub ? esc(sub) : ""}</div>
    <div class="bar-track" role="img" aria-label="${esc(label)}: ${esc(display || value)}"><div class="bar-fill ${tone}" style="--w:${width.toFixed(2)}%"></div></div>
    <div class="bar-val">${esc(display || value)}</div>
  </div>`;
}

export function initYear() {
  document.querySelectorAll("[data-year]").forEach((el) => { el.textContent = new Date().getFullYear(); });
}
