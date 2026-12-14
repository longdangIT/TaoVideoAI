/* TaoVideoAI Studio — giao diện dựng phim theo cảnh quay. */
"use strict";

const TOKEN = document.querySelector('meta[name="tvai-token"]').content;
const MIN_LEN = 0.3;
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const r3 = (v) => Math.round(v * 1000) / 1000;

const TRANSITIONS = {
  continue: "Nối liền: quay tiếp từ khung cuối cảnh trước (chỉ render video)",
  cut: "Cắt góc khác trong cùng cảnh (gửi kèm khung cuối cảnh trước làm tham chiếu)",
  scene_change: "Đổi cảnh / địa điểm",
  time_skip: "Nhảy thời gian",
  flashback: "Hồi tưởng",
  parallel: "Tuyến song song",
};
const COST = { keyframe: 1, video: 5 };

const S = {
  slug: null, data: null, shots: {}, clips: [],
  sel: null,            // {id, part: "video"|"audio"}
  selShot: null,
  T: 0, playing: false, T0: 0, t0: 0,
  pps: 48,
  undo: [], redo: [],
  libTab: "shots", inspTab: "video",
  saveTimer: null, savePromise: null, dirty: false,
  pendingSnap: null,
};

// ================================================================ API
async function api(method, url, body) {
  const opt = { method, headers: {} };
  if (body !== undefined) {
    opt.headers["Content-Type"] = "application/json";
    opt.headers["X-TVAI-Token"] = TOKEN;
    opt.body = JSON.stringify(body);
  }
  const r = await fetch(url, opt);
  const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}
const get = (u) => api("GET", u);
const post = (u, b = {}) => api("POST", u, b);
const projUrl = (rest) => `/api/project/${encodeURIComponent(S.slug)}/${rest}`;

// ================================================================ helpers
function fmt(t) {
  t = Math.max(0, t || 0);
  const m = Math.floor(t / 60), s = t - m * 60;
  return `${String(m).padStart(2, "0")}:${s.toFixed(1).padStart(4, "0")}`;
}
function toast(msg, isError = false) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.toggle("error", isError);
  el.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add("hidden"), isError ? 6000 : 2600);
}
function statusInfo(sh) {
  if (!sh) return ["—", "planned"];
  if (sh.status === "done") return ["Đã chốt", "done"];
  if (sh.status === "video_ready" && sh.approved) return ["Đã duyệt", "approved"];
  if (sh.status === "video_ready") return ["Chờ duyệt", "review"];
  if (sh.status === "needs_redo") return ["Cần làm lại", "redo"];
  if (sh.status === "keyframe_ready") return ["Có keyframe", "planned"];
  return ["Đã lập", "planned"];
}
const DOT = { done: "#22c55e", approved: "#22d3c5", review: "#f5a524", redo: "#ef4444", planned: "#8b8f99" };
const shotDur = (sid) => S.shots[sid]?.media?.duration || 10;
const clipById = (id) => S.clips.find((c) => c.id === id);
const charName = (id) => S.data.assets.character.find((a) => a.id === id)?.name || id;

function layout() {
  let t = 0;
  return S.clips.map((c) => {
    const d = c.out - c.in;
    const r = { c, start: t, end: t + d };
    t += d;
    return r;
  });
}
const totalDur = () => S.clips.reduce((s, c) => s + (c.out - c.in), 0);
function audioSpan(r) {
  const a = r.c.audio;
  const start = r.start + a.offset;
  return { start, end: start + (a.out - a.in) };
}
function syncLinked(c) {
  const a = c.audio;
  c.in = r3(c.in); c.out = r3(c.out);
  if (a.linked) { a.in = c.in; a.out = c.out; a.offset = 0; }
  a.in = r3(a.in); a.out = r3(a.out); a.offset = r3(a.offset);
  const len = a.out - a.in;
  a.fade_in = clamp(a.fade_in, 0, len / 2);
  a.fade_out = clamp(a.fade_out, 0, len / 2);
}
function fadeGain(a, tIn, len) {
  let g = 1;
  if (a.fade_in > 0 && tIn < a.fade_in) g *= tIn / a.fade_in;
  if (a.fade_out > 0 && tIn > len - a.fade_out) g *= Math.max(0, (len - tIn) / a.fade_out);
  return clamp(g, 0, 1);
}

// ================================================================ undo / save
function snapshot() { return JSON.stringify(S.clips); }
function pushUndo(snap = snapshot()) {
  S.undo.push(snap);
  if (S.undo.length > 100) S.undo.shift();
  S.redo = [];
}
function mutate(fn) {
  pushUndo();
  fn();
  afterChange();
}
function afterChange() {
  S.clips.forEach(syncLinked);
  if (S.sel && !clipById(S.sel.id)) S.sel = null;
  renderTimeline();
  renderInspector();
  renderLibrary();
  scheduleSave();
  syncMedia(true);
  $("#undoBtn").disabled = !S.undo.length;
  $("#redoBtn").disabled = !S.redo.length;
}
function undo() {
  if (!S.undo.length) return;
  S.redo.push(snapshot());
  S.clips = JSON.parse(S.undo.pop());
  afterChange();
}
function redo() {
  if (!S.redo.length) return;
  S.undo.push(snapshot());
  S.clips = JSON.parse(S.redo.pop());
  afterChange();
}
function beginEdit() { if (!S.pendingSnap) S.pendingSnap = snapshot(); }
function commitEdit() {
  if (S.pendingSnap && S.pendingSnap !== snapshot()) pushUndo(S.pendingSnap);
  S.pendingSnap = null;
  afterChange();
}
function scheduleSave() {
  S.dirty = true;
  $("#saveState").textContent = "Chưa lưu…";
  clearTimeout(S.saveTimer);
  S.saveTimer = setTimeout(saveNow, 600);
}
async function saveNow() {
  clearTimeout(S.saveTimer);
  if (!S.dirty) return;
  S.dirty = false;
  $("#saveState").textContent = "Đang lưu…";
  try {
    const res = await post(projUrl("edit"), { clips: S.clips });
    $("#saveState").textContent = "Đã lưu";
    // giữ id do server chuẩn hoá
    if (res.clips && res.clips.length === S.clips.length) {
      res.clips.forEach((c, i) => { S.clips[i].id = c.id; });
    }
  } catch (e) {
    S.dirty = true;
    $("#saveState").textContent = "Lỗi lưu";
    toast("Không lưu được bản dựng: " + e.message, true);
  }
}

// ================================================================ load
async function loadProjects() {
  const list = await get("/api/projects");
  const sel = $("#projectSelect");
  sel.innerHTML = list.map((p) => `<option value="${esc(p.slug)}">${esc(p.title)} (${esc(p.slug)})</option>`).join("");
  const want = decodeURIComponent(location.hash.slice(1)) || list[0]?.slug;
  if (want) { sel.value = want; await loadProject(want); }
}

async function loadProject(slug, keep = false) {
  if (S.slug && S.slug !== slug) await saveNow();
  const d = await get(`/api/project/${encodeURIComponent(slug)}`);
  const changed = S.slug !== slug;
  S.slug = slug;
  S.data = d;
  S.shots = Object.fromEntries(d.shots.map((s) => [s.id, s]));
  if (changed || !keep) {
    S.clips = d.edit.clips;
    S.undo = []; S.redo = [];
    S.sel = null; S.T = 0;
    S.selShot = d.shots[d.shots.length - 1]?.id || null;
  } else {
    // giữ bản dựng đang sửa, chỉ bỏ clip của cảnh không còn video và thêm cảnh mới
    S.clips = S.clips.filter((c) => S.shots[c.shot]?.media);
    const onTl = new Set(S.clips.map((c) => c.shot));
    d.edit.clips.forEach((c) => { if (!onTl.has(c.shot)) S.clips.push(c); });
    S.clips.forEach((c) => {
      const dur = shotDur(c.shot);
      c.out = Math.min(c.out, dur); c.in = Math.min(c.in, c.out - MIN_LEN);
      c.audio.out = Math.min(c.audio.out, dur); c.audio.in = Math.min(c.audio.in, c.audio.out - MIN_LEN);
    });
  }
  location.hash = slug;
  document.title = `${d.title} — TaoVideoAI Studio`;
  $("#budgetChip").innerHTML = `Credit: <b>${d.budget.spent}</b> / ${d.budget.max}`;
  $("#modeSelect").value = d.review_mode || "manual";
  $("#modeSelect").classList.toggle("auto", d.review_mode === "auto");
  const [w, h] = (d.aspect_ratio || "16:9").split(":").map(Number);
  S.aspect = w / h;
  fitStage();
  buildVideos();
  renderAll();
  syncMedia(true);
}

function renderAll() {
  S.clips.forEach(syncLinked);
  renderLibrary();
  renderTimeline();
  renderInspector();
  $("#undoBtn").disabled = !S.undo.length;
  $("#redoBtn").disabled = !S.redo.length;
}

// ================================================================ media players
const videoEls = new Map();   // shotId -> <video>
const audioEls = new Map();   // clipId -> {el, gain, src}
let actx = null;

function buildVideos() {
  const stage = $("#stage");
  for (const sh of Object.values(S.shots)) {
    if (!sh.video_url) continue;
    let v = videoEls.get(sh.id);
    if (!v) {
      v = document.createElement("video");
      v.muted = true; v.preload = "auto"; v.playsInline = true;
      stage.appendChild(v);
      videoEls.set(sh.id, v);
    }
    if (v.dataset.src !== sh.video_url) { v.dataset.src = sh.video_url; v.src = sh.video_url; }
  }
  for (const [sid, v] of videoEls) {
    if (!S.shots[sid]?.video_url) { v.remove(); videoEls.delete(sid); }
  }
}
function ensureCtx() {
  if (!actx) {
    try { actx = new AudioContext(); } catch { actx = null; }
  }
  if (actx && actx.state === "suspended") actx.resume();
  for (const e of audioEls.values()) routeAudio(e);
}
function routeAudio(e) {
  if (!actx || e.gain) return;
  try {
    const src = actx.createMediaElementSource(e.el);
    e.gain = actx.createGain();
    src.connect(e.gain).connect(actx.destination);
  } catch { /* phát thẳng bằng el.volume */ }
}
function ensureAudio(c) {
  const url = S.shots[c.shot].audio_url;
  let e = audioEls.get(c.id);
  if (e && e.src !== url) { e.el.pause(); audioEls.delete(c.id); e = null; }
  if (!e) {
    const el = new Audio();
    el.preload = "auto"; el.src = url;
    e = { el, gain: null, src: url };
    audioEls.set(c.id, e);
    routeAudio(e);
  }
  return e;
}

function syncMedia(force = false) {
  const L = layout();
  const T = S.T;
  const cur = L.find((r) => T >= r.start && T < r.end);
  for (const [sid, v] of videoEls) {
    if (cur && cur.c.shot === sid) {
      v.classList.add("on");
      const target = cur.c.in + (T - cur.start);
      if (S.playing) {
        if (v.paused) { v.currentTime = target; v.play().catch(() => {}); }
        else if (Math.abs(v.currentTime - target) > 0.3) v.currentTime = target;
      } else {
        if (!v.paused) v.pause();
        if (force || Math.abs(v.currentTime - target) > 0.04) v.currentTime = target;
      }
    } else {
      v.classList.remove("on");
      if (!v.paused) v.pause();
    }
  }
  $("#stageEmpty").classList.toggle("hidden", !!cur);
  $("#stageEmpty").textContent = S.clips.length ? "Hết timeline" : "Timeline trống";

  const active = new Set();
  if (S.playing) {
    for (const r of L) {
      const a = r.c.audio, sh = S.shots[r.c.shot];
      if (!sh?.audio_url || a.mute) continue;
      const sp = audioSpan(r);
      if (T < sp.start || T >= sp.end) continue;
      active.add(r.c.id);
      const e = ensureAudio(r.c);
      const target = a.in + (T - sp.start);
      if (e.el.paused) { e.el.currentTime = target; e.el.play().catch(() => {}); }
      else if (Math.abs(e.el.currentTime - target) > 0.25) e.el.currentTime = target;
      const g = a.volume * fadeGain(a, T - sp.start, sp.end - sp.start);
      if (e.gain) e.gain.gain.value = g; else e.el.volume = clamp(g, 0, 1);
    }
  }
  for (const [id, e] of audioEls) if (!active.has(id) && !e.el.paused) e.el.pause();

  // playhead + thông tin
  $("#playhead").style.left = `${T * S.pps}px`;
  $("#tcNow").textContent = fmt(T);
  $("#tcTotal").textContent = fmt(totalDur());
  $("#playBtn").textContent = S.playing ? "❚❚" : "▶";
  const sh = cur && S.shots[cur.c.shot];
  $("#clipLabel").textContent = sh ? `Cảnh ${sh.id} · ${sh.beat || ""}` : "";
}

function play() {
  const total = totalDur();
  if (!total) return;
  ensureCtx();
  if (S.T >= total - 0.05) S.T = 0;
  S.playing = true;
  S.T0 = S.T; S.t0 = performance.now();
  syncMedia(true);
  requestAnimationFrame(loop);
}
function pause() {
  S.playing = false;
  syncMedia(true);
}
function loop() {
  if (!S.playing) return;
  const total = totalDur();
  let T = S.T0 + (performance.now() - S.t0) / 1000;
  // bám theo video đang phát để hình không giật vì sửa lệch liên tục
  const L = layout();
  const cur = L.find((r) => S.T >= r.start && S.T < r.end);
  const v = cur && videoEls.get(cur.c.shot);
  if (v && !v.paused && v.readyState >= 3) {
    const vt = cur.start + (v.currentTime - cur.c.in);
    if (Math.abs(vt - T) < 0.3 && vt < cur.end) { T = vt; S.T0 = vt; S.t0 = performance.now(); }
  }
  if (T >= total) { S.T = total; pause(); return; }
  S.T = T;
  syncMedia();
  followPlayhead();
  requestAnimationFrame(loop);
}
function seek(t) {
  S.T = clamp(t, 0, totalDur());
  if (S.playing) { S.T0 = S.T; S.t0 = performance.now(); }
  syncMedia(true);
}
function followPlayhead() {
  const sc = $("#tlScroll");
  const x = S.T * S.pps;
  if (x < sc.scrollLeft || x > sc.scrollLeft + sc.clientWidth - 40) sc.scrollLeft = Math.max(0, x - 80);
}
function fitStage() {
  const wrap = $(".stage-wrap"), st = $("#stage");
  const W = wrap.clientWidth - 24, H = wrap.clientHeight - 24;
  const a = S.aspect || 16 / 9;
  let w = W, h = W / a;
  if (h > H) { h = H; w = H * a; }
  st.style.width = `${Math.max(0, w)}px`;
  st.style.height = `${Math.max(0, h)}px`;
}

// ================================================================ timeline
const imgCache = new Map();
function getImg(url) {
  let img = imgCache.get(url);
  if (!img) {
    img = new Image();
    img.onload = () => renderTimeline();
    img.src = url;
    imgCache.set(url, img);
  }
  return img;
}

function renderRuler(total) {
  const pps = S.pps;
  const steps = [0.5, 1, 2, 5, 10, 15, 30, 60, 120];
  const major = steps.find((s) => s * pps >= 60) || 120;
  const minor = major / 5;
  const end = Math.max(total + 4, ($("#tlScroll").clientWidth / pps));
  let html = "";
  for (let t = 0; t <= end; t = r3(t + minor)) {
    const isMajor = Math.abs(t / major - Math.round(t / major)) < 1e-6;
    html += `<div class="tick${isMajor ? " major" : ""}" style="left:${t * pps}px">${isMajor ? `<label>${fmt(t).replace(/\.0$/, "")}</label>` : ""}</div>`;
  }
  $("#ruler").innerHTML = html;
}

function renderTimeline() {
  if (!S.data) return;
  const pps = S.pps;
  const L = layout();
  const total = totalDur();
  const content = $("#tlContent");
  const scrollW = $("#tlScroll").clientWidth;
  let maxEnd = total;
  L.forEach((r) => { maxEnd = Math.max(maxEnd, audioSpan(r).end); });
  content.style.width = `${Math.max(maxEnd * pps + 200, scrollW)}px`;
  renderRuler(maxEnd);

  const tv = $("#trackV"), ta = $("#trackA");
  tv.innerHTML = ""; ta.innerHTML = "";
  for (const r of L) {
    const c = r.c, sh = S.shots[c.shot];
    const [stText, stCls] = statusInfo(sh);
    const sel = S.sel && S.sel.id === c.id;
    // --- hình
    const w = (r.end - r.start) * pps;
    const ve = document.createElement("div");
    ve.className = `clip video${sel && S.sel.part === "video" ? " selected" : ""}`;
    ve.dataset.id = c.id; ve.dataset.part = "video";
    ve.style.left = `${r.start * pps}px`; ve.style.width = `${w}px`;
    ve.title = `Cảnh ${sh.id} — ${stText}\n${sh.beat || ""}`;
    ve.innerHTML = `<canvas></canvas><div class="label"><span class="dot" style="background:${DOT[stCls]}"></span>${esc(sh.id)} · ${esc(sh.beat || "")}</div><div class="handle l"></div><div class="handle r"></div>`;
    tv.appendChild(ve);
    drawFilmstrip($("canvas", ve), c, sh, w, 84);

    // --- âm thanh
    if (!sh.audio_url) continue;
    const a = c.audio, sp = audioSpan(r);
    const aw = (sp.end - sp.start) * pps;
    const ae = document.createElement("div");
    ae.className = `clip audio${a.linked ? "" : " detached"}${a.mute ? " muted" : ""}${sel && S.sel.part === "audio" ? " selected" : ""}`;
    ae.dataset.id = c.id; ae.dataset.part = "audio";
    ae.style.left = `${sp.start * pps}px`; ae.style.width = `${aw}px`;
    const tag = a.mute ? "🔇" : a.linked ? "🔊" : "⛓ đã tách";
    ae.innerHTML = `<canvas></canvas><div class="label">${tag} ${esc(sh.id)}${a.volume !== 1 ? ` · ${Math.round(a.volume * 100)}%` : ""}</div><div class="handle l"></div><div class="handle r"></div>`;
    ta.appendChild(ae);
    drawWave($("canvas", ae), a, sh, aw, 62);
  }
  $("#playhead").style.left = `${S.T * pps}px`;
  const has = !!S.sel;
  $("#splitBtn").disabled = !S.clips.length;
  $("#deleteBtn").disabled = !has;
  $("#detachBtn").disabled = !has || !S.shots[clipById(S.sel?.id)?.shot]?.audio_url;
  $("#muteBtn").disabled = $("#detachBtn").disabled;
  if (has) {
    const c = clipById(S.sel.id);
    $("#detachBtn").textContent = c.audio.linked ? "⛓ Tách âm thanh" : "🔗 Gắn lại âm thanh";
    $("#muteBtn").textContent = c.audio.mute ? "🔊 Bật tiếng" : "🔇 Tắt tiếng";
  }
}

function setupCanvas(cv, w, h) {
  const dpr = window.devicePixelRatio || 1;
  cv.width = Math.max(1, Math.round(w * dpr));
  cv.height = Math.round(h * dpr);
  const ctx = cv.getContext("2d");
  ctx.scale(dpr, dpr);
  return ctx;
}
function drawFilmstrip(cv, c, sh, w, h) {
  if (!sh.filmstrip_url || !sh.media) return;
  const img = getImg(sh.filmstrip_url);
  if (!img.complete || !img.naturalWidth) return;
  const ctx = setupCanvas(cv, w, h);
  const n = sh.media.frames, fps = sh.media.frames_per_sec;
  const tw = img.naturalWidth / n, th = img.naturalHeight;
  const tileW = (h * tw) / th;
  for (let x = 0; x < w; x += tileW) {
    const t = c.in + (x + tileW / 2) / S.pps;
    const idx = clamp(Math.floor(t * fps), 0, n - 1);
    ctx.drawImage(img, idx * tw, 0, tw, th, x, 0, tileW, h);
  }
  ctx.fillStyle = "rgba(0,0,0,.18)";
  ctx.fillRect(0, 0, w, h);
}
function drawWave(cv, a, sh, w, h) {
  const peaks = sh.media?.peaks || [];
  if (!peaks.length) return;
  const ctx = setupCanvas(cv, w, h);
  const pr = sh.media.peaks_per_sec;
  const len = a.out - a.in;
  const mid = h / 2 + 7, maxAmp = (h - 20) / 2;
  const span = Math.max(1, Math.ceil(pr / S.pps));
  ctx.fillStyle = a.mute ? "#6b7280" : "#6ee7b7";
  for (let x = 0; x < w; x++) {
    const tIn = x / S.pps;
    const i = Math.floor((a.in + tIn) * pr);
    let v = 0;
    for (let k = i; k < i + span && k < peaks.length; k++) v = Math.max(v, peaks[k]);
    const amp = Math.min(1, v * a.volume) * fadeGain(a, tIn, len) * maxAmp;
    ctx.fillRect(x, mid - amp, 1, Math.max(1, amp * 2));
  }
}

// ---------------------------------------------------------------- tương tác timeline
function timeAt(clientX) {
  const rect = $("#tlContent").getBoundingClientRect();
  return (clientX - rect.left) / S.pps;
}
function select(id, part) {
  S.sel = id ? { id, part } : null;
  if (id) S.selShot = clipById(id).shot;
  if (part === "audio" && S.inspTab === "video") S.inspTab = "audio";
  if (part === "video" && S.inspTab === "audio") S.inspTab = "video";
  syncTabs();
  renderTimeline();
  renderInspector();
  renderLibrary();
}

function onTrackDown(e) {
  if (e.button !== 0) return;
  const el = e.target.closest(".clip");
  if (!el) {
    if (e.target.closest(".track")) { select(null); seek(timeAt(e.clientX)); }
    return;
  }
  e.preventDefault();
  const id = el.dataset.id, part = el.dataset.part;
  const c = clipById(id);
  const mode = e.target.classList.contains("handle") ? (e.target.classList.contains("l") ? "l" : "r") : "move";
  const snap = snapshot();
  const orig = JSON.parse(JSON.stringify(c));
  const x0 = e.clientX;
  const dur = shotDur(c.shot);
  let moved = false, dropIdx = null, marker = null;
  select(id, part);
  const dragEl = () => $(`.clip.${part}[data-id="${id}"]`);

  const onMove = (ev) => {
    if (!moved && Math.abs(ev.clientX - x0) < 4) return;
    moved = true;
    const dx = (ev.clientX - x0) / S.pps;
    const a = c.audio;
    const trimsVideo = part === "video" || (part === "audio" && a.linked && mode !== "move");
    if (trimsVideo && mode === "l") {
      c.in = clamp(orig.in + dx, 0, orig.out - MIN_LEN);
    } else if (trimsVideo && mode === "r") {
      c.out = clamp(orig.out + dx, orig.in + MIN_LEN, dur);
    } else if (part === "video" && mode === "move") {
      // đổi thứ tự: kéo clip theo chuột, hiện vạch chỗ thả
      const de = dragEl();
      de.classList.add("dragging");
      de.style.transform = `translateX(${ev.clientX - x0}px)`;
      const tp = timeAt(ev.clientX);
      const others = layout().filter((r) => r.c.id !== id);
      let t = 0; dropIdx = 0;
      for (const r of others) {
        const d = r.end - r.start;
        if (tp > t + d / 2) { dropIdx++; t += d; } else break;
      }
      if (!marker) { marker = document.createElement("div"); marker.className = "drop-marker"; $("#trackV").appendChild(marker); }
      marker.style.left = `${t * S.pps - 1}px`;
      return;
    } else if (part === "audio" && !a.linked) {
      if (mode === "l") {
        a.in = clamp(orig.audio.in + dx, 0, orig.audio.out - MIN_LEN);
        a.offset = orig.audio.offset + (a.in - orig.audio.in);
      } else if (mode === "r") {
        a.out = clamp(orig.audio.out + dx, orig.audio.in + MIN_LEN, dur);
      } else {
        const r = layout().find((x) => x.c.id === id);
        a.offset = Math.max(orig.audio.offset + dx, -r.start);
      }
    } else if (part === "audio" && a.linked && mode === "move") {
      return; // âm đang gắn với hình: không kéo riêng
    }
    syncLinked(c);
    renderTimeline();
    if (trimsVideo) {
      const r = layout().find((x) => x.c.id === id);
      seek(mode === "l" ? r.start : Math.max(r.start, r.end - 0.04));
    }
  };
  const onUp = (ev) => {
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", onUp);
    if (marker) marker.remove();
    if (!moved) {
      if (part === "audio" && c.audio.linked && mode === "move") { /* chỉ chọn */ }
      seek(timeAt(ev.clientX));
      return;
    }
    if (part === "video" && mode === "move" && dropIdx !== null) {
      const from = S.clips.findIndex((x) => x.id === id);
      const [it] = S.clips.splice(from, 1);
      S.clips.splice(dropIdx, 0, it);
    }
    if (part === "audio" && c.audio.linked && mode === "move") {
      toast("Âm thanh đang gắn với hình. Bấm “Tách âm thanh” để kéo riêng.");
    }
    if (snap !== snapshot()) pushUndo(snap);
    afterChange();
  };
  window.addEventListener("pointermove", onMove);
  window.addEventListener("pointerup", onUp);
}

function onRulerDown(e) {
  if (e.button !== 0) return;
  e.preventDefault();
  seek(timeAt(e.clientX));
  const mv = (ev) => seek(timeAt(ev.clientX));
  const up = () => { window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); };
  window.addEventListener("pointermove", mv);
  window.addEventListener("pointerup", up);
}

// ---------------------------------------------------------------- thao tác clip
function splitAtPlayhead() {
  const r = layout().find((x) => S.T > x.start + MIN_LEN && S.T < x.end - MIN_LEN);
  if (!r) { toast("Đặt đầu phát vào giữa một clip (cách mép ít nhất 0,3 giây) để tách.", true); return; }
  mutate(() => {
    const c = r.c;
    const s = r3(c.in + (S.T - r.start));
    const right = JSON.parse(JSON.stringify(c));
    right.id = "c" + Math.random().toString(16).slice(2, 10);
    c.out = s; right.in = s;
    if (!c.audio.linked) {
      right.audio.mute = true; // đoạn âm đã tách ở lại clip bên trái
      toast("Đoạn âm đã tách ở lại clip bên trái. Clip bên phải tạm tắt tiếng.");
    }
    S.clips.splice(S.clips.indexOf(c) + 1, 0, right);
    S.sel = { id: right.id, part: "video" };
  });
}
function deleteSelected() {
  if (!S.sel) return;
  const c = clipById(S.sel.id);
  if (S.sel.part === "audio") {
    mutate(() => { c.audio.mute = true; });
    toast("Đã tắt tiếng đoạn âm này (hình giữ nguyên).");
    return;
  }
  mutate(() => { S.clips.splice(S.clips.indexOf(c), 1); S.sel = null; });
  toast(`Đã bỏ cảnh ${c.shot} khỏi timeline. File gốc vẫn còn, thêm lại ở mục Cảnh quay.`);
}
function toggleDetach(c = clipById(S.sel?.id)) {
  if (!c) return;
  mutate(() => { c.audio.linked = !c.audio.linked; });
  toast(c.audio.linked ? "Đã gắn lại âm thanh vào hình." : "Đã tách âm thanh: kéo đoạn âm để lệch sớm/muộn, kéo mép để cắt riêng.");
}
function toggleMute(c = clipById(S.sel?.id)) {
  if (!c) return;
  mutate(() => { c.audio.mute = !c.audio.mute; });
}
function addShotToTimeline(sid) {
  const sh = S.shots[sid];
  if (!sh?.media) return;
  mutate(() => {
    const d = sh.media.duration;
    S.clips.push({ id: "c" + Math.random().toString(16).slice(2, 10), shot: sid, in: 0, out: d,
      audio: { linked: true, offset: 0, in: 0, out: d, volume: 1, mute: false, fade_in: 0, fade_out: 0 } });
  });
}

// ================================================================ thư viện
function renderLibrary() {
  const body = $("#libBody");
  if (!S.data) { body.innerHTML = ""; return; }
  const tab = S.libTab;
  if (tab === "shots") {
    const count = {};
    S.clips.forEach((c) => { count[c.shot] = (count[c.shot] || 0) + 1; });
    body.innerHTML = S.data.shots.map((sh) => {
      const [t, cls] = statusInfo(sh);
      const img = sh.keyframe_url || sh.last_url;
      const onTl = count[sh.id] ? `<span>trên timeline${count[sh.id] > 1 ? ` ×${count[sh.id]}` : ""}</span>`
        : sh.media ? `<button class="mini-btn" data-add="${sh.id}">+ Thêm vào timeline</button>` : `<span>chưa có video</span>`;
      return `<div class="card${S.selShot === sh.id ? " selected" : ""}" data-shot="${sh.id}">
        <div class="thumb" style="${img ? `background-image:url('${img}')` : ""}"><span class="num">${sh.id}</span></div>
        <div class="meta"><div class="title">${esc(sh.beat || "(chưa có beat)")}</div>
        <div class="sub"><span class="badge ${cls}">${t}</span><span>${esc(sh.transition || "?")}</span></div>
        <div class="sub">${onTl}</div></div></div>`;
    }).join("") || `<div class="empty">Chưa có cảnh nào.<br>Nhờ Claude lập cảnh đầu tiên.</div>`;
  } else if (tab === "characters" || tab === "locations") {
    const kind = tab === "characters" ? "character" : "location";
    const items = S.data.assets[kind];
    body.innerHTML = items.map((a) => `<div class="asset"><h4>${esc(a.name || a.id)} <span class="sub" style="color:var(--muted);font-weight:400">· ${esc(a.id)}</span></h4>
      ${a.role ? `<div class="voice" style="font-style:normal">${esc(a.role)}</div>` : ""}
      ${a.versions.map((v) => `<div class="ver"><b>${esc(v.id)}</b> <span class="badge ${v.approved ? "done" : "review"}">${v.approved ? "Đã duyệt" : "Chờ duyệt"}</span></div>
        <div class="imgs">${Object.entries(v.images).filter(([, u]) => u).map(([view, u]) => `<img src="${u}" title="${esc(view)}" data-big="${u}">`).join("")}</div>
        <div class="voice" style="font-style:normal">${esc(v.description)}</div>`).join("")}
      ${kind === "character" ? `<div class="voice" style="margin-top:6px">🎙 ${esc(a.voice || "chưa có hồ sơ giọng")}</div>` : ""}
    </div>`).join("") || `<div class="empty">Chưa có ${tab === "characters" ? "nhân vật" : "bối cảnh"}.</div>`;
  } else if (tab === "renders") {
    body.innerHTML = S.data.renders.map((r) => `<div class="card" data-render="${r.url}" style="grid-template-columns:1fr"><div class="meta"><div class="title">🎬 ${esc(r.name)}</div><div class="sub">Bấm để xem</div></div></div>`).join("")
      || `<div class="empty">Chưa xuất bản dựng nào.<br>Bấm “Xuất phim” ở góc trên.</div>`;
  }
}

// ================================================================ thuộc tính
function syncTabs() {
  $$('[data-tabs="insp"] .tab').forEach((t) => t.classList.toggle("active", t.dataset.tab === S.inspTab));
  $$('[data-tabs="lib"] .tab').forEach((t) => t.classList.toggle("active", t.dataset.tab === S.libTab));
}

function renderInspector() {
  const body = $("#inspBody");
  if (!S.data) { body.innerHTML = ""; return; }
  const c = S.sel ? clipById(S.sel.id) : null;
  const sh = S.shots[c ? c.shot : S.selShot];
  if (S.inspTab === "shot") { body.innerHTML = sh ? shotEditorHtml(sh) : emptyMsg(); bindShotEditor(sh); return; }
  if (!c) {
    body.innerHTML = `<div class="empty">Chọn một clip trên timeline để chỉnh ${S.inspTab === "audio" ? "âm thanh" : "hình ảnh"}.<br>Chọn cảnh ở thư viện rồi mở tab “Phân cảnh” để sửa prompt.</div>`;
    return;
  }
  body.innerHTML = S.inspTab === "audio" ? audioHtml(c, sh) : videoHtml(c, sh);
  bindInspector(c, sh);
}
const emptyMsg = () => `<div class="empty">Chọn một cảnh ở thư viện hoặc trên timeline.</div>`;

function reviewHtml(sh) {
  let h = "";
  if (sh.status === "video_ready" && !sh.approved) {
    h += `<div class="note warn">Cảnh ${sh.id} đang chờ bạn xem và duyệt.</div>
      <div class="btn-row"><button class="btn ok" data-act="approve">✓ Duyệt cảnh ${sh.id}</button></div>
      <div class="field" style="margin-top:12px"><label>Hoặc báo lỗi (ghi đúng điều cần sửa)</label>
      <textarea id="rejNote" placeholder="vd: Marcus quay lưng, cần nhìn thẳng vào Daniel"></textarea></div>
      <div class="row"><select id="rejRedo"><option value="video">Làm lại video</option><option value="keyframe">Làm lại cả khung đầu + video</option></select>
      <button class="btn danger" data-act="reject">Gửi góp ý</button></div>`;
  } else if (sh.status === "video_ready" && sh.approved) {
    h += `<div class="note">Đã duyệt. Nhắn Claude để chốt cảnh (cập nhật trạng thái truyện rồi commit) và làm cảnh tiếp.</div>`;
  } else if (sh.status === "needs_redo") {
    const last = (sh.feedback || []).slice(-1)[0];
    h += `<div class="note danger">Cần làm lại${last ? `: “${esc(last.note)}”` : ""}. Sửa ở tab Phân cảnh rồi render lại, hoặc nhờ Claude sửa theo góp ý.</div>`;
  }
  if ((sh.feedback || []).length) {
    h += `<div class="section-title">Góp ý trước đây</div>` + sh.feedback.map((f) => `<div class="feedback"><time>${esc(f.at)} · làm lại ${esc(f.redo)}</time>${esc(f.note)}</div>`).join("");
  }
  return h;
}

function videoHtml(c, sh) {
  const [t, cls] = statusInfo(sh);
  const img = sh.keyframe_url || sh.last_url;
  const dur = shotDur(c.shot);
  return `${img ? `<img class="keyframe-img" src="${img}" data-big="${img}">` : ""}
    <div class="kv"><span>Cảnh</span><span><b>${sh.id}</b> <span class="badge ${cls}">${t}</span></span>
    <span>Chuyển cảnh</span><span>${esc(sh.transition || "?")}</span>
    <span>Beat</span><span>${esc(sh.beat || "")}</span></div>
    <div class="section-title">Cắt đoạn hình</div>
    <div class="row"><div class="field"><label>Điểm vào (giây)</label><input type="number" id="vIn" step="0.1" min="0" max="${dur}" value="${c.in}"></div>
    <div class="field"><label>Điểm ra (giây)</label><input type="number" id="vOut" step="0.1" min="0" max="${dur}" value="${c.out}"></div></div>
    <div class="kv"><span>Độ dài</span><span>${(c.out - c.in).toFixed(2)} s / gốc ${dur.toFixed(2)} s</span></div>
    <div class="btn-row"><button class="btn" data-act="split">✂ Tách tại đầu phát</button><button class="btn" data-act="reset">Khôi phục đủ 10 giây</button><button class="btn danger" data-act="delete">Xoá khỏi timeline</button></div>
    <div class="section-title">Duyệt cảnh</div>${reviewHtml(sh) || `<div class="note">${sh.status === "done" ? "Cảnh đã chốt." : "Chưa có video mới để duyệt."}</div>`}`;
}

function audioHtml(c, sh) {
  if (!sh.audio_url) return `<div class="empty">Video cảnh ${sh.id} không có tiếng.</div>`;
  const a = c.audio, len = a.out - a.in;
  const dlg = (sh.dialogue || []).map((d) => `<div>${esc(charName(d.speaker))}: “${esc(d.line)}” <i style="color:var(--muted)">(${esc(d.delivery)})</i></div>`).join("");
  return `<div class="note">${a.linked ? "Âm thanh đang <b>gắn với hình</b>: cắt hình thì âm cắt theo." : "Âm thanh <b>đã tách</b>: kéo đoạn âm trên track A1 để lệch sớm/muộn, kéo mép để cắt riêng."}</div>
    <div class="btn-row" style="margin-bottom:12px"><button class="btn" data-act="detach">${a.linked ? "⛓ Tách âm thanh" : "🔗 Gắn lại vào hình"}</button>
    <label class="check"><input type="checkbox" id="aMute" ${a.mute ? "checked" : ""}> Tắt tiếng</label></div>
    <div class="field"><label>Âm lượng</label><div class="slider-row"><input type="range" id="aVol" min="0" max="200" step="1" value="${Math.round(a.volume * 100)}"><span class="readout" id="aVolR">${Math.round(a.volume * 100)}%</span></div></div>
    <div class="field"><label>Fade vào</label><div class="slider-row"><input type="range" id="aFi" min="0" max="${(len / 2).toFixed(2)}" step="0.05" value="${a.fade_in}"><span class="readout" id="aFiR">${a.fade_in.toFixed(2)} s</span></div></div>
    <div class="field"><label>Fade ra</label><div class="slider-row"><input type="range" id="aFo" min="0" max="${(len / 2).toFixed(2)}" step="0.05" value="${a.fade_out}"><span class="readout" id="aFoR">${a.fade_out.toFixed(2)} s</span></div></div>
    ${a.linked ? "" : `<div class="section-title">Vị trí đoạn âm</div>
    <div class="row"><div class="field"><label>Lệch so với hình (giây, âm = sớm hơn)</label><input type="number" id="aOff" step="0.1" value="${a.offset}"></div></div>
    <div class="row"><div class="field"><label>Âm vào (giây)</label><input type="number" id="aIn" step="0.1" min="0" value="${a.in}"></div>
    <div class="field"><label>Âm ra (giây)</label><input type="number" id="aOut" step="0.1" min="0" value="${a.out}"></div></div>`}
    <div class="section-title">Âm thanh đã yêu cầu engine tạo</div>
    <div class="kv"><span>Môi trường</span><span>${esc(sh.ambience || "—")}</span>
    <span>Lời thoại</span><span>${dlg || "Không lời"}</span>
    ${sh.narration ? `<span>Dẫn truyện</span><span>${esc(sh.narration)}</span>` : ""}</div>`;
}

function bindInspector(c, sh) {
  const body = $("#inspBody");
  const num = (id, fn) => {
    const el = $(id, body);
    if (!el) return;
    el.addEventListener("focus", beginEdit);
    el.addEventListener("change", () => { const v = parseFloat(el.value); if (!isNaN(v)) fn(v); c.audio && syncLinked(c); commitEdit(); });
  };
  const dur = shotDur(c.shot);
  num("#vIn", (v) => { c.in = clamp(v, 0, c.out - MIN_LEN); });
  num("#vOut", (v) => { c.out = clamp(v, c.in + MIN_LEN, dur); });
  num("#aOff", (v) => { const r = layout().find((x) => x.c.id === c.id); c.audio.offset = Math.max(v, -r.start); });
  num("#aIn", (v) => { c.audio.in = clamp(v, 0, c.audio.out - MIN_LEN); });
  num("#aOut", (v) => { c.audio.out = clamp(v, c.audio.in + MIN_LEN, dur); });
  const slider = (id, rid, fn, show) => {
    const el = $(id, body);
    if (!el) return;
    el.addEventListener("pointerdown", beginEdit);
    el.addEventListener("input", () => { beginEdit(); fn(parseFloat(el.value)); $(rid, body).textContent = show(); renderTimeline(); scheduleSave(); });
    el.addEventListener("change", commitEdit);
  };
  slider("#aVol", "#aVolR", (v) => { c.audio.volume = v / 100; }, () => `${Math.round(c.audio.volume * 100)}%`);
  slider("#aFi", "#aFiR", (v) => { c.audio.fade_in = v; }, () => `${c.audio.fade_in.toFixed(2)} s`);
  slider("#aFo", "#aFoR", (v) => { c.audio.fade_out = v; }, () => `${c.audio.fade_out.toFixed(2)} s`);
  $("#aMute", body)?.addEventListener("change", () => toggleMute(c));
  body.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", () => {
    const act = b.dataset.act;
    if (act === "split") splitAtPlayhead();
    else if (act === "delete") { S.sel = { id: c.id, part: "video" }; deleteSelected(); }
    else if (act === "reset") mutate(() => { c.in = 0; c.out = dur; });
    else if (act === "detach") toggleDetach(c);
    else if (act === "approve") approveShot(sh);
    else if (act === "reject") rejectShot(sh);
  }));
}

// ---------------------------------------------------------------- phân cảnh (shot.json)
function shotEditorHtml(sh) {
  const ro = sh.status === "done";
  const dis = ro ? "disabled" : "";
  const chars = sh.characters || [];
  const speakers = [...new Set([...chars.map((c) => c.id), ...S.data.assets.character.map((a) => a.id)])];
  const words = [...(sh.dialogue || []).map((d) => d.line), sh.narration || ""].join(" ").split(/\s+/).filter(Boolean).length;
  const used = sh.attempts || {}, allowed = sh.allowed || {};
  const isCont = sh.transition === "continue";
  return `${ro ? `<div class="note">Cảnh ${sh.id} đã chốt nên chỉ xem, không sửa được.</div>` : ""}
    ${reviewHtml(sh)}
    <div class="section-title">Nội dung cảnh ${sh.id}</div>
    <div class="field"><label>Beat (cảnh này là gì)</label><input type="text" id="fBeat" value="${esc(sh.beat)}" ${dis} style="width:100%"></div>
    <div class="field"><label>Kiểu chuyển cảnh</label><select id="fTrans" ${dis} style="width:100%">
      <option value="">— chọn —</option>${Object.entries(TRANSITIONS).map(([k, v]) => `<option value="${k}" ${sh.transition === k ? "selected" : ""}>${k} — ${esc(v)}</option>`).join("")}</select></div>
    <div class="kv"><span>Bối cảnh</span><span>${esc(sh.location?.id || "—")} / ${esc(sh.location?.version || "")}</span></div>
    ${chars.map((c) => `<div class="field"><label>${esc(charName(c.id))} (${esc(c.version)}) — hành động</label><input type="text" data-action="${esc(c.id)}" value="${esc(c.action)}" ${dis} style="width:100%"></div>`).join("")}
    <div class="row"><div class="field"><label>Máy quay</label><input type="text" id="fCam" value="${esc(sh.camera)}" ${dis}></div>
    <div class="field"><label>Ánh sáng</label><input type="text" id="fLight" value="${esc(sh.lighting)}" ${dis}></div></div>

    <div class="section-title">Âm thanh (engine tạo trong video)</div>
    <div class="field"><label>Âm môi trường — bắt buộc, tiếng Anh</label><textarea id="fAmb" ${dis} rows="2">${esc(sh.ambience)}</textarea></div>
    <label class="section-title" style="border:none;padding:0;margin:8px 0 6px">Lời thoại · ${words} từ ${words > 25 ? '<span style="color:var(--warn)">(nên ≤ 25 từ cho 10 giây)</span>' : ""}</label>
    <div id="dlgList">${(sh.dialogue || []).map((d, i) => dlgRow(d, speakers, dis, i)).join("")}</div>
    ${ro ? "" : `<button class="btn" id="addDlg" style="margin-bottom:12px">+ Thêm câu thoại</button>`}
    <div class="field"><label>Lời dẫn truyện</label><textarea id="fNarr" ${dis} rows="2">${esc(sh.narration)}</textarea></div>

    <div class="section-title">Prompt (tiếng Anh)</div>
    <label class="check" style="margin-bottom:10px"><input type="checkbox" id="fCons" ${sh.consistency_prefix !== false ? "checked" : ""} ${dis}> Giữ nguyên ngoại hình theo ảnh tham chiếu (tắt ở cảnh biến đổi)</label>
    <div class="field"><label>Keyframe prompt (ảnh khung đầu)${isCont ? " — không dùng với continue" : ""}</label><textarea id="fKf" ${dis} rows="6">${esc(sh.keyframe_prompt)}</textarea></div>
    <div class="field"><label>Video prompt (chuyển động 10 giây, không viết âm thanh ở đây)</label><textarea id="fVp" ${dis} rows="6">${esc(sh.video_prompt)}</textarea></div>
    ${ro ? "" : `<div class="btn-row"><button class="btn primary" id="saveShot">Lưu phân cảnh</button></div>
    <div class="section-title">Tạo ảnh / video</div>
    <div class="kv"><span>Keyframe</span><span>đã tạo ${used.keyframe || 0}/${allowed.keyframe ?? 1} lượt · ${COST.keyframe} credit</span>
    <span>Video</span><span>đã tạo ${used.video || 0}/${allowed.video ?? 1} lượt · ${COST.video} credit</span></div>
    <div class="note">Bấm “Xem trước” để thấy đúng các ảnh và prompt sẽ gửi đi (không tốn credit). Render thật chỉ có ở bước sau. Mỗi bước chỉ tạo được 1 lần, muốn tạo lại phải báo lỗi trước.</div>
    <div class="btn-row"><button class="btn" data-render="keyframe" ${isCont ? "disabled" : ""}>Xem trước keyframe</button><button class="btn" data-render="video">Xem trước video</button></div>`}`;
}
function dlgRow(d, speakers, dis, i) {
  return `<div class="dlg" data-i="${i}"><div class="row"><select data-k="speaker" ${dis}>${speakers.map((s) => `<option value="${esc(s)}" ${d.speaker === s ? "selected" : ""}>${esc(charName(s))}</option>`).join("")}</select>
    <input type="text" data-k="delivery" placeholder="cách nói lúc này (tiếng Anh)" value="${esc(d.delivery)}" ${dis}>
    ${dis ? "" : `<button class="icon-btn" data-del="${i}" title="Xoá câu">✕</button>`}</div>
    <input type="text" data-k="line" placeholder="lời thoại" value="${esc(d.line)}" ${dis}></div>`;
}
function readShotForm() {
  const body = $("#inspBody");
  const actions = {};
  $$("[data-action]", body).forEach((el) => { actions[el.dataset.action] = el.value; });
  return {
    beat: $("#fBeat", body).value,
    transition: $("#fTrans", body).value,
    camera: $("#fCam", body).value,
    lighting: $("#fLight", body).value,
    ambience: $("#fAmb", body).value,
    narration: $("#fNarr", body).value,
    consistency_prefix: $("#fCons", body).checked,
    keyframe_prompt: $("#fKf", body).value,
    video_prompt: $("#fVp", body).value,
    dialogue: $$(".dlg", body).map((row) => ({
      speaker: $('[data-k="speaker"]', row).value,
      line: $('[data-k="line"]', row).value,
      delivery: $('[data-k="delivery"]', row).value,
    })),
    actions,
  };
}
function bindShotEditor(sh) {
  if (!sh) return;
  const body = $("#inspBody");
  body.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.act === "approve") approveShot(sh);
    if (b.dataset.act === "reject") rejectShot(sh);
  }));
  if (sh.status === "done") return;
  const speakers = [...new Set([...(sh.characters || []).map((c) => c.id), ...S.data.assets.character.map((a) => a.id)])];
  $("#addDlg", body)?.addEventListener("click", () => {
    const list = $("#dlgList", body);
    list.insertAdjacentHTML("beforeend", dlgRow({ speaker: speakers[0], line: "", delivery: "" }, speakers, "", list.children.length));
  });
  $("#dlgList", body).addEventListener("click", (e) => {
    const del = e.target.closest("[data-del]");
    if (del) del.closest(".dlg").remove();
  });
  $("#saveShot", body)?.addEventListener("click", () => saveShot(sh, true));
  body.querySelectorAll("[data-render]").forEach((b) => b.addEventListener("click", async () => {
    if (!(await saveShot(sh, false))) return;
    previewRender(sh.id, b.dataset.render);
  }));
}
async function saveShot(sh, reload) {
  try {
    await post(projUrl(`shot/${sh.id}`), readShotForm());
    toast(`Đã lưu phân cảnh ${sh.id}`);
    if (reload) await loadProject(S.slug, true);
    return true;
  } catch (e) { toast(e.message, true); return false; }
}

// ================================================================ duyệt / báo lỗi / render
async function approveShot(sh) {
  if (!confirm(`Duyệt video cảnh ${sh.id}?\nSau đó nhắn Claude để chốt cảnh và làm cảnh tiếp.`)) return;
  try {
    const r = await post(projUrl("approve"), { shot: sh.id });
    toast(r.code === 0 ? `Đã duyệt cảnh ${sh.id}` : r.output, r.code !== 0);
    await loadProject(S.slug, true);
  } catch (e) { toast(e.message, true); }
}
async function rejectShot(sh) {
  const note = $("#rejNote")?.value.trim();
  if (!note) { toast("Ghi rõ lỗi cần sửa trước khi gửi.", true); return; }
  const redo = $("#rejRedo").value;
  try {
    const r = await post(projUrl("reject"), { shot: sh.id, note, redo });
    toast(r.code === 0 ? `Đã ghi góp ý, cảnh ${sh.id} được thêm 1 lượt làm lại` : r.output, r.code !== 0);
    await loadProject(S.slug, true);
  } catch (e) { toast(e.message, true); }
}

async function previewRender(sid, stage) {
  try {
    const job = await post(projUrl("render"), { shot: sid, stage, dry_run: true });
    showJob(job, {
      after: (j) => {
        if (j.code !== 0) return "";
        return `<span style="color:var(--muted)">Kiểm tra ảnh và prompt ở trên rồi mới render.</span>
          <button class="btn primary" id="doRender">Render thật (−${COST[stage]} credit)</button>`;
      },
      bind: () => $("#doRender")?.addEventListener("click", () => realRender(sid, stage)),
    });
  } catch (e) { toast(e.message, true); }
}
async function realRender(sid, stage) {
  if (!confirm(`Render ${stage} cảnh ${sid}? Sẽ trừ ${COST[stage]} credit và dùng 1 lượt tạo.`)) return;
  try {
    const job = await post(projUrl("render"), { shot: sid, stage, dry_run: false });
    showJob(job, { onDone: () => loadProject(S.slug, true) });
  } catch (e) { toast(e.message, true); }
}

// ================================================================ xuất phim
function openExport() {
  saveNow();
  const total = totalDur();
  const notDone = [...new Set(S.clips.map((c) => c.shot))].filter((s) => S.shots[s].status !== "done");
  openModal("Xuất phim", `
    <div class="kv"><span>Số clip</span><span>${S.clips.length}</span><span>Độ dài</span><span>${fmt(total)}</span>
    <span>Khung hình</span><span>${esc(S.data.aspect_ratio)}</span></div>
    ${notDone.length ? `<div class="note warn">Có cảnh chưa chốt trên timeline: ${notDone.join(", ")}. Vẫn xuất được để xem thử.</div>` : ""}
    <div class="field"><label>Độ phân giải</label><select id="expRes"><option value="720p">720p (giữ nguyên chất lượng gốc)</option><option value="1080p">1080p (phóng to)</option></select></div>
    <div class="note">Xuất theo đúng bản dựng: thứ tự, điểm cắt, âm lượng, fade, đoạn âm đã tách. Không tốn credit (chạy ffmpeg trên máy).</div>`,
    `<button class="btn" data-close>Huỷ</button><button class="btn primary" id="expGo" ${S.clips.length ? "" : "disabled"}>Xuất</button>`);
  $("#expGo").addEventListener("click", async () => {
    await saveNow();
    try {
      const job = await post(projUrl("export"), { resolution: $("#expRes").value });
      showJob(job, {
        onDone: () => loadProject(S.slug, true),
        after: (j) => (j.status === "done" && j.result ? `<span style="color:var(--muted)">${esc(j.result.path)}</span>` : ""),
        extra: (j) => (j.status === "done" && j.result ? `<video src="${j.result.url}" controls style="width:100%;margin-top:10px;border-radius:6px"></video>` : ""),
      });
    } catch (e) { toast(e.message, true); }
  });
}

// ================================================================ modal & tác vụ
function openModal(title, body, foot = "") {
  $("#modalTitle").textContent = title;
  $("#modalBody").innerHTML = body;
  $("#modalFoot").innerHTML = foot;
  $("#modalBack").classList.remove("hidden");
  $$("[data-close]", $("#modalFoot")).forEach((b) => b.addEventListener("click", closeModal));
}
function closeModal() {
  $("#modalBack").classList.add("hidden");
  $("#modalBody").innerHTML = "";
  clearTimeout(showJob._t);
}
function showJob(job, opt = {}) {
  openModal(job.title, `<div class="log" id="jobLog">Đang chạy…</div><div id="jobExtra"></div>`);
  let finished = false;
  const tick = async () => {
    let j;
    try { j = await get(`/api/job/${job.id}`); } catch (e) { $("#jobLog").textContent = e.message; return; }
    if ($("#modalBack").classList.contains("hidden") && finished) return;
    const log = $("#jobLog");
    if (!log) return;
    const elapsed = j.status === "running" ? `\n… đang chạy` : "";
    log.textContent = (j.lines.join("\n") || "") + elapsed;
    log.scrollTop = log.scrollHeight;
    if (j.status === "running") { showJob._t = setTimeout(tick, 900); return; }
    finished = true;
    const msg = j.code === 0 ? "✓ Xong" : j.code === 2 ? "⛔ Cần bạn quyết định (đọc thông báo ở trên)" : `✕ Lỗi (mã ${j.code})`;
    $("#modalFoot").innerHTML = `<span style="margin-right:auto">${msg}</span>${opt.after ? opt.after(j) : ""}<button class="btn" data-close>Đóng</button>`;
    $$("[data-close]", $("#modalFoot")).forEach((b) => b.addEventListener("click", closeModal));
    if (opt.extra) $("#jobExtra").innerHTML = opt.extra(j);
    if (opt.bind) opt.bind(j);
    if (opt.onDone) opt.onDone(j);
  };
  tick();
}

// ================================================================ sự kiện
function bindUI() {
  $("#projectSelect").addEventListener("change", (e) => loadProject(e.target.value));
  $("#modeSelect").addEventListener("change", async (e) => {
    const mode = e.target.value;
    const msg = mode === "auto"
      ? "Bật TỰ DUYỆT HẾT?\n\nẢnh và video cảnh tạo xong sẽ được duyệt ngay, Agent làm liền các cảnh sau. "
        + "Cảnh/ảnh đang chờ duyệt cũng được duyệt luôn. Bạn xem bản dựng cuối rồi báo lỗi từng cảnh."
      : "Chuyển về DUYỆT THỦ CÔNG?\n\nTừ giờ mỗi ảnh và mỗi video cảnh sẽ dừng lại chờ bạn duyệt.";
    if (!confirm(msg)) { e.target.value = S.data.review_mode || "manual"; return; }
    try {
      const r = await post(projUrl("mode"), { mode });
      toast(r.code === 0 ? (mode === "auto" ? "Đã bật tự duyệt hết" : "Đã chuyển về duyệt thủ công") : r.output, r.code !== 0);
    } catch (err) { toast(err.message, true); }
    await loadProject(S.slug, true);
  });
  $("#playBtn").addEventListener("click", () => (S.playing ? pause() : play()));
  $("#prevBtn").addEventListener("click", () => {
    const L = layout();
    const cur = L.findIndex((r) => S.T >= r.start && S.T < r.end + 0.001);
    const r = L[cur];
    seek(r && S.T - r.start > 0.5 ? r.start : (L[cur - 1]?.start ?? 0));
  });
  $("#nextBtn").addEventListener("click", () => {
    const r = layout().find((x) => x.start > S.T + 0.001);
    seek(r ? r.start : totalDur());
  });
  $("#undoBtn").addEventListener("click", undo);
  $("#redoBtn").addEventListener("click", redo);
  $("#exportBtn").addEventListener("click", openExport);
  $("#splitBtn").addEventListener("click", splitAtPlayhead);
  $("#deleteBtn").addEventListener("click", deleteSelected);
  $("#detachBtn").addEventListener("click", () => toggleDetach());
  $("#muteBtn").addEventListener("click", () => toggleMute());
  $("#zoom").addEventListener("input", (e) => { S.pps = +e.target.value; renderTimeline(); followPlayhead(); });
  $("#tlScroll").addEventListener("pointerdown", (e) => {
    if (e.target.closest(".ruler") || e.target.closest(".ph-knob")) onRulerDown(e); else onTrackDown(e);
  });
  $("#tlScroll").addEventListener("wheel", (e) => {
    if (e.ctrlKey) {
      e.preventDefault();
      const z = $("#zoom");
      z.value = clamp(+z.value * (e.deltaY < 0 ? 1.15 : 0.87), +z.min, +z.max);
      S.pps = +z.value; renderTimeline();
    } else if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
      e.preventDefault();
      $("#tlScroll").scrollLeft += e.deltaY;
    }
  }, { passive: false });

  document.querySelectorAll(".tabs").forEach((nav) => nav.addEventListener("click", (e) => {
    const t = e.target.closest(".tab");
    if (!t) return;
    if (nav.dataset.tabs === "lib") { S.libTab = t.dataset.tab; renderLibrary(); }
    else { S.inspTab = t.dataset.tab; renderInspector(); }
    syncTabs();
  }));
  $("#libBody").addEventListener("click", (e) => {
    const add = e.target.closest("[data-add]");
    if (add) { addShotToTimeline(add.dataset.add); return; }
    const big = e.target.closest("[data-big]");
    if (big) { openModal("Ảnh", `<img class="big-img" src="${big.dataset.big}">`); return; }
    const rnd = e.target.closest("[data-render]");
    if (rnd) { openModal("Bản dựng", `<video src="${rnd.dataset.render}" controls autoplay style="width:100%;border-radius:6px"></video>`); return; }
    const card = e.target.closest("[data-shot]");
    if (card) {
      const sid = card.dataset.shot;
      S.selShot = sid;
      const r = layout().find((x) => x.c.shot === sid);
      if (r) { S.sel = { id: r.c.id, part: "video" }; seek(r.start); followPlayhead(); }
      else { S.sel = null; S.inspTab = "shot"; }
      syncTabs(); renderTimeline(); renderInspector(); renderLibrary();
    }
  });
  $("#inspBody").addEventListener("click", (e) => {
    const big = e.target.closest("[data-big]");
    if (big) openModal("Ảnh khung đầu", `<img class="big-img" src="${big.dataset.big}">`);
  });
  $("#modalClose").addEventListener("click", closeModal);
  $("#modalBack").addEventListener("click", (e) => { if (e.target.id === "modalBack") closeModal(); });

  document.addEventListener("keydown", (e) => {
    if (e.target.closest("input, textarea, select")) return;
    if (!$("#modalBack").classList.contains("hidden")) { if (e.key === "Escape") closeModal(); return; }
    const k = e.key.toLowerCase();
    if (e.ctrlKey && k === "z") { e.preventDefault(); e.shiftKey ? redo() : undo(); }
    else if (e.ctrlKey && k === "y") { e.preventDefault(); redo(); }
    else if (e.ctrlKey && k === "s") { e.preventDefault(); saveNow(); }
    else if (k === " ") { e.preventDefault(); S.playing ? pause() : play(); }
    else if (k === "s") splitAtPlayhead();
    else if (k === "delete" || k === "backspace") deleteSelected();
    else if (k === "arrowleft") seek(S.T - (e.shiftKey ? 1 : 1 / 24));
    else if (k === "arrowright") seek(S.T + (e.shiftKey ? 1 : 1 / 24));
    else if (k === "home") seek(0);
    else if (k === "end") seek(totalDur());
  });
  window.addEventListener("beforeunload", () => { if (S.dirty) navigator.sendBeacon && saveNow(); });
  new ResizeObserver(() => { fitStage(); renderTimeline(); }).observe($(".stage-wrap"));
}

bindUI();
loadProjects().catch((e) => toast("Không tải được dự án: " + e.message, true));
