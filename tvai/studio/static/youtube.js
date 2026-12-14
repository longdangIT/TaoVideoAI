"use strict";
// Trang YouTube của Studio: vẽ thumbnail 1280x720 bằng canvas, soạn tiêu đề / mô tả / mục lục / hashtag / tag.
const TOKEN = document.querySelector('meta[name="tvai-token"]').content;
const $ = (s) => document.querySelector(s);
const W = 1280, H = 720;
const MAX_VARIANTS = 3;

const DEFAULT_THUMB = {
  bg: "", bg_x: 0.5, bg_y: 0.5, zoom: 1, darken: 0.35,
  headline: "TIÊU ĐỀ\n*NỔI BẬT*", sub: "", badge: "",
  font: "Impact", pos: "left", size: 150, upper: true,
  color: "#ffffff", accent: "#f5c518",
  vignette: true, stripe: false,
  inset: "", inset_shape: "none", inset_size: 340,
};

let S = null;          // dữ liệu dự án từ /api/youtube/<slug>
let meta = null;       // youtube.json đang sửa
let cur = 0;           // mẫu thumbnail đang mở
let dirty = false, saveTimer = null;
const imgCache = new Map();

// ------------------------------------------------------------------ tiện ích
async function api(method, url, body) {
  const opt = { method, headers: {} };
  if (body !== undefined) {
    opt.headers["Content-Type"] = "application/json";
    opt.headers["X-TVAI-Token"] = TOKEN;
    opt.body = JSON.stringify(body);
  }
  const r = await fetch(url, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.error) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}
let toastTimer;
function toast(msg, isError = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (isError ? " error" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), 2600);
}
function fmtTime(sec) {
  sec = Math.max(0, Math.floor(sec + 1e-6));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}
function mediaUrl(path) { return path ? `/media/${S.slug}/${path}` : ""; }
function loadImg(path) {
  if (!path) return null;
  if (imgCache.has(path)) return imgCache.get(path);
  const im = new Image();
  im.onload = () => draw();
  im.src = mediaUrl(path);
  imgCache.set(path, im);
  return im;
}
const ready = (im) => im && im.complete && im.naturalWidth > 0;
function thumb() { return meta.thumbnails[cur]; }

// ------------------------------------------------------------------ vẽ thumbnail
function parseRuns(line, upper) {
  // "*chữ*" -> đoạn tô màu nhấn
  const runs = [];
  const parts = line.split("*");
  parts.forEach((p, i) => { if (p) runs.push({ text: upper ? p.toUpperCase() : p, accent: i % 2 === 1 }); });
  return runs;
}

function wrapLines(ctx, headline, maxW, upper) {
  // trả về các dòng, mỗi dòng là mảng từ {text, accent}
  const out = [];
  for (const raw of headline.split("\n")) {
    const words = [];
    for (const r of parseRuns(raw, upper)) {
      r.text.split(/(\s+)/).forEach((w) => { if (w.trim()) words.push({ text: w, accent: r.accent }); });
    }
    let line = [];
    for (const w of words) {
      const test = [...line, w];
      if (line.length && measure(ctx, test) > maxW) { out.push(line); line = [w]; } else line = test;
    }
    if (line.length || !words.length) out.push(line);
  }
  return out;
}
function measure(ctx, words) {
  return ctx.measureText(words.map((w) => w.text).join(" ")).width;
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}

function drawCover(ctx, im, x, y, w, h, fx = 0.5, fy = 0.5, zoom = 1) {
  const sc = Math.max(w / im.naturalWidth, h / im.naturalHeight) * zoom;
  const dw = im.naturalWidth * sc, dh = im.naturalHeight * sc;
  ctx.drawImage(im, x + (w - dw) * fx, y + (h - dh) * fy, dw, dh);
}

function render(ctx, t) {
  ctx.save();
  ctx.fillStyle = "#0b0b0d";
  ctx.fillRect(0, 0, W, H);
  const bg = loadImg(t.bg);
  if (ready(bg)) drawCover(ctx, bg, 0, 0, W, H, t.bg_x, t.bg_y, t.zoom);

  // làm tối phía có chữ để chữ nổi
  const d = +t.darken;
  ctx.fillStyle = `rgba(0,0,0,${d * 0.35})`;
  ctx.fillRect(0, 0, W, H);
  let g;
  if (t.pos === "left") g = ctx.createLinearGradient(0, 0, W * 0.75, 0);
  else if (t.pos === "right") g = ctx.createLinearGradient(W, 0, W * 0.25, 0);
  else if (t.pos === "bottom") g = ctx.createLinearGradient(0, H, 0, H * 0.3);
  if (g) {
    g.addColorStop(0, `rgba(0,0,0,${Math.min(0.95, d + 0.3)})`);
    g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, W, H);
  } else {
    ctx.fillStyle = `rgba(0,0,0,${d * 0.4})`;
    ctx.fillRect(0, 0, W, H);
  }
  if (t.vignette) {
    const v = ctx.createRadialGradient(W / 2, H / 2, H * 0.35, W / 2, H / 2, W * 0.72);
    v.addColorStop(0, "rgba(0,0,0,0)");
    v.addColorStop(1, "rgba(0,0,0,0.7)");
    ctx.fillStyle = v;
    ctx.fillRect(0, 0, W, H);
  }

  // ảnh chèn, đặt ở phía không có chữ
  const ins = loadImg(t.inset);
  if (t.inset_shape !== "none" && ready(ins)) {
    const s = +t.inset_size;
    const iw = t.inset_shape === "circle" ? s : s * 0.8, ih = s;
    let cx = t.pos === "right" ? W * 0.27 : t.pos === "left" ? W * 0.75 : W * 0.5;
    let cy = t.pos === "bottom" ? H * 0.4 : H * 0.5;
    if (t.pos === "center") cy = H * 0.3;
    const x = cx - iw / 2, y = cy - ih / 2;
    ctx.save();
    ctx.shadowColor = "rgba(0,0,0,.7)"; ctx.shadowBlur = 30;
    ctx.beginPath();
    if (t.inset_shape === "circle") ctx.arc(cx, cy, s / 2, 0, Math.PI * 2); else roundRect(ctx, x, y, iw, ih, 18);
    ctx.fillStyle = "#000"; ctx.fill();
    ctx.shadowBlur = 0;
    ctx.save(); ctx.clip();
    drawCover(ctx, ins, x, y, iw, ih, 0.5, 0.3, 1);
    ctx.restore();
    ctx.lineWidth = 10; ctx.strokeStyle = t.accent; ctx.stroke();
    ctx.restore();
  }

  // chữ lớn
  const pad = 64;
  const side = t.pos === "left" || t.pos === "right";
  const maxW = side ? W * 0.56 : W - pad * 2;
  const font = (px) => `900 ${px}px "${t.font}", Impact, "Arial Black", sans-serif`;
  let size = +t.size, lines, lh;
  const subSize = () => Math.max(30, Math.round(size * 0.3));
  const avail = H - pad * 2 - (t.badge ? 70 : 0) - (t.sub ? 0 : 0);
  for (;;) {
    ctx.font = font(size);
    lines = wrapLines(ctx, t.headline || "", maxW, t.upper);
    lh = size * 1.02;
    const total = lines.length * lh + (t.sub ? subSize() * 1.6 : 0);
    if (total <= avail || size <= 40) break;
    size -= 4;
  }
  const blockH = lines.length * lh + (t.sub ? subSize() * 1.6 : 0);
  let y0;
  if (t.pos === "bottom") y0 = H - pad - blockH - (t.stripe ? 14 : 0);
  else if (t.pos === "center") y0 = (H - blockH) / 2 + (t.badge ? 30 : 0);
  else y0 = Math.max(pad + (t.badge ? 70 : 0), (H - blockH) / 2 + (t.badge ? 24 : 0));
  const align = t.pos === "right" ? "right" : side ? "left" : "center";
  const xAnchor = t.pos === "right" ? W - pad : side ? pad : W / 2;

  ctx.textBaseline = "top";
  ctx.lineJoin = "round";
  ctx.font = font(size);
  lines.forEach((ln, i) => {
    const y = y0 + i * lh;
    const full = measure(ctx, ln);
    let x = align === "left" ? xAnchor : align === "right" ? xAnchor - full : xAnchor - full / 2;
    for (const [k, w] of ln.entries()) {
      const txt = w.text + (k < ln.length - 1 ? " " : "");
      ctx.save();
      ctx.shadowColor = "rgba(0,0,0,.85)"; ctx.shadowBlur = size * 0.18; ctx.shadowOffsetY = size * 0.04;
      ctx.lineWidth = Math.max(6, size * 0.11);
      ctx.strokeStyle = "#000";
      ctx.strokeText(txt, x, y);
      ctx.restore();
      ctx.fillStyle = w.accent ? t.accent : t.color;
      ctx.fillText(txt, x, y);
      x += ctx.measureText(txt).width;
    }
  });

  // dòng phụ
  if (t.sub) {
    const ss = subSize();
    ctx.font = `700 ${ss}px "${t.font}", "Segoe UI", sans-serif`;
    const txt = t.upper ? t.sub.toUpperCase() : t.sub;
    const tw = ctx.measureText(txt).width;
    const y = y0 + lines.length * lh + ss * 0.35;
    const x = align === "left" ? xAnchor : align === "right" ? xAnchor - tw : xAnchor - tw / 2;
    ctx.fillStyle = "rgba(0,0,0,.6)";
    roundRect(ctx, x - 14, y - 8, tw + 28, ss + 16, 8); ctx.fill();
    ctx.fillStyle = t.color;
    ctx.fillText(txt, x, y);
  }

  // nhãn góc
  if (t.badge) {
    const bs = 30;
    ctx.font = `800 ${bs}px "Segoe UI", "Arial Black", sans-serif`;
    const txt = t.badge.toUpperCase();
    const tw = ctx.measureText(txt).width;
    const x = t.pos === "right" ? W - pad - tw - 28 : pad - 8;
    const y = 38;
    ctx.fillStyle = t.accent;
    roundRect(ctx, x, y, tw + 28, bs + 18, 8); ctx.fill();
    ctx.fillStyle = "#111";
    ctx.fillText(txt, x + 14, y + 9);
  }

  if (t.stripe) {
    ctx.fillStyle = t.accent;
    ctx.fillRect(0, H - 12, W, 12);
  }
  ctx.restore();
}

let pvTimer;
function draw() {
  if (!meta || !meta.thumbnails.length) return;
  const cv = $("#thumb");
  render(cv.getContext("2d"), thumb());
  clearTimeout(pvTimer);
  pvTimer = setTimeout(() => {
    const url = cv.toDataURL("image/jpeg", 0.8);
    $("#pvImg1").src = url; $("#pvImg2").src = url;
    $("#dlThumb").href = url;
    $("#dlThumb").download = `${S.slug}_thumbnail_${cur + 1}.jpg`;
  }, 150);
}

// ------------------------------------------------------------------ điều khiển thumbnail
const FIELDS = {
  t_headline: "headline", t_sub: "sub", t_badge: "badge", t_font: "font", t_pos: "pos", t_size: "size",
  t_upper: "upper", t_color: "color", t_accent: "accent", t_darken: "darken", t_zoom: "zoom", t_bgx: "bg_x",
  t_bgy: "bg_y", t_vignette: "vignette", t_stripe: "stripe", t_inset_shape: "inset_shape", t_inset_size: "inset_size",
};
function fillControls() {
  const t = thumb();
  for (const [id, k] of Object.entries(FIELDS)) {
    const el = document.getElementById(id);
    if (el.type === "checkbox") el.checked = !!t[k]; else el.value = t[k] ?? "";
  }
  renderVariantTabs();
  markGrid();
}
function bindControls() {
  for (const [id, k] of Object.entries(FIELDS)) {
    const el = document.getElementById(id);
    el.addEventListener("input", () => {
      const t = thumb();
      if (el.type === "checkbox") t[k] = el.checked;
      else if (el.type === "range") t[k] = +el.value;
      else t[k] = el.value;
      changed();
      draw();
    });
  }
}
function renderVariantTabs() {
  const box = $("#variantTabs");
  box.innerHTML = "";
  meta.thumbnails.forEach((_, i) => {
    const b = document.createElement("button");
    b.textContent = `Mẫu ${i + 1}`;
    if (i === cur) b.classList.add("active");
    if (S.saved_thumbs[String(i + 1)]) b.classList.add("saved");
    b.onclick = () => { cur = i; fillControls(); draw(); };
    box.appendChild(b);
  });
  $("#dupVariantBtn").disabled = meta.thumbnails.length >= MAX_VARIANTS;
  $("#delVariantBtn").disabled = meta.thumbnails.length <= 1;
}

// ------------------------------------------------------------------ chọn ảnh
function renderGrid() {
  const grid = $("#imgGrid");
  const g = $("#imgGroup").value, q = $("#imgSearch").value.trim().toLowerCase();
  grid.innerHTML = "";
  for (const im of S.images) {
    if (g && im.group !== g) continue;
    if (q && !im.label.toLowerCase().includes(q)) continue;
    const d = document.createElement("div");
    d.className = "img";
    d.dataset.path = im.path;
    d.title = im.label;
    d.innerHTML = `<img loading="lazy" src="${im.url}" alt=""><span></span>`;
    d.querySelector("span").textContent = im.label;
    d.onclick = () => {
      const t = thumb();
      const forInset = document.querySelector('input[name="pickFor"]:checked').value === "inset";
      if (forInset) {
        t.inset = im.path;
        if (t.inset_shape === "none") { t.inset_shape = "circle"; $("#t_inset_shape").value = "circle"; }
      } else {
        t.bg = im.path;
      }
      markGrid(); changed(); draw();
    };
    grid.appendChild(d);
  }
  markGrid();
}
function markGrid() {
  const t = thumb();
  document.querySelectorAll("#imgGrid .img").forEach((d) => {
    d.classList.toggle("bg", d.dataset.path === t.bg);
    d.classList.toggle("inset", d.dataset.path === t.inset && t.inset_shape !== "none");
  });
}

// ------------------------------------------------------------------ nội dung
function chapterRows() {
  const byShot = Object.fromEntries(S.timeline.map((r) => [r.shot, r]));
  return meta.chapters
    .map((c) => ({ ...c, start: byShot[c.shot] ? byShot[c.shot].start : null }))
    .filter((c) => c.start !== null)
    .sort((a, b) => a.start - b.start);
}
function fullDescription() {
  let txt = (meta.description || "").trim();
  const rows = chapterRows();
  if (rows.length) {
    txt += "\n\nChapters\n" + rows.map((r) => `${fmtTime(r.start)} ${r.label}`).join("\n");
  }
  if (meta.hashtags.length) txt += "\n\n" + meta.hashtags.join(" ");
  return txt.trim();
}
function tagsText() { return meta.tags.join(", "); }

function renderChapters() {
  const box = $("#chapters");
  box.innerHTML = "";
  meta.chapters.forEach((c, i) => {
    const row = document.createElement("div");
    row.className = "ch-row";
    const tl = S.timeline.find((r) => r.shot === c.shot);
    row.innerHTML = `<span class="time">${tl ? fmtTime(tl.start) : "--:--"}</span><select></select>
      <input type="text"><button title="Xoá mốc">✕</button>`;
    const sel = row.querySelector("select");
    for (const r of S.timeline) {
      const o = document.createElement("option");
      o.value = r.shot;
      o.textContent = `${fmtTime(r.start)} · cảnh ${r.shot} · ${r.beat}`;
      sel.appendChild(o);
    }
    sel.value = c.shot;
    sel.onchange = () => { c.shot = sel.value; changed(); renderChapters(); updateMeta(); };
    const inp = row.querySelector("input");
    inp.value = c.label;
    inp.oninput = () => { c.label = inp.value; changed(); updateMeta(); };
    row.querySelector("button").onclick = () => { meta.chapters.splice(i, 1); changed(); renderChapters(); updateMeta(); };
    box.appendChild(row);
  });
}
function renderHashtags() {
  const box = $("#hashChips");
  box.innerHTML = "";
  meta.hashtags.forEach((h, i) => {
    const c = document.createElement("span");
    c.className = "chip-tag" + (i < 3 ? " top" : "");
    c.title = i < 3 ? "Hiện phía trên tiêu đề" : "";
    c.textContent = h;
    const x = document.createElement("button");
    x.textContent = "✕";
    x.onclick = () => { meta.hashtags.splice(i, 1); changed(); renderHashtags(); updateMeta(); };
    c.appendChild(x);
    box.appendChild(c);
  });
}

function setCounter(el, n, max, warnAt) {
  el.textContent = `${n} / ${max}`;
  el.className = "counter" + (n > max ? " bad" : warnAt && n > warnAt ? " warn" : "");
}
function updateMeta() {
  const title = meta.title || "";
  setCounter($("#titleCount"), title.length, 100, 60);
  const th = $("#titleHint");
  if (title.length > 60) {
    th.textContent = `Trên điện thoại chỉ hiện khoảng 60 ký tự đầu: "${title.slice(0, 60)}…"`;
    th.className = "hint warn";
  } else {
    th.textContent = "Độ dài tốt: hiện đủ trên điện thoại.";
    th.className = "hint ok";
  }
  const full = fullDescription();
  setCounter($("#descCount"), full.length, 5000, 4500);
  $("#m_full").value = full;
  setCounter($("#tagCount"), meta.hashtags.length, 15);
  setCounter($("#kwCount"), tagsText().length, 500, 450);

  const rows = chapterRows();
  const ch = $("#chapterHint");
  const problems = [];
  if (rows.length) {
    if (rows[0].start > 0.5) problems.push("mốc đầu tiên phải ở 00:00");
    if (rows.length < 3) problems.push("cần ít nhất 3 mốc");
    for (let i = 1; i < rows.length; i++) {
      if (rows[i].start - rows[i - 1].start < 10) problems.push(`"${rows[i - 1].label}" ngắn hơn 10 giây`);
    }
    const lastLen = S.duration - rows[rows.length - 1].start;
    if (lastLen < 10) problems.push(`"${rows[rows.length - 1].label}" ngắn hơn 10 giây`);
  }
  ch.textContent = !rows.length ? "Chưa có mốc nào. Giờ của mỗi mốc tự tính theo bản dựng (edit.json)."
    : problems.length ? "YouTube sẽ không hiện mục lục: " + problems.join("; ") + "."
    : `${rows.length} mốc, hợp lệ. Giờ tự tính theo bản dựng hiện tại.`;
  ch.className = "hint " + (problems.length ? "warn" : rows.length ? "ok" : "");

  $("#pvTitle1").textContent = title; $("#pvTitle2").textContent = title;
  const dur = fmtTime(S.duration);
  $("#pvDur1").textContent = dur; $("#pvDur2").textContent = dur;
}

// ------------------------------------------------------------------ lưu
function changed() {
  dirty = true;
  $("#saveState").textContent = "Chưa lưu";
  clearTimeout(saveTimer);
  saveTimer = setTimeout(save, 1200);
}
async function save() {
  clearTimeout(saveTimer);
  if (!dirty) return;
  try {
    $("#saveState").textContent = "Đang lưu…";
    const body = { title: meta.title, description: meta.description, chapters: meta.chapters,
                   hashtags: meta.hashtags, tags: meta.tags, thumbnails: meta.thumbnails };
    await api("POST", `/api/project/${S.slug}/youtube`, body);
    dirty = false;
    $("#saveState").textContent = "Đã lưu";
  } catch (e) {
    $("#saveState").textContent = "Lỗi lưu";
    toast(e.message, true);
  }
}
function whenLoaded(path) {
  const im = loadImg(path);
  if (!im || im.complete) return Promise.resolve();
  return new Promise((res) => { im.addEventListener("load", res, { once: true }); im.addEventListener("error", res, { once: true }); });
}
async function saveThumb() {
  const t = thumb();
  await Promise.all([whenLoaded(t.bg), t.inset_shape !== "none" ? whenLoaded(t.inset) : null]);
  draw();
  const cv = $("#thumb");
  let q = 0.92, data = cv.toDataURL("image/jpeg", q);
  while (data.length * 0.75 > 1.9e6 && q > 0.5) { q -= 0.08; data = cv.toDataURL("image/jpeg", q); }
  try {
    await save();
    const r = await api("POST", `/api/project/${S.slug}/youtube_thumb`, { index: cur + 1, data });
    S.saved_thumbs[String(cur + 1)] = r.url;
    renderVariantTabs();
    $("#thumbInfo").textContent = `Đã lưu ${(r.bytes / 1024).toFixed(0)} KB: ${r.path}`;
    toast(`Đã lưu thumbnail mẫu ${cur + 1}`);
  } catch (e) {
    toast(e.message, true);
  }
}
async function copy(kind) {
  const txt = kind === "title" ? meta.title : kind === "tags" ? tagsText() : kind === "hashtags" ? meta.hashtags.join(" ")
    : kind === "full" ? fullDescription()
    : `${meta.title}\n\n${fullDescription()}\n\nTags: ${tagsText()}`;
  try {
    await navigator.clipboard.writeText(txt);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = txt; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
  }
  toast("Đã chép");
}

// ------------------------------------------------------------------ nạp dự án
async function loadProject(slug) {
  if (dirty) await save();
  S = await api("GET", `/api/youtube/${encodeURIComponent(slug)}`);
  meta = S.meta;
  if (!meta.thumbnails.length) {
    const firstKf = S.images.find((x) => x.group === "Cảnh quay");
    meta.thumbnails.push({ ...DEFAULT_THUMB, bg: firstKf ? firstKf.path : "", headline: S.project_title });
  }
  meta.thumbnails = meta.thumbnails.map((t) => ({ ...DEFAULT_THUMB, ...t }));
  cur = 0;
  location.hash = slug;
  $("#backLink").href = "/#" + slug;
  document.title = `YouTube · ${S.project_title}`;

  $("#m_title").value = meta.title;
  $("#m_desc").value = meta.description;
  $("#m_tags").value = tagsText();
  const groups = [...new Set(S.images.map((x) => x.group))];
  $("#imgGroup").innerHTML = `<option value="">Tất cả ảnh (${S.images.length})</option>` +
    groups.map((g) => `<option>${g}</option>`).join("");
  renderGrid();
  fillControls();
  renderChapters();
  renderHashtags();
  updateMeta();
  dirty = false;
  $("#saveState").textContent = "";
  draw();
}

async function init() {
  bindControls();
  $("#m_title").addEventListener("input", (e) => { meta.title = e.target.value; changed(); updateMeta(); });
  $("#m_desc").addEventListener("input", (e) => { meta.description = e.target.value; changed(); updateMeta(); });
  $("#m_tags").addEventListener("input", (e) => {
    meta.tags = e.target.value.split(",").map((s) => s.trim()).filter(Boolean);
    changed(); updateMeta();
  });
  $("#hashInput").addEventListener("keydown", (e) => {
    if (e.key !== "Enter" && e.key !== ",") return;
    e.preventDefault();
    for (let h of e.target.value.split(/[\s,]+/)) {
      h = h.replace(/^#*/, "");
      if (h && !meta.hashtags.includes("#" + h)) meta.hashtags.push("#" + h);
    }
    e.target.value = "";
    changed(); renderHashtags(); updateMeta();
  });
  $("#addChapterBtn").onclick = () => {
    const used = new Set(meta.chapters.map((c) => c.shot));
    const next = S.timeline.find((r) => !used.has(r.shot));
    if (!next) return;
    meta.chapters.push({ shot: next.shot, label: next.beat });
    changed(); renderChapters(); updateMeta();
  };
  $("#dupVariantBtn").onclick = () => {
    if (meta.thumbnails.length >= MAX_VARIANTS) return;
    meta.thumbnails.push(JSON.parse(JSON.stringify(thumb())));
    cur = meta.thumbnails.length - 1;
    changed(); fillControls(); draw();
  };
  $("#delVariantBtn").onclick = () => {
    if (meta.thumbnails.length <= 1 || !confirm(`Xoá mẫu ${cur + 1}? (Ảnh JPG đã lưu vẫn còn trong thư mục youtube)`)) return;
    meta.thumbnails.splice(cur, 1);
    cur = Math.max(0, cur - 1);
    changed(); fillControls(); draw();
  };
  $("#imgGroup").onchange = renderGrid;
  $("#imgSearch").oninput = renderGrid;
  $("#saveThumbBtn").onclick = saveThumb;
  $("#saveBtn").onclick = async () => { dirty = true; await save(); toast("Đã lưu"); };
  $("#copyAllBtn").onclick = () => copy("all");
  document.querySelectorAll("[data-copy]").forEach((b) => (b.onclick = () => copy(b.dataset.copy)));
  window.addEventListener("beforeunload", (e) => { if (dirty) { save(); e.preventDefault(); } });
  document.fonts && document.fonts.ready.then(draw);

  const list = await api("GET", "/api/projects");
  const sel = $("#projectSelect");
  sel.innerHTML = list.map((p) => `<option value="${p.slug}">${p.title}</option>`).join("");
  const want = decodeURIComponent(location.hash.slice(1)) || list[0]?.slug;
  if (want) { sel.value = want; await loadProject(want); }
  sel.onchange = () => loadProject(sel.value);
}
init().catch((e) => toast(e.message, true));
