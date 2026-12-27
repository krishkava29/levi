"use strict";
/* Levi's web app. No framework and no build step.
   Every value goes in as text, never as HTML: names and headlines come from the open web. */

const $ = s => document.querySelector(s);
function el(tag, attrs, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k === "style") Object.assign(n.style, v);
    else if (k === "value") n.value = v;
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat(9)) if (c != null && c !== false && c !== "") n.append(c);
  if (attrs && "value" in attrs && attrs.value != null) n.value = attrs.value; // a select needs its options first
  return n;
}
const NS = "http://www.w3.org/2000/svg";
const ICONS = {home: "M2.5 7.2 8 2.6l5.5 4.6v6.3h-11z", targets: "M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11M8 6.2a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6", directory: "M3 13.5v-11h6.5v11M9.5 6.5H13v7M1.8 13.5h12.4M5.2 5.3h2M5.2 8h2M5.2 10.7h2",
  pipeline: "M2.5 2.8h2.8v10.4H2.5zM6.6 2.8h2.8v6.6H6.6zM10.7 2.8h2.8v8.4h-2.8z", activity: "M1.6 8.2h2.9l2-5 3 9.8 2-4.8h2.9", settings: "M2 4.7h6.4M12 4.7h2M2 11.3h2M7.600 11.3H14M10.2 3a1.7 1.7 0 1 0 0 3.4 1.7 1.7 0 0 0 0-3.4M5.800 9.600a1.7 1.7 0 1 0 0 3.4 1.7 1.7 0 0 0 0-3.4",
  calls: "M3.200 2.800h2.600l1.200 3-1.600 1.100a7.500 7.500 0 0 0 3.700 3.700l1.100-1.600 3 1.200v2.600a.900.900 0 0 1-1 .900A10.300 10.300 0 0 1 2.300 3.800a.900.900 0 0 1 .900-1", addons: "M8 14s4.600-4.200 4.600-7.400a4.600 4.600 0 0 0-9.200 0C3.400 9.800 8 14 8 14M8 5a1.600 1.600 0 1 0 0 3.200A1.600 1.600 0 0 0 8 5", outreach: "M2 3.800h12v8.400H2zM2.300 4.200 8 8.700l5.700-4.500",
  search: "M7 2.700a4.300 4.300 0 1 0 0 8.600 4.300 4.300 0 0 0 0-8.600M10.200 10.200l3.300 3.300", plus: "M8 3v10M3 8h10", close: "M4 4l8 8M12 4l-8 8", filter: "M2.500 4h11M4.500 8h7M6.500 12h3", down: "M8 2.500v8M4.700 7.300 8 10.600l3.300-3.300M3 13.500h10",
  view: "M4.200 2.500h7.600v11L8 10.700l-3.800 2.800z", tag: "M2.500 2.500h5.200l5.800 5.800-5.200 5.200-5.800-5.800zM5.300 5.300h.01", go: "M8 13V3M4 7l4-4 4 4", person: "M8 2.700a2.600 2.600 0 1 0 0 5.200 2.600 2.600 0 0 0 0-5.200M2.900 13.500c.5-2.500 2.500-3.900 5.100-3.900s4.600 1.400 5.100 3.900", more: "M3.500 8h.01M8 8h.01M12.500 8h.01", web: "M8 2.500a5.500 5.500 0 1 0 0 11 5.500 5.500 0 0 0 0-11M2.500 8h11M8 2.500c3.200 3.300 3.200 7.700 0 11-3.200-3.300-3.200-7.700 0-11", list: "M2.500 4h11M2.500 8h11M2.500 12h11"};
function icon(name) { const n = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path"); n.setAttribute("viewBox", "0 0 16 16"); n.setAttribute("class", "ic"); n.setAttribute("aria-hidden", "true"); p.setAttribute("d", ICONS[name]); n.append(p); return n; }
const face = name => el("span", {class: "face", "aria-hidden": "true", "data-hue": [...String(name)].reduce((a, c) => a + c.charCodeAt(0), 0) % 6}, (String(name).match(/[\p{L}\p{N}]/u) || ["?"])[0].toUpperCase());
const MAC = /Mac|iPhone|iPad/.test(navigator.platform), CMD = MAC ? "⌘K" : "Ctrl K";
const link = (t, u) => /^https?:\/\//i.test(u || "") ? el("a", {href: u, target: "_blank", rel: "noopener noreferrer"}, t) : t;
const usd = v => v == null ? "n/a" : v >= 1e9 ? "$" + (v / 1e9).toFixed(1) + "B" : v >= 1e6 ? "$" + (v / 1e6).toFixed(v >= 1e8 ? 0 : 1) + "M" : "$" + Math.round(v / 1e3) + "k";
const pct = v => v == null ? "n/a" : Math.round(v * 100) + "%";
const day = t => new Date(t * 1000).toLocaleDateString(undefined, {day: "numeric", month: "short", year: "numeric"});
const moment = t => new Date(t * 1000).toLocaleString(undefined, {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"});
const cap = s => s ? s[0].toUpperCase() + s.slice(1) : "";
const words = s => cap(String(s || "").replaceAll("-", " "));
const plural = (n, one, many) => n.toLocaleString() + " " + (n === 1 ? one : many || one + "s");
const place = c => [c.city, c.state].filter(Boolean).join(", ");

const PAGES = [["home", "Home"], ["directory", "Directory"], ["targets", "Targets"], ["calls", "Call list"], ["outreach", "Outreach"], ["pipeline", "Pipeline"], ["addons", "Add-ons"], ["activity", "Activity"]];
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const S = {me: null, page: "home", f: {}, board: null, open: null, tab: "overview", detail: null, picked: new Set(), views: [], people: [], jobs: null, showFilters: false, logs: new Set(), fresh: new Set(), marketF: {}};
const can = role => S.me.roles.indexOf(S.me.user.role) >= S.me.roles.indexOf(role);

/* ---------- talking to the server ---------- */
let sayTimer;
function say(text) { const s = $("#say"); s.textContent = text; s.hidden = false; clearTimeout(sayTimer); sayTimer = setTimeout(() => s.hidden = true, Math.max(3500, text.length * 70)); }
class SignedOut extends Error {}
let asking = 0;  // a thin line at the top moves while the server is thinking; quick answers never show it
const busy = n => { asking += n; document.documentElement.toggleAttribute("data-busy", asking > 0); };
async function api(path, body) {
  busy(1);
  const r = await fetch(path, body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {})
    .catch(() => { throw Error("Levi is not answering. Check your connection, or that `levi serve` is still running."); }).finally(() => busy(-1));
  const j = await r.json().catch(() => ({}));
  if (r.status === 401 && path !== "/api/login") throw new SignedOut(j.error);
  if (!r.ok) throw Object.assign(Error(j.error || "Something went wrong (" + r.status + ")"), {code: j.code, told: r.status < 500});
  return j;
}
const guard = f => async (...a) => {
  try { return await f(...a); } catch (e) { if (e instanceof SignedOut) signIn(e.message === "please sign in" ? "" : e.message); else { if (!e.told) console.error(e); say(e.message); } }
};
/* a button that cannot be pressed twice while it works */
const act = f => guard(async e => { const b = e.currentTarget; if (b.disabled) return; b.disabled = true; try { await f(e); } finally { b.disabled = false; } });
const submit = f => guard(async e => {
  e.preventDefault(); const form = e.currentTarget, b = form.querySelector("button.btn:not([type=button])"); if (b.disabled) return;
  b.disabled = true; try { await f(Object.fromEntries(new FormData(form)), form); } finally { b.disabled = false; }
});

/* ---------- the address bar is the state, so links can be shared ---------- */
function writeHash() {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(S.f)) if (v !== "" && v != null && v !== false && !(Array.isArray(v) && !v.length)) p.set(k, Array.isArray(v) ? v.join("|") : v === true ? 1 : v);
  if (S.open) p.set("company", S.open);
  const h = "#" + S.page + (p.size ? "?" + p : "");
  if (location.hash !== h) history.pushState(null, "", h);
}
function readHash() {
  const [page, q] = location.hash.slice(1).split("?"), p = Object.fromEntries(new URLSearchParams(q || ""));
  S.page = ["settings", ...PAGES.map(x => x[0])].includes(page) ? page : "home";
  S.open = +p.company || null; delete p.company;
  for (const k of ["status", "state", "thesis", "tag", "ownership"]) if (p[k]) p[k] = p[k].split("|");
  S.f = p;
}
const query = (extra = {}) => { const p = new URLSearchParams(); for (const [k, v] of Object.entries({...S.f, ...extra})) if (v !== "" && v != null && v !== false) p.set(k, Array.isArray(v) ? v.join("|") : v === true ? 1 : v); return p.toString(); };
const go = guard(async (page, f) => { S.page = page; if (f) S.f = f; S.open = null; S.picked.clear(); writeHash(); mark(); await load(); $("#list").scrollTop = 0; });
const refine = guard(async change => { S.f = {...S.f, page: null, ...change}; writeHash(); await load(); });

/* ---------- small pieces ---------- */
const bar = v => el("div", {class: "bar"}, el("i", {style: {width: Math.max(0, Math.min(100, v || 0)) + "%"}}));
const field = (label, input) => el("label", {class: "field"}, label, input);
const option = (value, text, selected) => el("option", {value, selected}, text ?? cap(value));
const flags = r => [S.fresh.has(r.id) && el("span", {class: "tag new"}, "New here"), r.warning && (r.maybe_sold && r.sale_url ? el("a", {class: "flag", href: r.sale_url, target: "_blank", rel: "noopener noreferrer", title: "A page links this name to " + r.sale_buyer + ". Look before you call."}, r.warning) : el("span", {class: "flag", title: r.warning === "Look first" ? r.look + "." : null}, r.warning)), r.owned && el("span", {class: "tag"}, "We own it"), r.no_contact && el("span", {class: "flag"}, "Do not contact"), r.in_crm && el("span", {class: "flag"}, "In CRM: " + r.in_crm), (r.tags || []).map(t => el("span", {class: "tag"}, t))];
function statusPick(id, current, name) {
  return el("span", {class: "status", "data-s": current, onclick: e => e.stopPropagation()}, el("select", {"aria-label": "Status of " + name, disabled: !can("analyst"), onclick: e => e.stopPropagation(), value: current,
    onchange: guard(async e => { const to = e.target.value; e.target.value = current; await moveTo([id], to, name); })}, S.me.statuses.map(s => option(s))));
}
/* every change of status goes through here: passing asks why, because that is what Levi learns from */
async function moveTo(ids, status, name) {
  const go = async more => { await api("/api/bulk", {ids, status, ...more}); say(`${name} ${ids.length === 1 ? "is" : "are"} now ${status}`); S.picked.clear(); await load(); };
  if (status !== "passed") return go({});
  const d = dialog("Pass on " + name + "?", "Say why and Levi learns what suits you. You can also leave it empty.", el("form", {onsubmit: submit(async (v, form) => { await go({reasons: [...form.querySelectorAll("[name=why]:checked")].map(x => x.value), note: v.note}); d.close(); })},
    el("div", {class: "why"}, Object.entries(S.me.pass_reasons).map(([k, t]) => el("label", {class: "chip"}, el("input", {type: "checkbox", name: "why", value: k}), t))), field("Note, if you like", el("input", {name: "note", maxlength: 500})), buttons("Pass")));
}
function dialog(title, intro, ...content) {
  const d = el("dialog", {"aria-label": title, onclose: () => d.remove(), onclick: e => { if (e.target === d) d.close(); }}, el("h2", {}, title), intro && el("p", {class: "soft"}, intro), content);
  document.body.append(d); d.showModal(); return d;
}
const closing = e => e.target.closest("dialog").close();
const buttons = (label, cls) => el("div", {class: "end"}, el("button", {type: "button", class: "btn quiet", onclick: closing}, "Cancel"), el("button", {class: "btn " + (cls || "")}, label));
function confirmBox(title, text, label, f) {
  const d = dialog(title, text, el("form", {onsubmit: submit(async () => { await f(); d.close(); })}, buttons(label, "danger")));
}
function secretBox(title, text, secret) {
  dialog(title, text, el("p", {class: "secret", style: {margin: "14px 0"}}, secret), el("div", {class: "end"},
    el("button", {class: "btn quiet", onclick: act(async () => { await navigator.clipboard.writeText(secret); say("Copied"); })}, "Copy"), el("button", {class: "btn", onclick: closing}, "Done")));
}
function menu(label, items, cls = "btn quiet") {
  const box = el("div", {hidden: true}, items), b = el("button", {class: cls, "aria-haspopup": "true", "aria-expanded": "false", "aria-label": cls.includes("icon") ? "More" : null}, label), m = el("div", {class: "menu"}, b, box);
  const set = open => { box.hidden = !open; b.setAttribute("aria-expanded", String(open)); };
  b.addEventListener("click", () => set(box.hidden));
  m.addEventListener("keydown", e => { if (e.key === "Escape" && !box.hidden) { e.stopPropagation(); set(false); b.focus(); } });
  document.addEventListener("click", e => { if (!m.contains(e.target) || box.contains(e.target)) set(false); });
  return m;
}
const thesisInput = (value, required) => [el("input", {name: "thesis", list: "theses", value, required, maxlength: 200, placeholder: "e.g. independent veterinary clinics in Texas", autocomplete: "off"}),
  el("datalist", {id: "theses"}, [...new Set([...S.me.theses, ...(S.board?.facets.thesis || []).map(t => t.value)])].map(t => el("option", {value: t})))];

/* ---------- signing in ---------- */
async function signIn(message) {
  document.querySelectorAll("dialog").forEach(d => d.close()); S.me = null;
  const how = await fetch("/api/signin").then(r => r.json()).catch(() => ({password: true}));
  const back = new URLSearchParams(location.search).get("signin"); if (back) history.replaceState(null, "", "/" + location.hash);
  const single = how.sso && el("a", {class: "btn", href: "/sso/start", onclick: () => { if (location.pathname === CONNECT) sessionStorage.setItem("connect", location.search); }}, "Sign in with your work account");
  const came = back && el("p", {class: "bad", role: "alert", style: {margin: "0 0 14px"}}, back === "unknown" ? "Your work account is fine, but nobody has added it here. Ask an admin." : "That did not work. Try again, or ask whoever runs Levi to look at its log.");
  if (!message && !how.password) return $("#app").replaceChildren(el("main", {class: "signin"}, el("img", {src: "/icon.svg", alt: "", width: 36, height: 36}), el("h1", {}, "Levi"), came, single));
  $("#app").replaceChildren(el("main", {class: "signin"}, el("img", {src: "/icon.svg", alt: "", width: 36, height: 36}), el("h1", {}, "Levi"), came,
    message ? el("p", {class: "notice"}, message) : el("form", {onsubmit: submit(async (v, form) => {
      const note = form.querySelector("[role=alert]"); note.textContent = "";
      try { S.me = await api("/api/login", v); } catch (e) { if (e.code) { form.querySelector("[data-code]").hidden = false; note.textContent = e.message; form.code.value = ""; form.code.focus(); return; } note.textContent = e.message; form.password.value = ""; form.password.focus(); return; }
      await start();
    })}, field("Email", el("input", {name: "email", type: "email", required: true, autocomplete: "username", autofocus: true})),
      field("Password", el("input", {name: "password", type: "password", required: true, autocomplete: "current-password"})),
      el("div", {"data-code": true, hidden: true}, field("Code from your app, or a recovery code", el("input", {name: "code", inputmode: "numeric", autocomplete: "one-time-code"}))),
      el("p", {class: "bad", role: "alert"}), el("button", {class: how.sso ? "btn quiet" : "btn"}, "Sign in"), single, el("p", {class: "soft"}, "Forgot it? An admin can reset it for you."))));
  $("input")?.focus();
}
const passwordForm = done => el("form", {onsubmit: submit(async (v, form) => {
  if (v.new !== v.again) throw Error("The two new passwords are different");
  await api("/api/password", {old: v.old, new: v.new}); form.reset(); say("Password changed"); done?.();
})}, field("Current password", el("input", {name: "old", type: "password", required: true, autocomplete: "current-password"})),
  field("New password, at least 12 characters", el("input", {name: "new", type: "password", required: true, minlength: 12, autocomplete: "new-password"})),
  field("New password again", el("input", {name: "again", type: "password", required: true, autocomplete: "new-password"})), el("div", {}, el("button", {class: "btn"}, "Change password")));
function firstPassword() {
  $("#app").replaceChildren(el("main", {class: "signin"}, el("img", {src: "/icon.svg", alt: "", width: 36, height: 36}), el("h1", {}, "Levi"), el("p", {style: {marginBottom: "16px"}}, "Welcome, " + S.me.user.name + ". Choose your own password to finish setting up."),
    passwordForm(guard(async () => { S.me = await api("/api/me"); await start(); }))));
}

/* ---------- two-factor ---------- */
async function twoFactorForm(done) {
  const k = await api("/api/2fa/start", {});
  return el("form", {onsubmit: submit(async v => { const r = await api("/api/2fa/on", {secret: k.secret, code: v.code}); $("#say").hidden = true; done(r.codes); })},
    el("p", {}, "1. In your authenticator app, add an account by key and type this in. On this phone, ", el("a", {href: k.link}, "open the app directly"), "."), el("p", {class: "secret"}, k.secret.match(/.{4}/g).join(" ")),
    field("2. The six digits it shows now", el("input", {name: "code", required: true, inputmode: "numeric", autocomplete: "one-time-code"})), el("div", {}, el("button", {class: "btn"}, "Turn on")));
}
const recovery = (codes, done) => dialog("Keep these recovery codes", "Each signs you in once if you lose your phone. They are shown only now. Store them away from the phone.", el("pre", {class: "secret", style: {margin: "14px 0"}}, codes.join("\n")), el("div", {class: "end"}, el("button", {class: "btn", onclick: guard(async e => { closing(e); await done(); })}, "I have saved them")));
async function firstTwoFactor() {
  const form = await twoFactorForm(codes => recovery(codes, async () => { S.me = await api("/api/me"); await start(); }));
  $("#app").replaceChildren(el("main", {class: "signin"}, el("img", {src: "/icon.svg", alt: "", width: 36, height: 36}), el("h1", {}, "Levi"), el("p", {style: {marginBottom: "16px"}}, "Your team requires a second step at sign-in."), form));
}

/* ---------- letting an AI assistant in ---------- */
const CONNECT = "/oauth/authorize";
async function connectPage() {
  const q = Object.fromEntries(new URLSearchParams(location.search)), page = (...x) => $("#app").replaceChildren(el("main", {class: "signin"}, el("img", {src: "/icon.svg", alt: "", width: 36, height: 36}), x));
  let a; try { a = await api("/api/oauth/ask?" + new URLSearchParams(q)); }
  catch (e) { if (e instanceof SignedOut) throw e; return page(el("h1", {}, "This does not look right"), el("p", {class: "notice", role: "alert"}, cap(e.message) + "."), el("a", {href: "/"}, "Go to Levi")); }
  const answer = async more => { const r = await api("/api/oauth/answer", {...q, ...more}); page(el("h1", {}, more.allow ? "Connected" : "Not connected"), el("p", {class: "soft"}, "You can close this page if it stays open.")); location.assign(r.go); };
  if (a.bad) return answer({allow: false});
  const tick = (name, on, title, text) => el("label", {class: "allow"}, el("input", {type: "checkbox", name, checked: on, disabled: name === "read"}), el("span", {}, el("b", {}, title), el("span", {class: "soft"}, text)));
  page(el("h1", {}, "Connect " + a.client + "?"), el("p", {}, "It will act in Levi as you, ", el("b", {}, S.me.user.name), ", and what it reads goes to the company that runs it."),
    el("p", {class: "notice"}, a.here ? "The answer goes to a program on this computer." : ["The answer goes to ", el("b", {}, a.to), "."], " Only go on if you just started this yourself. Levi cannot check the name above."),
    el("form", {onsubmit: submit(v => answer({allow: true, write: !!v.write, ai: !!v.ai}))}, tick("read", true, "Look", "Companies, notes, scores and the directory"),
      a.write && tick("write", true, "Make changes", "Add companies, move them, log notes, save drafts, start free jobs"), a.ai && tick("ai", false, "Spend the AI budget", "Start research that uses your firm's AI key"),
      el("p", {class: "soft"}, "It can never send email, write to your CRM, delete companies or manage people."),
      el("div", {class: "end"}, el("button", {type: "button", class: "btn quiet", onclick: act(() => answer({allow: false}))}, "Cancel"), el("button", {class: "btn"}, "Allow"))));
}
function assistants(c) {
  if (!c.on) return [el("h2", {}, "AI assistants"), el("p", {class: "soft"}, "Turned off by whoever runs this server.")];
  const copy = (label, text) => el("div", {class: "copy"}, el("div", {class: "soft"}, label), el("div", {class: "line"}, el("code", {}, text), el("button", {type: "button", class: "btn quiet", "aria-label": "Copy: " + label, onclick: act(async () => { await navigator.clipboard.writeText(text); say("Copied"); })}, "Copy")));
  const may = x => ["Can look", x.write && "make changes", x.ai && "spend AI budget"].filter(Boolean).join(", ");
  return [el("h2", {}, "AI assistants"), el("p", {}, "Use Levi from Claude, ChatGPT, Codex or any assistant that speaks MCP. " + (S.me.user.id == null ? "On this computer it needs no sign-in." : "It asks you to sign in here, and you choose what it may do.")),
    copy("Address of this server, for the assistant's connector settings", c.url), copy("Claude Code", "claude mcp add --transport http levi " + c.url), copy("Codex", "codex mcp add levi --url " + c.url),
    !/^https:/.test(c.url) && el("p", {class: "soft"}, "This address only works on this computer. Claude and ChatGPT on the web need a server with an https address (see docs/MCP.md)."),
    c.connections.length ? el("table", {class: "simple"}, el("tbody", {}, c.connections.map(x => el("tr", {}, el("td", {}, x.name, el("div", {class: "soft"}, may(x))), el("td", {class: "soft num"}, "Last used " + moment(x.used)),
      el("td", {class: "r"}, el("button", {class: "link", onclick: () => confirmBox("Disconnect " + x.name + "?", "It loses access to Levi at once.", "Disconnect", async () => { await api("/api/connections/delete", {id: x.id}); await load(); })}, "Disconnect")))))) : ""];
}

/* ---------- the frame ---------- */
const visit = k => { document.documentElement.removeAttribute("data-nav"); return go(k, k === S.page ? {} : k === "directory" ? S.marketF : ["targets", "pipeline"].includes(k) && ["targets", "pipeline"].includes(S.page) ? S.f : {}); };
const signOut = guard(async () => { await api("/api/logout", {}); signIn(); });
const ADD = () => [["One company", addCompany], ["Groups from the health-care register", searchRegister], ["A list (CSV)", () => importList(false)], ["Companies already in our CRM", () => importList(true)]];
function frame() {
  const u = S.me.user;
  $("#app").replaceChildren(el("div", {class: "shell"},
    el("aside", {id: "rail"}, el("div", {class: "brand"}, el("img", {src: "/icon.svg", alt: "", width: 22, height: 22}), "Levi"),
      el("button", {class: "ask", "aria-label": "Search or jump to", onclick: palette}, icon("search"), el("span", {}, "Search"), el("kbd", {}, CMD)),
      el("nav", {"aria-label": "Pages"}, PAGES.map(([k, t]) => el("button", {"data-page": k, onclick: () => visit(k)}, icon(k), el("span", {}, t)))),
      el("div", {id: "side"}),
      el("div", {class: "me"}, menu([u.local ? icon("settings") : face(u.name), el("span", {}, u.local ? "Settings" : u.name)], [el("button", {onclick: () => visit("settings")}, "Settings"), el("div", {class: "seg", role: "group", "aria-label": "Colours"}, ["system", "light", "dark"].map(t => el("button", {"data-theme": t, "aria-pressed": String(theme() === t), onclick: e => { e.stopPropagation(); setTheme(t); }}, cap(t)))),
        el("button", {onclick: shortcuts}, "Keyboard shortcuts"), !u.local && el("button", {onclick: signOut}, "Sign out")], "who"))),
    el("button", {class: "veil", "aria-label": "Close the menu", onclick: () => document.documentElement.removeAttribute("data-nav")}),
    el("div", {class: "stage"}, el("header", {}, el("button", {class: "btn quiet icon burger", "aria-label": "Menu", onclick: () => document.documentElement.toggleAttribute("data-nav")}, icon("list")), el("h1", {id: "title"}),
      el("div", {class: "right"}, can("analyst") && menu([icon("plus"), "Add"], ADD().map(([t, f]) => el("button", {onclick: f}, t))), can("analyst") && el("button", {class: "btn", onclick: findCompanies}, "Find companies"))),
      el("div", {class: "body", id: "body"}, el("main", {id: "list", tabindex: "-1"}), el("aside", {id: "detail", hidden: true, "aria-label": "Company"})))));
}
const theme = () => { try { return localStorage.getItem("theme") || "system"; } catch { return "system"; } };
function setTheme(t) { try { localStorage.setItem("theme", t); } catch { /* private window: it lasts until the page closes */ } document.documentElement.style.colorScheme = t === "system" ? "" : t; document.querySelectorAll(".seg button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.theme === t))); }
if (theme() !== "system") document.documentElement.style.colorScheme = theme();
function mark() {
  document.querySelectorAll("nav button").forEach(b => b.dataset.page === S.page ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  $("#title").replaceChildren(S.page === "settings" ? "Settings" : PAGES.find(p => p[0] === S.page)[1]);
}
function shortcuts() {
  dialog("Keyboard shortcuts", null, el("dl", {class: "keys"}, [[CMD, "Search, jump to a page or start something"], ["/", "Search this list"], ["J, K", "Next and previous company"], ["Esc", "Close the company"], ["?", "Show this"]].map(([k, t]) => [el("dt", {}, k.split(", ").map(x => el("kbd", {}, x))), el("dd", {}, t)])), el("div", {class: "end"}, el("button", {class: "btn", onclick: closing}, "Done")));
}

/* ---------- one box for everything (Ctrl K) ---------- */
function palette() {
  if ($("dialog.palette")) return;
  const analyst = can("analyst"), doing = [...[...PAGES, ["settings", "Settings"]].map(([k, t]) => ["Go to " + t, k, () => visit(k)]),
    ...(analyst ? [["Find companies with AI", "web", findCompanies], ...ADD().map(([t, f]) => ["Add " + t[0].toLowerCase() + t.slice(1), "plus", f]), ["Check who owns the top 500", "activity", () => startJob("owner", {top: 500}, "Checking who owns the top companies")], ["Refresh signals and news", "activity", () => startJob("watch", {}, "Refreshing signals and news")], ["Read company websites", "calls", () => startJob("read", {top: 500}, "Finding and reading websites")]] : []),
    ["Switch to light colours", "settings", () => setTheme("light")], ["Switch to dark colours", "settings", () => setTheme("dark")], ["Keyboard shortcuts", "settings", shortcuts]];
  let items = [], at = 0, turn = 0, t;
  const list = el("div", {role: "listbox", id: "found", "aria-label": "Results"}), box = el("input", {type: "text", role: "combobox", "aria-expanded": "true", "aria-controls": "found", "aria-label": "Search or jump to", placeholder: "Search companies, or type what to do", autocomplete: "off", autofocus: true});
  const d = el("dialog", {class: "palette", "aria-label": "Search or jump to", onclose: () => d.remove(), onclick: e => { if (e.target === d) d.close(); }}, el("div", {class: "ask-line"}, icon("search"), box, el("kbd", {}, "Esc")), list);
  const pick = i => { const x = items[i]; if (x) { d.close(); guard(x.run)(); } };
  const point = i => { at = Math.max(0, Math.min(items.length - 1, i)); list.querySelectorAll("[role=option]").forEach((n, j) => { n.setAttribute("aria-selected", String(j === at)); if (j === at) { n.scrollIntoView({block: "nearest"}); box.setAttribute("aria-activedescendant", n.id); } }); };
  const show = groups => { items = groups.flatMap(g => g[1]); let i = 0;
    list.replaceChildren(...groups.filter(g => g[1].length).flatMap(([name, xs]) => [el("p", {class: "group"}, name), ...xs.map(x => { const n = i++; return el("div", {role: "option", id: "opt" + n, onclick: () => pick(n), onpointermove: () => { if (at !== n) point(n); }}, x.face || icon(x.icon), el("span", {class: "what"}, x.text), x.sub && el("span", {class: "soft"}, x.sub)); })])); point(0); };
  const look = async () => { const q = box.value.trim(), mine = ++turn, low = q.toLowerCase(), act = doing.filter(a => low.split(/\s+/).every(w => a[0].toLowerCase().includes(w))).map(([text, icon, run]) => ({text, icon, run}));
    if (!q) return show([["Go and do", act]]);
    const market = {text: `Look for “${q}” in the US directory`, icon: "directory", run: () => ask(q)};
    if (!list.children.length) show([["Go and do", act], ["Search wider", [market]]]);
    const b = await api("/api/board?q=" + encodeURIComponent(q)); if (mine !== turn) return;
    show([["Your companies", b.rows.slice(0, 7).map(r => ({text: r.name, sub: [r.category, place(r)].filter(Boolean).join(" · "), face: face(r.name), run: async () => { if (S.page !== "targets" && S.page !== "pipeline") await visit("targets"); await openCo(r.id); }}))], ["Go and do", act], ["Search wider", [market]]]); };
  box.addEventListener("input", () => { clearTimeout(t); t = setTimeout(guard(look), 120); });
  d.addEventListener("keydown", e => { if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); point(at + (e.key === "ArrowDown" ? 1 : -1)); } if (e.key === "Enter") { e.preventDefault(); pick(at); } });
  document.body.append(d); d.showModal(); guard(look)();
}
/* plain words -> the right place in the directory */
const ask = guard(async q => { const m = (await api("/api/directory/industries?q=" + encodeURIComponent(q))).meant; await go("directory", {...(m.industry && {naics: m.industry.code}), ...Object.fromEntries(["state", "city", "name"].filter(k => m[k]).map(k => [k, m[k]]))}); });

/* ---------- home ---------- */
function home() {
  const d = S.digest, b = S.board, analyst = can("analyst"), n = Object.fromEntries(b.facets.status.map(x => [x.value, x.n])), running = S.jobs.jobs.filter(live);
  const co = (id, name) => el("button", {class: "name", onclick: () => openCo(id)}, name), tells = Object.entries(d.tells);
  const sec = (t, items, f, sub) => items.length ? el("section", {class: "panel"}, el("h3", {}, t), sub && el("p", {class: "soft"}, sub), el("ul", {class: "lines"}, items.map(i => el("li", {}, f(i))))) : "";
  const box = el("textarea", {name: "q", id: "ask", rows: 2, maxlength: 200, required: true, "aria-label": "What kind of company are you looking for?", placeholder: "HVAC companies in Texas", onkeydown: e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); e.target.form.requestSubmit(); } }});
  const some = d.follow_ups.length || d.first_calls.length || tells.length || d.movers.length || d.new.length;
  return el("div", {class: "home"}, el("h2", {}, "What kind of company are you looking for?"),
    el("form", {class: "composer", onsubmit: submit(async v => { await ask(v.q); })}, box, el("div", {class: "row"}, analyst && S.me.ai && el("button", {type: "button", class: "btn quiet", onclick: () => findCompanies(box.value.trim())}, icon("web"), "Search the web with AI"), el("span", {class: "soft hide-s"}, "Free search of US companies, by industry, state or city"), el("button", {class: "btn send", "aria-label": "Search the directory"}, icon("go")))),
    el("div", {class: "row tries"}, ["Vet clinics in Florida", "Machine shops in Ohio", "Pest control in Georgia", "IT services in Colorado"].map(t => el("button", {class: "chip", onclick: () => ask(t)}, t))),
    b.tracked ? el("div", {class: "stats num"}, [["Companies tracked", b.tracked, () => go("targets", {})], ["Contacted", n.contacted || 0, () => go("pipeline", {})], ["In the pipeline", n.pipeline || 0, () => go("pipeline", {})], ["Follow-ups due", d.follow_ups.length, null]].map(([t, v, f]) => el(f ? "button" : "div", {class: "stat", onclick: f}, el("span", {}, t), el("b", {}, v.toLocaleString()))))
      : analyst && el("section", {class: "panel start"}, el("h3", {}, "Or start with companies you know"), el("div", {class: "row"}, el("button", {class: "btn quiet", onclick: () => importList(false)}, "Import a list"), el("button", {class: "btn quiet", onclick: addCompany}, "Add one company"), el("button", {class: "btn quiet", onclick: searchRegister}, "Search the health-care register"))),
    running.length > 0 && el("section", {class: "panel"}, el("h3", {}, "Working on it"), el("ul", {class: "lines"}, running.map(j => el("li", {}, el("span", {class: "pulse"}), j.label + (j.about ? ": " + words(j.about) : ""), " ", el("span", {class: "soft"}, STATE[j.status])))), el("button", {class: "link", onclick: () => go("activity", {})}, "See the details")),
    b.tracked > 0 && [el("h2", {class: "minor"}, "The last 7 days"), el("div", {class: "panels"}, sec("Follow up", d.follow_ups, f => [co(f.id, f.name), " ", el("span", {class: "soft"}, f.why)]),
      sec("Best first calls", d.first_calls, r => [co(r.id, r.name), el("span", {class: "soft num end"}, r.alpha.toFixed(1)), el("div", {class: "soft"}, r.reasons.join("; "))]),
      tells.map(([k, items]) => sec(d.kinds[k][0], items, e => [co(e.company_id, e.name), " ", link(e.title, e.url), " ", el("span", {class: "soft"}, day(e.ts))], d.kinds[k][1])),
      sec("Movers", d.movers, m => [co(m.id, m.name), " ", el("span", {class: "num"}, (m.delta > 0 ? "up " : "down ") + Math.abs(m.delta) + " to " + m.alpha), " ", m.warning && el("span", {class: "flag"}, cap(m.warning))]),
      sec("New this week", d.new, r => [co(r.id, r.name), el("span", {class: "soft num end"}, r.alpha.toFixed(1))])),
      el("p", {class: "soft foot"}, tells.length ? "Headlines are sorted by rules and can be misread. Open the link before acting on one." : [some ? "No news or hiring signals this week. " : "Nothing new this week. ", analyst && el("button", {class: "link", onclick: act(() => startJob("watch", {}, "Checking every company for news"))}, "Check for fresh ones now")])]);
}

/* ---------- directory: the whole market, before anyone tracks it ---------- */
/* the filters that the directory and the comparison of markets share */
const numberBox = (k, attrs, scale = 1) => el("input", {type: "number", min: 0, step: "any", ...attrs, value: S.f[k] ? +S.f[k] / scale : "", onchange: e => refine({[k]: e.target.value === "" ? "" : String(+e.target.value * scale)})});
const sizeBoxes = () => [el("label", {}, "People", el("span", {class: "pair"}, numberBox("min_jobs", {placeholder: "from", "aria-label": "People from"}), numberBox("max_jobs", {placeholder: "to", "aria-label": "People to"}))),
  el("label", {}, "Revenue estimate, $M", el("span", {class: "pair"}, numberBox("min_revenue", {placeholder: "from", "aria-label": "Revenue from, $M"}, 1e6), numberBox("max_revenue", {placeholder: "to", "aria-label": "Revenue to, $M"}, 1e6))),
  el("label", {}, "Franchisees", el("select", {onchange: e => refine({franchise: e.target.value}), value: S.f.franchise || ""}, option("", "Any"), option("none", "Leave out"), option("only", "Only these")))];
function tradePick(codes) {
  let t; const box = el("div", {class: "suggest", role: "listbox", hidden: true});
  const type = el("input", {type: "search", id: "trade", placeholder: "e.g. hvac, machine shops, 5617", "aria-label": "Industry", autocomplete: "off", oninput: e => { clearTimeout(t); const q = e.target.value.trim(); t = setTimeout(guard(async () => {
    const found = q ? (await api("/api/directory/industries?q=" + encodeURIComponent(q))).industries : [];
    box.replaceChildren(...found.map(i => el("button", {type: "button", role: "option", onclick: () => refine({naics: [...new Set([...codes, i.code])].join("|")})}, i.title, el("span", {class: "soft num"}, " " + i.code)))); box.hidden = !found.length; }), 180); },
    onkeydown: e => { if (e.key === "Enter") { e.preventDefault(); box.querySelector("button")?.click(); } if (e.key === "Escape") { e.stopPropagation(); box.hidden = true; } }});
  return el("label", {}, "Industry", el("span", {class: "typed"}, type, box));
}
const tradeChips = (list, codes) => list.map(i => el("span", {class: "chip"}, i.title, el("button", {"aria-label": "Remove " + i.title, onclick: () => refine({naics: codes.filter(c => c !== i.code).join("|")})}, "✕")));
const people = r => r.jobs ? r.jobs + (r.jobs >= 500 ? "+" : "") : "n/a";
function directory() {
  const d = S.market, f = S.f, analyst = can("analyst");
  if (f.compare && S.markets?.loaded) return markets();
  if (!d) return "";
  if (!d.loaded) { const busy = S.jobs?.jobs.find(j => j.kind === "directory" && ["running", "waiting"].includes(j.status));
    return el("div", {class: "empty"}, el("h2", {}, busy ? "The directory is loading" : "Search about 700,000 US companies"),
      el("p", {}, busy ? "This takes some minutes. You can keep working." : "By industry, state and size, without AI. The list is free and official: companies that took a pandemic payroll loan over $150,000, with their headcount and payroll. Levi downloads it once, about 450 MB."),
      busy ? el("p", {class: "soft"}, busy.tail?.trim().split("\n").at(-1).slice(9) || "Waiting to start") : analyst ? el("button", {class: "btn", onclick: act(async () => { await startJob("directory", {}, "Loading the directory"); await load(); })}, "Load the directory") : el("p", {class: "soft"}, "Ask an analyst or admin to load it.")); }
  const codes = f.naics ? f.naics.split("|") : [];
  const word = (k, attrs) => el("input", {type: "text", ...attrs, value: f[k] || "", onchange: e => refine({[k]: e.target.value.trim()})});
  const free = d.rows.filter(r => !r.tracked), top = Math.max(...d.sizes.map(s => s.n), 1), pages = Math.ceil(d.total / d.page_size);
  const head = (key, text, cls) => el("th", {class: cls, "aria-sort": (f.sort || "revenue") === key ? key === "name" ? "ascending" : "descending" : "none"}, el("button", {class: "sort", "data-on": (f.sort || "revenue") === key, onclick: () => refine({sort: key})}, text));
  return [el("div", {class: "filters first"},
      tradePick(codes), el("label", {}, "State", word("state", {maxlength: 60, placeholder: "TX, or TX|OK"})), el("label", {}, "City", word("city", {})), el("label", {}, "Name contains", word("name", {})),
      sizeBoxes()),
    d.industries.length || f.middle ? el("div", {class: "chips"}, tradeChips(d.industries, codes), f.middle && (f.min_revenue || f.max_revenue) && el("span", {class: "chip"}, "Middle of the revenue estimate is in the range", el("button", {"aria-label": "Also show companies whose estimate only touches the range", onclick: () => refine({middle: ""})}, "✕")), el("button", {class: "link", onclick: () => go("directory", {})}, "Clear all")) : "",
    el("div", {class: "market"}, el("div", {}, el("p", {class: "big num"}, d.total.toLocaleString()), el("p", {class: "soft"}, plural(d.total, "company", "companies").replace(/^[\d,]+ /, "") + " match"),
        d.top10_share >= .01 && d.total > 10 && el("p", {class: "soft"}, `The ten largest employ ${Math.round(d.top10_share * 100)}% of the people.`), d.census_firms_20_to_499 && el("p", {class: "soft"}, `Census counts ${d.census_firms_20_to_499.toLocaleString()} US firms with 20 to 499 people here.`)),
      el("table", {class: "sizes"}, el("caption", {}, "By number of people"), el("tbody", {}, d.sizes.map(s => el("tr", {}, el("th", {scope: "row"}, s.size), el("td", {}, bar(s.n / top * 100)), el("td", {class: "num"}, s.n.toLocaleString()))))),
      el("div", {class: "where"}, el("p", {class: "soft"}, "Where they are"), el("div", {class: "chips"}, d.states.slice(0, 12).map(s => el("button", {class: "chip", onclick: () => refine({state: s.state})}, s.state + " ", el("span", {class: "num soft"}, s.n.toLocaleString())))),
        el("div", {class: "row"}, (codes.length > 0 || !f.state) && el("button", {class: "link", onclick: () => compareBy("state")}, "Compare states"), f.state && el("button", {class: "link", onclick: () => compareBy("industry")}, "Compare industries in " + f.state)))),
    analyst && !S.picked.size && d.total > 0 && el("div", {class: "row", style: {margin: "4px 0 18px"}}, el("button", {class: "btn", disabled: !(codes.length && f.state && !f.state.includes("|") && !f.name), onclick: findWhoToCall}, "Find who to call"),
      el("span", {class: "soft"}, codes.length && f.state && !f.state.includes("|") && !f.name ? "Reads their websites, looks for past sales and ranks them. Free, no AI." : "Choose an industry and one state, without a name, to let Levi do the whole search.")),
    S.picked.size > 0 && el("div", {class: "selected"}, el("b", {}, plural(S.picked.size, "company", "companies") + " selected"), el("button", {class: "btn", onclick: addFromDirectory}, "Add to targets"), el("button", {class: "btn", onclick: () => { S.picked.clear(); render(); }}, "Deselect")),
    d.rows.length ? el("table", {class: "board plain"}, el("thead", {}, el("tr", {}, analyst && el("th", {class: "pick"}, el("input", {type: "checkbox", "aria-label": "Select all on this page", checked: free.length > 0 && free.every(r => S.picked.has(r.id)), onchange: e => { free.forEach(r => e.target.checked ? S.picked.add(r.id) : S.picked.delete(r.id)); render(); }})), head("name", "Company"), head("jobs", "People", "num"), head("revenue", "Revenue estimate", "num"))),
      el("tbody", {}, d.rows.map(r => el("tr", {}, analyst && el("td", {class: "pick"}, r.tracked ? "" : el("input", {type: "checkbox", "aria-label": "Select " + r.name, checked: S.picked.has(r.id), onchange: e => { e.target.checked ? S.picked.add(r.id) : S.picked.delete(r.id); render(); }})),
        el("td", {}, el("div", {class: "co"}, face(r.name), el("div", {}, r.tracked ? el("button", {class: "name", onclick: guard(async () => { await go("targets", {}); await openCo(r.tracked); })}, r.name) : el("span", {class: "name"}, r.name), r.tracked ? el("span", {class: "tag"}, "Tracked") : "", r.franchise ? el("span", {class: "tag"}, "Franchisee: " + r.franchise) : "", r.esop ? el("span", {class: "tag"}, "Employee-owned") : "", el("div", {class: "soft clip"}, [r.industry, r.city + ", " + r.state].filter(Boolean).join(" · "))))),
        el("td", {class: "num"}, people(r), r.id >= 1e9 ? el("div", {class: "soft", title: "Not in the loan file. Known from its staff plan filing."}, "in its plan, " + r.year) : r.odd ? el("div", {class: "soft"}, "doubtful") : "", r.id >= 1e9 ? "" : r.plan?.now ? el("div", {class: "soft", title: "People in its staff plan" + (r.plan.then ? `, ${r.plan.then} in ${r.plan.then_year}` : "")}, `${r.plan.now} in ${r.plan.now_year}`) : r.plan?.status === "ended" ? el("div", {class: "soft", title: "This often follows a sale, and also a closure or a change of plan."}, "plan ended" + (r.plan.gone_by ? " by " + r.plan.gone_by : " " + r.plan.then_year)) : ""), el("td", {class: "num"}, r.low ? usd(r.low) + " – " + usd(r.high) : "No estimate"))))) : el("p", {class: "empty"}, "No company matches. Try a wider size or another industry."),
    pages > 1 && el("div", {class: "pager"}, el("button", {class: "btn quiet", disabled: d.page <= 1, onclick: () => refine({page: String(d.page - 1)})}, "Previous"), el("span", {class: "soft"}, `Page ${d.page} of ${pages.toLocaleString()}`), el("button", {class: "btn quiet", disabled: d.page >= Math.min(pages, 1000), onclick: () => refine({page: String(d.page + 1)})}, "Next")),
    el("p", {class: "soft about"}, "Headcount and payroll are from 2020-21 loan records (", link("Small Business Administration", d.loaded.source), "). Revenue is estimated from payroll; for listed companies with $5M to $100M, the true figure was inside the range about seven times in ten; private firms may fit less well. Not every company took a loan, and some have since closed or been sold. ", ...planLine(d))];
}
/* where to hunt: one industry across the states, or one state across industries */
const market = () => Object.fromEntries(["min_jobs", "max_jobs", "min_revenue", "max_revenue", "franchise"].filter(k => S.f[k]).map(k => [k, S.f[k]]));
const compareBy = by => go("directory", {compare: by, ...market(), naics: S.f.naics, state: S.f.state});
function markets() {
  const d = S.markets, f = S.f, states = d.by === "state", codes = f.naics ? f.naics.split("|") : [], asked = states ? codes.length : f.state, most = k => Math.max(...d.rows.map(r => r[k] || 0), 0) || 1;
  const low = Math.min(0, ...d.rows.map(r => r.growth || 0)), span = Math.max(0, ...d.rows.map(r => r.growth || 0)) - low || 1, top = {n: most("n"), median: most("median"), top10: most("top10")}, shown = f.all ? d.rows : d.rows.slice(0, 60);
  const few = why => el("span", {class: "soft"}, why), signed = v => (v > 0 ? "+" : "") + Math.round(v * 100) + "%", down = {name: false, top10: false}[d.sort] ?? true;
  const head = (key, text, cls) => el("th", {class: cls, scope: "col", "aria-sort": d.sort !== key ? "none" : down !== d.reverse ? "descending" : "ascending"}, el("button", {class: "sort", "data-sort": key, "data-on": d.sort === key, onclick: async () => { await refine({sort: key, reverse: d.sort === key && !d.reverse ? "1" : ""}); $(`[data-sort=${key}]`)?.focus(); }}, text));
  const wait = d.working ? "Matching…" : "n/a", grow = v => el("div", {class: "bar", style: {background: low < 0 ? `linear-gradient(to right,transparent calc(${-low / span * 100}% - 1px),var(--edge) 0 calc(${-low / span * 100}% + 1px),transparent 0),var(--track)` : ""}}, el("i", {style: {marginLeft: (Math.min(v, 0) - low) / span * 100 + "%", width: Math.abs(v) / span * 100 + "%"}}));
  const line = (r, name, bars) => el("tr", {}, el("th", {scope: "row"}, name), el("td", {class: "num"}, r.n.toLocaleString(), bars && bar(r.n / top.n * 100)),
    d.plans && el("td", {class: "num"}, r.newer == null ? few(wait) : [r.newer.toLocaleString(), el("div", {class: "soft"}, pct(r.newer / (r.n || 1)))]),
    el("td", {class: "num"}, r.median == null ? few("Too few") : [r.median.toLocaleString(), bars && bar(r.median / top.median * 100)]), el("td", {class: "num"}, r.top10 == null ? few("Too few") : [r.top10 < .01 ? "Under 1%" : pct(r.top10), bars && bar(r.top10 / top.top10 * 100)]),
    d.plans && el("td", {class: "num"}, r.growth == null ? few(r.growth_n == null ? wait : "Too few") : [signed(r.growth), bars && grow(r.growth), el("div", {class: "soft"}, `${r.growth_n.toLocaleString()} lasted, ${r.ended.toLocaleString()} ended`)]));
  return [el("div", {class: "top", style: {paddingTop: "18px"}}, el("h2", {}, states ? "Which state to hunt in" : "Which industry to hunt in"), el("button", {class: "btn quiet", onclick: () => go("directory", {...market(), naics: f.naics, state: f.state, middle: f.min_revenue || f.max_revenue ? "1" : ""})}, "Back to companies")),
    el("div", {class: "filters first"}, el("label", {}, "Compare", el("select", {id: "compare", value: d.by, onchange: e => compareBy(e.target.value)}, option("state", "States"), option("industry", "Industries"))),
      states ? tradePick(codes) : el("label", {}, "State", el("input", {type: "text", maxlength: 60, placeholder: "TX, or TX|OK", value: f.state || "", onchange: e => refine({state: e.target.value.trim()})})), sizeBoxes()),
    states && d.industries.length > 0 && el("div", {class: "chips"}, tradeChips(d.industries, codes)),
    !asked ? el("p", {class: "empty"}, states ? "Choose an industry, and Levi compares the states." : "Choose a state, and Levi compares its industries.") : !d.rows.length ? el("p", {class: "empty"}, "No company matches. Try a wider size or another market.") : [
      d.working && el("p", {class: "notice", role: "status"}, "Levi is matching the directory with the staff plan filings. This takes about a minute, once. Head counts and growth appear by themselves."),
      !d.plans && el("p", {class: "soft"}, ...planLine(d)),
      el("div", {class: "scroll"}, el("table", {class: "board plain markets"}, el("thead", {}, el("tr", {}, head("name", states ? "State" : "Industry"), head("companies", "Companies", "num"), d.plans && head("newer", `With a count for ${d.newest - 1}-${String(d.newest).slice(2)}`, "num"), head("size", "Middle size, people", "num"), head("top10", "Ten largest, all sizes", "num"), d.plans && head("growth", "Growth, plans that lasted", "num"))),
        el("tbody", {}, shown.map(r => line(r, el("button", {class: "name", title: "See these companies", onclick: () => go("directory", {...market(), naics: states ? f.naics : r.key, state: states ? r.key : f.state, middle: f.min_revenue || f.max_revenue ? "1" : ""})}, r.title), true))),
        el("tfoot", {}, line(d.all, states ? "All states" : "All industries")))),
      shown.length < d.rows.length && el("div", {class: "pager"}, el("button", {class: "btn quiet", onclick: () => refine({all: "1"})}, `Show all ${d.rows.length.toLocaleString()}`)),
      d.none.length > 0 && el("p", {class: "soft about"}, "No company in range in " + d.none.join(", ") + "."), d.unsorted > 0 && el("p", {class: "soft about"}, plural(d.unsorted, "company gives", "companies give") + " no industry, or a code that Census has retired. They count in the last line only."),
      el("h3", {}, "What these numbers cannot say"), el("ul", {class: "limits soft"}, d.limits.map(t => el("li", {}, t)))]];
}
const planLine = d => { const busy = S.jobs?.jobs.find(j => j.kind === "plans" && live(j));
  if (d.plans?.industries) return ["The second number is the people in its staff plan, from yearly filings up to " + d.plans.newest + " (", link("Department of Labor", d.plans.source), "). Not everybody joins the plan. Companies marked “in its plan” are not in the loan file; their revenue is a rougher guess from the usual pay in their industry."];
  return busy ? ["Newer head counts and more companies are loading."] : can("analyst") ? [el("button", {class: "link", onclick: act(async () => { await startJob("plans", {}, "Loading newer head counts"); await load(); })}, "Add newer head counts and 223,000 more companies"), " from staff plan filings: free, about 460 MB."] : []; };
function findWhoToCall() {
  const f = S.f, trade = S.market.industries[0], shared = f.naics.split("|").some(c => "238220".startsWith(c) || c.startsWith("23822"));
  const d = dialog("Find who to call", `Levi takes the largest companies that match, reads their websites, looks for past sales and ranks who to call. Free, no AI. It takes some minutes; you can keep working.`, el("form", {onsubmit: submit(async v => {
    const p = {industry: f.naics, state: f.state, top: +v.top, thesis: v.thesis}; if (v.only) p.only = v.only; if (f.city) p.city = f.city;
    for (const [a, b] of [["min_revenue", "min_revenue"], ["max_revenue", "max_revenue"], ["min_jobs", "min_people"], ["max_jobs", "max_people"]]) if (f[a]) p[b] = Math.round(+f[a]);
    if (f.franchise !== "none") p.franchisees = true;
    d.close(); await startJob("hunt", p, "Finding who to call"); await go("activity", {}); })},
    field("How many companies, at most 500", el("input", {type: "number", name: "top", min: 1, max: 500, required: true, value: 200})),
    shared && field("This industry holds more than one trade. Keep", el("select", {name: "only"}, option("", "All of them"), option("hvac", "Heating and air, by name"), option("plumbing", "Plumbing, by name"))),
    field("Thesis they belong to", thesisInput([trade.title.toLowerCase(), f.state].join(" "), true)), el("p", {class: "soft"}, "With a revenue range, the middle of the estimate must be inside it, so fewer match than on this page."), buttons("Start")));
}
function addFromDirectory(named) {
  const ids = [...S.picked], trade = S.market.industries[0]?.title, suggest = typeof named === "string" ? named : [trade?.toLowerCase(), S.f.state].filter(Boolean).join(" ");
  const d = dialog("Track " + plural(ids.length, "company", "companies"), "They join your targets with their payroll record and a revenue estimate.", el("form", {onsubmit: submit(async v => {
    const r = await api("/api/directory/add", {ids, thesis: v.thesis}); if (v.sites) await api("/api/jobs/add", {kind: "read", params: {thesis: r.thesis, top: 500}}); d.close(); S.picked.clear();
    say(plural(r.added, "company", "companies") + " added" + (r.tracked ? `, ${r.tracked} already tracked` : "")); await go("targets", {thesis: [r.thesis]}); })},
    field("Thesis they belong to", thesisInput(suggest, true)), el("label", {class: "tick"}, el("input", {type: "checkbox", name: "sites", checked: true}), " Find and read their websites, free"), buttons("Add to targets")));
}

/* ---------- targets ---------- */
function sidebar() {
  const same = f => S.page === "targets" && JSON.stringify(Object.entries(tidy(f)).sort()) === JSON.stringify(Object.entries(tidy(S.f)).sort());
  const item = (pic, name, f, right, extra) => el("div", {class: "side-item", "aria-current": String(same(f))}, el("button", {onclick: extra?.open || (() => go("targets", f))}, icon(pic), el("span", {title: name}, name), right), extra?.del);
  const me = S.me.user.id;
  $("#side").replaceChildren(...(!S.board.tracked ? [] : [el("h3", {}, "Views"), me != null ? item("person", "Assigned to me", {assignee: String(me)}) : "", item("view", "Founder owned, not sold", {ownership: ["founder"], hide_sold: "1"}),
    ...S.views.map(v => item("view", v.name, asText(v.filters), v.new ? el("span", {class: "count num", title: plural(v.new, "new match", "new matches")}, "+" + v.new) : el("span", {class: "soft num"}, String(v.total)), {
      open: guard(async () => { S.fresh = new Set((await api("/api/views/seen", {id: v.id})).new); await go("targets", asText(v.filters)); }),
      del: (v.mine || can("admin")) && el("button", {class: "del", "aria-label": "Delete view " + v.name, onclick: () => confirmBox("Delete this view?", `"${v.name}" goes away for everyone. The companies stay.`, "Delete", async () => { await api("/api/views/delete", {id: v.id}); await loadViews(); sidebar(); })}, icon("close"))})),
    ...(S.board.facets.tag.length ? [el("h3", {}, "Tags"), ...S.board.facets.tag.map(t => item("tag", t.value, {tag: [t.value]}, el("span", {class: "soft num"}, String(t.n))))] : [])]));
}
const asText = f => Object.fromEntries(Object.entries(f).map(([k, v]) => [k, Array.isArray(v) ? v : v === true ? "1" : String(v)]));
const tidy = f => Object.fromEntries(Object.entries(f).filter(([k, v]) => k !== "page" && v !== "" && v != null && !(Array.isArray(v) && !v.length)));

function chips() {
  const f = S.f, out = [], person = id => id === "none" ? "Nobody" : S.people.find(p => String(p.id) === String(id))?.name || "Someone";
  const add = (text, clear) => out.push(el("span", {class: "chip"}, text, el("button", {"aria-label": "Remove filter " + text, onclick: () => refine(clear)}, "✕")));
  const owned = Object.fromEntries(S.board.facets.ownership.map(o => [o.value, o.label]));
  for (const [k, label] of [["thesis", words], ["status", cap], ["state", x => x], ["tag", x => "Tag: " + x], ["ownership", x => owned[x] || x]])
    for (const v of f[k] || []) add(label(v), {[k]: f[k].filter(x => x !== v)});
  if (f.min_alpha) add("Alpha from " + f.min_alpha, {min_alpha: ""});
  if (f.min_score) add("Score from " + f.min_score, {min_score: ""});
  if (f.min_evidence) add("Evidence from " + f.min_evidence + "%", {min_evidence: ""});
  if (f.min_revenue) add("Revenue from " + usd(+f.min_revenue), {min_revenue: ""});
  if (f.max_revenue) add("Revenue up to " + usd(+f.max_revenue), {max_revenue: ""});
  if (f.assignee) add("Owner: " + person(f.assignee), {assignee: ""});
  for (const [k, t] of [["hide_crm", "Not in our CRM"], ["hide_sold", "Not already sold"], ["has_memo", "Has a memo"], ["owned", "Companies we own"]]) if (f[k]) add(t, {[k]: ""});
  if (!out.length && !f.q) return null;
  return el("div", {class: "chips"}, out, el("button", {class: "link", onclick: () => go("targets", {})}, "Clear all"), el("button", {class: "link", onclick: saveView}, "Save as a view"));
}
function filterPanel() {
  const f = S.f, pick = (k, items, text) => el("select", {onchange: e => refine({[k]: e.target.value ? [e.target.value] : []}), value: (f[k] || [])[0] || ""}, option("", "Any"), items.map(i => option(i.value, `${text ? text(i) : i.label || i.value} (${i.n})`)));
  const num = (k, attrs, scale = 1) => el("input", {type: "number", min: 0, inputmode: "decimal", ...attrs, value: f[k] ? +f[k] / scale : "", onchange: e => refine({[k]: e.target.value === "" ? "" : String(+e.target.value * scale)})});
  const tick = (k, text) => el("label", {}, el("input", {type: "checkbox", checked: !!f[k], onchange: e => refine({[k]: e.target.checked ? "1" : ""})}), text), F = S.board.facets;
  return el("div", {class: "filters"},
    el("label", {}, "Thesis", pick("thesis", F.thesis, i => words(i.value))), el("label", {}, "Status", pick("status", F.status, i => cap(i.value))), el("label", {}, "State", pick("state", F.state)),
    el("label", {}, "Ownership", pick("ownership", F.ownership)), F.tag.length ? el("label", {}, "Tag", pick("tag", F.tag)) : "",
    S.people.length ? el("label", {}, "Owner on our team", el("select", {onchange: e => refine({assignee: e.target.value}), value: f.assignee || ""}, option("", "Any"), option("none", "Nobody yet"), S.people.map(p => option(String(p.id), p.name)))) : "",
    el("label", {}, "Alpha at least", num("min_alpha", {max: 100})), el("label", {}, "Evidence at least, %", num("min_evidence", {max: 100})),
    el("label", {}, "Revenue estimate, $M", el("span", {class: "pair"}, num("min_revenue", {placeholder: "from", "aria-label": "Revenue from, $M", step: "any"}, 1e6), num("max_revenue", {placeholder: "to", "aria-label": "Revenue to, $M", step: "any"}, 1e6))),
    el("div", {class: "checks"}, tick("hide_sold", "Hide already sold"), tick("hide_crm", "Hide companies in our CRM"), tick("has_memo", "Only with a memo"), tick("owned", "Only companies we own")));
}
function targets() {
  const b = S.board, f = S.f, analyst = can("analyst");
  if (!b.tracked) return el("div", {class: "empty"}, el("h2", {}, "Start with the kind of company you want"),
    el("p", {}, "Describe it in plain words and Levi searches the web, scores what it finds and researches the best ones. Or bring a list you already have."),
    analyst ? el("div", {class: "row"}, el("button", {class: "btn", onclick: findCompanies}, "Find companies"), el("button", {class: "btn quiet", onclick: () => importList(false)}, "Import a list"), el("button", {class: "btn quiet", onclick: addCompany}, "Add one company")) : "");
  const active = Object.keys(tidy(f)).filter(k => !["q", "sort", "dir"].includes(k)).length;
  let t; const search = el("input", {id: "find", type: "search", value: f.q || "", placeholder: "Search name, trade, place or tag", "aria-label": "Search companies", oninput: e => { clearTimeout(t); const q = e.target.value; t = setTimeout(() => refine({q}), 220); }});
  const head = (key, text, cls, title) => { const on = (f.sort || "alpha") === key, down = f.dir ? f.dir === "desc" : key !== "name";
    return el("th", {class: cls, "aria-sort": on ? down ? "descending" : "ascending" : "none"}, el("button", {class: "sort", title, "data-on": on, onclick: () => refine({sort: key, dir: on ? down ? "asc" : "desc" : key === "name" ? "asc" : "desc"})}, text, on ? down ? " ↓" : " ↑" : "")); };
  const all = b.rows.length && b.rows.every(r => S.picked.has(r.id)), last = Math.ceil(b.total / b.page_size);
  return [el("div", {class: "bar-top"}, el("span", {class: "find"}, icon("search"), search, el("kbd", {class: "hide-s"}, "/")), el("button", {class: "btn quiet", "aria-expanded": String(S.showFilters), onclick: () => { S.showFilters = !S.showFilters; render(); }}, icon("filter"), "Filters" + (active ? ` (${active})` : "")),
      menu([icon("down"), "Export"], [el("a", {href: "/api/export?" + query({page: null})}, `Spreadsheet, ${plural(b.total, "company", "companies")}`), S.me.crm_formats.map(x => el("a", {href: "/api/export?" + query({page: null, format: x})}, "For " + (x === "hubspot" ? "HubSpot" : cap(x))))])),
    S.showFilters && filterPanel(), chips(), S.picked.size > 0 && bulkBar(),
    !b.rows.length ? el("div", {class: "empty"}, el("h2", {}, "No company matches"), el("p", {}, "Loosen a filter, or look for new companies of this kind."), el("button", {class: "btn quiet", onclick: () => go("targets", {})}, "Clear all filters")) :
      el("table", {class: "board"}, el("thead", {}, el("tr", {}, analyst && el("th", {class: "hide-s"}, el("input", {type: "checkbox", checked: !!all, "aria-label": "Select every company on this page", onchange: e => { b.rows.forEach(r => e.target.checked ? S.picked.add(r.id) : S.picked.delete(r.id)); render(); }})),
          head("name", "Company"), head("alpha", "Alpha", "", "Quality, discounted by how known the company already is to buyers"), b.rows.some(r => r.fit != null) && head("fit", "For us", "r hide-s", "Alpha, moved by what you contacted and passed on before. See Settings"), head("score", "Score", "r hide-s hide-m"), head("revenue", "Revenue estimate", "r"),
          head("coverage", "Evidence", "r hide-s hide-m", "Share of the signals Levi has evidence for"), S.people.length ? el("th", {class: "hide-s hide-m"}, "Owner") : "", el("th", {class: "hide-s"}, "Status"))),
        el("tbody", {}, b.rows.map(r => el("tr", {"data-id": r.id, "aria-selected": String(S.open === r.id), onclick: () => openCo(r.id)},
          analyst && el("td", {class: "hide-s", onclick: e => e.stopPropagation()}, el("input", {type: "checkbox", checked: S.picked.has(r.id), "aria-label": "Select " + r.name, onchange: e => { e.target.checked ? S.picked.add(r.id) : S.picked.delete(r.id); render(); }})),
          el("td", {class: "who-cell"}, el("div", {class: "co"}, face(r.name), el("div", {}, el("button", {class: "name"}, r.name), flags(r), el("div", {class: "soft clip"}, [r.category, place(r)].filter(Boolean).join(" · "))))),
          el("td", {}, el("div", {class: "alpha num"}, r.alpha.toFixed(1), bar(r.alpha))), b.rows.some(x => x.fit != null) && el("td", {class: "r num hide-s", title: r.fit_why.join(", ")}, r.fit == null ? "" : r.fit.toFixed(1)), el("td", {class: "r num hide-s hide-m"}, r.score.toFixed(1)),
          el("td", {class: "r num"}, r.rev_low ? el("span", {class: "keep"}, usd(r.rev_low) + " – " + usd(r.rev_high)) : el("span", {class: "soft"}, "No estimate"), r.rev_low && el("div", {class: "soft"}, pct(r.rev_confidence) + " confident")),
          el("td", {class: "r num hide-s hide-m"}, pct(r.coverage)), S.people.length ? el("td", {class: "hide-s hide-m"}, r.assignee_name || "") : "", el("td", {class: "hide-s"}, statusPick(r.id, r.status, r.name)))))),
    b.total > b.page_size && el("div", {class: "pager num"}, el("span", {class: "soft"}, `${(b.page - 1) * b.page_size + 1} to ${Math.min(b.total, b.page * b.page_size)} of ${b.total.toLocaleString()}`),
      el("button", {class: "btn quiet", disabled: b.page <= 1, onclick: () => refine({page: b.page - 1})}, "Previous"), el("button", {class: "btn quiet", disabled: b.page >= last, onclick: () => refine({page: b.page + 1})}, "Next"))];
}
function bulkBar() {
  const ids = [...S.picked], done = async (body, text) => { await api("/api/bulk", {ids, ...body}); say(text); S.picked.clear(); await load(); };
  return el("div", {class: "selected"}, el("b", {}, plural(ids.length, "company", "companies") + " selected"),
    el("select", {"aria-label": "Move to", onchange: guard(async e => { const to = e.target.value; e.target.value = ""; await moveTo(ids, to, plural(ids.length, "company", "companies")); })}, option("", "Move to"), S.me.statuses.map(s => option(s))),
    S.people.length ? el("select", {"aria-label": "Give to", onchange: guard(e => done({assignee: e.target.value === "none" ? null : e.target.value}, "Owner changed"))}, option("", "Give to"), option("none", "Nobody"), S.people.map(p => option(String(p.id), p.name))) : "",
    el("form", {class: "line", style: {display: "flex", gap: "6px"}, onsubmit: submit(v => done({tag: v.tag}, "Tagged " + v.tag))}, el("input", {name: "tag", required: true, maxlength: 40, placeholder: "Add a tag", "aria-label": "Tag", size: 14}), el("button", {class: "btn"}, "Tag")),
    el("button", {class: "btn", onclick: () => { S.picked.clear(); render(); }}, "Deselect"));
}
function saveView() {
  const d = dialog("Save this view", "Everyone on the team sees it. A number appears beside it when new companies match.", el("form", {onsubmit: submit(async v => {
    const f = tidy(S.f); await api("/api/views/save", {name: v.name, filters: f}); d.close(); say("Saved"); await loadViews(); sidebar(); })},
    field("Name", el("input", {name: "name", required: true, maxlength: 60, autofocus: true, value: S.f.q ? cap(S.f.q) : ""})), buttons("Save view")));
}

/* ---------- adding companies ---------- */
function findCompanies(words) {
  if (!S.me.ai) return dialog("Finding companies needs an AI model", "None is set up on the server yet. Whoever runs it can log in to Codex, or set OPENAI_API_KEY or ANTHROPIC_API_KEY, and restart Levi. Until then you can import lists, add companies and use every free check.", el("div", {class: "end", style: {marginTop: "16px"}}, el("button", {class: "btn", onclick: closing}, "OK")));
  const d = dialog("Find companies", "Levi searches the web, scores every company it finds, then researches the best ones. It runs in the background.", el("form", {onsubmit: submit(async v => {
    await api("/api/jobs/add", {kind: "run", params: v}); d.close(); say("Searching. Follow it under Activity"); await go("activity", {}); })},
    field("What kind of company?", thesisInput(typeof words === "string" ? words : "", true)),
    el("div", {class: "pair"}, field("Research the best", el("input", {name: "enrich_top", type: "number", min: 0, max: 50, value: 10})), field("Write memos for", el("input", {name: "memo_top", type: "number", min: 0, max: 20, value: 3})), field("Most AI calls to spend", el("input", {name: "max_calls", type: "number", min: 1, max: 500, value: Math.min(60, S.jobs?.cap || 60)}))),
    buttons("Start searching")));
}
function searchRegister() {
  const d = dialog("Search the health-care register", "The official US list of providers, free and without AI. Levi adds the groups with several locations. It takes a few minutes for a large state.", el("form", {onsubmit: submit(async v => {
    await api("/api/jobs/add", {kind: "register", params: v}); d.close(); say("Searching. Follow it under Activity"); await go("activity", {}); })},
    el("div", {class: "pair"}, field("What", el("select", {name: "sector"}, S.me.sectors.map(s => option(s)))), field("State", el("input", {name: "state", required: true, maxlength: 2, pattern: "[A-Za-z]{2}", placeholder: "TX"})), field("At least, locations", el("input", {name: "least", type: "number", min: 2, max: 1000, value: 3})), field("Add at most", el("input", {name: "top", type: "number", min: 1, max: 1000, value: 200}))),
    buttons("Search")));
}
function addCompany() {
  const d = dialog("Add a company", null, el("form", {onsubmit: submit(async v => {
    const r = await api("/api/company/add", v); d.close(); say(r.already ? "Levi already tracks this company" : "Added"); await load(); await openCo(r.id); })}, companyFields({}, true), buttons("Add company")));
}
const companyFields = (c, name) => [name && field("Name", el("input", {name: "name", required: true, maxlength: 200, autofocus: true})), field("Website", el("input", {name: "website", value: c.website || "", placeholder: "example.com", inputmode: "url"})),
  el("div", {class: "pair"}, field("City", el("input", {name: "city", value: c.city || ""})), field("State", el("input", {name: "state", value: c.state || "", placeholder: "TX"}))), field("What it does", el("input", {name: "category", value: c.category || "", placeholder: "HVAC and plumbing"})), field("Thesis", thesisInput(c.thesis || ""))];
function importList(crm) {
  const d = dialog(crm ? "Companies already in our CRM" : "Import a list", crm ? "Upload your CRM's company export. Levi then marks those companies and stops presenting them as discoveries." : "Any CSV with a company name column: a ranking, a conference list, your own research. Known companies are updated, the rest are added.",
    el("form", {onsubmit: submit(async v => {
      const r = await api("/api/import", {csv: await v.file.text(), source: v.source, thesis: v.thesis, url: v.url, crm}); d.close(); await load();
      say(`${plural(r.rows, "row")} read, columns found: ${Object.keys(r.columns).join(", ")}. ${crm ? plural(r.matched, "tracked company is", "tracked companies are") + " in your CRM" : r.added + " added, " + r.matched + " updated"}.`); })},
      field("CSV file", el("input", {name: "file", type: "file", accept: ".csv,text/csv", required: true})), field("Where it comes from", el("input", {name: "source", required: true, maxlength: 80, value: crm ? "CRM" : "", placeholder: "Inc. 5000 2026"})),
      !crm && [field("Link to the list, if public", el("input", {name: "url", type: "url", placeholder: "https://"})), field("Thesis", thesisInput(""))], buttons("Import")));
}

/* ---------- pipeline and this week ---------- */
function pipeline() {
  const stages = S.me.statuses.filter(s => s !== "new"), rows = S.pipe, analyst = can("analyst");
  if (!rows.length) return el("div", {class: "empty"}, el("h2", {}, "Nothing in the pipeline yet"), el("p", {}, "Change a company's status in Targets and it appears here."), el("button", {class: "btn quiet", onclick: () => go("targets", {})}, "Go to targets"));
  return el("div", {class: "cols"}, stages.map(s => { const mine = rows.filter(r => r.status === s), over = (e, on) => { if (e.dataTransfer.types.includes("text/levi")) { e.preventDefault(); e.currentTarget.toggleAttribute("data-over", on); } };
    return el("section", {"aria-label": cap(s), ondragover: e => over(e, true), ondragleave: e => { if (!e.currentTarget.contains(e.relatedTarget)) over(e, false); }, ondrop: guard(async e => { over(e, false); const r = rows.find(x => String(x.id) === e.dataTransfer.getData("text/levi")); if (!r || r.status === s) return; await moveTo([r.id], s, r.name); })},
      el("h3", {}, el("span", {class: "status", "data-s": s}, cap(s)), el("span", {class: "soft num"}, String(mine.length))), mine.length ? mine.map(r => el("div", {class: "card", draggable: analyst ? "true" : null, ondragstart: e => { e.dataTransfer.setData("text/levi", String(r.id)); e.dataTransfer.effectAllowed = "move"; }}, el("div", {class: "co"}, face(r.name), el("div", {}, el("button", {class: "name", onclick: () => openCo(r.id)}, r.name),
      el("div", {class: "soft num"}, r.rev_low ? usd(r.rev_low) + " – " + usd(r.rev_high) : "No revenue estimate"))), el("div", {}, flags(r)), el("div", {class: "foot-line"}, el("span", {class: "soft num"}, "Alpha " + r.alpha.toFixed(1) + (r.assignee_name ? " · " + r.assignee_name : "")), statusPick(r.id, r.status, r.name)))) : el("p", {class: "soft drop"}, analyst ? "Drag a company here" : "Empty")); }));
}
/* ---------- activity: jobs and schedules ---------- */
async function startJob(kind, params, text) { await api("/api/jobs/add", {kind, params}); say(text + ". You can keep working"); await loadJobs(); watchJobs(); if (S.page === "activity") render(); }
const STATE = {waiting: "Waiting", running: "Working", stopping: "Stopping", done: "Done", failed: "Did not work", stopped: "Stopped", interrupted: "Interrupted"};
const live = j => ["waiting", "running", "stopping"].includes(j.status);
function activity() {
  const J = S.jobs, analyst = can("analyst"), admin = can("admin");
  const when = s => (s.every === "day" ? "Every day" : "Every " + WEEKDAYS[s.weekday]) + " at " + String(s.hour).padStart(2, "0") + ":00";
  return el("div", {class: "page"}, el("div", {class: "top"}, el("p", {class: "soft"}, "What Levi is doing and has done, newest first."), analyst && menu("Start", [
      el("button", {onclick: act(() => startJob("watch", {}, "Refreshing signals and news"))}, "Refresh signals and news"), el("button", {onclick: act(() => startJob("owner", {top: 500}, "Checking who owns the top companies"))}, "Check who owns the top 500 (free)"), el("button", {onclick: act(() => startJob("read", {top: 500}, "Finding and reading websites"))}, "Find and read websites (free)"),
      Object.entries(S.me.crms).map(([k, t]) => el("button", {onclick: act(() => startJob("crm", {system: k}, "Syncing with " + t))}, `Sync with ${t}: read its companies, add our pipeline`)),
      J.ai && el("button", {onclick: act(() => startJob("fill", {top: 20}, "Filling missing facts"))}, "Fill missing facts for the top 20"), admin && el("button", {onclick: act(() => startJob("backup", {}, "Backing up"))}, "Back up the database")])),
    !J.working && el("p", {class: "notice"}, "Background work is off: another copy of Levi is using this folder, or it stopped. Restart the server."),
    !J.jobs.length && el("p", {class: "soft", style: {padding: "20px 0"}}, "Nothing has run yet."),
    J.jobs.map(j => el("div", {class: "job", "data-s": j.status}, el("div", {class: "top"}, el("div", {}, el("b", {}, j.label), j.about && ": " + words(j.about), el("div", {class: "soft num"},
        el("span", {class: j.status === "failed" ? "bad" : j.status === "done" ? "good" : ""}, STATE[j.status]), " · " + j.who + " · " + moment(j.created) + (j.finished && j.started ? " · took " + took(j.finished - j.started) : "") + (j.calls ? " · " + plural(j.calls, "AI call") : ""))),
        el("div", {class: "row"}, el("button", {class: "btn quiet", "aria-expanded": String(S.logs.has(j.id)), onclick: guard(async () => { S.logs.has(j.id) ? S.logs.delete(j.id) : S.logs.add(j.id); await loadLogs(); render(); })}, S.logs.has(j.id) ? "Hide log" : "Log"),
          live(j) && analyst && el("button", {class: "btn quiet", disabled: j.status === "stopping", onclick: act(async () => { await api("/api/jobs/stop", {id: j.id}); say("It stops after the step it is on"); await loadJobs(); render(); })}, "Stop"))),
      j.status === "running" && j.tail && el("div", {class: "soft"}, j.tail.trim().split("\n").at(-1).slice(9)), j.result && el("div", {class: "prose", style: {whiteSpace: "pre-wrap", marginTop: "4px"}}, S.logs.has(j.id) || j.result.length < 400 ? j.result : j.result.slice(0, 400) + "…"),
      S.logs.has(j.id) && el("pre", {class: "log", tabindex: 0}, S.logText?.[j.id] || "Nothing logged yet."))),
    el("h2", {}, "Schedules"), el("p", {}, "Runs by itself, on the server's clock. Levi also backs up its database once a day."),
    J.schedules.length ? el("table", {class: "simple"}, el("thead", {}, el("tr", {}, ["What", "When", "Next", ""].map(h => el("th", {}, h)))), el("tbody", {}, J.schedules.map(s => el("tr", {}, el("td", {}, s.label + (s.params.thesis ? ": " + words(s.params.thesis) : s.params.system ? ": " + (S.me.crms[s.params.system] || s.params.system) : "")), el("td", {}, when(s)), el("td", {class: "num"}, moment(s.next_run)),
      el("td", {class: "r"}, admin && el("button", {class: "link", onclick: () => confirmBox("Remove this schedule?", s.label + " will no longer run by itself.", "Remove", async () => { await api("/api/schedules/delete", {id: s.id}); await loadJobs(); render(); })}, "Remove")))))) : el("p", {class: "soft"}, "None yet. A weekly refresh is a good first one: it is free, and it is how Levi notices growth and news."),
    admin && el("div", {style: {marginTop: "14px"}}, el("button", {class: "btn quiet", onclick: addSchedule}, "Add a schedule")));
}
const took = s => s < 90 ? Math.round(s) + " s" : s < 5400 ? Math.round(s / 60) + " min" : (s / 3600).toFixed(1) + " h";
function addSchedule() {
  const kinds = [...Object.entries(S.jobs.kinds).filter(([k, v]) => ["watch", "run", "owner", "digest", "read", S.me.weekly.ready && "email"].includes(k) && (!v.ai || S.jobs.ai)), ...Object.entries(S.me.crms).map(([k, t]) => ["crm:" + k, {label: "Sync with " + t}])];
  const d = dialog("Add a schedule", null, el("form", {onsubmit: submit(async v => { const [kind, system] = v.kind.split(":"), params = system ? {system} : kind === "email" ? {} : {thesis: v.thesis, ...(["owner", "read"].includes(kind) && {top: 500})};
    await api("/api/schedules/add", {kind, params, every: v.every, weekday: v.weekday, hour: v.hour}); d.close(); say("Scheduled"); await loadJobs(); render(); })},
    field("What", el("select", {name: "kind"}, kinds.map(([k, v]) => option(k, v.label)))), field("Thesis (leave empty for all companies; needed for Find companies)", thesisInput("")),
    el("div", {class: "pair"}, field("How often", el("select", {name: "every"}, option("week", "Every week"), option("day", "Every day"))), field("Day, if weekly", el("select", {name: "weekday"}, WEEKDAYS.map((w, i) => option(i, w)))), field("Time", el("select", {name: "hour", value: "6"}, [...Array(24).keys()].map(h => option(h, String(h).padStart(2, "0") + ":00"))))), buttons("Add schedule")));
}

/* ---------- settings ---------- */
function settings() {
  const u = S.me.user, X = S.set, admin = can("admin");
  const roles = {viewer: "Viewer: can look and export", analyst: "Analyst: can edit and start work", admin: "Admin: can also manage people"};
  const team = admin && [el("h2", {}, "People"), el("p", {}, S.me.accounts ? "Everyone here sees the same companies." : "Nobody has an account, so Levi only answers this computer and asks for no password. The first account you add must be an admin, and from then on everyone signs in."),
    X.users.length ? el("table", {class: "simple"}, el("thead", {}, el("tr", {}, ["Name", "Role", "Last signed in", ""].map(h => el("th", {}, h)))), el("tbody", {}, X.users.map(p => el("tr", {}, el("td", {}, p.name, el("div", {class: "soft"}, p.email)),
      el("td", {}, el("select", {"aria-label": "Role of " + p.name, value: p.role, disabled: !!p.disabled, onchange: guard(async e => { try { await api("/api/users/update", {id: p.id, role: e.target.value}); say("Role changed"); } finally { await load(); } })}, S.me.roles.map(r => option(r)))),
      el("td", {class: "num"}, p.disabled ? "Turned off" : p.last_login ? moment(p.last_login) : "Not yet", p.two_factor ? el("div", {class: "soft"}, "Two-factor on") : ""), el("td", {class: "r"}, el("div", {class: "row", style: {justifyContent: "flex-end"}},
        !p.disabled && p.id !== u.id && el("button", {class: "link", onclick: () => confirmBox("Reset this password?", p.name + " is signed out and gets a new password from you.", "Reset", async () => { const r = await api("/api/users/reset", {id: p.id}); secretBox("New password for " + p.name, "Shown once. Pass it on privately; they choose their own when they sign in.", r.password); await load(); })}, "Reset password"),
        p.id !== u.id && el("button", {class: "link", onclick: act(async () => { await api("/api/users/update", {id: p.id, disabled: !p.disabled}); await load(); })}, p.disabled ? "Turn on" : "Turn off"))))))) : "",
    el("div", {style: {marginTop: "14px"}}, el("button", {class: "btn quiet", onclick: () => {
      const d = dialog("Add a person", "Levi makes a first password for you to pass on.", el("form", {onsubmit: submit(async v => { const r = await api("/api/users/add", v); d.close();
        dialog("Password for " + v.email, "Shown once. Pass it on privately; they choose their own when they sign in.", el("p", {class: "secret", style: {margin: "14px 0"}}, r.password), el("div", {class: "end"}, el("button", {class: "btn", onclick: guard(async e => { closing(e); await load(); })}, "I have copied it"))); })},
        field("Email", el("input", {name: "email", type: "email", required: true, autofocus: true})), field("Name", el("input", {name: "name", required: true, maxlength: 80})), field("Role", el("select", {name: "role", value: S.me.accounts ? "analyst" : "admin"}, S.me.roles.filter(r => S.me.accounts || r === "admin").map(r => option(r, roles[r])))), buttons("Add person"))); }}, "Add a person"))];
  const mine = u.id != null && [el("h2", {}, "Your password"), el("p", {}, "Changing it signs you out everywhere else."), el("div", {style: {maxWidth: "340px"}}, passwordForm()),
    el("h2", {}, "Two-factor sign-in"), el("p", {}, u.sso ? "You signed in with your work account, which has its own second step." : u.two_factor ? "On. Signing in with your password also needs a code from your phone." : "Off. With it, a stolen password is not enough to get in."),
    u.two_factor ? el("button", {class: "btn quiet", onclick: () => { const d = dialog("Turn off two-factor sign-in?", null, el("form", {onsubmit: submit(async v => { await api("/api/2fa/off", v); d.close(); say("Turned off"); await load(); })}, field("Your password", el("input", {name: "password", type: "password", required: true, autocomplete: "current-password"})), buttons("Turn off", "danger"))); }}, "Turn off")
      : el("button", {class: "btn quiet", onclick: act(async () => { const d = dialog("Two-factor sign-in", null, await twoFactorForm(codes => { d.close(); recovery(codes, load); })); })}, "Turn on"),
    el("h2", {}, "API tokens"), el("p", {}, "Let a script or spreadsheet use Levi as you, with your role. See docs/API.md."),
    X.tokens.length ? el("table", {class: "simple"}, el("tbody", {}, X.tokens.map(t => el("tr", {}, el("td", {}, t.name), el("td", {class: "soft num"}, t.used ? "Last used " + moment(t.used) : "Never used"), el("td", {class: "r"}, el("button", {class: "link", onclick: () => confirmBox("Delete this token?", `Whatever uses "${t.name}" stops working at once.`, "Delete", async () => { await api("/api/tokens/delete", {id: t.id}); await load(); })}, "Delete")))))) : "",
    el("form", {class: "line", style: {display: "flex", marginTop: "12px"}, onsubmit: submit(async v => { const r = await api("/api/tokens/add", v); await load(); secretBox("Your new token", "Shown once. Keep it like a password.", r.token); })}, el("input", {name: "name", required: true, maxlength: 80, placeholder: "What is it for?", "aria-label": "Token name"}), el("button", {class: "btn quiet"}, "Create token"))];
  const log = admin && [el("h2", {}, "History"), el("p", {}, "Who did what. It cannot be edited here."), X.audit.length ? el("table", {class: "simple"}, el("tbody", {}, X.audit.map(a => el("tr", {}, el("td", {class: "soft num", style: {whiteSpace: "nowrap"}}, moment(a.ts)), el("td", {}, el("b", {}, a.who), " " + a.action + (a.target ? ": " + a.target : ""), a.detail && el("div", {class: "soft"}, a.detail)))))) : el("p", {class: "soft"}, "Nothing yet."),
    X.audit.length > 0 && X.audit.length % 100 === 0 && el("button", {class: "btn quiet", style: {marginTop: "12px"}, onclick: act(async () => { X.audit.push(...(await api("/api/audit?before=" + X.audit.at(-1).id)).entries); render(); })}, "Older")];
  const W = S.me.weekly, weekly = [el("h2", {}, "Weekly email"), el("p", {}, "Follow-ups due, new matches in your views, possible sales and big movers. One email on Monday morning, and none when nothing happened."),
    !W.ready ? el("p", {class: "soft"}, "Email is not set up on the server. Whoever runs it sets SMTP_HOST and SMTP_FROM (see docs/DEPLOY.md).") : W.on ? el("div", {class: "row"}, el("span", {}, `On, to ${W.to}. ${W.next ? "Next: " + moment(W.next) + "." : "No schedule yet: an admin can add one under Activity."}`),
      el("button", {class: "btn quiet", onclick: act(async () => { const r = await api("/api/weekly/now", {}); say(r.sent ? "Sent" : "Nothing new to tell, so no email"); })}, "Send me one now"), el("button", {class: "link", onclick: act(async () => { await api("/api/weekly", {on: false}); say("Turned off"); await load(); })}, "Turn off"))
      : el("form", {class: "line", style: {display: "flex"}, onsubmit: submit(async v => { await api("/api/weekly", {on: true, to: v.to}); say("On"); await load(); })}, u.id == null && el("input", {name: "to", type: "email", required: true, placeholder: "you@example.com", "aria-label": "Your email"}), el("button", {class: "btn quiet"}, "Send me the weekly email"))];
  return el("div", {class: "page"}, team, tastes(X.taste), assistants(X.connect), weekly, mine, log, el("p", {class: "soft", style: {marginTop: "40px"}}, "Levi " + S.me.version));
}

/* what the firm's own decisions say about its taste */
function tastes(t) {
  const n = t.yes + t.no, tell = t.auc == null ? "" : ` Predicting each decision from the others puts the right company first ${pct(t.auc)} of the time; 50% is chance.`;
  return [el("h2", {}, "What Levi has learned from you"), el("p", {}, "Contacting a company counts as yes, passing as no, and the reasons you give say what to learn. It adds a “For us” column and never changes alpha."),
    el("p", {class: "num"}, `${plural(n, "decision")} so far: ${t.yes} contacted, ${t.no} passed on.` + tell),
    !t.active && el("p", {class: "soft"}, t.why.startsWith("not enough") ? `Levi starts looking at ${t.needed}, with at least ${t.needed_each} of each. A clear pattern usually takes about 100.` : t.why === "turned off" ? "Turned off." : `Not used yet: ${t.why}. It needs ${pct(t.bar)}.`),
    t.active && [el("table", {class: "simple num"}, el("thead", {}, el("tr", {}, ["What moves a company", "Points", "Contacted", "Passed"].map((h, i) => el("th", {class: i ? "r" : ""}, h)))), el("tbody", {}, t.rules.map(r => el("tr", {}, el("td", {}, cap(r.what)), el("td", {class: "r"}, (r.points > 0 ? "+" : "") + r.points), el("td", {class: "r"}, String(r.yes)), el("td", {class: "r"}, String(r.no)))))),
      el("h3", {}, "The top of your list now"), el("table", {class: "simple num"}, el("thead", {}, el("tr", {}, ["Company", "Place", "By alpha alone", "Why"].map(h => el("th", {}, h)))), el("tbody", {}, t.moves.map(m => el("tr", {}, el("td", {}, el("button", {class: "name", onclick: () => openCo(m.id)}, m.name)), el("td", {}, String(m.now)), el("td", {}, String(m.was)), el("td", {class: "soft"}, m.why.join(", "))))))],
    can("analyst") && (t.active || t.why === "turned off") && el("div", {style: {marginTop: "14px"}}, el("button", {class: "btn quiet", onclick: act(async () => { await api("/api/taste", {on: !t.on}); await load(); })}, t.on ? "Turn it off" : "Turn it on"))];
}

/* ---------- call list ---------- */
const callSaid = r => r.result && el("div", {class: "said"}, el("b", {}, r.result.label + (r.result.final || r.result.tries < 2 ? "" : ` (${r.result.tries} times)`)), el("span", {class: "soft"}, " · " + day(r.result.ts) + (r.result.who ? " · " + r.result.who : "")), r.result.note && el("div", {class: "soft"}, r.result.note));
function callResult(r) {
  const send = async (body, text) => { const at = [...document.querySelectorAll("#list .log")].findIndex(b => b.closest("tr").dataset.id === String(r.id)); await api("/api/calls/result", {id: r.id, ...body}); d.close(); say(text); await load(); const all = document.querySelectorAll("#list .log"); all[Math.min(at, all.length - 1)]?.focus({preventScroll: true}); };
  const d = dialog("How did the call to " + r.name + " go?", null, el("form", {onsubmit: submit(v => send(v, v.outcome === "no_answer" ? "Noted. " + r.name + " stays on the list" : "Noted. " + r.name + " is under Called"))},
    el("div", {class: "why", role: "radiogroup", "aria-label": "Result"}, Object.entries(S.calls.outcomes).map(([k, t]) => el("label", {class: "chip"}, el("input", {type: "radio", name: "outcome", value: k, required: true}), t))),
    field("Note, if you like", el("input", {name: "note", maxlength: 500, autocomplete: "off"})), el("p", {class: "soft"}, "This is kept as what you were told. It does not change the company's status or ownership."),
    r.result && el("p", {class: "soft"}, `Last result: ${r.result.label.toLowerCase()}, ${day(r.result.ts)}. `, el("button", {type: "button", class: "link", onclick: act(() => send({undo: true}, "Took back the last result"))}, "Take it back")), buttons("Save")));
}
function importResults() {
  const d = dialog("Read results from a spreadsheet", "Download the call list, fill in the result column, save it as CSV and choose it here. Reading the same file twice adds nothing.", el("form", {onsubmit: submit(async v => {
    const r = await api("/api/calls/import", {csv: await v.file.arrayBuffer().then(b => { try { return new TextDecoder("utf-8", {fatal: true}).decode(b); } catch { return new TextDecoder("windows-1252").decode(b); } })}); d.close(); await load();
    const told = `${plural(r.added.length, "result")} recorded, ${r.same} recorded before.`; if (!r.problems.length) return say(told);
    dialog("Some lines need a look", told + " These were not recorded:", el("ul", {class: "lines"}, r.problems.map(p => el("li", {}, el("b", {}, `Line ${p.line}, ${p.company || "no name"}`), `: “${p.result}”. ${cap(p.why)}`))), el("div", {class: "end"}, el("button", {class: "btn", onclick: closing}, "Done"))); })},
    field("CSV file", el("input", {name: "file", type: "file", accept: ".csv,text/csv", required: true})), buttons("Read it")));
}
/* was the list right? shares only where there are enough calls */
function callReport(r) {
  const share = g => g.share == null ? el("span", {class: "soft"}, "Too few calls") : [pct(g.share), el("span", {class: "soft"}, ` (${pct(g.low)} to ${pct(g.high)})`)], stat = (t, v) => el("div", {class: "stat"}, el("span", {}, t), el("b", {class: "num"}, v));
  return [el("div", {class: "stats three"}, stat("Called", String(r.called)), stat("Reached", String(r.reached)), stat("Good targets", String(r.good) + (r.share == null ? "" : ` (${pct(r.share)})`))),
    el("p", {class: "soft num"}, r.outcomes.filter(o => o.n).map(o => o.label + " " + o.n).join(" · "), r.share == null ? `. A share is shown from ${r.least} companies reached.` : `. The true share of good targets is likely between ${pct(r.low)} and ${pct(r.high)}.`),
    el("details", {class: "report"}, el("summary", {}, "Was the list right? Results by what Levi knew before the call"), !r.splits.some(s => s.sure) && el("p", {class: "soft"}, r.splits[0].says), el("table", {class: "simple num"}, el("thead", {}, el("tr", {}, ["", "Called", "Reached", "Good", "Share good"].map((h, i) => el("th", {class: i ? "r" : ""}, h)))),
      r.splits.map(s => el("tbody", {}, el("tr", {}, el("th", {colspan: 5, scope: "rowgroup"}, el("b", {}, s.title), r.splits.some(x => x.sure) && el("div", {}, s.says))), s.groups.map(g => el("tr", {}, el("td", {}, g.label), [g.called, g.reached, g.good].map(n => el("td", {class: "r"}, String(n))), el("td", {class: "r"}, share(g))))))),
      el("p", {class: "soft about"}, "Reached means the call settled what the company is, closed ones included. Each company counts once, by its newest result, with what Levi knew when it was recorded."))];
}
const tel = p => p && el("a", {href: "tel:+1" + p.replace(/\D/g, "")}, p);
function calls() {
  const d = S.calls, done = !!S.f.called, analyst = can("analyst"), reading = S.jobs.jobs.some(j => live(j) && j.kind === "read");
  const start = analyst && el("button", {class: "btn" + (d.read ? " quiet" : ""), disabled: reading, onclick: act(async () => { await startJob("read", {top: 500, thesis: S.f.thesis?.[0]}, "Finding and reading websites"); render(); })}, reading ? "Reading…" : d.read ? "Read again" : "Read their websites");
  if (!d.read && !d.called) return el("div", {class: "empty"}, el("h2", {}, "Who should you call first?"), el("p", {}, d.tracked ? "Levi visits each company's own website, slowly and politely, and picks out what matters to a buyer: family owned, how old, how many places, hiring, part of a group. Free, no AI, and every fact keeps its link." : "Track some companies first. The directory is a good place to start."), d.tracked ? start : el("button", {class: "btn", onclick: () => go("directory", {})}, "Open the directory"));
  return [el("div", {class: "bar-top"}, el("div", {class: "seg", role: "group", "aria-label": "Which companies"}, [["To call", d.to_call, false], ["Called", d.called, true]].map(([t, n, on]) => el("button", {"aria-pressed": String(done === on), onclick: () => refine({called: on ? 1 : null})}, `${t} (${n.toLocaleString()})`))), el("p", {class: "soft", style: {flex: "1 1 300px", maxWidth: "76ch"}}, done ? "Every company with a call result, newest first. What was said on a call is a claim: set the status yourself." : `${plural(d.total, "company", "companies")} to call, from ${plural(d.read, "website")} read and from staff plan filings. Then come those with only a phone number, those to look at first, and possibly sold ones. Left out: already sold, in your CRM, called with a result, contacted, passed on or marked do not contact.`),
      el("select", {"aria-label": "Thesis", value: S.f.thesis?.[0] || "", onchange: e => refine({thesis: e.target.value ? [e.target.value] : []})}, option("", "Every thesis"), S.board.facets.thesis.map(t => option(t.value, words(t.value)))), !done && d.total > 0 && el("a", {class: "btn quiet", href: "/api/calls/export" + (S.f.thesis?.[0] ? "?thesis=" + encodeURIComponent(S.f.thesis[0]) : "")}, "Download"), !done && d.total > 0 && menu("Print call pack", [5, 10, 20, 40].filter((n, i, a) => !i || a[i - 1] < d.total).map(n => el("a", {href: "/api/brief/pack?calls=" + n + (S.f.thesis?.[0] ? "&thesis=" + encodeURIComponent(S.f.thesis[0]) : ""), target: "_blank", rel: "noopener"}, n < d.total ? `The first ${n}` : `All ${d.total}`))),
      done ? analyst && el("button", {class: "btn quiet", onclick: importResults}, "Read results from a file") : start),
    done && d.called > 0 && callReport(d.report),
    d.rows.length ? el("table", {class: "board plain"}, el("thead", {}, el("tr", {}, el("th", {}, ""), el("th", {}, "Company"), el("th", {}, "What Levi read"), el("th", {class: "num", title: "Family owned 3, several locations 2, 25 years or older 2, hiring 1, service plans 1, part of a group −6"}, "Points"), el("th", {class: "hide-s"}, "Status"), analyst && el("th", {class: "hide-s"}, ""))),
      el("tbody", {}, d.rows.map((r, i) => el("tr", {"data-id": r.id}, el("td", {class: "soft num"}, String(i + 1)), el("td", {}, el("div", {class: "co"}, el("div", {}, el("button", {class: "name", onclick: () => openCo(r.id)}, r.name), flags({...r, tags: []}), el("div", {class: "soft"}, place(r)), r.also.length > 0 && el("div", {class: "soft"}, "Same website: " + r.also.join(", ")), el("div", {class: "tel"}, tel(r.site.phone), r.site.phone_from && el("span", {class: "soft"}, " from its filing"), analyst && el("button", {class: "btn quiet log", "aria-label": "Record the result of the call to " + r.name, onclick: () => callResult(r)}, "Result")), callSaid(r)))),
        el("td", {class: "says"}, r.site.facts.length ? r.site.facts.map(f => el("a", {class: "chip" + (f.kind === "group" ? " warn" : ""), href: f.url, target: "_blank", rel: "noopener noreferrer", title: f.quote ? "“" + f.quote + "”" : "From its staff plan filing. No website was read."}, f.text)) : el("span", {class: "soft"}, "Nothing useful"), r.site.unread && el("div", {class: "soft"}, "No website read, so check who owns it before you call")),
        el("td", {class: "num"}, r.site.unread ? "" : String(r.site.points)), el("td", {class: "hide-s"}, statusPick(r.id, r.status, r.name)), analyst && el("td", {class: "hide-s"}, el("button", {class: "btn quiet", onclick: act(() => compose(r.id, r.name))}, "Write")))))) : el("p", {class: "empty"}, done ? "No call has a result yet. Record one with the Result button beside a company, or read a filled-in spreadsheet." : "Nobody left to call here."),
    d.total > d.rows.length && el("p", {class: "soft"}, `The first ${d.rows.length} are shown.`), el("p", {class: "soft about"}, "Point at a fact to see the exact words, or open it to see the page. What a site says about its owner is a claim: check ownership before you call.")];
}

/* ---------- outreach: Levi drafts, a person sends ---------- */
async function compose(id, name, message) {
  const old = message && (await api("/api/outreach/fill?message=" + message)).message, m = old || await api("/api/outreach/fill?id=" + id), done = old && old.state !== "draft";
  let mid = old?.id; const form = el("form", {onsubmit: e => e.preventDefault()}), v = () => Object.fromEntries(new FormData(form));
  const save = async () => { mid = (await api("/api/outreach/save", mid ? {message: mid, ...v()} : {id, ...v()})).id; };
  const letter = async part => { const f = await api(`/api/outreach/fill?id=${id}&part=${part}`); form.subject.value = f.subject; form.body.value = f.body; };
  const mail = el("a", {class: "btn quiet", href: "#", onclick: e => { const x = v(); e.currentTarget.href = "mailto:?subject=" + encodeURIComponent(x.subject) + "&body=" + encodeURIComponent(x.body); }}, "Open in my email");
  form.append(...[el("div", {class: "pair"}, field("How", el("select", {name: "kind", value: m.kind || "email", disabled: done}, option("email"), option("letter"), option("call"))), field("Subject", el("input", {name: "subject", maxlength: 300, value: m.subject || "", readonly: done}))),
    field("Text", el("textarea", {name: "body", rows: 13, maxlength: 20000, readonly: done, value: m.body})), m.source && el("p", {class: "soft"}, "The first sentence comes from ", link("this page", m.source), "."),
    !done && [el("div", {class: "row"}, el("button", {type: "button", class: "link", onclick: act(() => letter("body"))}, "First letter"), el("button", {type: "button", class: "link", onclick: act(() => letter("follow_up"))}, "Reminder a week later"), S.me.ai && el("button", {type: "button", class: "link", onclick: act(async () => { await startJob("draft", {company: id}, "Drafting an email to " + name); d.close(); })}, "Draft it with AI")),
      el("p", {class: "soft"}, "Levi never sends anything. Send it yourself, then say so here, and Levi reminds you."),
      el("div", {class: "end wrap"}, el("button", {type: "button", class: "btn quiet", onclick: act(async () => { await save(); d.close(); say("Draft saved"); await load(); })}, "Save draft"), mail,
        el("label", {class: "tick"}, "Remind me after", el("input", {name: "days", type: "number", min: 0, max: 365, value: 7, style: {width: "64px"}}), "days"), el("button", {type: "button", class: "btn", onclick: act(async () => { const days = v().days; await save(); await api("/api/outreach/sent", {message: mid, follow_days: days}); d.close(); say("Noted. " + name + " is contacted"); await load(); })}, "I sent it"))]].flat(9).filter(Boolean));
  const d = dialog((done ? "Sent to " : "Write to ") + name, null, form); d.classList.add("wide");
}
function answer(m) {
  const d = dialog("What did " + m.name + " answer?", null, el("form", {onsubmit: submit(async v => { await api("/api/outreach/answered", {message: m.id, ...v}); d.close(); say("Noted"); await load(); })},
    el("div", {class: "why"}, Object.entries(S.outreach.answers).map(([k, t], i) => el("label", {class: "chip"}, el("input", {type: "radio", name: "answer", value: k, required: true, checked: !i}), t))), field("What they said, if you like", el("input", {name: "note", maxlength: 2000})),
    el("p", {class: "soft"}, "Interested moves it to the pipeline. Later sets a reminder in 90 days. Not interested passes on it. Asked not to be contacted blocks further drafts."), buttons("Save")));
}
function outreach() {
  const d = S.outreach, L = d.lists, analyst = can("analyst"), n = d.counts;
  const tpl = analyst && el("button", {class: "btn quiet", onclick: () => { const t = d.template, x = dialog("Your template", "Levi fills {company}, {city}, {state}, {sender} and {opening}: one true sentence from the company's website, with its source.", el("form", {onsubmit: submit(async v => { await api("/api/outreach/template", v); x.close(); say("Template saved"); await load(); })},
    field("Subject", el("input", {name: "subject", value: t.subject, maxlength: 300})), field("First letter", el("textarea", {name: "body", rows: 9, required: true, value: t.body})), field("Reminder a week later", el("textarea", {name: "follow_up", rows: 5, value: t.follow_up})), buttons("Save"))); x.classList.add("wide"); }}, "Edit the template");
  if (!n.draft && !n.sent) return el("div", {class: "empty"}, el("h2", {}, "Nothing written yet"), el("p", {}, "Levi drafts from your firm's template and one true sentence about the company. You send it from your own email, and Levi keeps track of answers and next steps."), el("div", {class: "row"}, el("button", {class: "btn", onclick: () => go("calls", {})}, "Pick from the call list"), tpl));
  const part = (t, rows, sub, buttons) => rows.length ? [el("h3", {}, `${t} (${rows.length})`), el("table", {class: "simple"}, el("tbody", {}, rows.map(m => el("tr", {}, el("td", {}, el("button", {class: "name", onclick: () => openCo(m.company_id)}, m.name), el("div", {class: "soft"}, [m.city, m.st].filter(Boolean).join(", "))),
    el("td", {}, el("button", {class: "link", onclick: act(() => compose(m.company_id, m.name, m.id))}, m.subject || cap(m.kind)), el("div", {class: "soft"}, [cap(m.kind), m.who].filter(Boolean).join(" · "))), el("td", {class: "num"}, sub(m)), el("td", {class: "r"}, analyst && buttons(m))))))] : "";
  const replied = m => el("button", {class: "btn quiet", onclick: () => answer(m)}, "They answered");
  return [el("div", {class: "bar-top"}, el("p", {class: "soft", style: {flex: "1 1 300px"}}, "Levi does not read your mailbox, so tell it when you sent something and when they answered."), tpl),
    el("div", {class: "stats num"}, [["Sent", n.sent], ["Answered", n.answered + (n.sent ? ` (${pct(n.answered / n.sent)})` : "")], ["Interested", d.said.interested], ["Time to follow up", n.due]].map(([t, v]) => el("div", {class: "stat"}, el("span", {}, t), el("b", {}, String(v))))),
    part("Time to follow up", L.due, m => "Due " + day(m.due), m => el("div", {class: "row end"}, el("button", {class: "btn quiet", onclick: act(() => compose(m.company_id, m.name))}, "Write again"), replied(m))),
    part("Drafts", L.draft, m => "Changed " + day(m.changed), m => el("button", {class: "link", onclick: () => confirmBox("Throw this draft away?", m.name, "Throw away", async () => { await api("/api/outreach/discard", {message: m.id}); await load(); })}, "Throw away")),
    part("Waiting for an answer", L.waiting, m => ["Sent " + day(m.sent), m.due && el("div", {class: "soft"}, "Reminder " + day(m.due))], replied),
    part("Answered", L.answered, m => [d.answers[m.answer], el("div", {class: "soft"}, day(m.answered))], () => "")];
}

/* ---------- add-ons: who is near a company we own ---------- */
async function nearby() {
  const p = await api("/api/near"), id = S.f.id || p.platforms[0]?.id; S.states ||= await api("/states.json");
  if (!id) return p;
  return api("/api/near?" + new URLSearchParams({miles: 50, ...tidy(S.f), id})).catch(e => { if (!e.told) throw e; return {...p, id, error: e.message}; });
}
function addons() {
  const d = S.addons, analyst = can("analyst"), f = S.f;
  const choose = () => { const list = el("div", {class: "row", style: {marginTop: "12px"}}); let t; dialog("Which company do you own?", "It must be one of your tracked companies.", el("form", {onsubmit: e => e.preventDefault()}, el("input", {type: "search", autofocus: true, placeholder: "Search your companies", "aria-label": "Search your companies", oninput: e => { clearTimeout(t); const q = e.target.value; t = setTimeout(guard(async () => {
      const b = await api("/api/board?status=new|watching|contacted|pipeline|passed&q=" + encodeURIComponent(q)); list.replaceChildren(...b.rows.slice(0, 8).map(r => el("button", {type: "button", class: "btn quiet", onclick: act(async ev => { await api("/api/company/mark", {id: r.id, what: "owned", on: true}); closing(ev); await go("addons", {id: String(r.id)}); })}, r.name))); }), 180); }})), list); };
  if (!d.platforms.length && !d.company && !d.error) return el("div", {class: "empty"}, el("h2", {}, "Find add-ons near a company you own"), el("p", {}, "Choose the company, and Levi shows smaller ones in the same trade around it: the ones you track and those in the US directory."), analyst && el("button", {class: "btn", onclick: choose}, "Choose a company"));
  const c = d.company, top = el("div", {class: "bar-top"}, el("select", {"aria-label": "Company you own", value: String(c?.id || d.id), onchange: e => go("addons", {id: e.target.value})}, [...d.platforms, ...(c && !d.platforms.some(x => x.id === c.id) ? [c] : [])].map(x => option(String(x.id), x.name))),
    el("select", {"aria-label": "Distance", value: f.miles || "50", onchange: e => refine({miles: e.target.value})}, [25, 50, 100, 200, 400].map(m => option(String(m), `within ${m} miles`))), el("label", {class: "tick"}, el("input", {type: "checkbox", checked: f.bigger === "1", onchange: e => refine({bigger: e.target.checked ? "1" : ""})}), "Larger ones too"), analyst && el("button", {class: "btn quiet", style: {marginLeft: "auto"}, onclick: choose}, "Choose another"));
  if (d.error) return [top, el("p", {class: "notice"}, d.error + ".")];
  const trade = el("form", {class: "line", style: {display: "flex"}, onsubmit: submit(async v => { const i = (await api("/api/directory/industries?q=" + encodeURIComponent(v.q))).industries[0]; if (!i) throw Error("No industry of that name"); await refine({naics: i.code}); })}, el("input", {name: "q", required: true, placeholder: "e.g. hvac", "aria-label": "Industry"}), el("button", {class: "btn quiet"}, "Use this industry"));
  if (!d.industries.length) return [top, el("p", {}, `Levi does not know what ${c.name} does. Name its industry:`), trade];
  const free = d.rows.filter(r => !r.id);
  return [top, el("p", {}, el("b", {class: "num"}, d.total.toLocaleString()), ` ${d.size_known && f.bigger !== "1" ? "smaller " : ""}${d.total === 1 ? "company" : "companies"} in ${d.industries.map(i => i.title.toLowerCase()).join(" or ")} around ${c.name}.`, d.left_out ? el("span", {class: "soft"}, ` ${plural(d.left_out, "larger one")} left out.`) : "", !d.size_known && el("span", {class: "soft"}, ` The size of ${c.name} is not known, so larger ones are included.`), !d.directory && el("span", {class: "soft"}, " Only companies you track: load the directory to see the rest."), d.rows.length < d.total && el("span", {class: "soft"}, ` The nearest ${d.rows.length} are shown.`)),
    d.rows.length ? map(d) : "", S.picked.size > 0 && el("div", {class: "selected"}, el("b", {}, plural(S.picked.size, "company", "companies") + " selected"), el("button", {class: "btn", onclick: () => { S.market = {industries: d.industries}; addFromDirectory("add-ons for " + c.name); }}, "Add to targets"), el("button", {class: "btn", onclick: () => { S.picked.clear(); render(); }}, "Deselect")),
    d.rows.length ? el("table", {class: "board plain"}, el("thead", {}, el("tr", {}, analyst && el("th", {}, el("input", {type: "checkbox", "aria-label": "Select every company not yet tracked", checked: free.length > 0 && free.every(r => S.picked.has(r.firm)), onchange: e => { free.forEach(r => e.target.checked ? S.picked.add(r.firm) : S.picked.delete(r.firm)); render(); }})), el("th", {}, "Company"), el("th", {class: "num"}, "Miles"), el("th", {class: "num hide-s"}, "People"), el("th", {class: "num"}, "Revenue estimate"))),
      el("tbody", {}, d.rows.map((r, i) => el("tr", {"data-near": i}, analyst && el("td", {}, r.id ? "" : el("input", {type: "checkbox", "aria-label": "Select " + r.name, checked: S.picked.has(r.firm), onchange: e => { e.target.checked ? S.picked.add(r.firm) : S.picked.delete(r.firm); render(); }})),
        el("td", {}, r.id ? el("button", {class: "name", onclick: () => openCo(r.id)}, r.name) : el("span", {class: "name"}, r.name), " ", r.id ? el("span", {class: "tag"}, "Tracked" + (r.status && r.status !== "new" ? ": " + r.status : "")) : "", r.sold ? el("span", {class: "flag"}, "Already sold") : "", el("div", {class: "soft clip"}, place(r))),
        el("td", {class: "num"}, String(r.miles)), el("td", {class: "num hide-s"}, people(r)), el("td", {class: "num"}, r.low ? usd(r.low) + " – " + usd(r.high) : "No estimate"))))) : el("p", {class: "empty"}, "None. Try a longer distance."),
    el("p", {class: "soft about"}, "Distances are between the middles of ZIP areas or towns. Headcount and payroll are from 2020-21 loan records and revenue is estimated from them; some of these companies have since closed or been sold. State outlines and positions: US Census.")];
}
/* state outlines, the circle, and a dot for each company. The table below says the same in words. */
function map(d) {
  const W = innerWidth < 700 ? 440 : 860, H = 430, [lat, lon] = d.company.at, k = Math.cos(lat * Math.PI / 180), scale = (H / 2 - 24) / (d.within / 69.05), n = (t, a, ...kids) => { const x = document.createElementNS(NS, t); for (const q in a) x.setAttribute(q, a[q]); x.append(...kids); return x; };
  const X = v => W / 2 + (v - lon) * k * scale, Y = v => H / 2 - (v - lat) * scale, svg = n("svg", {viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `Map: ${plural(d.rows.length, "company", "companies")} within ${d.within} miles of ${d.company.name}. The table below lists them.`});
  for (const [name, rings] of Object.entries(S.states)) for (const g of rings) { const pts = []; let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9; for (let i = 0; i < g.length; i += 2) { const x = X(g[i]), y = Y(g[i + 1]); pts.push(x.toFixed(1) + "," + y.toFixed(1)); x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
    if (x1 < 0 || x0 > W || y1 < 0 || y0 > H) continue; svg.append(n("polygon", {class: "land", points: pts.join(" ")})); }
  for (const [name, rings] of Object.entries(S.states)) { const g = rings.reduce((a, b) => b.length > a.length ? b : a), xs = g.filter((_, i) => !(i % 2)).map(X), ys = g.filter((_, i) => i % 2).map(Y), x = (Math.min(...xs) + Math.max(...xs)) / 2, y = (Math.min(...ys) + Math.max(...ys)) / 2; if (x > 20 && x < W - 20 && y > 20 && y < H - 10) svg.append(n("text", {class: "st", x, y}, name)); }
  svg.append(n("circle", {class: "reach", cx: W / 2, cy: H / 2, r: d.within / 69.05 * scale}));
  const tip = el("div", {class: "tip num", hidden: true}), used = {};
  const show = (e, text) => { const b = box.getBoundingClientRect(), q = e.target.getBoundingClientRect(); tip.textContent = text; tip.hidden = false; tip.style.left = Math.min(b.width - 130, Math.max(130, q.left - b.left + q.width / 2)) + "px"; tip.style.top = q.top - b.top - 30 + "px"; };
  [...d.rows].map((r, i) => [r, i]).reverse().forEach(([r, i]) => { if (!r.at) return; const at = r.at.join(), m = used[at] = (used[at] ?? -1) + 1, a = m * 2.4, far = m ? 4 + 3.4 * Math.sqrt(m) : 0; // companies in one ZIP area fan out around its middle
    const dot = n("circle", {class: r.id ? "dot ours" : "dot", cx: X(r.at[1]) + Math.cos(a) * far, cy: Y(r.at[0]) + Math.sin(a) * far, r: 4.5}); dot.addEventListener("pointerenter", e => show(e, `${r.name}: ${r.miles} miles` + (r.jobs ? `, ${people(r)} people` : ""))); dot.addEventListener("pointerleave", () => tip.hidden = true);
    dot.addEventListener("click", () => { const row = $(`tr[data-near="${i}"]`); row?.scrollIntoView({block: "center"}); row?.querySelector("button,input")?.focus(); }); svg.append(dot); });
  const towns = {}, taken = [[W / 2 + 60, H / 2]]; for (const r of d.rows) if (r.at && r.city) (towns[r.city] ||= []).push(r.at); // names of the towns with most companies, where there is room
  for (const [name, ats] of Object.entries(towns).sort((a, b) => b[1].length - a[1].length)) { const x = X(ats[0][1]), y = Y(ats[0][0]) + 21; if (taken.length > 9) break; if (name === d.company.city || taken.some(t => Math.abs(t[0] - x) < 90 && Math.abs(t[1] - y) < 26)) continue; taken.push([x, y]); svg.append(n("text", {class: "town", x, y}, name)); }
  svg.append(n("rect", {class: "home-mark", x: W / 2 - 6, y: H / 2 - 6, width: 12, height: 12, rx: 2}), n("text", {class: "lab", x: W / 2 + 12, y: H / 2 + 4}, d.company.name));
  const key = (cls, t) => el("span", {}, el("i", {class: cls}), t), box = el("div", {class: "map"}, svg, tip, el("div", {class: "legend"}, key("mark", "You own it"), d.rows.some(r => r.id) && key("ours", "You track it"), d.rows.some(r => !r.id) && key("", "In the directory"), el("span", {class: "soft"}, `Circle: ${d.within} miles`)));
  return box;
}

/* ---------- one company ---------- */
const openCo = guard(async id => { if (S.open !== id) S.tab = "overview"; const d = await api("/api/company?id=" + id); S.open = id; S.detail = d; writeHash(); render(); $("#detail").scrollTop = 0; });
function shut() { const id = S.open; S.open = S.detail = null; writeHash(); render(); $(`tr[data-id="${id}"] .name`)?.focus(); }
const reload = async () => { await load(); };

function chart(h) { // one point per day, last reading wins
  const pts = [...new Map(h.map(p => [new Date(p.ts * 1000).toDateString(), p])).values()];
  if (pts.length < 2) return null;
  const W = 400, H = 96, t0 = pts[0].ts, t1 = pts.at(-1).ts, vs = pts.map(p => Math.round(p.alpha * 10) / 10), lo = Math.max(0, Math.floor(Math.min(...vs) - 4)), hi = Math.min(100, Math.ceil(Math.max(...vs) + 4));
  const x = p => (p.ts - t0) / (t1 - t0) * W, y = p => H - (p.alpha - lo) / (hi - lo) * H, s = (t, a) => { const n = document.createElementNS(NS, t); for (const k in a) n.setAttribute(k, a[k]); return n; };
  const svg = s("svg", {viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img", "aria-label": `Alpha went from ${vs[0]} to ${vs.at(-1)} between ${day(t0)} and ${day(t1)}`});
  svg.append(s("line", {x1: 0, x2: W, y1: H, y2: H, stroke: "var(--line)", "vector-effect": "non-scaling-stroke"}), s("polyline", {points: pts.map(p => x(p) + "," + y(p)).join(" "), fill: "none", stroke: "var(--fill)", "stroke-width": 2, "stroke-linejoin": "round", "vector-effect": "non-scaling-stroke"}));
  const cross = s("line", {y1: 0, y2: H, stroke: "var(--ink2)", "vector-effect": "non-scaling-stroke", visibility: "hidden"}); svg.append(cross);
  const tip = el("div", {class: "tip num", hidden: true});
  svg.addEventListener("pointermove", e => { const b = svg.getBoundingClientRect(), q = (e.clientX - b.left) / b.width * W, p = pts.reduce((a, c) => Math.abs(x(c) - q) < Math.abs(x(a) - q) ? c : a);
    cross.setAttribute("x1", x(p)); cross.setAttribute("x2", x(p)); cross.setAttribute("visibility", "visible"); tip.textContent = p.alpha.toFixed(1) + " on " + day(p.ts); tip.style.left = Math.min(82, Math.max(18, x(p) / W * 100)) + "%"; tip.hidden = false; });
  svg.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
  return [el("h3", {}, "Alpha over time"), el("div", {class: "chart"}, svg, tip), el("div", {class: "soft num", style: {display: "flex", justifyContent: "space-between"}}, el("span", {}, day(t0) + ": " + vs[0]), el("span", {}, day(t1) + ": " + vs.at(-1)))];
}
const lines = (t, items, fn) => items && items.length ? [el("h3", {}, t), el("ul", {class: "lines"}, items.map(i => el("li", {}, fn(i))))] : null;

function company(d) {
  const c = d.company, s = d.score || {}, analyst = can("analyst"), id = d.id, name = c.name;
  const ai = (kind, text, doing) => el("button", {class: "btn quiet", disabled: !S.me.ai || !!busyWith(id, kind), title: S.me.ai ? "One AI call" : "Needs an AI model on the server", onclick: act(() => startJob(kind, {company: id}, doing + " " + name).then(render))}, busyWith(id, kind) ? "Working…" : text);
  const sale = d.sale, flagged = sale && sale.verdict !== "none";
  const news = d.events.filter(x => ["sale_process", "sold", "raised"].includes(x.kind) && !(flagged && sale.evidence.some(e => e.url === x.url)));
  const tabs = [["overview", "Overview"], ["evidence", "Evidence"], ["memo", "Memo"], ["notes", "Notes" + (d.touches.length ? ` (${d.touches.length})` : "")]];
  const move = e => { const i = tabs.findIndex(t => t[0] === S.tab) + ({ArrowRight: 1, ArrowLeft: -1}[e.key] || 0); if (e.key.startsWith("Arrow") && tabs[i]) { S.tab = tabs[i][0]; render(); $(".tabs [aria-selected=true]").focus(); } };
  return [el("div", {class: "top"}, el("div", {class: "co large"}, face(name), el("div", {}, el("h2", {}, name), el("p", {class: "soft"}, [c.category, place(c)].filter(Boolean).join(" · ")))),
      el("div", {class: "row noprint"}, menu(icon("more"), [el("a", {href: "/api/brief?id=" + id, target: "_blank", rel: "noopener"}, "Print brief"), el("a", {href: "/api/report?id=" + id}, "Download the report"), el("button", {onclick: () => print()}, "Print"), analyst && el("button", {onclick: () => editCompany(d)}, "Edit details"), analyst && Object.entries(S.me.crms).map(([k, t]) => el("button", {onclick: act(() => startJob("crm", {system: k, company: id}, "Sending " + name + " to " + t))}, "Send to " + t)),
        analyst && [["owned", d.owned, "We own this company", "We do not own this company"], ["no_contact", d.no_contact, "Do not contact them", "They may be contacted again"]].map(([what, on, a, b]) => el("button", {onclick: act(async () => { await api("/api/company/mark", {id, what, on: !on}); say("Saved"); await reload(); })}, on ? b : a)),
        can("admin") && el("button", {class: "bad", onclick: () => confirmBox("Delete " + name + "?", "Its scores, notes and history go too. This cannot be undone. To keep it but hide it, use the status Passed.", "Delete for good", async () => { await api("/api/company/delete", {id}); S.open = S.detail = null; writeHash(); say(name + " deleted"); await load(); })}, "Delete")], "btn quiet icon"), el("button", {class: "btn quiet icon", "aria-label": "Close", onclick: shut}, icon("close")))),
    (d.owned || d.no_contact || d.hooks.already_in_crm) && el("p", {}, d.owned && el("span", {class: "tag"}, "We own it"), d.no_contact && el("span", {class: "flag"}, "They asked not to be contacted"), d.hooks.already_in_crm && el("span", {class: "flag"}, "Already in your CRM: " + d.hooks.already_in_crm)),
    flagged && el("div", {class: "notice"}, el("b", {}, sale.label), sale.evidence.map(e => el("p", {}, e.buyer + (e.backing ? ` (owned by ${e.backing})` : "") + ": " + e.says + (e.why ? ". Not proven: " + e.why : "") + " ", e.url && link("Source", e.url))),
      analyst && el("button", {class: "link", onclick: () => { const x = dialog("This company was not sold", "Levi puts the score back and will not raise the same page again.", el("form", {onsubmit: submit(async v => { await api("/api/company/not-sold", {id, reason: v.reason}); x.close(); await reload(); })}, field("How do you know?", el("input", {name: "reason", required: true, maxlength: 500, autofocus: true, placeholder: "Spoke to the owner; same name, different company"})), buttons("Clear the flag"))); }}, "This is wrong")),
    news.map(w => el("p", {}, el("span", {class: "flag"}, d.kinds[w.kind]), " ", link(w.title, w.url))),
    el("div", {class: "stats three num"}, [["Alpha", s.levi_alpha, s.levi_alpha], ["Score", s.levi_score, s.levi_score], ["Evidence", s.coverage == null ? null : pct(s.coverage), (s.coverage || 0) * 100]].map(([t, v, w]) => el("div", {class: "stat"}, el("span", {}, t), el("b", {}, v ?? "n/a"), bar(w)))),
    el("dl", {class: "props"}, el("dt", {}, "Status"), el("dd", {}, statusPick(id, c.status, name)),
      S.people.length ? [el("dt", {}, "Owner"), el("dd", {}, el("select", {class: "bare", "aria-label": "Owner on our team", disabled: !analyst, value: d.assignee == null ? "" : String(d.assignee), onchange: guard(async e => { await api("/api/bulk", {ids: [id], assignee: e.target.value || null}); say("Owner changed"); await reload(); })}, option("", "Nobody yet"), S.people.map(p => option(String(p.id), p.name))))] : "",
      el("dt", {}, "Website"), el("dd", {}, c.website ? link(c.website.replace(/^https?:\/\/(www\.)?|\/$/g, ""), /^http/.test(c.website) ? c.website : "https://" + c.website) : el("span", {class: "soft"}, "Not known")),
      el("dt", {}, "Tags"), el("dd", {class: "row"}, d.tags.map(t => el("span", {class: "chip"}, t, analyst && el("button", {"aria-label": "Remove tag " + t, onclick: guard(async () => { await api("/api/bulk", {ids: [id], untag: t}); await reload(); })}, "✕"))),
        analyst && el("form", {onsubmit: submit(async v => { await api("/api/bulk", {ids: [id], tag: v.tag}); await reload(); })}, el("input", {class: "bare", name: "tag", size: 9, required: true, maxlength: 40, placeholder: "Add tag", "aria-label": "Add tag"}), el("button", {class: "btn", hidden: true}, "Add")))),
    d.fit && el("p", {class: "num", style: {marginTop: "10px"}}, el("b", {}, `${d.fit.fit.toFixed(1)} for us. `), el("span", {class: "soft"}, "From your past decisions: " + (d.fit.why.join(", ") || "nothing stands out") + ".")),
    analyst && el("div", {class: "row noprint", style: {marginTop: "10px"}}, d.owned ? el("button", {class: "btn quiet", onclick: () => go("addons", {id: String(id)})}, "Find add-ons nearby") : !d.no_contact && el("button", {class: "btn quiet", onclick: act(() => compose(id, name))}, "Write to them"), el("button", {class: "btn quiet", disabled: !!busyWith(id, "read"), onclick: act(() => startJob("read", {company: id}, "Reading the website of " + name).then(render))}, busyWith(id, "read") ? "Reading…" : "Read its website"), ai("enrich", "Research", "Researching"), ai("fill", "Fill missing facts", "Filling facts for"), el("button", {class: "btn quiet", disabled: !!busyWith(id, "owner"), onclick: act(() => startJob("owner", {company: id, ai: S.me.ai}, "Checking who owns " + name).then(render))}, busyWith(id, "owner") ? "Working…" : "Check ownership")),
    el("div", {class: "tabs noprint", role: "tablist", onkeydown: move}, tabs.map(([k, t]) => el("button", {role: "tab", "aria-selected": String(S.tab === k), tabindex: S.tab === k ? 0 : -1, onclick: () => { S.tab = k; render(); }}, t))),
    el("div", {role: "tabpanel"}, {overview, evidence, memo, notes}[S.tab](d))];
}
const busyWith = (id, kind) => S.jobs?.jobs.find(j => live(j) && j.kind === kind && j.params.company === id);

function overview(d) {
  const e = d.explain, s = d.score || {}, f = d.financials || {}, moves = (t, items) => items.length ? [el("h3", {}, t), el("div", {class: "kv num"}, items.map(i => [el("b", {}, (i.impact > 0 ? "+" : "") + i.impact), el("span", {}, i.name)]))] : null;
  const P = {love: "Customer love", heat: "Brand heat", discover: "Discoverability", velocity: "Operating velocity", moat: "Product and moat", dealability: "Deal-ability", financial: "Financial fit", risk: "Clean of risk"};
  const p = f.indicative_pnl;
  return [siteFacts(d), el("h3", {}, "Ownership"), el("p", {}, words(d.company.ownership?.replaceAll("_", " ") || "unknown") + ". ", el("span", {class: "soft"}, !d.sale ? "Not checked against known buyers yet." : d.sale.verdict === "none" ? `No sale found on the pages of ${d.sale.checked.buyers} buyers, as of ${day(d.sale.ts)}. That does not prove it is independent.` : ""), d.sale?.claim && el("span", {class: "soft"}, ` Its website says: "${d.sale.claim}"`)), d.look && el("p", {}, el("b", {}, "Look first. "), d.look[0] + ". ", link(d.look[1].includes("dol.gov") ? "Department of Labor" : "Its website", d.look[1])),
    f.mid && [el("h3", {}, "Revenue estimate"), el("p", {class: "num"}, el("b", {}, usd(f.low) + " – " + usd(f.high)), ` (${pct(f.confidence)} confident)`),
      el("p", {class: "soft num"}, `EBITDA ${usd(p.ebitda_range[0])} – ${usd(p.ebitda_range[1])}, from an industry margin, not reported by the company.`), p.filed_net_income != null && el("p", {class: "num"}, el("b", {}, `Its own filing shows a net ${p.filed_net_income < 0 ? "loss" : "income"} of ${usd(Math.abs(p.filed_net_income))}.`), " Trust that over the industry figure.")],
    s.pillars && [el("h3", {}, "Pillars"), el("div", {class: "pillars num"}, Object.entries(P).filter(([k]) => s.pillars[k] != null).map(([k, n]) => [el("span", {}, n), bar(s.pillars[k]), el("span", {style: {textAlign: "right"}}, String(Math.round(s.pillars[k])))])),
      Object.keys(P).some(k => s.pillars[k] == null) && el("p", {class: "soft", style: {marginTop: "8px"}}, "No evidence yet: " + Object.entries(P).filter(([k]) => s.pillars[k] == null).map(([, n]) => n.toLowerCase()).join(", ") + ".")],
    chart(d.history), moves("Lifting alpha", e.helping), moves("Holding it back", e.hurting),
    lines("Find out next", e.next.slice(0, 4), n => [el("b", {}, n.name), " ", el("span", {class: "soft num"}, `Alpha would land between ${n.if_bad} and ${n.if_good}. ${n.how}`)]),
    lines("Reasons to call now", d.hooks.hooks, h => [link(h.hook, h.source), h.date && el("span", {class: "soft"}, " " + h.date)]),
    [["pe_angle", "Why it could work"], ["red_flags", "Red flags"], ["buzz", "What people are saying"], ["growth_evidence", "Growth evidence"]].map(([k, t]) => d.about[k] && d.about[k].length !== 0 && [el("h3", {}, t), Array.isArray(d.about[k]) ? el("ul", {class: "lines"}, d.about[k].map(x => el("li", {}, String(x)))) : el("p", {}, String(d.about[k]))]),
    lines("Similar companies", d.similar, x => [el("button", {class: "name", onclick: () => openCo(x.id)}, x.name), " ", el("span", {class: "soft"}, x.category || "")])];
}
const siteFacts = d => d.site?.facts?.length ? [lines("What its website says", d.site.facts, f => [el("b", {}, f.text), " ", el("span", {class: "soft"}, link("“" + f.quote + "”", f.url))]), el("p", {class: "soft"}, `Read ${day(d.site.ts)}. These are the company's own words, so no score uses them.`)]
  : d.site ? [el("h3", {}, "What its website says"), el("p", {class: "soft"}, d.site.problem ? "Not read: " + d.site.problem + "." : "Nothing useful on the pages Levi read.")] : null;
function evidence(d) {
  const f = d.financials || {}, fd = d.fdd;
  const reg = d.register, dir = d.directory, out = [dir && !dir.filed && [el("h3", {}, "Payroll record"), el("p", {}, `${dir.legal}, ${dir.city}, ${dir.state}: ${dir.jobs || "an unknown number of"} people and about ${usd(dir.payroll)} payroll in ${dir.year}${dir.capped ? " or more" : ""}. `, link("Small Business Administration", dir.url)), dir.odd ? el("p", {class: "soft"}, "The headcount looks wrong for this payroll.") : "", el("p", {class: "soft"}, "Worked back from its pandemic loan. Matched by name and place, so check that it is the same company.")], d.plan && [el("h3", {}, "Staff plan"), el("p", {}, d.plan.now ? `${d.plan.now} people in ${d.plan.now_year}` + (d.plan.then ? `, ${d.plan.then} in ${d.plan.then_year}` : "") + (d.plan.as ? `, filed as ${d.plan.as}` : "") + ". " : `${d.plan.then} people in ${d.plan.then_year}. ` + (d.plan.gone_by ? `Not filed any more by ${d.plan.gone_by}. ` : "That was its last filing. "), link("Department of Labor", d.plan.url)),
      el("p", {class: "soft"}, d.plan.status === "ended" ? "That often follows a sale, and also a closure or a change of plan. Look before you call." : (d.plan.status === "new" ? "Another legal entity files it now, which can follow a sale. " : "") + "Counts people in its retirement or health plan, which is not always everybody. Matched by name and place.")], d.site_proof && [el("h3", {}, "Website"), el("p", {}, "Found by trying its name. The page " + d.site_proof + ".")], reg && [el("h3", {}, "Official register"), el("p", {}, `${reg.locations} registered locations in ${reg.state}, as ${reg.legal_name}. `, link("Registration", reg.url)), el("p", {class: "soft"}, "The register keeps old addresses, so the real number may be lower. No score uses it.")], lines("Checked facts", d.checked.added, i => [el("b", {}, cap(i.text)), (i.as_of || i.by) && el("span", {class: "soft"}, " " + [i.as_of, i.by && "found by " + i.by].filter(Boolean).join(", ")), el("br"), link("“" + i.quote + "”", i.url)]),
    lines("Not scored, check these yourself", d.checked.held, i => [link(cap(i.text), i.url), el("br"), el("span", {class: "soft"}, cap(i.why))]),
    f.mid && [el("h3", {}, "How revenue was estimated"), el("table", {class: "mini num"}, el("thead", {}, el("tr", {}, ["Method", "Range", "Basis"].map(h => el("th", {}, h)))), el("tbody", {}, f.methods.map(m => el("tr", {}, el("td", {}, cap(m.method.replaceAll("_", " "))), el("td", {}, usd(m.low) + " – " + usd(m.high)), el("td", {}, link(m.note, m.source)))))), (f.conflicts || []).map(x => el("p", {class: "soft"}, "Disagrees with the blend: " + x))],
    fd && [el("h3", {}, "Franchise filing"), el("p", {class: "soft"}, "Issued " + (fd.issued || "date not found") + ". ", link("Source", fd.source)), el("ul", {class: "lines num"}, fd.financials.revenue && el("li", {}, `Franchisor revenue ${usd(fd.financials.revenue)}` + (fd.financials.year ? ` in ${fd.financials.year}` : "") + (fd.financials.audited ? ", audited" : ", not confirmed as audited") + (fd.financials.net_income != null ? `; net ${fd.financials.net_income < 0 ? "loss" : "income"} ${usd(Math.abs(fd.financials.net_income))}` : "")),
      fd.outlets.total && (([y, o]) => el("li", {}, `${o.end} outlets at the end of ${y}, from ${o.start}`))(Object.entries(fd.outlets.total).at(-1)), fd.outlets.latest_year && el("li", {}, `${fd.outlets.latest_year.opened} opened, ${pct(fd.outlets.latest_year.closure_rate)} of franchised outlets closed`), fd.warnings.map(w => el("li", {class: "soft"}, w)))],
    lines("What happened", d.events, x => [el("span", {class: "soft"}, day(x.ts) + " · " + (d.kinds[x.kind] || x.kind)), el("br"), link(x.title, x.url)]), lines("Sources", d.sources, u => link(u, u))].flat(9).filter(Boolean);
  return out.length ? out : el("p", {class: "soft", style: {padding: "20px 0"}}, "No evidence collected yet. Use Research or Fill missing facts above.");
}
function memo(d) {
  const m = d.memo, go = can("analyst") && el("button", {class: "btn quiet noprint", disabled: !S.me.ai || !!busyWith(d.id, "memo"), onclick: act(() => startJob("memo", {company: d.id}, "Writing the memo").then(render))}, busyWith(d.id, "memo") ? "Writing…" : m ? "Write it again" : "Write a screening memo");
  if (!m) return el("div", {class: "empty", style: {paddingTop: "24px"}}, el("p", {}, "No memo yet. Levi writes a one-page screening memo from the evidence it holds, so research the company first." + (S.me.ai ? "" : " This needs an AI model on the server.")), go);
  const part = (t, x) => x && x.length ? [el("h3", {}, t), el("ul", {class: "lines"}, x.map(i => el("li", {}, i)))] : null;
  return el("div", {class: "prose"}, el("h3", {}, m.headline), el("p", {}, m.thesis), part("Why now", m.why_now), part("Value creation", m.value_creation), part("Key risks", m.key_risks), part("Questions for diligence", m.diligence_questions), m.outreach_hook && [el("h3", {}, "First line for the founder"), el("p", {}, m.outreach_hook)],
    el("p", {class: "soft", style: {margin: "18px 0"}}, (m.by ? `Written by ${m.by}. ` : "Written by AI from Levi's evidence. ") + "Check a claim against its source before relying on it."), go);
}
function notes(d) {
  return [can("analyst") && el("form", {class: "noprint", style: {marginTop: "16px"}, onsubmit: submit(async (v, form) => { await api("/api/note", {id: d.id, ...v}); form.reset(); say("Note saved"); await reload(); })},
      el("textarea", {name: "text", required: true, maxlength: 5000, "aria-label": "Note", placeholder: "What happened, or what to remember"}), el("div", {class: "line"}, el("select", {name: "kind", "aria-label": "Kind"}, ["note", "call", "email", "meeting"].map(k => option(k))), el("label", {class: "tick"}, "Follow up on", el("input", {name: "follow_up", type: "date"})), el("button", {class: "btn"}, "Save note"))),
    d.messages.length ? [el("h3", {}, "Outreach"), el("ul", {class: "lines"}, d.messages.map(m => el("li", {}, el("button", {class: "name", onclick: guard(() => compose(d.id, d.company.name, m.id))}, m.subject || cap(m.kind)), " ", el("span", {class: "soft"}, m.state === "draft" ? "Draft" : m.state === "sent" ? "Sent " + day(m.sent) : "Answered " + day(m.answered)))))] : "",
    d.touches.length ? el("ul", {class: "lines", style: {marginTop: "14px"}}, d.touches.map(t => el("li", {}, el("span", {class: "soft"}, [day(t.ts), cap(t.kind), t.who, t.due && "follow up " + day(t.due)].filter(Boolean).join(" · ")), el("div", {style: {whiteSpace: "pre-wrap"}}, t.body)))) : el("p", {class: "soft", style: {marginTop: "14px"}}, "No notes yet.")];
}
function editCompany(d) {
  const x = dialog("Edit " + d.company.name, null, el("form", {onsubmit: submit(async v => { await api("/api/company/edit", {id: d.id, ...v}); x.close(); say("Saved"); await reload(); })}, companyFields(d.company), buttons("Save")));
}

/* ---------- drawing and loading ---------- */
function render() {
  if (!$("#list")) return;
  mark(); sidebar();
  const n = (S.jobs?.jobs || []).filter(live).length, a = $("nav [data-page=activity]"); a.querySelector(".count")?.remove(); if (n) a.append(el("span", {class: "count num", title: plural(n, "job") + " running or waiting"}, String(n)));
  const page = {targets, directory, pipeline, home, activity, settings, calls, outreach, addons}[S.page], box = $("#list"), top = box.scrollTop, f = document.activeElement, typing = ["find", "ask"].includes(f?.id) && [f.value, f.selectionStart, f.id], asked = $("#ask")?.value;
  box.replaceChildren(...[page()].flat(9).filter(Boolean)); box.scrollTop = top;
  if (asked && $("#ask")) $("#ask").value = asked;
  if (typing) { const n = $("#" + typing[2]); if (n) { n.value = typing[0]; n.focus(); n.setSelectionRange(typing[1], typing[1]); } }
  const pane = $("#detail"), showing = !!S.detail; pane.hidden = !showing;
  const draft = pane.querySelector("textarea")?.value, was = pane.scrollTop, whose = pane.dataset.id;
  if (showing) { pane.replaceChildren(...[company(S.detail)].flat(9).filter(Boolean)); pane.dataset.id = S.detail.id; if (whose == S.detail.id) { pane.scrollTop = was; const t = pane.querySelector("textarea"); if (t && draft) t.value = draft; } }
  $("#body").className = "body" + (showing ? " open" : "");
  document.title = (S.detail ? S.detail.company.name + " · " : "") + "Levi";
}
const loadViews = async () => { S.views = (await api("/api/views")).views; };
async function loadLogs() { S.logText = Object.fromEntries(await Promise.all([...S.logs].map(async id => [id, (await api("/api/job?id=" + id)).log]))); }
async function loadJobs() {
  const before = new Map((S.jobs?.jobs || []).map(j => [j.id, j])); S.jobs = await api("/api/jobs"); if (S.logs.size) await loadLogs();
  return S.jobs.jobs.filter(j => !live(j) && before.has(j.id) && live(before.get(j.id)));
}
let loading = 0, marketTimer;
const again = guard(async () => { if (!S.me || S.page !== "directory" || !S.f.compare) return; if (document.activeElement?.tagName === "INPUT" || document.hidden) marketTimer = setTimeout(again, 4000); else await load(); });
async function load() {
  const turn = ++loading, page = S.page, want = [api("/api/board?" + (page === "targets" ? query() : ""))];
  if (page === "directory") want.push(api((S.f.compare ? "/api/markets?" : "/api/directory?") + query()));
  if (page === "pipeline") want.push(allRows());
  if (page === "calls") want.push(api("/api/calls?" + query()));
  if (page === "outreach") want.push(api("/api/outreach"));
  if (page === "addons") want.push(nearby());
  if (page === "home") want.push(api("/api/digest?days=7"));
  if (page === "settings") want.push(Promise.all([can("admin") ? api("/api/users") : {users: []}, S.me.user.id != null ? api("/api/tokens") : {tokens: []}, can("admin") ? api("/api/audit") : {entries: []}, api("/api/me"), api("/api/taste"), api("/api/connections")]));
  const [[board, more], people, , , detail] = await Promise.all([Promise.all(want), api("/api/people"), loadViews(), loadJobs(), S.open ? api("/api/company?id=" + S.open) : null]);
  if (turn !== loading) return; // a newer click already asked for something else
  S.board = board; S.people = people.people; S.detail = detail;
  clearTimeout(marketTimer);
  if (page === "directory") { S.marketF = S.f; if (S.f.compare) { S.markets = more; if (!more.loaded) S.market = more; if (more.working) marketTimer = setTimeout(again, 4000); } else S.market = more; }
  if (page === "pipeline") S.pipe = more;
  if (page === "home") S.digest = more;
  if (page === "settings") { S.set = {users: more[0].users, tokens: more[1].tokens, audit: more[2].entries, taste: more[4], connect: more[5]}; S.me = more[3]; }
  if (["calls", "outreach", "addons"].includes(page)) S[page] = more;
  render(); watchJobs();
}
async function allRows() { const out = []; for (let p = 1; ; p++) { const b = await api("/api/board?status=watching|contacted|pipeline|passed&page=" + p); out.push(...b.rows); if (p * b.page_size >= b.total) return out; } }

/* look again every 3 s while something runs, and refresh the screen when it is done */
let jobTimer;
function watchJobs() {
  clearTimeout(jobTimer); if (!S.jobs?.jobs.some(live)) return;
  jobTimer = setTimeout(guard(async () => { const done = await loadJobs(); if (!S.me) return;
    if (done.length) { const j = done[0]; say(`${j.label}${j.about ? " (" + words(j.about) + ")" : ""}: ${STATE[j.status].toLowerCase()}`); if (document.querySelector("dialog[open]")) watchJobs(); else await load(); }
    else { if (["activity", "home"].includes(S.page) || S.page === "directory" && !S.market?.loaded) render(); watchJobs(); } }), document.hidden ? 15000 : 3000);
}

addEventListener("popstate", guard(async () => { if (S.me) { readHash(); S.picked.clear(); await load(); } }));
addEventListener("keydown", e => {
  if (S.me && $("#rail") && (e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k" && !document.querySelector("dialog[open]")) { e.preventDefault(); return palette(); }
  if (!S.me || document.querySelector("dialog[open]") || e.metaKey || e.ctrlKey || e.altKey) return;
  const typing = /INPUT|TEXTAREA|SELECT/.test(e.target.tagName);
  if (e.key === "Escape" && S.open && !typing) shut();
  if (e.key === "?" && !typing && $("#rail")) shortcuts();
  if (e.key === "/" && !typing && $("#find")) { e.preventDefault(); $("#find").focus(); }
  if ((e.key === "j" || e.key === "k") && !typing && S.page === "targets" && S.board?.rows.length) { const ids = S.board.rows.map(r => r.id), i = ids.indexOf(S.open), n = ids[i < 0 ? 0 : i + (e.key === "j" ? 1 : -1)]; if (n) openCo(n).then(() => $(`tr[data-id="${n}"]`)?.scrollIntoView({block: "nearest"})); }
});
const start = guard(async () => { if (S.me.user.must_change) return firstPassword(); if (S.me.user.must_2fa) return firstTwoFactor();
  const asked = sessionStorage.getItem("connect"); if (asked) { sessionStorage.removeItem("connect"); history.replaceState(null, "", CONNECT + asked); }
  if (location.pathname === CONNECT) return connectPage(); readHash(); frame(); await load(); });
guard(async () => { S.me = await api("/api/me"); await start(); })();
