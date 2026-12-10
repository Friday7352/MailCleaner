"use strict";
/* Mail Cleaner dashboard: a small single-page app over /api. All user/mail text goes through textContent. */

// ---------- tiny DOM helpers ----------
const $ = (sel, el = document) => el.querySelector(sel);
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "html") el.innerHTML = v; // only ever used with constant icon markup
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const ICONS = {
  activity: '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
  shield: '<path d="M12 3l8 3v6c0 4.5-3.4 8.2-8 9-4.6-.8-8-4.5-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  alert: '<circle cx="12" cy="12" r="9"/><path d="M12 7v6M12 16.5v.5"/>',
  filter: '<path d="M4 5h16l-6 8v5l-4 2v-7z"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1-4 4.5-6 8-6s7 2 8 6"/><path d="M16 11l2 2 3-3"/>',
  chart: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M4 7l8 6 8-6"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  home: '<path d="M3 11l9-7 9 7"/><path d="M5 10v10h5v-6h4v6h5V10"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  logs: '<path d="M7 3h8l4 4v14H7z"/><path d="M15 3v4h4M10 12h6M10 15h6M10 18h4"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7.5v.5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  pause: '<path d="M8 5v14M16 5v14"/>',
  play: '<path d="M7 5l12 7-12 7z"/>',
  refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/>',
  pulse: '<circle cx="12" cy="12" r="3"/><path d="M5.6 5.6a9 9 0 0 0 0 12.8M18.4 5.6a9 9 0 0 1 0 12.8M8.5 8.5a5 5 0 0 0 0 7M15.5 8.5a5 5 0 0 1 0 7"/>',
  inbox: '<path d="M3 13h5l2 3h4l2-3h5"/><path d="M5 5h14l2 8v6H3v-6z"/>',
  send: '<path d="M21 3L10 14M21 3l-7 18-4-7-7-4z"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
  star: '<path d="M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z"/>',
  archive: '<rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v11h14V8M10 12h4"/>',
  draft: '<path d="M4 20h4L19 9l-4-4L4 16z"/>',
  spam: '<path d="M8 3h8l5 5v8l-5 5H8l-5-5V8z"/><path d="M12 8v5M12 16v.5"/>',
  clip: '<path d="M20 11l-8.5 8.5a5 5 0 0 1-7-7L13 4a3.5 3.5 0 0 1 5 5l-8.5 8.5a2 2 0 0 1-3-3L14 7"/>',
  external: '<path d="M14 4h6v6M20 4l-9 9M18 14v6H4V6h6"/>',
  "chevron-left": '<path d="M15 5l-7 7 7 7"/>',
  chevron: '<path d="M9 6l6 6-6 6"/>',
  chip: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
};
const icon = (name) => h("span", { html: `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ""}</svg>`, style: "display:inline-flex" });

// ---------- API ----------
async function api(method, url, body) {
  const res = await fetch(url, {
    method, credentials: "same-origin",
    headers: body !== undefined ? { "Content-Type": "application/json" } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401 && !url.startsWith("/api/login")) { showGate(); throw new Error("Sign in first"); }
  let data = null;
  try { data = await res.json(); } catch (_) { /* empty body */ }
  if (!res.ok) {
    const d = data && data.detail;
    const err = new Error((d && typeof d === "object" ? d.message : d) || `Something went wrong (${res.status})`);
    if (d && typeof d === "object" && d.job_id) err.jobId = d.job_id;
    throw err;
  }
  return data;
}
function toast(msg, isErr = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast" + (isErr ? " err" : ""); t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), isErr ? 6000 : 3000);
}
async function act(fn, okMsg) {
  try { const r = await fn(); if (okMsg) toast(okMsg); return r; }
  catch (e) { toast(e.message, true); throw e; }
}
function confirmBox(title, text, okLabel = "OK", danger = false) {
  return new Promise((resolve) => {
    const m = $("#modal"), box = $(".modal", m);
    const done = (v) => { m.hidden = true; resolve(v); };
    box.replaceChildren(h("h3", {}, title), h("p", {}, text),
      h("div", { class: "actions" },
        h("button", { class: "btn", onclick: () => done(false) }, "Cancel"),
        h("button", { class: "btn primary" + (danger ? " danger" : ""), onclick: () => done(true) }, okLabel)));
    m.hidden = false;
  });
}

// ---------- formatting ----------
const CATEGORY_LABEL = { ad: "Ad", code: "Code", receipt: "Receipt", shipping: "Shipping", bill: "Bill",
  security: "Security", personal: "Personal", other: "Other" };
const ACTION_LABEL = { quarantined: "Quarantined", would_quarantine: "Would quarantine", kept: "Kept",
  allowlisted: "Kept (allowlist)", contact: "Kept (someone you've emailed)", error: "Error, will retry",
  filed: "Filed", would_file: "Would file" };
const STATUS_LABEL = { quarantined: "In Quarantine", rescued: "Moved back to inbox", restored: "Moved back to inbox",
  trashed: "In Trash", filed: "Filed", moved: "Moved elsewhere" };
function when(iso) {
  if (!iso) return "";
  const d = new Date(iso), now = new Date();
  if (d.toDateString() === now.toDateString()) return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const days = (now - d) / 86400000;
  if (days < 6) return d.toLocaleDateString([], { weekday: "long" });
  return d.toLocaleDateString([], { month: "short", day: "numeric" });
}
const full = (iso) => iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "";
const pct = (c) => (c === null || c === undefined) ? "" : `${Math.round(c * 100)}%`;
function chip(cat, conf) {
  if (!cat) return null;
  return h("span", { class: `chip ${cat}` }, `${CATEGORY_LABEL[cat] || cat}${conf !== undefined && conf !== null ? " " + pct(conf) : ""}`);
}
function dotFor(r) {
  if (r.status === "quarantined" || r.action === "quarantined") return "q";
  if (r.action === "would_quarantine" || r.action === "would_file") return "w";
  if (r.filed) return "f";
  if (r.action === "error") return "e";
  return null;
}

// ---------- app state ----------
const S = { mail: null, folders: {}, open: {}, live: { seq: 0, scanId: 0, events: [], timer: null }, logs: { problems: false, auto: true, timer: null }, view: "home", qsub: "in", mailbox: "", q: "", rows: [], sel: null, status: null, offset: 0,
  rules: null, mailboxSel: null, allowSel: null };
const MESSAGE_VIEWS = { activity: "Activity", quarantine: "Quarantine", filtered: "Filtered", errors: "Errors" };

// ---------- gate: setup / sign in ----------
async function showGate() {
  $("#app").hidden = true;
  const gate = $("#gate"); gate.hidden = false;
  let s;
  try { s = await (await fetch("/api/session", { credentials: "same-origin" })).json(); }
  catch (_) { gate.replaceChildren(h("div", { class: "gate-card" }, h("h1", {}, "Can't reach Mail Cleaner"), h("p", {}, "Check that it's running on the server."))); return; }
  if (s.authenticated) { gate.hidden = true; return start(); }
  const card = h("div", { class: "gate-card" }, h("div", { class: "big-icon brand-icon" }));
  const err = h("div", { class: "err-text" });
  if (!s.password_set && !s.local) {
    card.append(h("h1", {}, "Finish setup on the server"),
      h("p", {}, "Open Mail Cleaner on the server itself (tray icon → Open dashboard) to choose a password. Then you can sign in from here."));
  } else if (!s.password_set) {
    const pw = h("input", { type: "password", placeholder: "At least 6 characters", autocomplete: "new-password", required: true });
    const pw2 = h("input", { type: "password", placeholder: "Type it again", autocomplete: "new-password", required: true });
    card.append(h("h1", {}, "Welcome to Mail Cleaner"),
      h("p", {}, "Choose a password for this dashboard. You'll use it to open Mail Cleaner from other computers on your network."),
      h("form", { onsubmit: async (e) => {
        e.preventDefault();
        if (pw.value !== pw2.value) { err.textContent = "The passwords don't match."; return; }
        try { await api("POST", "/api/setup/password", { password: pw.value }); gate.hidden = true; start(); }
        catch (x) { err.textContent = x.message; }
      } }, pw, pw2, err, h("button", { class: "btn primary", type: "submit" }, "Continue")));
  } else {
    const pw = h("input", { type: "password", placeholder: "Password", autocomplete: "current-password", required: true, autofocus: true });
    const rem = h("input", { type: "checkbox", checked: true });
    card.append(h("h1", {}, "Mail Cleaner"), h("p", {}, "Sign in to continue."),
      h("form", { onsubmit: async (e) => {
        e.preventDefault();
        try { await api("POST", "/api/login", { password: pw.value, remember: rem.checked }); gate.hidden = true; start(); }
        catch (x) { err.textContent = x.message; pw.select(); }
      } }, pw, h("label", { class: "check" }, rem, h("span", {}, "Keep me signed in on this device")), err,
        h("button", { class: "btn primary", type: "submit" }, "Sign in")));
  }
  gate.replaceChildren(card);
}

// ---------- toolbar + sidebar ----------
const STATE_TEXT = { running: "Running", paused: "Paused", cpu: "Running on CPU", error: "Needs attention" };
function renderToolbar() {
  const st = S.status; if (!st) return;
  const pill = $("#state-pill");
  let text = STATE_TEXT[st.state] || st.state;
  // 2.3: name the problem in the pill and send the click to Home, where the fix button is.
  const real = (st.problems || []).filter((p) => p.level === "problem");
  const alert = st.state === "error" && real.length;
  if (alert) text = real.length === 1 ? real[0].title : `${real.length} things need attention`;
  else if (st.busy) text += " · checking now";
  else if (st.next_check) {
    const mins = Math.max(0, Math.round((new Date(st.next_check) - new Date()) / 60000));
    text += ` · next check in ${mins} min`;
  }
  pill.className = `pill ${st.state}${st.busy ? " busy" : ""}`;
  pill.textContent = text;
  pill.style.cursor = "pointer";
  pill.title = alert ? "Open Home to see what's wrong and fix it" : "See what Mail Cleaner is doing";
  pill.onclick = () => go(alert ? "home" : "live");
  const pause = $("#btn-pause");
  pause.replaceChildren(icon(st.paused ? "play" : "pause"), h("span", { class: "lbl" }, st.paused ? "Resume" : "Pause"));
  pause.onclick = () => control(st.paused ? "resume" : "pause");
  const check = $("#btn-check");
  check.replaceChildren(icon("refresh"), h("span", { class: "lbl" }, "Check now"));
  check.disabled = st.paused;
  check.onclick = async () => { await control("check"); go("live"); };
  const gpu = $("#btn-gpu");
  gpu.replaceChildren(icon("chip"), h("span", { class: "lbl" }, st.use_gpu ? "GPU on" : "GPU off"));
  gpu.classList.toggle("on", st.use_gpu);
  gpu.title = st.use_gpu ? "The AI is using the GPU. Click to run on the CPU only." : "The AI is running on the CPU. Click to use the GPU.";
  gpu.onclick = () => control(st.use_gpu ? "gpu_off" : "gpu_on", st.use_gpu ? "AI switched to CPU only. GPU memory freed." : "AI will use the GPU again");
}
async function control(action, msg) {
  S.status = await act(() => api("POST", "/api/control", { action }), msg);
  renderToolbar(); renderSidebar();
}
function sideItem(view, ico, label, extra, opts = {}) {
  const sel = S.view === view && (opts.mailbox === undefined || S.mailboxSel === opts.mailbox);
  return h("button", { class: "side-item" + (sel ? " sel" : ""), title: label, onclick: () => go(view, opts) },
    icon(ico), h("span", { class: "lbl" }, label), extra || null);
}
const ROLE_ICON = { inbox: "inbox", quarantine: "shield", sent: "send", drafts: "draft", trash: "trash", spam: "spam",
  archive: "archive", starred: "star", important: "star", custom: "folder" };
function renderSidebar() {
  const st = S.status; if (!st) return;
  const c = st.counts || {};
  const nav = $("#sidebar");
  const live = sideItem("live", "pulse", "Live check", st.busy ? h("span", { class: "spin", title: "Checking now" }) : null);
  const home = sideItem("home", "home", "Home", st.problem_count ? h("span", { class: "badge warn", title: "Things that need your attention" }, String(st.problem_count)) : null);
  const items = [home, live, h("div", { class: "side-h" }, "Mail")];
  for (const m of st.mailboxes) {
    const open = !!S.open[m.name];
    const mode = !m.enabled ? ["off", "off"] : m.error ? ["err", "error"] : m.dry_run ? ["dry", "dry run"] : ["live", "live"];
    items.push(h("button", { class: "side-item box" + (open ? " open" : ""), title: m.name, onclick: () => toggleBox(m.name) },
      h("span", { class: "caret" }, icon("chevron")), icon("mail"), h("span", { class: "lbl" }, m.name),
      h("span", { class: `mode ${mode[0]}` }, mode[1])));
    if (open) {
      const folders = S.folders[m.name];
      if (!folders) items.push(h("div", { class: "side-sub muted" }, "Loading folders…"));
      else if (folders.error) items.push(h("div", { class: "side-sub bad" }, folders.error));
      else for (const f of folders) {
        const sel = S.view === "mail" && S.mail && S.mail.mailbox === m.name && S.mail.folder === f.id;
        items.push(h("button", { class: "side-item sub" + (sel ? " sel" : ""), title: f.name, onclick: () => openFolder(m.name, f) },
          icon(ROLE_ICON[f.role] || "folder"), h("span", { class: "lbl" }, f.name),
          f.unread ? h("span", { class: "count strong" }, String(f.unread)) : null));
      }
    }
  }
  items.push(h("div", { class: "side-h" }, "Mail Cleaner"),
    sideItem("activity", "activity", "Activity"),
    sideItem("quarantine", "shield", "Quarantine log", h("span", { class: "count" }, String((c.in_quarantine || 0) + (c.preview || 0) || ""))),
    sideItem("filtered", "folder", "Filtered"));
  if (c.error) items.push(sideItem("errors", "alert", "Errors", h("span", { class: "count" }, String(c.error))));
  items.push(h("div", { class: "side-h" }, "Organize"),
    sideItem("filters", "filter", "Filters", h("span", { class: "count" }, String(st.rules || ""))),
    sideItem("allowlist", "user", "Allowlist", st.unreviewed ? h("span", { class: "badge" }, String(st.unreviewed)) : null),
    sideItem("reports", "chart", "Reports"),
    h("div", { class: "side-h" }, "App"),
    sideItem("mailboxes", "mail", "Manage mailboxes"),
    sideItem("history", "clock", "Check history"),
    sideItem("logs", "logs", "Logs"),
    sideItem("settings", "gear", "Settings"));
  nav.replaceChildren(...items);
  renderTabbar();
}
// ---------- phone: bottom tabs, More sheet, back button (2.3) ----------
const PHONE = window.matchMedia("(max-width: 760px)");
function openFirstInbox() {
  const st = S.status || {}; const first = (st.mailboxes || []).find((m) => m.enabled);
  if (!first) return go("mailboxes");
  loadFolders(first.name).then((fs) => {
    const inbox = Array.isArray(fs) && fs.find((f) => f.role === "inbox");
    if (inbox) openFolder(first.name, inbox); else go("mailboxes");
  });
}
function renderTabbar() {
  const st = S.status; const bar = $("#tabbar"); if (!st || !bar) return;
  const c = st.counts || {};
  const more = document.body.classList.contains("more-open");
  const tab = (id, ico, label, onclick, active, badge) => h("button", { class: "tab" + (active ? " on" : ""), onclick, "aria-label": label },
    h("span", { class: "tab-ico" }, icon(ico), badge ? h("span", { class: "tab-badge" }, String(badge)) : null), h("span", {}, label));
  bar.replaceChildren(
    tab("home", "home", "Home", () => go("home"), !more && S.view === "home", st.problem_count),
    tab("mail", "mail", "Mail", () => { document.body.classList.remove("more-open"); openFirstInbox(); }, !more && S.view === "mail"),
    tab("quarantine", "shield", "Quarantine", () => go("quarantine"), !more && S.view === "quarantine", (c.in_quarantine || 0) + (c.preview || 0)),
    tab("live", "pulse", "Live", () => go("live"), !more && S.view === "live"),
    tab("more", "menu", "More", () => { document.body.classList.toggle("more-open"); renderTabbar(); },
      more || !["home", "mail", "quarantine", "live"].includes(S.view)));
}
// Folding or unfolding a foldable (or rotating a tablet) changes the layout: close the More sheet and redraw
// the current page so charts and panes are sized for the new screen.
const TOUCH_WIDE = window.matchMedia("(min-width: 761px) and (max-width: 1180px) and (pointer: coarse)");
let relayoutTimer;
function relayout() {
  clearTimeout(relayoutTimer);
  relayoutTimer = setTimeout(() => {
    document.body.classList.remove("more-open");
    if (!PHONE.matches) $(".panes").classList.remove("show-detail");
    if (S.status) { renderTabbar(); if (["home", "reports", "logs"].includes(S.view)) render(); }
  }, 150);
}
PHONE.addEventListener("change", relayout);
TOUCH_WIDE.addEventListener("change", relayout);
function backFromDetail() {
  $(".panes").classList.remove("show-detail");
  if (S.mail) S.mail.sel = null;
  S.sel = null;
}

async function loadFolders(name, force) {
  if (S.folders[name] && !force && !S.folders[name].error) return S.folders[name];
  try { S.folders[name] = (await api("GET", `/api/mail/${encodeURIComponent(name)}/folders`)).folders; }
  catch (e) { S.folders[name] = { error: e.message }; }
  renderSidebar(); return S.folders[name];
}
async function toggleBox(name) {
  S.open[name] = !S.open[name]; renderSidebar();
  if (S.open[name]) {
    const folders = await loadFolders(name);
    if (Array.isArray(folders) && S.view !== "mail") { const inbox = folders.find((f) => f.role === "inbox") || folders[0]; if (inbox) openFolder(name, inbox); }
  }
}
function openFolder(mailbox, f) {
  S.mail = { mailbox, folder: f.id, folderName: f.name, role: f.role, rows: [], sel: null, offset: 0, q: "", picked: new Set(), last: null };
  $("#search").value = "";
  go("mail");
}

// ---------- navigation ----------
function go(view, opts = {}) {
  if (view !== "live" && S.live.timer) { clearTimeout(S.live.timer); S.live.timer = null; }
  if (S.logs.timer) { clearTimeout(S.logs.timer); S.logs.timer = null; }
  S.view = view; S.sel = null; S.offset = 0;
  if (opts.mailbox !== undefined) S.mailboxSel = opts.mailbox;
  if (view !== "mailboxes") S.mailboxSel = null;
  $(".panes").classList.remove("show-detail");
  document.body.classList.remove("more-open");
  renderSidebar(); render();
}
function setWide(wide) { $(".panes").classList.toggle("wide", wide); }
function listHead(title, sub, extra) {
  return h("div", { class: "list-head" }, h("h1", {}, title), sub ? h("div", { class: "sub" }, sub) : null, extra || null);
}
function placeholder(text) { $("#detail-pane").replaceChildren(h("div", { class: "placeholder" }, text)); }
function showDetail(node) { $("#detail-pane").replaceChildren(node); $(".panes").classList.add("show-detail"); }

async function render() {
  const v = S.view;
  $("#search").parentElement.hidden = !(v in MESSAGE_VIEWS || v === "mail");
  if (v === "home") return renderHome();
  if (v === "live") return renderLive();
  if (v === "mail") return renderMail();
  if (v in MESSAGE_VIEWS) return renderMessages();
  if (v === "filters") return renderFilters();
  if (v === "allowlist") return renderAllowlist();
  if (v === "mailboxes") return renderMailboxes();
  if (v === "reports") return renderReports();
  if (v === "history") return renderHistory();
  if (v === "logs") return renderLogs();
  if (v === "settings") return renderSettings();
}

// ---------- message views ----------
async function renderMessages(append = false) {
  setWide(false);
  const view = S.view === "quarantine" && S.qsub === "preview" ? "preview" : S.view;
  const data = await act(() => api("GET", `/api/messages?view=${view}&q=${encodeURIComponent(S.q)}&offset=${S.offset}`));
  S.rows = append ? S.rows.concat(data.rows) : data.rows;
  const pane = $("#list-pane");
  let head;
  if (S.view === "quarantine") {
    const seg = h("div", { class: "seg" },
      h("button", { class: S.qsub === "in" ? "on" : "", onclick: () => { S.qsub = "in"; S.sel = null; renderMessages(); } }, "In Quarantine"),
      h("button", { class: S.qsub === "preview" ? "on" : "", onclick: () => { S.qsub = "preview"; S.sel = null; renderMessages(); } }, "Dry-run preview"));
    const tools = h("div", { class: "row-actions" });
    if (S.qsub === "in" && S.rows.length) tools.append(h("button", { class: "btn small", onclick: releaseAll }, "Release all"));
    if (S.qsub === "preview") {
      for (const m of (S.status.mailboxes || [])) {
        const n = S.rows.filter((r) => r.mailbox === m.name).length;
        if (n) tools.append(h("button", { class: "btn small", onclick: () => applyPreview(m.name, n) }, `Apply ${n} for ${m.name}`));
      }
    }
    const sub = S.qsub === "in"
      ? "Ads moved out of your inbox. They go to Trash after the retention period."
      : "What would happen if a mailbox in dry run were live. Nothing here has been moved.";
    head = listHead("Quarantine", sub, h("div", {}, seg, tools));
  } else if (S.view === "filtered") {
    head = listHead("Filtered", "Mail your filters filed into folders, or would in dry run.");
  } else if (S.view === "errors") {
    head = listHead("Errors", "Emails the AI couldn't check yet. They're retried automatically.");
  } else {
    head = listHead("Activity", "Every email Mail Cleaner has looked at, newest first.");
  }
  const list = h("div", { class: "list" });
  if (!S.rows.length) {
    const empty = { quarantine: S.qsub === "in" ? ["Quarantine is empty", "Ads will show up here once a mailbox is live."]
      : ["Nothing in the preview", "Mailboxes in dry run will show what they would move here."],
      filtered: ["Nothing filed yet", "Create a filter on the Filters page to sort mail into folders."],
      errors: ["No errors", "Everything has been checked."],
      activity: ["No mail checked yet", "The first check runs a minute after Mail Cleaner starts."] }[S.view];
    list.append(h("div", { class: "empty" }, h("b", {}, empty[0]), empty[1]));
  }
  for (const r of S.rows) list.append(messageRow(r));
  if (data.rows.length === 100) list.append(h("div", { class: "more" }, h("button", { class: "btn small", onclick: () => { S.offset += 100; renderMessages(true); } }, "Load more")));
  pane.replaceChildren(head, list);
  const keep = S.sel && S.rows.find((r) => r.id === S.sel);
  if (keep) showMessage(keep); else placeholder(S.rows.length ? "Select an email" : "");
}
function messageRow(r) {
  const d = dotFor(r);
  const el = h("div", { class: "row" + (r.id === S.sel ? " sel" : ""), onclick: () => { S.sel = r.id; document.querySelectorAll(".row.sel").forEach((x) => x.classList.remove("sel")); el.classList.add("sel"); showMessage(r); } },
    d ? h("span", { class: `dot ${d}` }) : null,
    h("div", { class: "row-top" }, h("span", { class: "who" }, r.sender_name || r.sender || "(unknown sender)"), h("span", { class: "time" }, when(r.received_at || r.created_at))),
    h("div", { class: "subj" }, r.subject || "(no subject)"),
    h("div", { class: "why" }, chip(r.category, r.confidence), ...(r.tags || []).map((t) => h("span", { class: "chip tag" }, t)),
      r.filed ? h("span", { class: "chip" }, `→ ${r.filed}`) : null, h("span", { class: "r" }, r.sentence || r.reason || ACTION_LABEL[r.action] || "")));
  return el;
}
function showMessage(r) {
  const rows = [
    ["From", `${r.sender_name ? r.sender_name + " · " : ""}${r.sender || ""}`],
    ["Mailbox", r.mailbox],
    ["Received", full(r.received_at)],
    ["AI verdict", r.category ? `${CATEGORY_LABEL[r.category] || r.category}, ${pct(r.confidence)} sure` : "Not checked yet"],
    ["Why", r.reason || "—"],
  ];
  if (r.tags && r.tags.length) rows.push(["Your types", r.tags.join(", ")]);
  rows.push(["What happened", ACTION_LABEL[r.action] || r.action]);
  if (r.filed) rows.push(["Folder", r.filed]);
  if (r.status) rows.push(["Now", STATUS_LABEL[r.status] || r.status]);
  if (r.trash_in_days !== undefined) rows.push(["Goes to Trash in", `${r.trash_in_days} day${r.trash_in_days === 1 ? "" : "s"}`]);
  const dl = h("dl", { class: "kv" }); for (const [k, v] of rows) dl.append(h("dt", {}, k), h("dd", {}, v));
  const acts = h("div", { class: "actions" });
  const btn = (label, action, cls, msg) => h("button", { class: "btn " + (cls || ""), onclick: async () => {
    const updated = await act(() => api("POST", `/api/messages/${r.id}/${action}`), msg);
    Object.assign(r, updated); refreshStatus(); renderMessages();
  } }, label);
  if (r.status === "quarantined") {
    acts.append(btn("Not junk, keep sender", "not-junk", "primary", "Moved back to your inbox. This sender is now allowlisted."),
      btn("Keep whole domain", "keep-domain", "", "Moved back. Everything from this domain is allowlisted."),
      btn("Trash now", "trash", "danger", "Moved to Trash"));
  } else if (!r.status && r.action === "would_quarantine") {
    acts.append(btn("The AI is wrong, keep sender", "not-junk", "primary", "Sender allowlisted"),
      btn("Move to Quarantine now", "quarantine", "", "Moved to Quarantine"));
  } else if (!r.status && ["kept", "allowlisted", "contact", "would_file"].includes(r.action)) {
    acts.append(btn("This is junk, quarantine it", "quarantine", "", "Moved to Quarantine"));
    if (r.action === "kept" && r.sender) acts.append(btn("Always keep this sender", "not-junk", "", "Sender allowlisted"));
  }
  showDetail(h("div", { class: "detail" }, h("h2", {}, r.subject || "(no subject)"),
    h("div", { class: "meta" }, h("b", {}, r.sender_name || r.sender || ""), r.sender_name ? ` <${r.sender}>` : ""),
    r.sentence ? verdictBanner(r) : null, h("div", { class: "card" }, dl), acts));
}
async function releaseAll() {
  if (!await confirmBox("Release all quarantined mail?", "Every email in Quarantine moves back to its inbox. Senders aren't added to the allowlist.", "Release all")) return;
  const r = await act(() => api("POST", "/api/quarantine/release-all", {}));
  toast(`${r.released} emails moved back to the inbox${r.failed ? `, ${r.failed} couldn't be moved` : ""}`);
  refreshStatus(); renderMessages();
}
async function applyPreview(mailbox, n) {
  if (!await confirmBox(`Apply ${n} moves in ${mailbox}?`, "Ads go to Quarantine and filtered mail goes to its folder, as listed. The mailbox itself stays in dry run.", "Apply")) return;
  const r = await act(() => api("POST", "/api/preview/apply", { mailbox }));
  toast(`${r.moved} emails moved`); refreshStatus(); renderMessages();
}

// ---------- filters ----------
const TIMING_LABEL = { now: "right away", read: "after I've read it", days: "after some days" };
const ACTION_NAMES = { move: "Move to folder", quarantine: "Quarantine", mark_read: "Mark as read", star: "Star / flag", notify: "Notify Discord" };
async function renderFilters(selectId) {
  setWide(false);
  const data = S.rules = await act(() => api("GET", "/api/rules"));
  const list = h("div", { class: "list" });
  for (const r of data.rules) {
    const el = h("div", { class: "row rule-row" + (r.enabled ? "" : " off") + (S.sel === r.id ? " sel" : ""), onclick: () => { S.sel = r.id; renderFilters(r.id); } },
      h("div", { class: "row-top" }, h("span", { class: "who" }, r.name), h("span", { class: "time" }, r.enabled ? "On" : "Off")),
      h("div", { class: "why" }, h("span", { class: "r" }, r.summary)));
    list.append(el);
  }
  let banner = null;
  try {
    const cur = await api("GET", "/api/jobs/current");
    if (["scanning", "applying", "ready"].includes(cur.state)) {
      const running = cur.state !== "ready";
      banner = h("div", { class: "note info job-banner" },
        running ? h("span", { class: "spin", style: "margin:0 8px 0 0;display:inline-block;vertical-align:-2px" }) : null,
        h("b", {}, `“${cur.rule_name}” preview: `), running ? cur.progress : `ready, ${cur.items.length} emails to review`,
        h("span", { class: "inline", style: "margin-left:auto" },
          h("button", { class: "btn small", onclick: () => showJob(cur.id) }, running ? "Show" : "Review"),
          h("button", { class: "btn small", onclick: async () => { await api("POST", `/api/jobs/${cur.id}/cancel`); toast("Preview stopped"); renderFilters(); } }, running ? "Stop" : "Discard")));
      if (running) setTimeout(() => { if (S.view === "filters" && !$(".job-progress")) renderFilters(S.sel); }, 4000);
    }
  } catch (_) { /* no preview yet */ }
  $("#list-pane").replaceChildren(...(banner ? [banner] : []), listHead("Filters", "Rules run top to bottom. The first one that moves an email wins.",
    h("div", { class: "row-actions" }, h("button", { class: "btn small primary", onclick: () => { S.sel = "new"; renderFilters("new"); } }, "New filter"),
      h("button", { class: "btn small", onclick: () => { S.sel = "types"; renderFilters("types"); } }, "Your email types"))), list);
  const id = selectId ?? S.sel;
  if (id === "new") return showDetail(ruleEditor(null));
  if (id === "types") return showDetail(typesEditor());
  const rule = data.rules.find((r) => r.id === id);
  if (rule) showDetail(ruleEditor(rule)); else placeholder("Select a filter, or create a new one");
}
function select(options, value, attrs = {}) {
  const s = h("select", attrs);
  for (const [v, label] of options) s.append(h("option", { value: v, selected: String(v) === String(value) }, label));
  return s;
}
function ruleEditor(rule) {
  const d = S.rules, isNew = !rule, builtin = rule && rule.builtin;
  rule = rule || { name: "", enabled: true, match: {}, timing: "now", days: 3, actions: [{ type: "move", folder: "" }] };
  const m = rule.match || {};
  const kindValue = m.tag ? "tag:" + m.tag : m.category ? "cat:" + m.category : m.sender ? "sender" : "cat:bill";
  const KIND = { ad: "an ad", code: "a one-time code", receipt: "a receipt", shipping: "a shipping update", bill: "a bill",
    security: "a security alert", personal: "a personal email", other: "something else useful" };
  const kindOpts = [...d.categories.map((c) => ["cat:" + c, KIND[c] || c]),
    ...Object.keys(d.custom_types).map((t) => ["tag:" + t, `about: ${t}`]), ["sender", "from a specific sender"]];
  const kind = select(kindOpts, kindValue, { disabled: builtin });
  const sender = h("input", { type: "text", value: m.sender || "", placeholder: "billing@power.com or power.com", disabled: builtin });
  const box = select([["", "any mailbox"], ...d.mailboxes.map((n) => [n, n])], m.mailbox || "", { disabled: builtin });
  const timing = select(Object.entries(TIMING_LABEL), rule.timing, { disabled: builtin });
  const days = h("input", { type: "number", min: 1, max: 365, value: rule.days || 3, style: "width:80px", disabled: builtin });
  const name = h("input", { type: "text", value: rule.name, placeholder: "Bills" });
  const moveAct = (rule.actions || []).find((a) => a.type === "move" || a.type === "quarantine");
  const dest = select([["move", "move it to a folder"], ["quarantine", "quarantine it"], ["", "leave it in the inbox"]], moveAct ? moveAct.type : "", { disabled: builtin });
  const folder = h("input", { type: "text", value: (moveAct && moveAct.folder) || "", placeholder: "Folder name, like Bills", disabled: builtin });
  const extras = {};
  const extraBox = h("div", { class: "inline", style: "gap:18px" });
  for (const t of ["mark_read", "star", "notify"]) {
    extras[t] = h("input", { type: "checkbox", checked: (rule.actions || []).some((a) => a.type === t), disabled: builtin });
    extraBox.append(h("label", { class: "check" }, extras[t], h("span", {}, ACTION_NAMES[t])));
  }
  const senderRow = h("div", { class: "srow" }, h("span", { class: "w" }, "from"), sender);
  const daysRow = h("span", { class: "inline", style: "flex:0 0 auto" }, days, "days");
  const folderRow = h("div", { style: "flex:1;min-width:160px" }, folder);
  const sync = () => {
    senderRow.hidden = kind.value !== "sender";
    daysRow.hidden = timing.value !== "days";
    folderRow.hidden = dest.value !== "move";
  };
  [kind, timing, dest].forEach((x) => x.addEventListener("change", sync)); sync();
  const save = async () => {
    const match = {};
    if (kind.value.startsWith("cat:")) match.category = kind.value.slice(4);
    else if (kind.value.startsWith("tag:")) match.tag = kind.value.slice(4);
    else match.sender = sender.value;
    if (box.value) match.mailbox = box.value;
    const actions = [];
    if (dest.value === "move") actions.push({ type: "move", folder: folder.value });
    if (dest.value === "quarantine") actions.push({ type: "quarantine" });
    for (const t of Object.keys(extras)) if (extras[t].checked) actions.push({ type: t });
    const payload = { id: rule.id, name: name.value, enabled: rule.enabled, match, timing: timing.value, days: Number(days.value), actions };
    const res = await act(() => api("POST", "/api/rules", payload), "Filter saved");
    const saved = isNew ? res.rules[res.rules.length - 1] : res.rules.find((r) => r.id === rule.id);
    S.sel = saved ? saved.id : null; S.justCreated = isNew ? S.sel : null; refreshStatus(); renderFilters(S.sel);
  };
  const enabled = h("input", { type: "checkbox", checked: rule.enabled });
  enabled.addEventListener("change", async () => {
    if (isNew) { rule.enabled = enabled.checked; return; }
    await act(() => api("POST", `/api/rules/${rule.id}/toggle`, { enabled: enabled.checked }), enabled.checked ? "Filter on" : "Filter off");
    renderFilters(rule.id);
  });
  const del = !isNew && !builtin ? h("button", { class: "btn danger", onclick: async () => {
    if (!await confirmBox("Delete this filter?", "Mail it already moved stays where it is.", "Delete", true)) return;
    await act(() => api("DELETE", `/api/rules/${rule.id}`), "Filter deleted"); S.sel = null; refreshStatus(); renderFilters();
  } }, "Delete") : null;
  const move = (dir) => async () => {
    const ids = d.rules.map((r) => r.id); const i = ids.indexOf(rule.id); const j = i + dir;
    if (j < 0 || j >= ids.length) return; [ids[i], ids[j]] = [ids[j], ids[i]];
    await act(() => api("POST", "/api/rules/reorder", { ids })); renderFilters(rule.id);
  };
  const offer = !isNew && S.justCreated === rule.id ? h("div", { class: "note info offer" },
    h("b", {}, "Filter saved. "), "It acts on new mail from now on. Want it to clean up emails already in your inbox too? ",
    h("button", { class: "btn small primary", onclick: () => { S.justCreated = null; startPreview(rule); } }, "Preview on my inbox")) : null;
  return h("div", { class: "detail" }, offer,
    h("div", { class: "inline", style: "justify-content:space-between" }, h("h2", {}, isNew ? "New filter" : rule.name),
      h("label", { class: "switch", title: "Filter on or off" }, enabled, h("span", {}))),
    builtin ? h("div", { class: "note info" }, "This is the built-in ad filter. It uses the confidence level in Settings. You can switch it off, but not change what it does.") : null,
    h("div", { class: "card form" },
      h("div", { class: "srow" }, h("span", { class: "w" }, "When"), h("div", { class: "inline" }, h("span", {}, "an email is"), kind, box)),
      senderRow,
      h("div", { class: "srow" }, h("span", { class: "w" }, "and"), h("div", { class: "inline" }, timing, daysRow)),
      h("div", { class: "srow" }, h("span", { class: "w" }, "then"), h("div", { class: "inline" }, dest, folderRow)),
      h("div", { class: "srow" }, h("span", { class: "w" }, "also"), extraBox),
      h("div", { class: "field" }, h("label", {}, "Name"), name)),
    h("div", { class: "actions" }, builtin ? null : h("button", { class: "btn primary", onclick: save }, isNew ? "Create filter" : "Save changes"),
      builtin && !isNew ? h("button", { class: "btn primary", onclick: save }, "Save name") : null,
      !isNew ? h("button", { class: "btn", title: "See which emails already in your inbox this filter would handle, then apply it", onclick: () => startPreview(rule) }, "Preview on my inbox") : null,
      !isNew ? h("button", { class: "btn", onclick: move(-1) }, "Move up") : null,
      !isNew ? h("button", { class: "btn", onclick: move(1) }, "Move down") : null, del),
    h("h3", {}, "Tips"),
    h("ul", { class: "steps" },
      h("li", {}, "\"After I've read it\" keeps the email in your inbox until you open it, then files it on the next check."),
      h("li", {}, "Mailboxes in dry run only show what a filter would do, under Filtered and Quarantine → Dry-run preview."),
      h("li", {}, "Allowlisted senders and people you've emailed are never quarantined, but other filters still apply to them."),
      h("li", {}, "Use \"Your email types\" to describe things in your own words, like \"about my rental property\".")));
}
function typesEditor() {
  const d = S.rules;
  const list = h("div", { class: "card" });
  const names = Object.keys(d.custom_types);
  if (!names.length) list.append(h("div", { class: "meta" }, "No types yet."));
  for (const n of names) {
    list.append(h("div", { class: "result" }, h("b", {}, n), h("span", { class: "meta", style: "flex:1" }, d.custom_types[n]),
      h("button", { class: "btn small danger", onclick: async () => { await act(() => api("DELETE", `/api/types/${encodeURIComponent(n)}`), "Type deleted"); renderFilters("types"); } }, "Delete")));
  }
  const name = h("input", { type: "text", placeholder: "rental" });
  const desc = h("textarea", { placeholder: "Emails about my rental property, tenants, repairs or rent payments" });
  return h("div", { class: "detail" }, h("h2", {}, "Your email types"),
    h("div", { class: "meta" }, "Describe a kind of email in your own words. The AI tags matching mail, and filters can use the tag."),
    list, h("h3", {}, "Add a type"),
    h("div", { class: "form" }, h("div", { class: "field" }, h("label", {}, "Short name"), name),
      h("div", { class: "field" }, h("label", {}, "Description"), desc, h("div", { class: "help" }, "Be specific. The AI reads this for every email.")),
      h("div", {}, h("button", { class: "btn primary", onclick: async () => {
        await act(() => api("POST", "/api/types", { name: name.value, description: desc.value }), "Type added"); renderFilters("types");
      } }, "Add type"))));
}

// ---------- apply a filter to existing mail ----------
async function startPreview(rule) {
  let job;
  try { job = await api("POST", `/api/rules/${rule.id}/preview`); }
  catch (e) {
    if (e.jobId) { toast(`${e.message} Showing it now.`); return showJob(e.jobId); }
    toast(e.message, true); return;
  }
  pollJob(job.id, rule);
}
async function showJob(jobId) {
  const data = S.rules || await api("GET", "/api/rules");
  let j; try { j = await api("GET", `/api/jobs/${jobId}`); } catch (e) { toast(e.message, true); return; }
  const rule = data.rules.find((r) => r.id === j.rule_id) || { id: j.rule_id, name: j.rule_name, timing: "now" };
  pollJob(jobId, rule);
}
function pollJob(id, rule) {
  const tick = async () => {
    if (S.view !== "filters") return;
    let j;
    try { j = await api("GET", `/api/jobs/${id}`); }
    catch (e) { showDetail(h("div", { class: "detail" }, h("div", { class: "note err" }, e.message))); return; }
    showDetail(jobPanel(j, rule));
    if (["scanning", "applying"].includes(j.state)) setTimeout(tick, 1000);
    else if (j.state === "done") { refreshStatus(); for (const name of Object.keys(S.open)) if (S.open[name]) loadFolders(name, true); }
  };
  tick();
}
function jobPanel(j, rule) {
  const back = h("button", { class: "btn", onclick: () => renderFilters(rule.id) }, "Back to filter");
  const parts = [h("h2", {}, `Apply “${j.rule_name}” to your inbox`)];
  if (j.state === "scanning" || j.state === "applying") {
    parts.push(h("div", { class: "card job-progress" }, h("span", { class: "spin", style: "margin:0 10px 0 0;display:inline-block;vertical-align:-2px" }), j.progress),
      h("div", { class: "actions" }, h("button", { class: "btn", onclick: async () => { await api("POST", `/api/jobs/${j.id}/cancel`); } }, "Stop")));
  } else if (j.state === "error") {
    parts.push(h("div", { class: "note err" }, j.error), h("div", { class: "actions" },
      h("button", { class: "btn primary", onclick: () => startPreview(rule) }, "Preview again"), back));
  } else if (j.state === "done" || j.state === "cancelled") {
    const r = j.result || {};
    parts.push(h("div", { class: "note info" }, j.progress));
    if (r.errors && r.errors.length) parts.push(h("ul", { class: "steps" }, ...r.errors.map((e) => h("li", {}, e))));
    parts.push(h("div", { class: "actions" }, back));
  } else if (j.state === "ready") {
    const n = j.items.length;
    parts.push(h("div", { class: "meta" }, n ? `${j.count_now} email${j.count_now === 1 ? "" : "s"} will be handled now` +
      (j.count_wait ? `, and ${j.count_wait} will wait until ${rule.timing === "read" ? "you read them" : "they're old enough"}` : "") + "."
      : "No emails in your inbox match this filter."));
    for (const note of j.notes) parts.push(h("div", { class: "note" }, note));
    parts.push(h("div", { class: "actions" },
      n ? h("button", { class: "btn primary", onclick: async () => {
        await act(() => api("POST", `/api/jobs/${j.id}/apply`)); pollJob(j.id, rule);
      } }, `Apply to ${n} email${n === 1 ? "" : "s"}`) : null, back));
    if (n) {
      const table = h("table", { class: "t" }, h("tr", {}, ...["From", "Subject", "Date", "What happens", "Mailbox"].map((x) => h("th", {}, x))));
      for (const it of j.items.slice(0, 400)) {
        table.append(h("tr", { class: it.when === "wait" ? "wait" : "" }, h("td", {}, it.sender_name || it.sender),
          h("td", {}, it.subject || "(no subject)"), h("td", { class: "nowrap" }, when(it.date)),
          h("td", {}, it.summary), h("td", { class: "muted" }, it.mailbox)));
      }
      parts.push(h("div", { class: "card", style: "overflow-x:auto" }, table));
      if (n > 400) parts.push(h("div", { class: "meta" }, `Showing the first 400 of ${n}. Apply handles all of them.`));
    }
  }
  return h("div", { class: "detail" }, ...parts);
}

// ---------- allowlist ----------
async function renderAllowlist() {
  setWide(false);
  const rows = await act(() => api("GET", "/api/allowlist"));
  const list = h("div", { class: "list" });
  const SOURCE = { rescue: "Added when you moved their email out of Quarantine", dashboard: "Added by you", manual: "Added by you" };
  if (!rows.length) list.append(h("div", { class: "empty" }, h("b", {}, "No senders yet"), "Senders you keep show up here."));
  for (const a of rows) {
    list.append(h("div", { class: "row" + (S.allowSel === a.id ? " sel" : ""), onclick: () => { S.allowSel = a.id; renderAllowlist(); } },
      !a.reviewed ? h("span", { class: "dot w" }) : null,
      h("div", { class: "row-top" }, h("span", { class: "who" }, a.pattern), h("span", { class: "time" }, a.kind === "domain" ? "Domain" : "Address")),
      h("div", { class: "why" }, h("span", { class: "r" }, !a.reviewed ? "Needs review · " + SOURCE[a.source] : SOURCE[a.source] || a.source))));
  }
  const input = h("input", { type: "text", placeholder: "news@store.com or store.com" });
  const add = h("form", { class: "inline", style: "margin-top:10px", onsubmit: async (e) => {
    e.preventDefault(); await act(() => api("POST", "/api/allowlist", { pattern: input.value }), "Added"); input.value = ""; refreshStatus(); renderAllowlist();
  } }, input, h("button", { class: "btn small primary", type: "submit" }, "Add"));
  $("#list-pane").replaceChildren(listHead("Allowlist", "Mail from these senders is never quarantined.", add), list);
  const a = rows.find((x) => x.id === S.allowSel);
  if (!a) return placeholder("Select a sender");
  showDetail(h("div", { class: "detail" }, h("h2", {}, a.pattern),
    h("div", { class: "card" }, h("dl", { class: "kv" }, h("dt", {}, "Type"), h("dd", {}, a.kind === "domain" ? `Everything from ${a.pattern} and its subdomains` : "This exact address"),
      h("dt", {}, "Added"), h("dd", {}, full(a.created_at)), h("dt", {}, "How"), h("dd", {}, SOURCE[a.source] || a.source))),
    !a.reviewed ? h("div", { class: "note" }, "You moved one of this sender's emails out of Quarantine, so it was kept automatically. Keep it, or remove it to let the AI judge their mail again.") : null,
    h("div", { class: "actions" },
      !a.reviewed ? h("button", { class: "btn primary", onclick: async () => { await act(() => api("POST", `/api/allowlist/${a.id}/review`), "Kept"); refreshStatus(); renderAllowlist(); } }, "Keep") : null,
      h("button", { class: "btn danger", onclick: async () => { await act(() => api("DELETE", `/api/allowlist/${a.id}`), "Removed"); S.allowSel = null; refreshStatus(); renderAllowlist(); } }, "Remove"))));
}

// ---------- mailboxes ----------
async function renderMailboxes() {
  setWide(false);
  const boxes = await act(() => api("GET", "/api/mailboxes"));
  const list = h("div", { class: "list" });
  for (const m of boxes) {
    const state = !m.enabled ? "Off" : m.error ? "Can't connect" : m.dry_run ? "Dry run" : "Live";
    list.append(h("div", { class: "row" + (S.mailboxSel === m.name ? " sel" : ""), onclick: () => { S.mailboxSel = m.name; renderSidebar(); renderMailboxes(); } },
      h("span", { class: "dot " + (m.error ? "q" : m.dry_run ? "w" : ""),
        title: m.error ? "Can't connect: open it to sign in again" : m.dry_run ? "Dry run: shows what it would do, moves nothing" : "" }),
      h("div", { class: "row-top" }, h("span", { class: "who" }, m.name), h("span", { class: "time" }, state)),
      h("div", { class: "subj" }, m.kind === "outlook" ? "Hotmail / Outlook.com" : "Gmail"),
      h("div", { class: "why" }, h("span", { class: "r" }, m.address || (m.kind === "outlook" ? "Microsoft account" : "")))));
  }
  list.append(h("div", { class: "more" }, h("button", { class: "btn small", onclick: () => { S.mailboxSel = "__add"; renderSidebar(); renderMailboxes(); } }, "Add mailbox")));
  // 2.3: say what the colored dots mean.
  const key = h("div", { class: "dot-key" }, h("span", {}, h("i", { class: "dot w" }), "Dry run: moves nothing yet"),
    h("span", {}, h("i", { class: "dot q" }), "Can't connect"), h("span", {}, "No dot: live"));
  $("#list-pane").replaceChildren(listHead("Manage mailboxes", "Connections, live or dry run, and sign-ins. New mailboxes start in dry run.", key), list);
  if (S.mailboxSel === "__add" || (!boxes.length)) return showDetail(addMailbox());
  const m = boxes.find((b) => b.name === S.mailboxSel);
  if (!m) return placeholder("Select a mailbox");
  showDetail(mailboxDetail(m));
}
function mailboxDetail(m) {
  const live = h("input", { type: "checkbox", checked: !m.dry_run });
  live.addEventListener("change", async () => {
    if (live.checked && !await confirmBox(`Make ${m.name} live?`, "Ads will really be moved to Quarantine and filters will really move mail. You can switch back any time.", "Go live")) { live.checked = false; return; }
    await act(() => api("PUT", `/api/mailboxes/${m.id}`, { dry_run: !live.checked }), live.checked ? `${m.name} is live` : `${m.name} is in dry run`);
    refreshStatus(); renderMailboxes();
  });
  const on = h("input", { type: "checkbox", checked: m.enabled });
  on.addEventListener("change", async () => { await act(() => api("PUT", `/api/mailboxes/${m.id}`, { enabled: on.checked }), on.checked ? "Checking resumed" : "Not checking this mailbox"); refreshStatus(); renderMailboxes(); });
  const last = m.last_run;
  const parts = [
    h("h2", {}, m.name), h("div", { class: "meta" }, m.kind === "outlook" ? "Hotmail / Outlook.com" : `Gmail · ${m.address}`),
    m.error ? h("div", { class: "note err" }, m.error) : null,
    h("div", { class: "group", style: "margin-top:16px" },
      h("div", { class: "setting" }, h("div", { class: "t" }, h("b", {}, "Live"), h("span", {}, "Off means dry run: it only shows what it would move.")), h("label", { class: "switch" }, live, h("span", {}))),
      h("div", { class: "setting" }, h("div", { class: "t" }, h("b", {}, "Check this mailbox"), h("span", {}, "Turn off to skip it without removing it.")), h("label", { class: "switch" }, on, h("span", {})))),
    last ? h("div", { class: "card" }, h("dl", { class: "kv" }, h("dt", {}, "Last check"), h("dd", {}, full(last.started_at)),
      h("dt", {}, "New emails"), h("dd", {}, String(last.seen)), h("dt", {}, "Ads caught"), h("dd", {}, String((last.quarantined || 0) + (last.would_quarantine || 0))),
      h("dt", {}, "Filed"), h("dd", {}, String((last.filed || 0) + (last.would_file || 0))))) : null,
  ];
  const actions = h("div", { class: "actions" },
    h("button", { class: "btn", onclick: async () => { const r = await act(() => api("POST", `/api/mailboxes/${m.id}/test`)); toast(`Connected. ${r.in_quarantine_folder} emails in its Quarantine folder.`); } }, "Test connection"));
  if (m.kind === "outlook") actions.append(h("button", { class: "btn primary", onclick: () => outlookSignin(m) }, m.signed_in ? "Sign in again" : "Sign in with Microsoft"));
  actions.append(h("button", { class: "btn danger", onclick: async () => {
    if (!await confirmBox(`Remove ${m.name}?`, "Mail Cleaner stops checking it and forgets its password or sign-in. Your mail and its Quarantine folder are untouched.", "Remove", true)) return;
    await act(() => api("DELETE", `/api/mailboxes/${m.id}`), "Mailbox removed"); S.mailboxSel = null; refreshStatus(); renderMailboxes();
  } }, "Remove"));
  parts.push(actions);
  if (m.kind === "gmail_imap") {
    const pw = h("input", { type: "password", placeholder: "New 16-character app password" });
    parts.push(h("h3", {}, "Change app password"), h("div", { class: "inline" }, pw, h("button", { class: "btn", onclick: async () => {
      await act(() => api("PUT", `/api/mailboxes/${m.id}`, { app_password: pw.value }), "App password updated"); pw.value = ""; refreshStatus(); renderMailboxes();
    } }, "Save")));
  }
  parts.push(h("div", { id: "signin-area" }));
  return h("div", { class: "detail" }, ...parts);
}
async function outlookSignin(m) {
  const area = $("#signin-area");
  const st = await act(() => api("POST", `/api/mailboxes/${m.id}/signin`));
  const status = h("div", { class: "meta" }, "Waiting for you to finish signing in…");
  area.replaceChildren(h("div", { class: "card" }, h("b", {}, "1. Open "), h("a", { href: st.url, target: "_blank", rel: "noopener" }, st.url),
    h("div", { style: "margin:12px 0" }, h("b", {}, "2. Enter this code:")), h("div", { class: "code-box" }, st.code),
    h("div", { style: "margin-top:12px" }, "3. Sign in with your Hotmail account and accept."), h("div", { style: "margin-top:12px" }, status)));
  const poll = async () => {
    try {
      const s = await api("GET", `/api/signin/${st.id}`);
      if (s.state === "done") { toast("Signed in to Microsoft"); refreshStatus(); return renderMailboxes(); }
      if (s.state === "error") { status.textContent = s.error; status.className = "bad"; return; }
      setTimeout(poll, 2500);
    } catch (e) { status.textContent = e.message; }
  };
  setTimeout(poll, 2500);
}
function addMailbox() {
  const kind = select([["gmail_imap", "Gmail"], ["outlook", "Hotmail / Outlook.com"]], "gmail_imap");
  const body = h("div", {});
  const draw = () => {
    if (kind.value === "gmail_imap") {
      const addr = h("input", { type: "text", placeholder: "you@gmail.com", autocomplete: "off" });
      const pw = h("input", { type: "password", placeholder: "abcd efgh ijkl mnop", autocomplete: "off" });
      body.replaceChildren(
        h("ol", { class: "steps" }, h("li", {}, "Turn on 2-Step Verification for your Google account."),
          h("li", {}, "Create an app password at ", h("a", { href: "https://myaccount.google.com/apppasswords", target: "_blank", rel: "noopener" }, "myaccount.google.com/apppasswords"), ".")),
        h("div", { class: "form", style: "margin-top:14px" }, h("div", { class: "field" }, h("label", {}, "Gmail address"), addr),
          h("div", { class: "field" }, h("label", {}, "App password"), pw, h("div", { class: "help" }, "Mail Cleaner tests it before saving. It's stored encrypted on the server.")),
          h("div", {}, h("button", { class: "btn primary", onclick: async (e) => {
            e.target.disabled = true; e.target.textContent = "Testing…";
            try {
              const r = await act(() => api("POST", "/api/mailboxes", { kind: "gmail_imap", address: addr.value, app_password: pw.value }), "Gmail added in dry run");
              S.mailboxSel = r.name; refreshStatus(); renderMailboxes();
            } catch (_) { e.target.disabled = false; e.target.textContent = "Test and add"; }
          } }, "Test and add"))));
    } else {
      const cid = h("input", { type: "text", placeholder: "1a2b3c4d-....", autocomplete: "off" });
      body.replaceChildren(
        h("ol", { class: "steps" }, h("li", {}, "In portal.azure.com, open App registrations → New registration. Choose Personal Microsoft accounts only."),
          h("li", {}, "Under Authentication → Settings, turn on Allow public client flows."),
          h("li", {}, "Under API permissions, add Microsoft Graph → Delegated → Mail.ReadWrite."),
          h("li", {}, "Copy the Application (client) ID from Overview.")),
        h("div", { class: "form", style: "margin-top:14px" }, h("div", { class: "field" }, h("label", {}, "Application (client) ID"), cid),
          h("div", {}, h("button", { class: "btn primary", onclick: async () => {
            const r = await act(() => api("POST", "/api/mailboxes", { kind: "outlook", client_id: cid.value }), "Hotmail added. Now sign in.");
            S.mailboxSel = r.name; await refreshStatus(); await renderMailboxes();
            const m = (await api("GET", "/api/mailboxes")).find((b) => b.name === r.name); if (m) outlookSignin(m);
          } }, "Add and sign in"))));
    }
  };
  kind.addEventListener("change", draw); draw();
  const first = S.status && S.status.setup_needed;
  return h("div", { class: "detail" }, h("h2", {}, first ? "Add your first mailbox" : "Add a mailbox"),
    h("div", { class: "meta" }, "New mailboxes start in dry run, so nothing moves until you say so."),
    h("div", { class: "field", style: "margin-top:16px" }, h("label", {}, "Type"), kind), h("div", { style: "margin-top:14px" }, body));
}

// ---------- reports ----------
async function renderReports() {
  setWide(true);
  const r = await act(() => api("GET", "/api/reports"));
  const sum = (stats, keys) => Object.values(stats.per_mailbox).reduce((t, c) => t + keys.reduce((a, k) => a + (c[k] || 0), 0), 0);
  const w = r.week, mo = r.month;
  const checked = (s) => Object.values(s.per_mailbox).reduce((t, c) => t + Object.entries(c).filter(([k]) => k !== "rescued").reduce((a, [, n]) => a + n, 0), 0);
  const stat = (n, label) => h("div", { class: "stat" }, h("b", {}, String(n)), h("span", {}, label));
  const table = h("table", { class: "t" }, h("tr", {}, h("th", {}, "When"), h("th", {}, "Mailbox"), h("th", {}, "Filter"), h("th", {}, "Action"), h("th", {}, "Email")));
  for (const f of r.filter_log) {
    table.append(h("tr", {}, h("td", {}, when(f.created_at)), h("td", {}, f.mailbox), h("td", {}, f.rule_name),
      h("td", {}, (f.dry ? "would " : "") + (f.action === "move" ? `file → ${f.detail}` : ACTION_NAMES[f.action] || f.action)),
      h("td", {}, `${f.sender} · ${f.subject}`)));
  }
  const top = h("ul", { class: "steps" }); for (const t of w.top_senders) top.append(h("li", {}, `${t.sender}: ${t.n}`));
  if (!w.top_senders.length) top.append(h("li", {}, "None this week"));
  $("#list-pane").replaceChildren(h("div", { class: "wide-page" },
    h("h2", {}, "Reports"), h("div", { class: "meta" }, r.last_report_at ? `Last weekly email: ${full(r.last_report_at)}` : "No weekly email sent yet."),
    r.report_unavailable ? h("div", { class: "note" }, r.report_unavailable) : null,
    h("div", { class: "group-h" }, "Last 7 days"),
    h("div", { class: "stats" }, stat(checked(w), "emails checked"), stat(sum(w, ["quarantined", "would_quarantine"]), "ads caught"),
      stat(sum(w, ["filed", "would_file"]), "filed by filters"), stat(sum(w, ["rescued"]), "rescued by you")),
    h("div", { class: "group-h" }, "Last 30 days"),
    h("div", { class: "stats" }, stat(checked(mo), "emails checked"), stat(sum(mo, ["quarantined", "would_quarantine"]), "ads caught"),
      stat(sum(mo, ["filed", "would_file"]), "filed by filters"), stat(sum(mo, ["rescued"]), "rescued by you")),
    h("div", { class: "group-h" }, "Top quarantined senders this week"), h("div", { class: "card" }, top),
    h("div", { class: "group-h" }, "Recent filter activity"), r.filter_log.length ? h("div", { class: "card" }, table) : h("div", { class: "card meta" }, "No filter activity yet.")));
}

// ---------- home ----------
// One screen that answers "is it working?": problems with a fix button, today's numbers, a 14-day chart,
// the health of the AI and each mailbox, and the latest emails it moved.
function greeting() {
  const hr = new Date().getHours();
  return hr < 12 ? "Good morning" : hr < 18 ? "Good afternoon" : "Good evening";
}
const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || one + "s")}`;
function ago(iso) {
  if (!iso) return "never";
  const mins = Math.round((Date.now() - new Date(iso)) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  if (mins < 1440) return plural(Math.round(mins / 60), "hour") + " ago";
  return when(iso);
}
async function fixProblem(p) {
  const f = p.fix || {};
  if (f.control) return control(f.control, "Checking resumed");
  if (f.recheck) { toast("Checking again…"); return renderHome(true); }
  go(f.view, f.mailbox ? { mailbox: f.mailbox } : {});
  if (f.anchor) setTimeout(() => { const el = document.getElementById(f.anchor); if (el) el.scrollIntoView({ block: "start" }); }, 600);
}
function problemCard(p) {
  return h("div", { class: `hp-card ${p.level}` },
    h("div", { class: "hp-ico" }, icon(p.level === "problem" ? "alert" : "info")),
    h("div", { class: "hp-body" }, h("b", {}, p.title), h("div", { class: "meta" }, p.detail)),
    p.fix ? h("button", { class: "btn" + (p.level === "problem" ? " primary" : ""), onclick: () => fixProblem(p) }, p.fix.label) : null);
}
function dayLabel(iso, short) {
  const d = new Date(iso + "T12:00:00");
  return short ? d.toLocaleDateString([], { weekday: "narrow" }) : d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
}
// Stacked bars: ads caught (blue) under filed by filters (orange), 2px gap between segments, rounded tops.
// Colors validated with the dataviz palette checker; orange is below 3:1 on light, so there's a legend,
// a hover tooltip with numbers, and a table view.
function activityChart(daily) {
  // Drawn at roughly its on-screen size so the 10px labels stay readable on a phone.
  const W = PHONE.matches ? 350 : 640, H = PHONE.matches ? 150 : 170, padL = 26, padB = 22, padT = 8;
  const max = Math.max(4, ...daily.map((d) => d.ads + d.filed));
  const step = Math.ceil(max / 4), top = step * 4;
  const plotW = W - padL, plotH = H - padB - padT;
  const bw = plotW / daily.length, barW = Math.min(26, bw * 0.62);
  const y = (v) => padT + plotH - (v / top) * plotH;
  const ns = "http://www.w3.org/2000/svg";
  const el = (tag, attrs, text) => { const e = document.createElementNS(ns, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); if (text !== undefined) e.textContent = text; return e; };
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "hp-chart", role: "img", "aria-label": "Ads caught and emails filed per day, last 14 days" });
  for (let i = 0; i <= 4; i++) {
    const v = step * i, yy = y(v);
    svg.append(el("line", { x1: padL, x2: W, y1: yy, y2: yy, class: i ? "grid" : "base" }));
    svg.append(el("text", { x: padL - 6, y: yy + 3.5, class: "axis", "text-anchor": "end" }, String(v)));
  }
  const tip = h("div", { class: "hp-tip", hidden: true });
  const bar = (x, y0, y1, cls, round) => {
    const hgt = y0 - y1; if (hgt <= 0) return null;
    const r = Math.min(4, hgt / 2, barW / 2);
    const d = round ? `M${x},${y0} V${y1 + r} Q${x},${y1} ${x + r},${y1} H${x + barW - r} Q${x + barW},${y1} ${x + barW},${y1 + r} V${y0} Z`
                    : `M${x},${y0} V${y1} H${x + barW} V${y0} Z`;
    return el("path", { d, class: cls });
  };
  daily.forEach((d, i) => {
    const x = padL + i * bw + (bw - barW) / 2, base = y(0);
    const yAds = y(d.ads), yAll = y(d.ads + d.filed);
    const g = el("g", { class: "hp-day" });
    if (d.ads) g.append(bar(x, base, yAds, "s-ads", !d.filed));
    if (d.filed) { const gapTop = d.ads ? yAds - 2 : base; const b = bar(x, gapTop, Math.min(yAll, gapTop - 1), "s-filed", true); if (b) g.append(b); }
    g.append(el("rect", { x: padL + i * bw, y: padT, width: bw, height: plotH + padB, class: "hit" }));
    const every = PHONE.matches ? 3 : 2;
    const show = i === daily.length - 1 || (daily.length - 1 - i) % every === 0;
    if (show) svg.append(el("text", { x: x + barW / 2, y: H - 6, class: "axis", "text-anchor": "middle" },
      i === daily.length - 1 ? "Today" : dayLabel(d.day, true)));
    g.addEventListener("mouseenter", () => {
      tip.replaceChildren(h("b", {}, i === daily.length - 1 ? "Today" : dayLabel(d.day)),
        h("div", {}, h("i", { class: "sw s-ads" }), `${plural(d.ads, "ad")} caught`),
        h("div", {}, h("i", { class: "sw s-filed" }), `${plural(d.filed, "email")} filed`),
        h("div", { class: "meta" }, `${plural(d.checked, "email")} checked`));
      tip.hidden = false;
      const left = ((padL + i * bw + bw / 2) / W) * 100;
      tip.style.left = `${left}%`; tip.classList.toggle("flip", left > 70);
    });
    g.addEventListener("mouseleave", () => { tip.hidden = true; });
    svg.append(g);
  });
  const table = h("table", { class: "t hp-table", hidden: true },
    h("tr", {}, h("th", {}, "Day"), h("th", {}, "Checked"), h("th", {}, "Ads caught"), h("th", {}, "Filed")),
    ...daily.slice().reverse().map((d) => h("tr", {}, h("td", {}, dayLabel(d.day)), h("td", {}, String(d.checked)), h("td", {}, String(d.ads)), h("td", {}, String(d.filed)))));
  const toggle = h("button", { class: "linkish", onclick: () => { table.hidden = !table.hidden; toggle.textContent = table.hidden ? "Show as table" : "Hide table"; } }, "Show as table");
  const legend = h("div", { class: "hp-legend" }, h("span", {}, h("i", { class: "sw s-ads" }), "Ads caught"),
    h("span", {}, h("i", { class: "sw s-filed" }), "Filed by your filters"), toggle);
  return h("div", {}, legend, h("div", { class: "hp-chart-wrap" }, svg, tip), table);
}
function healthRow(ok, title, detail, extra) {
  return h("div", { class: "hp-row" }, h("span", { class: "hp-dot " + (ok === true ? "ok" : ok === false ? "bad" : "off") }),
    h("div", { class: "hp-row-main" }, h("b", {}, title), h("div", { class: "meta" }, detail)), extra || null);
}
async function renderHome(recheck = false) {
  setWide(true);
  const data = await act(() => api("GET", "/api/home" + (recheck ? "?recheck=true" : "")));
  if (!data || S.view !== "home") return;
  S.status = data.status; renderToolbar(); renderSidebar();
  const st = data.status, probs = st.problems || [], real = probs.filter((p) => p.level === "problem");
  const t = data.today, w = data.week;
  const summary = real.length
    ? `${plural(real.length, "thing needs", "things need")} your attention.`
    : st.paused ? "Checking is paused." : (t.checked
      ? `All good. Today Mail Cleaner checked ${plural(t.checked, "email")} and caught ${plural(t.ads, "ad")}.`
      : "All good. No new mail checked yet today.");
  const stat = (n, label) => h("div", { class: "stat" }, h("b", {}, String(n)), h("span", {}, label));
  const ai = data.ai || {};
  const aiDetail = !ai.reachable ? "Ollama isn't answering" : !ai.model_ok ? `${ai.model} isn't downloaded`
    : `${ai.model || "Model"} · ${st.use_gpu ? "using the GPU" : "CPU only"}`;
  const boxes = st.mailboxes.map((m) => {
    const lr = m.last_run;
    const mode = m.dry_run ? "dry run" : "live";
    const detail = !m.enabled ? "Turned off" : m.error ? "Last check failed" :
      lr ? `${mode[0].toUpperCase() + mode.slice(1)} · checked ${ago(lr.finished_at || lr.started_at)}` : `${mode[0].toUpperCase() + mode.slice(1)} · not checked yet`;
    return healthRow(!m.enabled ? null : !m.error, m.name, detail,
      h("button", { class: "btn small", onclick: () => go("mailboxes", { mailbox: m.name }) }, "Manage"));
  });
  const recent = data.recent.length ? data.recent.map((r) => h("div", { class: "hp-recent", onclick: () => go(r.action.includes("quarantine") ? "quarantine" : "filtered") },
      h("div", { class: "hp-recent-top" }, h("b", {}, r.sender_name || r.sender), h("span", { class: "meta" }, when(r.created_at))),
      h("div", { class: "hp-subj" }, r.subject || "(no subject)"),
      h("div", { class: "meta" }, r.sentence)))
    : [h("div", { class: "meta", style: "padding:6px 0" }, "Nothing moved yet. Emails the AI moves will show up here.")];
  $("#list-pane").replaceChildren(h("div", { class: "wide-page home", style: "max-width:1000px" },
    h("h2", {}, greeting()),
    h("div", { class: "meta hp-summary" + (real.length ? " warn" : "") }, summary),
    probs.length ? h("div", { class: "hp-problems" }, ...probs.map(problemCard)) : null,
    h("div", { class: "stats" }, stat(t.checked, "checked today"), stat(t.ads, "ads caught today"),
      stat(w.ads, "ads caught this week"), stat(w.filed, "filed this week")),
    h("div", { class: "hp-grid" },
      h("section", { class: "card hp-span" }, h("h3", {}, "Last 14 days"), activityChart(data.daily)),
      h("section", { class: "card" }, h("h3", {}, "Health"),
        healthRow(!!ai.reachable && !!ai.model_ok, "AI (Ollama)", aiDetail,
          h("button", { class: "btn small", onclick: () => renderHome(true) }, "Check")),
        ...boxes,
        healthRow(!st.paused, "Schedule", st.paused ? "Paused" : st.busy ? "Checking now" :
          st.next_check ? `Next check in ${Math.max(0, Math.round((new Date(st.next_check) - new Date()) / 60000))} min` : "Waiting")),
      h("section", { class: "card" }, h("div", { class: "hp-head" }, h("h3", {}, "Recently moved"),
        h("button", { class: "linkish", onclick: () => go("activity") }, "See all")), ...recent))));
}

// ---------- check history ----------
async function renderHistory() {
  setWide(true);
  const runs = await act(() => api("GET", "/api/runs"));
  const table = h("table", { class: "t" }, h("tr", {}, ...["Started", "Mailbox", "New", "Ads", "Filed", "Kept", "Rescued", "Trashed", "Problem"].map((x) => h("th", {}, x))));
  for (const r of runs) {
    table.append(h("tr", {}, h("td", {}, full(r.started_at)), h("td", {}, r.mailbox), h("td", {}, String(r.seen)),
      h("td", {}, String((r.quarantined || 0) + (r.would_quarantine || 0))), h("td", {}, String((r.filed || 0) + (r.would_file || 0))),
      h("td", {}, String(r.kept)), h("td", {}, String(r.rescued)), h("td", {}, String(r.purged)),
      h("td", { class: r.error ? "bad" : "" }, r.error || (r.finished_at ? "" : "running…"))));
  }
  $("#list-pane").replaceChildren(h("div", { class: "wide-page", style: "max-width:1100px" }, h("h2", {}, "Check history"),
    h("div", { class: "meta" }, "Each row is one check of one mailbox."), h("div", { class: "card", style: "overflow-x:auto" }, table)));
}

// ---------- logs ----------
// Problems-only and auto-refresh stick for the session; the timer stops whenever another page opens (see go()).
const LEVEL_WORD = { WARNING: "Warning", ERROR: "Error", CRITICAL: "Error", INFO: "Info", DEBUG: "Debug" };
async function renderLogs() {
  setWide(true);
  const L = S.logs;
  const box = h("div", { class: "log-box", role: "log" });
  const info = h("div", { class: "meta" });
  const seg = h("div", { class: "seg" },
    h("button", { class: L.problems ? "" : "on", onclick: () => { L.problems = false; renderLogs(); } }, "Everything"),
    h("button", { class: L.problems ? "on" : "", onclick: () => { L.problems = true; renderLogs(); } }, "Problems only"));
  const auto = h("input", { type: "checkbox", checked: L.auto, onchange: (e) => { L.auto = e.target.checked; if (L.auto) load(); } });
  const tools = h("div", { class: "log-tools" }, seg,
    h("label", { class: "log-auto" }, auto, " Update live"),
    h("button", { class: "btn", onclick: () => load(true) }, "Refresh"),
    h("a", { class: "btn", href: "/api/logs/download", download: "mailcleaner.log" }, "Download full log"));
  $("#list-pane").replaceChildren(h("div", { class: "wide-page", style: "max-width:1100px" },
    h("h2", {}, "Logs"),
    h("div", { class: "meta" }, "Mail Cleaner's technical log, newest at the bottom. Warnings and errors are highlighted. ",
      "A warning about one email (like the AI timing out) only means that email was skipped and left where it was."),
    tools, info, box));

  let first = true;
  async function load(manual) {
    if (S.view !== "logs") return;
    if (L.timer) { clearTimeout(L.timer); L.timer = null; }
    try {
      const data = await api("GET", `/api/logs?lines=400&problems=${L.problems}`);
      if (S.view !== "logs") return;
      const nearBottom = first || box.scrollHeight - box.scrollTop - box.clientHeight < 40;
      if (!data.exists) {
        box.replaceChildren(h("div", { class: "log-empty" }, "No log yet. It starts the first time Mail Cleaner runs."));
      } else if (!data.entries.length) {
        box.replaceChildren(h("div", { class: "log-empty" }, L.problems ? "No warnings or errors in the recent log. 👍" : "The log is empty."));
      } else {
        box.replaceChildren(...data.entries.map((e) => h("div", { class: "log-line lv-" + e.level.toLowerCase() },
          h("span", { class: "log-time" }, e.time.slice(5)),
          h("span", { class: "log-lv" }, LEVEL_WORD[e.level] || e.level),
          h("span", { class: "log-src" }, e.source),
          h("span", { class: "log-msg" }, e.message))));
      }
      const kb = Math.round((data.size || 0) / 1024);
      info.textContent = data.exists ? `Showing the last ${data.entries.length} ${data.entries.length === 1 ? "entry" : "entries"} · file is ${kb} KB · ${data.path}` : "";
      if (nearBottom) box.scrollTop = box.scrollHeight;
      first = false;
      if (manual) toast("Log refreshed");
    } catch (err) {
      if (manual) toast(err.message, true);
    }
    if (L.auto && S.view === "logs") L.timer = setTimeout(load, 3000);
  }
  load();
}

// ---------- settings ----------
async function renderSettings() {
  setWide(true);
  const [s, ab, up] = await act(() => Promise.all([api("GET", "/api/settings"), api("GET", "/api/about"), api("GET", "/api/update")]));
  const save = async (patch, msg) => { await act(() => api("PUT", "/api/settings", patch), msg || "Saved"); refreshStatus(); };
  const sw = (key, checked, msg) => { const i = h("input", { type: "checkbox", checked }); i.addEventListener("change", () => save({ [key]: i.checked }, msg && msg(i.checked))); return h("label", { class: "switch" }, i, h("span", {})); };
  const setting = (title, help, control) => h("div", { class: "setting" }, h("div", { class: "t" }, h("b", {}, title), h("span", {}, help)), h("div", { class: "c" }, control));
  const num = (key, val, attrs) => { const i = h("input", { type: "number", value: val, ...attrs }); i.addEventListener("change", () => save({ [key]: i.value })); return i; };
  const models = s.models.length ? s.models : [s.model];
  const model = select(models.map((x) => [x, x]), s.model); model.addEventListener("change", () => save({ model: model.value }, "Model changed"));
  const day = select(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"].map((d, i) => [i, d]), s.report_day);
  day.addEventListener("change", () => save({ report_day: day.value }));
  const time = h("input", { type: "time", value: s.report_time }); time.addEventListener("change", () => save({ report_time: time.value }));
  const hook = h("input", { type: "url", placeholder: s.discord_set ? "Saved. Paste a new link to replace it." : "https://discord.com/api/webhooks/…" });
  const results = h("div", {});
  const cur = h("input", { type: "password", placeholder: "Current password" }), nw = h("input", { type: "password", placeholder: "New password" });
  $("#list-pane").replaceChildren(h("div", { class: "wide-page" }, h("h2", {}, "Settings"),
    h("div", { class: "group-h" }, "Running"),
    h("div", { class: "group" },
      setting("Pause checking", "Nothing is checked or moved while paused.", sw("paused", s.paused, (v) => v ? "Paused" : "Resumed")),
      setting("Start when I sign in", "Start Mail Cleaner automatically when you sign in to the server.", sw("start_at_login", s.start_at_login, (v) => v ? "Starts at sign-in" : "Won't start at sign-in")),
      setting("Check every", "Minutes between checks.", num("poll_minutes", s.poll_minutes, { min: 1, max: 1440 }))),
    h("div", { class: "group-h" }, "AI"),
    h("div", { class: "group" },
      setting("Use GPU", "Off runs the AI on the CPU only. Slower, but leaves the GPU free.", sw("use_gpu", s.use_gpu, (v) => v ? "Using the GPU" : "CPU only. GPU memory freed.")),
      setting("Free GPU memory after each check", "Unloads the model between checks. The next check takes a few seconds longer to start.", sw("unload_after_check", s.unload_after_check)),
      setting("Model", "Models you've downloaded with Ollama.", model),
      setting("Confidence needed to quarantine an ad", "Higher means fewer emails moved and fewer mistakes. Default 0.85.", num("threshold", s.threshold, { min: 0.5, max: 0.99, step: 0.01 })),
      setting("Check the AI", "Runs four sample emails through the model.", h("button", { class: "btn", onclick: async (e) => {
        e.target.disabled = true; e.target.textContent = "Checking…";
        try {
          const res = await act(() => api("POST", "/api/test/model"));
          results.replaceChildren(h("div", { class: "card" }, ...res.map((r) => h("div", { class: "result" }, h("span", { class: r.ok ? "ok" : "bad" }, r.ok ? "✓" : "✗"),
            h("b", {}, r.label), h("span", { class: "meta" }, `→ ${r.category || "no answer"} · ${r.seconds}s · ${r.reason}`)))));
        } finally { e.target.disabled = false; e.target.textContent = "Run check"; }
      } }, "Run check"))),
    results,
    h("div", { class: "group-h" }, "Quarantine"),
    h("div", { class: "group" }, setting("Keep in Quarantine for", "Days before quarantined mail moves to Trash. It stays recoverable there.", num("retention_days", s.retention_days, { min: 1, max: 365 }))),
    h("div", { class: "group-h" }, "Weekly report"),
    s.report_unavailable ? h("div", { class: "note" }, s.report_unavailable) : null,
    h("div", { class: "group" },
      setting("Email me a weekly report", "Sent to your own Gmail address.", sw("report_enabled", s.report_enabled)),
      setting("Day and time", "Server time. A missed report is sent at the next start.", h("span", { class: "inline" }, day, time)),
      setting("Send a test report", s.last_report_at ? `Last sent ${full(s.last_report_at)}` : "Sends this week's report now.", h("button", { class: "btn", onclick: () => act(() => api("POST", "/api/test/report"), "Report sent. Check your inbox.") }, "Send now"))),
    h("div", { class: "group-h" }, "Discord notifications"),
    h("div", { class: "group" },
      setting("Webhook link", "Discord channel → Edit channel → Integrations → Webhooks → Copy link. Filters with \"Notify Discord\" post here.", hook),
      setting("", "", h("span", { class: "inline" },
        h("button", { class: "btn", onclick: async () => { await save({ discord_webhook: hook.value }, hook.value ? "Webhook saved" : "Webhook removed"); hook.value = ""; renderSettings(); } }, hook.placeholder.startsWith("Saved") ? "Replace" : "Save"),
        s.discord_set ? h("button", { class: "btn", onclick: () => act(() => api("POST", "/api/test/discord"), "Test message sent") }, "Send test") : null,
        s.discord_set ? h("button", { class: "btn danger", onclick: async () => { await save({ discord_webhook: "" }, "Webhook removed"); renderSettings(); } }, "Remove") : null))),
    ...updateSettings(up, setting, sw),
    ...extraSettings(ab, setting),
    h("div", { class: "group-h" }, "Dashboard password"),
    h("div", { class: "group" }, h("div", { class: "setting" }, h("div", { class: "inline", style: "flex:1" }, cur, nw,
      h("button", { class: "btn", onclick: async () => { await act(() => api("POST", "/api/settings/password", { current: cur.value, new: nw.value }), "Password changed. Other browsers are signed out."); cur.value = nw.value = ""; } }, "Change")))),
    h("div", { class: "group" }, h("div", { class: "setting" }, h("div", { class: "t" }, h("b", {}, "Sign out"), h("span", {}, "Signs this browser out of the dashboard.")),
      h("button", { class: "btn", onclick: async () => { await api("POST", "/api/logout"); showGate(); } }, "Sign out")))));
}

// ---------- settings: updates (1.1) ----------
// Checks GitHub once a day (or on "Check now"). "Update now" downloads the new installer, checks it, and installs
// it in the background; Mail Cleaner restarts and this page reloads by itself.
function updateSettings(up, setting, sw) {
  const status = h("div", { class: "t" });
  const btns = h("div", { class: "c" });
  const notes = h("div", { class: "changes", hidden: true });
  const paint = (u) => {
    const busy = u.state && ["downloading", "installing"].includes(u.state.stage);
    const checked = u.checked_at ? `Checked ${ago(u.checked_at)}.` : "Not checked yet.";
    let title, line;
    if (busy) { title = u.state.stage === "installing" ? `Installing ${u.latest}` : `Downloading ${u.latest}`; line = u.state.message; }
    else if (u.available) { title = `Version ${u.latest} is available`; line = `You have ${u.current}. Your settings are kept when you update.`; }
    else if (u.error) { title = `Mail Cleaner ${u.current}`; line = u.error; }
    else { title = `Mail Cleaner ${u.current}`; line = `You're up to date. ${checked}`; }
    if (u.state && u.state.stage === "error") line = u.state.message;
    status.replaceChildren(h("b", {}, title), h("span", {}, line));
    const check = h("button", { class: "btn", disabled: busy, onclick: async (e) => {
      e.target.disabled = true; e.target.textContent = "Checking…";
      const r = await act(() => api("POST", "/api/update/check")); if (r) paint(r);
    } }, "Check now");
    const install = u.available ? h("button", { class: "btn primary", disabled: busy || !u.can_install,
      title: u.can_install ? "" : u.cannot_reason, onclick: () => startUpdate(u) }, busy ? "Updating…" : "Update now") : null;
    btns.replaceChildren(...[install, check].filter(Boolean));
    if (u.available && u.notes) {
      notes.replaceChildren(h("b", {}, `What's new in ${u.latest}`), h("pre", { class: "notes" }, u.notes.replace(/\*\*/g, "")));
      notes.hidden = false;
    } else notes.hidden = true;
    if (u.available && !u.can_install && u.cannot_reason) notes.prepend(h("div", { class: "note" }, u.cannot_reason));
    if (busy) setTimeout(async () => { try { const r = await api("GET", "/api/update"); paint(r); if (r.state.stage === "installing") waitForRestart(r.latest); } catch (_) { waitForRestart(u.latest); } }, 2000);
  };
  paint(up);
  return [h("div", { class: "group-h", id: "updates" }, "Updates"),
    h("div", { class: "group" }, h("div", { class: "setting" }, status, btns), notes,
      setting("Install updates automatically", "When a new version is out, install it between mail checks. Off: just let me know.",
        sw("auto_update", up.auto_update, (v) => v ? "Updates will install automatically" : "You'll be told about updates"))) ];
}
async function startUpdate(u) {
  if (!await confirmBox(`Update to ${u.latest}?`, "Mail Cleaner downloads the update, checks it, and installs it. It stops for about a minute and starts again by itself. Your settings, mailboxes and history are kept.", "Update now")) return;
  const r = await act(() => api("POST", "/api/update/install")); if (r) renderSettings();
}
// While the installer runs the dashboard goes away for a bit: show that, and reload once the new version answers.
function waitForRestart(version) {
  if (document.getElementById("update-overlay")) return;
  const msg = h("p", {}, "Mail Cleaner is installing the update and will be back in about a minute. This page reloads by itself.");
  document.body.append(h("div", { id: "update-overlay", class: "modal-backdrop" },
    h("div", { class: "modal" }, h("h3", {}, `Updating to ${version}…`), msg, h("div", { class: "spin big" }))));
  const started = Date.now();
  const poll = async () => {
    try {
      const r = await fetch("/api/session", { cache: "no-store" });
      const s = await r.json();
      if (s.version === version) { location.reload(); return; }
    } catch (_) { /* restarting */ }
    if (Date.now() - started > 8 * 60000) {
      msg.textContent = "This is taking longer than expected. Check the server, or reload this page in a minute.";
      return;
    }
    setTimeout(poll, 3000);
  };
  setTimeout(poll, 5000);
}

// ---------- settings: phone access, backup & restore, about (2.3) ----------
function extraSettings(ab, setting) {
  // Phone and other computers: the address to type (or scan) and whether Windows lets it through.
  const here = location.host;
  const urls = ab.lan_urls.length ? ab.lan_urls : [`${location.protocol}//${here}`];
  const url = urls[0];
  const fw = ab.firewall_open;
  const fwNote = !ab.allow_network
    ? h("div", { class: "note" }, "Only this computer can open the dashboard right now. To use it on your phone, run the Mail Cleaner installer again and tick ",
        h("b", {}, "Phone and other computers on my network"), ". Your settings are kept.")
    : fw === false
    ? h("div", { class: "note" }, "Windows Firewall is blocking other devices. Run the Mail Cleaner installer again and tick ",
        h("b", {}, "Phone and other computers"), ". Your settings are kept.")
    : null;
  const qr = h("img", { class: "qr", alt: `QR code for ${url}`, src: `/api/about/qr?url=${encodeURIComponent(url)}` });
  qr.onerror = () => qr.remove();
  const phone = h("div", { class: "group" },
    h("div", { class: "setting phone-access" },
      h("div", { class: "t" }, h("b", {}, "Open Mail Cleaner on your phone"),
        h("span", {}, "Connect your phone to the same Wi-Fi, then scan this code with the camera or type the address."),
        h("div", { class: "addr" }, ...urls.map((u) => h("code", {}, u))),
        h("span", {}, "On iPhone, tap Share, then ", h("strong", {}, "Add to Home Screen"), " so it opens like an app. ",
          "Sign in once inside that app (iPhone keeps it separate from Safari) and it stays signed in.")),
      h("div", { class: "c" }, qr)));
  // Backup & restore
  const file = h("input", { type: "file", accept: ".json,application/json", hidden: true });
  file.addEventListener("change", async () => {
    const f = file.files[0]; file.value = ""; if (!f) return;
    let data;
    try { data = JSON.parse(await f.text()); } catch (_) { return toast("That file isn't a Mail Cleaner backup.", true); }
    const p = await act(() => api("POST", "/api/backup/inspect", data)); if (!p) return;
    const parts = [`${plural(p.rules, "filter")} (these replace your current filters)`, plural(p.types, "email type"),
      `${plural(p.allow_new, "new allowlist entry", "new allowlist entries")}`, "your settings"];
    if (p.mailboxes_new.length) parts.push(`new mailbox${p.mailboxes_new.length > 1 ? "es" : ""}: ${p.mailboxes_new.join(", ")} (you'll need to sign in to ${p.mailboxes_new.length > 1 ? "them" : "it"})`);
    const from = p.exported_at ? ` from ${full(p.exported_at)}` : "";
    if (!await confirmBox(`Restore this backup${from}?`, `This brings in ${parts.join(", ")}. Your mailboxes, sign-ins and mail history stay as they are.`, "Restore")) return;
    await act(() => api("POST", "/api/backup/restore", data), "Backup restored");
    refreshStatus(); renderSettings();
  });
  const backupGroup = h("div", { class: "group" },
    setting("Save a backup", "Your filters, email types, allowlist, settings and mailbox list in one file. Passwords and sign-ins are never included.",
      h("a", { class: "btn", href: "/api/backup", download: "" }, "Download backup")),
    setting("Restore from a backup", "Shows what's in the file before anything changes.", h("span", {}, file,
      h("button", { class: "btn", onclick: () => file.click() }, "Choose file…"))));
  // About
  const notes = h("div", { class: "changes", hidden: true }, ...ab.changes.map((c) => h("div", {}, h("b", {}, c.version),
    h("ul", {}, ...c.items.map((i) => h("li", {}, i))))));
  const aboutGroup = h("div", { class: "group" },
    setting(`Mail Cleaner ${ab.version}`, "Private AI junk-mail cleaner. Runs on this server with Ollama; your mail never leaves it.",
      h("button", { class: "btn", onclick: (e) => { notes.hidden = !notes.hidden; e.target.textContent = notes.hidden ? "What's new" : "Hide"; } }, "What's new")),
    notes,
    setting("Data folder", "Settings, history and the encrypted password vault.", h("code", { class: "path" }, ab.data_dir)),
    setting("Logs folder", "Also on the Logs page.", h("code", { class: "path" }, ab.log_dir)));
  return [h("div", { class: "group-h" }, "Phone and other computers"), phone, fwNote,
    h("div", { class: "group-h" }, "Backup & restore"), backupGroup,
    h("div", { class: "group-h" }, "About"), aboutGroup];
}
// Shown once after an update (and never on a brand-new install).
async function maybeWhatsNew() {
  let ab; try { ab = await api("GET", "/api/about"); } catch (_) { return; }
  if (!ab.show_whats_new || !ab.whats_new.length) return;
  const m = $("#modal"), box = $(".modal", m);
  const done = () => { m.hidden = true; api("POST", "/api/about/seen").catch(() => {}); };
  box.replaceChildren(h("h3", {}, `What's new in Mail Cleaner ${ab.version}`),
    ...ab.whats_new.map((c) => h("div", { class: "changes" }, ab.whats_new.length > 1 ? h("b", {}, c.version) : null,
      h("ul", {}, ...c.items.map((i) => h("li", {}, i))))),
    h("div", { class: "actions" }, h("button", { class: "btn primary", onclick: done }, "Got it")));
  m.hidden = false;
}

// ---------- plain-English verdicts ----------
const OUTCOME = { quarantined: ["Quarantined", "q"], would_quarantine: ["Would quarantine", "w"], filed: ["Filed", "f"],
  would_file: ["Would file", "w"], waiting_read: ["Waiting until read", "p"], waiting_days: ["Waiting", "p"],
  kept: ["Kept", "k"], kept_allowlist: ["Kept: allowlist", "k"], kept_contact: ["Kept: you know them", "k"], error: ["Will retry", "e"] };
function verdictBanner(d) {
  const tone = d.action === "error" ? "e" : (d.status === "quarantined" || d.action === "quarantined") ? "q"
    : (d.action || "").startsWith("would") ? "w" : d.filed ? "f" : "k";
  return h("div", { class: `verdict v-${tone}` }, h("b", {}, "Mail Cleaner: "), d.sentence);
}

// ---------- live check ----------
async function renderLive() {
  setWide(true);
  if (S.live.timer) { clearTimeout(S.live.timer); S.live.timer = null; }
  const page = h("div", { class: "wide-page live-page" });
  $("#list-pane").replaceChildren(page);
  const draw = (data) => {
    const sc = data.scan, last = data.last_summary;
    const head = h("div", { class: "live-head" },
      h("div", {}, h("h2", {}, "Live check"),
        h("div", { class: "meta" }, sc.running ? `Checking ${sc.mailbox || "your mail"} now…`
          : last ? `Last check ${when(last.finished_at)}: ${last.sentence}` : "No check has run since Mail Cleaner started.")),
      h("button", { class: "btn primary", disabled: sc.running || S.status.paused, onclick: async () => { await control("check"); poll(true); } },
        sc.running ? "Checking…" : S.status.paused ? "Paused" : "Check now"));
    let t = sc.totals || {};
    if (sc.running) {  // count from the live lines so numbers move as emails are checked
      const key = { quarantined: "quarantined", would_quarantine: "would_quarantine", filed: "filed", would_file: "would_file",
        waiting_read: "waiting", waiting_days: "waiting", error: "errors" };
      t = { seen: 0 };
      for (const e of S.live.events) if (e.kind === "email") { t.seen++; const k = key[e.outcome]; if (k) t[k] = (t[k] || 0) + 1; }
    }
    const stats = h("div", { class: "stats" },
      ...[["seen", "new emails"], ["quarantined", "ads quarantined"], ["would_quarantine", "ads (dry run)"], ["filed", "filed"],
        ["would_file", "would file (dry run)"], ["waiting", "waiting until read"], ["errors", "to retry"]]
        .filter(([k]) => k === "seen" || t[k]).map(([k, label]) => h("div", { class: "stat" }, h("b", {}, String(t[k] || 0)), h("span", {}, label))));
    const feed = h("div", { class: "feed" });
    const evs = S.live.events;  // oldest first: reads top to bottom like a log
    if (!evs.length) feed.append(h("div", { class: "empty" }, h("b", {}, sc.running ? "Starting…" : "Nothing to show yet"),
      sc.running ? "Emails appear here as they're checked." : "Click Check now to watch Mail Cleaner work through your new mail."));
    for (const e of evs) feed.append(eventRow(e));
    if (sc.running && evs.length) feed.append(h("div", { class: "ev-note working" }, h("span", { class: "spin", style: "margin:0 8px 0 0;display:inline-block;vertical-align:-2px" }), "Checking the next email…"));
    page.replaceChildren(head, h("div", { class: "explain-card" },
      h("b", {}, "How to read this"), " Every new email gets one line: what the AI thinks it is, how sure it is, and what happens next. ",
      "Dry-run mailboxes only say what would happen."), stats, feed);
    if (sc.running) feed.lastElementChild && feed.lastElementChild.scrollIntoView({ block: "nearest" });
  };
  const poll = async (reset) => {
    try {
      const data = await api("GET", `/api/scan?after=${reset ? 0 : S.live.seq}`);
      if (reset || data.scan.id !== S.live.scanId) { S.live.events = []; S.live.scanId = data.scan.id; if (!reset) { S.live.seq = 0; return poll(true); } }
      S.live.events.push(...data.events);
      if (data.events.length) S.live.seq = data.events[data.events.length - 1].seq;
      if (S.view !== "live") return;
      draw(data);
      if (data.scan.running !== (S.status && S.status.busy)) refreshStatus();
      S.live.timer = setTimeout(() => poll(false), data.scan.running ? 1000 : 5000);
    } catch (_) { S.live.timer = setTimeout(() => poll(false), 5000); }
  };
  S.live.seq = 0; S.live.events = [];
  poll(true);
}
function eventRow(e) {
  if (e.kind === "email") {
    const [label, tone] = OUTCOME[e.outcome] || [e.outcome, "k"];
    return h("div", { class: "ev" },
      h("div", { class: "ev-top" }, h("span", { class: `oc oc-${tone}` }, label),
        h("span", { class: "who" }, e.sender_name || e.sender || ""), h("span", { class: "time" }, `${e.mailbox} · ${when(e.time)}`)),
      h("div", { class: "subj" }, e.subject || "(no subject)"),
      h("div", { class: "ev-why" }, e.sentence));
  }
  const cls = e.kind === "error" ? "ev-note bad" : e.kind === "scan_done" ? "ev-note done" : "ev-note";
  return h("div", { class: cls }, e.sentence || e.kind);
}

// ---------- mail viewer ----------
async function renderMail(append = false) {
  setWide(false);
  const M = S.mail; if (!M) return placeholder("Choose a folder");
  const box = encodeURIComponent(M.mailbox);
  const pane = $("#list-pane");
  if (!append) pane.replaceChildren(listHead(M.folderName, `${M.mailbox}${M.q ? ` · search: ${M.q}` : ""}`), h("div", { class: "list" }, h("div", { class: "empty" }, "Loading…")));
  let data;
  try { data = await api("GET", `/api/mail/${box}/messages?folder=${encodeURIComponent(M.folder)}&offset=${M.offset}&q=${encodeURIComponent(M.q || "")}`); }
  catch (e) { pane.replaceChildren(listHead(M.folderName, M.mailbox), h("div", { class: "empty" }, h("b", {}, "Couldn't load this folder"), e.message)); return; }
  M.rows = append ? M.rows.concat(data.messages) : data.messages;
  const folder = (S.folders[M.mailbox] || []).find ? (S.folders[M.mailbox] || []).find((f) => f.id === M.folder) : null;
  const sub = `${M.mailbox}${folder && folder.total !== null && folder.total !== undefined ? ` · ${folder.total} email${folder.total === 1 ? "" : "s"}` : ""}${folder && folder.unread ? `, ${folder.unread} unread` : ""}`;
  const list = h("div", { class: "list" });
  if (!M.rows.length) list.append(h("div", { class: "empty" }, h("b", {}, M.q ? "No matches" : "This folder is empty"), M.q ? "Try different words." : ""));
  M.rows.forEach((m, i) => list.append(mailRow(m, i)));
  if (data.has_more) list.append(h("div", { class: "more" }, h("button", { class: "btn small", onclick: () => { M.offset += 50; renderMail(true); } }, "Load more")));
  M.picked = new Set([...M.picked].filter((id) => M.rows.some((r) => r.id === id)));
  const all = h("input", { type: "checkbox", title: "Select all", checked: M.rows.length > 0 && M.picked.size === M.rows.length });
  all.addEventListener("change", () => { M.picked = all.checked ? new Set(M.rows.map((r) => r.id)) : new Set(); syncPicks(); });
  const head = listHead(M.folderName, sub + (M.q ? ` · search: ${M.q}` : ""),
    M.rows.length ? h("label", { class: "check select-all" }, all, h("span", {}, "Select all")) : null);
  pane.replaceChildren(head, list);
  list.classList.toggle("picking", M.picked.size > 0);
  if (M.picked.size) return showBulk();
  const keep = M.sel && M.rows.find((r) => r.id === M.sel);
  if (keep && M.noReopen) { M.noReopen = false; return; }
  if (keep) openMail(keep, false); else placeholder(M.rows.length ? "Select an email to read it" : "");
}
function pick(m, i, range) {
  const M = S.mail;
  if (range && M.last !== null) {
    const [a, b] = [Math.min(M.last, i), Math.max(M.last, i)];
    for (let k = a; k <= b; k++) M.picked.add(M.rows[k].id);
  } else if (M.picked.has(m.id)) M.picked.delete(m.id); else M.picked.add(m.id);
  M.last = i;
  syncPicks();
}
function syncPicks() {
  const M = S.mail;
  document.querySelectorAll(".mrow").forEach((el) => {
    const on = M.picked.has(el.dataset.id); el.classList.toggle("picked", on);
    const box = el.querySelector(".pick"); if (box) box.checked = on;
  });
  const list = $(".list-pane .list"); if (list) list.classList.toggle("picking", M.picked.size > 0);
  const all = $(".select-all input"); if (all) all.checked = M.rows.length > 0 && M.picked.size === M.rows.length;
  if (M.picked.size) showBulk(); else if (M.sel) { const r = M.rows.find((x) => x.id === M.sel); if (r) openMail(r, false); else placeholder("Select an email to read it"); }
  else placeholder("Select an email to read it");
}
function showBulk() {
  const M = S.mail, box = encodeURIComponent(M.mailbox);
  const items = M.rows.filter((r) => M.picked.has(r.id)).map((r) => ({ id: r.id, sender: r.sender, sender_name: r.sender_name, subject: r.subject }));
  const n = items.length;
  const run = async (action, extra = {}, verb = "done") => {
    const r = await act(() => api("POST", `/api/mail/${box}/bulk`, { items, action, from: M.folder, ...extra }));
    toast(`${r.done} ${verb}${r.failed ? `, ${r.failed} couldn't be changed` : ""}`, r.failed > 0);
    M.picked = new Set(); M.last = null; loadFolders(M.mailbox, true); refreshStatus(); renderMail();
  };
  const folders = Array.isArray(S.folders[M.mailbox]) ? S.folders[M.mailbox] : [];
  const move = select([["", "Move to…"], ...folders.filter((f) => f.id !== M.folder && !["drafts", "sent", "starred", "important"].includes(f.role)).map((f) => [f.id, f.name])], "");
  move.className = "move-select";
  move.addEventListener("change", () => { if (move.value) run("move", { to: move.value }, "moved"); });
  const inQ = M.role === "quarantine";
  showDetail(h("div", { class: "detail bulk" },
    h("h2", {}, `${n} email${n === 1 ? "" : "s"} selected`),
    h("div", { class: "meta" }, "Ctrl-click to add or remove one email, Shift-click to select a range."),
    h("div", { class: "actions" }, move,
      h("button", { class: "btn", onclick: () => run("read", {}, "marked read") }, "Mark read"),
      h("button", { class: "btn", onclick: () => run("unread", {}, "marked unread") }, "Mark unread"),
      h("button", { class: "btn", onclick: () => run("star", {}, "flagged") }, icon("star"), "Flag"),
      inQ ? h("button", { class: "btn primary", onclick: () => run("not-junk", {}, "moved back to your inbox, senders allowlisted") }, "Not junk")
          : M.role !== "trash" ? h("button", { class: "btn", onclick: () => run("quarantine", {}, "quarantined") }, icon("shield"), "Quarantine") : null,
      M.role !== "trash" ? h("button", { class: "btn danger", onclick: async () => {
        if (n >= 10 && !await confirmBox(`Delete ${n} emails?`, "They go to Trash, where you can still get them back.", "Delete", true)) return;
        run("trash", {}, "moved to Trash"); } }, icon("trash"), "Delete") : null,
      h("button", { class: "btn", onclick: () => { M.picked = new Set(); M.last = null; syncPicks(); } }, "Clear selection")),
    h("ul", { class: "steps" }, ...items.slice(0, 12).map((it) => h("li", {}, `${it.sender_name || it.sender}: ${it.subject || "(no subject)"}`)),
      n > 12 ? h("li", {}, `…and ${n - 12} more`) : null)));
}
function mailRow(m, i) {
  const M = S.mail;
  const box = h("input", { type: "checkbox", class: "pick", title: "Select", checked: M.picked.has(m.id) });
  box.addEventListener("click", (e) => { e.stopPropagation(); pick(m, i, e.shiftKey); });
  const el = h("div", { class: "row mrow" + (m.unread ? " unread" : "") + (M.sel === m.id ? " sel" : "") + (M.picked.has(m.id) ? " picked" : ""),
    "data-id": m.id, onclick: (e) => {
      if (e.ctrlKey || e.metaKey || e.shiftKey || M.picked.size) { e.preventDefault(); return pick(m, i, e.shiftKey); }
      M.last = i;
      document.querySelectorAll(".row.sel").forEach((x) => x.classList.remove("sel")); el.classList.add("sel"); openMail(m, true); } },
    box, m.unread ? h("span", { class: "unread-bar" }) : null,
    h("div", { class: "row-top" }, h("span", { class: "who" }, m.sender_name || m.sender || "(unknown)"),
      m.has_attachments ? h("span", { class: "time", title: "Has attachments" }, icon("clip")) : null,
      m.starred ? h("span", { class: "flag", title: "Starred" }, icon("star")) : null,
      h("span", { class: "time" }, when(m.date))),
    h("div", { class: "subj" }, m.subject || "(no subject)"),
    h("div", { class: "why" }, m.decision ? chip(m.decision.category, m.decision.confidence) : null,
      h("span", { class: "r" }, m.preview || (m.decision ? m.decision.sentence : ""))));
  return el;
}
let readTimer = null;
async function openMail(m, fresh, images = false) {
  const M = S.mail; M.sel = m.id;
  clearTimeout(readTimer);
  const box = encodeURIComponent(M.mailbox);
  showDetail(h("div", { class: "placeholder" }, "Opening…"));
  let msg;
  try { msg = await api("GET", `/api/mail/${box}/message?id=${encodeURIComponent(m.id)}&images=${images ? 1 : 0}`); }
  catch (e) { showDetail(h("div", { class: "detail" }, h("div", { class: "note err" }, e.message))); return; }
  if (M.sel !== m.id) return;
  const doAct = async (action, extra = {}, okMsg, removes = false) => {
    const r = await act(() => api("POST", `/api/mail/${box}/action`, { id: m.id, action, from: M.folder, sender: msg.sender,
      sender_name: msg.sender_name, subject: msg.subject, ...extra }), okMsg);
    loadFolders(M.mailbox, true); refreshStatus();
    if (removes) {
      const i = M.rows.findIndex((x) => x.id === m.id); M.rows.splice(i, 1);
      const next = M.rows[i] || M.rows[i - 1]; M.sel = next ? next.id : null;
      renderMail(); return;
    }
    Object.assign(m, action === "read" ? { unread: false } : action === "unread" ? { unread: true } : action === "star" ? { starred: true } : action === "unstar" ? { starred: false } : {});
    if (r && r.decision) m.decision = r.decision;
    M.noReopen = true; renderMail();
  };
  const folders = Array.isArray(S.folders[M.mailbox]) ? S.folders[M.mailbox] : [];
  const move = select([["", "Move to…"], ...folders.filter((f) => f.id !== M.folder && !["drafts", "sent", "starred", "important"].includes(f.role)).map((f) => [f.id, f.name])], "");
  move.className = "move-select";
  move.addEventListener("change", () => { if (!move.value) return; const f = folders.find((x) => x.id === move.value);
    doAct("move", { to: move.value }, `Moved to ${f ? f.name : move.value}`, true); });
  const inQ = M.role === "quarantine";
  const bar = h("div", { class: "mail-actions" }, move,
    h("button", { class: "btn small", onclick: () => doAct(m.unread || msg.unread ? "read" : "unread", {}, null) }, (m.unread ?? msg.unread) ? "Mark read" : "Mark unread"),
    h("button", { class: "btn small", onclick: () => doAct(m.starred ? "unstar" : "star", {}, null) }, icon("star"), m.starred ? "Unflag" : "Flag"),
    inQ ? h("button", { class: "btn small primary", onclick: () => doAct("not-junk", {}, "Back in your inbox. Sender allowlisted.", true) }, "Not junk")
        : M.role !== "trash" ? h("button", { class: "btn small", onclick: () => doAct("quarantine", {}, "Moved to Quarantine", true) }, icon("shield"), "Quarantine") : null,
    M.role !== "trash" ? h("button", { class: "btn small danger", onclick: () => doAct("trash", {}, "Moved to Trash", true) }, icon("trash"), "Delete") : null,
    msg.web_url ? h("a", { class: "btn small", href: msg.web_url, target: "_blank", rel: "noopener noreferrer" }, icon("external"), M.mailbox.includes("hot") || msg.web_url.includes("outlook") ? "Open in Outlook" : "Open in Gmail") : null);
  const frame = h("iframe", { class: "mail-frame", sandbox: "allow-popups allow-popups-to-escape-sandbox", referrerpolicy: "no-referrer", title: "Email content" });
  frame.srcdoc = msg.srcdoc;
  const atts = msg.attachments && msg.attachments.length ? h("div", { class: "atts" }, icon("clip"),
    ...msg.attachments.map((a) => h("span", { class: "att" }, `${a.name} (${Math.max(1, Math.round(a.size / 1024))} KB)`)),
    h("span", { class: "muted small" }, "Open in Gmail/Outlook to download")) : null;
  showDetail(h("div", { class: "reader" }, bar,
    h("div", { class: "reader-head" }, h("h2", {}, msg.subject || "(no subject)"),
      h("div", { class: "meta" }, h("b", {}, msg.sender_name || msg.sender), msg.sender_name ? ` <${msg.sender}>` : ""),
      h("div", { class: "meta small" }, `To: ${msg.to || "you"}${msg.cc ? ` · Cc: ${msg.cc}` : ""} · ${full(msg.date)}`),
      msg.decision ? verdictBanner(msg.decision) : h("div", { class: "verdict v-k" }, "Mail Cleaner hasn't checked this email. It only checks new mail in the inbox."),
      msg.remote_images && !msg.images ? h("div", { class: "images-bar" }, "Remote images are blocked so senders can't tell you opened this. ",
        h("button", { class: "btn small", onclick: () => openMail(m, false, true) }, "Load images")) : null,
      atts),
    frame));
  if (fresh && (m.unread)) readTimer = setTimeout(() => { if (S.mail && S.mail.sel === m.id) doAct("read"); }, 2000);
}

// ---------- status polling ----------
async function refreshStatus() {
  try {
    const prevBusy = S.status && S.status.busy;
    S.status = await api("GET", "/api/status");
    renderToolbar(); renderSidebar();
    if (prevBusy && !S.status.busy) {
      if ((S.view in MESSAGE_VIEWS) && !S.sel) renderMessages();
      for (const name of Object.keys(S.open)) if (S.open[name]) loadFolders(name, true);
    }
  } catch (_) { /* handled by api() */ }
}
let started = false;
async function start() {
  $("#app").hidden = false;
  await refreshStatus();
  if (!started) {
    started = true;
    const tick = async () => { await refreshStatus(); setTimeout(tick, S.status && S.status.busy ? 2000 : 8000); };
    setTimeout(tick, 8000);
    setInterval(renderToolbar, 30000);
    $("#m-back").replaceChildren(icon("chevron-left"), h("span", {}, "Back"));
    $("#m-back").onclick = backFromDetail;
    let t; $("#search").addEventListener("input", (e) => { clearTimeout(t); t = setTimeout(() => {
      if (S.view === "mail" && S.mail) { S.mail.q = e.target.value; S.mail.offset = 0; S.mail.sel = null; renderMail(); return; }
      S.q = e.target.value; S.offset = 0; S.sel = null; renderMessages(); }, 350); });
  }
  maybeWhatsNew();
  if (S.status.setup_needed) go("mailboxes", { mailbox: "__add" });
  else {
    const first = S.status.mailboxes.find((m) => m.enabled);
    // 2.3: open on Home; the first mailbox's folders stay expanded in the sidebar.
    if (first && !S.mail && !S.open[first.name]) { S.open[first.name] = true; loadFolders(first.name); }
    go(S.view);
  }
}
showGate();
