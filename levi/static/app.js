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
const link = (t, u) => /^https?:\/\//i.test(u || "") ? el("a", {href: u, target: "_blank", rel: "noopener noreferrer"}, t) : t;
const usd = v => v == null ? "n/a" : v >= 1e9 ? "$" + (v / 1e9).toFixed(1) + "B" : v >= 1e6 ? "$" + (v / 1e6).toFixed(v >= 1e8 ? 0 : 1) + "M" : "$" + Math.round(v / 1e3) + "k";
const pct = v => v == null ? "n/a" : Math.round(v * 100) + "%";
const day = t => new Date(t * 1000).toLocaleDateString(undefined, {day: "numeric", month: "short", year: "numeric"});
const moment = t => new Date(t * 1000).toLocaleString(undefined, {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"});
const cap = s => s ? s[0].toUpperCase() + s.slice(1) : "";
const words = s => cap(String(s || "").replaceAll("-", " "));
const plural = (n, one, many) => n.toLocaleString() + " " + (n === 1 ? one : many || one + "s");
const place = c => [c.city, c.state].filter(Boolean).join(", ");

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const S = {me: null, page: "targets", f: {}, board: null, open: null, tab: "overview", detail: null, picked: new Set(), views: [], people: [], jobs: null, showFilters: false, logs: new Set(), fresh: new Set(), marketF: {}};
const can = role => S.me.roles.indexOf(S.me.user.role) >= S.me.roles.indexOf(role);

/* ---------- talking to the server ---------- */
let sayTimer;
function say(text) { const s = $("#say"); s.textContent = text; s.hidden = false; clearTimeout(sayTimer); sayTimer = setTimeout(() => s.hidden = true, Math.max(3500, text.length * 70)); }
class SignedOut extends Error {}
async function api(path, body) {
  const r = await fetch(path, body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {})
    .catch(() => { throw Error("Levi is not answering. Check your connection, or that `levi serve` is still running."); });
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
  S.page = ["targets", "pipeline", "week", "activity", "settings", "directory"].includes(page) ? page : "targets";
  S.open = +p.company || null; delete p.company;
  for (const k of ["status", "state", "thesis", "tag", "ownership"]) if (p[k]) p[k] = p[k].split("|");
  S.f = p;
}
const query = (extra = {}) => { const p = new URLSearchParams(); for (const [k, v] of Object.entries({...S.f, ...extra})) if (v !== "" && v != null && v !== false) p.set(k, Array.isArray(v) ? v.join("|") : v === true ? 1 : v); return p.toString(); };
const go = guard(async (page, f) => { S.page = page; if (f) S.f = f; S.open = null; S.picked.clear(); writeHash(); await load(); $("#list").scrollTop = 0; });
const refine = guard(async change => { S.f = {...S.f, page: null, ...change}; writeHash(); await load(); });

/* ---------- small pieces ---------- */
const bar = v => el("div", {class: "bar"}, el("i", {style: {width: Math.max(0, Math.min(100, v || 0)) + "%"}}));
const field = (label, input) => el("label", {class: "field"}, label, input);
const option = (value, text, selected) => el("option", {value, selected}, text ?? cap(value));
const flags = r => [S.fresh.has(r.id) && el("span", {class: "tag new"}, "New here"), r.warning && el("span", {class: "flag"}, r.warning), r.in_crm && el("span", {class: "flag"}, "In CRM: " + r.in_crm), (r.tags || []).map(t => el("span", {class: "tag"}, t))];
function statusPick(id, current, name) {
  return el("select", {"aria-label": "Status of " + name, disabled: !can("analyst"), onclick: e => e.stopPropagation(), value: current,
    onchange: guard(async e => { await api("/api/status", {id, state: e.target.value}); say(name + " is now " + e.target.value); await load(); })}, S.me.statuses.map(s => option(s)));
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
  const box = el("div", {hidden: true}, items), b = el("button", {class: cls, "aria-haspopup": "true", "aria-expanded": "false"}, label), m = el("div", {class: "menu"}, b, box);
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
  const single = how.sso && el("a", {class: "btn", href: "/sso/start"}, "Sign in with your work account");
  const came = back && el("p", {class: "bad", role: "alert", style: {margin: "0 0 14px"}}, back === "unknown" ? "Your work account is fine, but nobody has added it here. Ask an admin." : "That did not work. Try again, or ask whoever runs Levi to look at its log.");
  if (!message && !how.password) return $("#app").replaceChildren(el("main", {class: "signin"}, el("h1", {}, "Levi"), came, single));
  $("#app").replaceChildren(el("main", {class: "signin"}, el("h1", {}, "Levi"), came,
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
  $("#app").replaceChildren(el("main", {class: "signin"}, el("h1", {}, "Levi"), el("p", {style: {marginBottom: "16px"}}, "Welcome, " + S.me.user.name + ". Choose your own password to finish setting up."),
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
  $("#app").replaceChildren(el("main", {class: "signin"}, el("h1", {}, "Levi"), el("p", {style: {marginBottom: "16px"}}, "Your team requires a second step at sign-in."), form));
}

/* ---------- the frame ---------- */
function frame() {
  const pages = [["targets", "Targets"], ["directory", "Directory"], ["pipeline", "Pipeline"], ["week", "This week"], ["activity", "Activity"]];
  $("#app").replaceChildren(el("div", {class: "shell"}, el("header", {}, el("h1", {}, "Levi"),
    el("nav", {"aria-label": "Pages"}, pages.map(([k, t]) => el("button", {"data-page": k, onclick: () => go(k, k === S.page ? {} : k === "directory" ? S.marketF : ["targets", "pipeline"].includes(k) && ["targets", "pipeline"].includes(S.page) ? S.f : {})}, t))),
    el("div", {class: "right"}, can("analyst") && el("button", {class: "btn", onclick: findCompanies}, "Find companies"),
      can("analyst") && menu("Add", [el("button", {onclick: addCompany}, "One company"), el("button", {onclick: searchRegister}, "Groups from the health-care register"), el("button", {onclick: () => importList(false)}, "A list (CSV)"), el("button", {onclick: () => importList(true)}, "Companies already in our CRM")]),
      menu(S.me.user.local ? "Settings" : S.me.user.name, [el("button", {onclick: () => go("settings", {})}, "Settings"),
        !S.me.user.local && el("button", {onclick: guard(async () => { await api("/api/logout", {}); signIn(); })}, "Sign out")]))),
    el("div", {class: "body", id: "body"}, el("aside", {id: "side", "aria-label": "Saved views"}), el("main", {id: "list", tabindex: "-1"}), el("aside", {id: "detail", hidden: true, "aria-label": "Company"}))));
}

/* ---------- directory: the whole market, before anyone tracks it ---------- */
const people = r => r.jobs ? r.jobs + (r.jobs >= 500 ? "+" : "") : "n/a";
function directory() {
  const d = S.market, f = S.f, analyst = can("analyst");
  if (!d.loaded) { const busy = S.jobs?.jobs.find(j => j.kind === "directory" && ["running", "waiting"].includes(j.status));
    return el("div", {class: "empty"}, el("h2", {}, busy ? "The directory is loading" : "Search about 700,000 US companies"),
      el("p", {}, busy ? "This takes some minutes. You can keep working." : "By industry, state and size, without AI. The list is free and official: companies that took a pandemic payroll loan over $150,000, with their headcount and payroll. Levi downloads it once, about 450 MB."),
      busy ? el("p", {class: "soft"}, busy.tail?.trim().split("\n").at(-1).slice(9) || "Waiting to start") : analyst ? el("button", {class: "btn", onclick: act(async () => { await startJob("directory", {}, "Loading the directory"); await load(); })}, "Load the directory") : el("p", {class: "soft"}, "Ask an analyst or admin to load it.")); }
  let t; const box = el("div", {class: "suggest", role: "listbox", hidden: true});
  const type = el("input", {type: "search", id: "trade", placeholder: "e.g. hvac, machine shops, 5617", "aria-label": "Industry", autocomplete: "off", oninput: e => { clearTimeout(t); const q = e.target.value.trim(); t = setTimeout(guard(async () => {
    const found = q ? (await api("/api/directory/industries?q=" + encodeURIComponent(q))).industries : [];
    box.replaceChildren(...found.map(i => el("button", {type: "button", role: "option", onclick: () => refine({naics: [...new Set([...codes, i.code])].join("|")})}, i.title, el("span", {class: "soft num"}, " " + i.code)))); box.hidden = !found.length; }), 180); },
    onkeydown: e => { if (e.key === "Enter") { e.preventDefault(); box.querySelector("button")?.click(); } if (e.key === "Escape") { e.stopPropagation(); box.hidden = true; } }});
  const codes = f.naics ? f.naics.split("|") : [], num = (k, attrs, scale = 1) => el("input", {type: "number", min: 0, step: "any", ...attrs, value: f[k] ? +f[k] / scale : "", onchange: e => refine({[k]: e.target.value === "" ? "" : String(+e.target.value * scale)})});
  const word = (k, attrs) => el("input", {type: "text", ...attrs, value: f[k] || "", onchange: e => refine({[k]: e.target.value.trim()})});
  const free = d.rows.filter(r => !r.tracked), top = Math.max(...d.sizes.map(s => s.n), 1), pages = Math.ceil(d.total / d.page_size);
  const head = (key, text, cls) => el("th", {class: cls, "aria-sort": (f.sort || "revenue") === key ? key === "name" ? "ascending" : "descending" : "none"}, el("button", {class: "sort", "data-on": (f.sort || "revenue") === key, onclick: () => refine({sort: key})}, text));
  return [el("div", {class: "filters first"},
      el("label", {}, "Industry", el("span", {class: "typed"}, type, box)), el("label", {}, "State", word("state", {maxlength: 60, placeholder: "TX, or TX|OK"})), el("label", {}, "City", word("city", {})), el("label", {}, "Name contains", word("name", {})),
      el("label", {}, "People", el("span", {class: "pair"}, num("min_jobs", {placeholder: "from", "aria-label": "People from"}), num("max_jobs", {placeholder: "to", "aria-label": "People to"}))),
      el("label", {}, "Revenue estimate, $M", el("span", {class: "pair"}, num("min_revenue", {placeholder: "from", "aria-label": "Revenue from, $M"}, 1e6), num("max_revenue", {placeholder: "to", "aria-label": "Revenue to, $M"}, 1e6))),
      el("label", {}, "Franchisees", el("select", {onchange: e => refine({franchise: e.target.value}), value: f.franchise || ""}, option("", "Any"), option("none", "Leave out"), option("only", "Only these")))),
    d.industries.length ? el("div", {class: "chips"}, d.industries.map(i => el("span", {class: "chip"}, i.title, el("button", {"aria-label": "Remove " + i.title, onclick: () => refine({naics: codes.filter(c => c !== i.code).join("|")})}, "✕"))), el("button", {class: "link", onclick: () => go("directory", {})}, "Clear all")) : "",
    el("div", {class: "market"}, el("div", {}, el("p", {class: "big num"}, d.total.toLocaleString()), el("p", {class: "soft"}, plural(d.total, "company", "companies").replace(/^[\d,]+ /, "") + " match"),
        d.top10_share >= .01 && d.total > 10 && el("p", {class: "soft"}, `The ten largest employ ${Math.round(d.top10_share * 100)}% of the people.`), d.census_firms_20_to_499 && el("p", {class: "soft"}, `Census counts ${d.census_firms_20_to_499.toLocaleString()} US firms with 20 to 499 people here.`)),
      el("table", {class: "sizes"}, el("caption", {}, "By number of people"), el("tbody", {}, d.sizes.map(s => el("tr", {}, el("th", {scope: "row"}, s.size), el("td", {}, bar(s.n / top * 100)), el("td", {class: "num"}, s.n.toLocaleString()))))),
      el("div", {class: "where"}, el("p", {class: "soft"}, "Where they are"), el("div", {class: "chips"}, d.states.slice(0, 12).map(s => el("button", {class: "chip", onclick: () => refine({state: s.state})}, s.state + " ", el("span", {class: "num soft"}, s.n.toLocaleString())))))),
    S.picked.size > 0 && el("div", {class: "selected"}, el("b", {}, plural(S.picked.size, "company", "companies") + " selected"), el("button", {class: "btn", onclick: addFromDirectory}, "Add to targets"), el("button", {class: "btn", onclick: () => { S.picked.clear(); render(); }}, "Deselect")),
    d.rows.length ? el("table", {class: "board plain"}, el("thead", {}, el("tr", {}, analyst && el("th", {class: "pick"}, el("input", {type: "checkbox", "aria-label": "Select all on this page", checked: free.length > 0 && free.every(r => S.picked.has(r.id)), onchange: e => { free.forEach(r => e.target.checked ? S.picked.add(r.id) : S.picked.delete(r.id)); render(); }})), head("name", "Company"), head("jobs", "People", "num"), head("revenue", "Revenue estimate", "num"))),
      el("tbody", {}, d.rows.map(r => el("tr", {}, analyst && el("td", {class: "pick"}, r.tracked ? "" : el("input", {type: "checkbox", "aria-label": "Select " + r.name, checked: S.picked.has(r.id), onchange: e => { e.target.checked ? S.picked.add(r.id) : S.picked.delete(r.id); render(); }})),
        el("td", {}, r.tracked ? el("button", {class: "name", onclick: guard(async () => { await go("targets", {}); await openCo(r.tracked); })}, r.name) : el("span", {class: "name"}, r.name), el("div", {class: "soft"}, [r.industry, r.city + ", " + r.state].filter(Boolean).join(" · ")), el("div", {}, r.tracked ? el("span", {class: "tag"}, "Tracked") : "", r.franchise ? el("span", {class: "tag"}, "Franchisee: " + r.franchise) : "", r.esop ? el("span", {class: "tag"}, "Employee-owned") : "")),
        el("td", {class: "num"}, people(r), r.odd ? el("div", {class: "soft"}, "doubtful") : ""), el("td", {class: "num"}, r.low ? usd(r.low) + " – " + usd(r.high) : "n/a"))))) : el("p", {class: "empty"}, "No company matches. Try a wider size or another industry."),
    pages > 1 && el("div", {class: "pager"}, el("button", {class: "btn quiet", disabled: d.page <= 1, onclick: () => refine({page: String(d.page - 1)})}, "Previous"), el("span", {class: "soft"}, `Page ${d.page} of ${pages.toLocaleString()}`), el("button", {class: "btn quiet", disabled: d.page >= Math.min(pages, 1000), onclick: () => refine({page: String(d.page + 1)})}, "Next")),
    el("p", {class: "soft about"}, "Headcount and payroll are from 2020-21 loan records (", link("Small Business Administration", d.loaded.source), "). Revenue is estimated from payroll; for listed companies with $5M to $100M, the true figure was inside the range about seven times in ten; private firms may fit less well. Not every company took a loan, and some have since closed or been sold.")];
}
function addFromDirectory() {
  const ids = [...S.picked], trade = S.market.industries[0]?.title, suggest = [trade?.toLowerCase(), S.f.state].filter(Boolean).join(" ");
  const d = dialog("Track " + plural(ids.length, "company", "companies"), "They join your targets with their payroll record and a revenue estimate.", el("form", {onsubmit: submit(async v => {
    const r = await api("/api/directory/add", {ids, thesis: v.thesis}); if (v.sites) await api("/api/jobs/add", {kind: "sites", params: {thesis: r.thesis}}); d.close(); S.picked.clear();
    say(plural(r.added, "company", "companies") + " added" + (r.tracked ? `, ${r.tracked} already tracked` : "")); await go("targets", {thesis: [r.thesis]}); })},
    field("Thesis they belong to", thesisInput(suggest, true)), el("label", {class: "tick"}, el("input", {type: "checkbox", name: "sites", checked: true}), " Look for their websites, free"), buttons("Add to targets")));
}

/* ---------- targets ---------- */
function sidebar() {
  const same = f => JSON.stringify(Object.entries(tidy(f)).sort()) === JSON.stringify(Object.entries(tidy(S.f)).sort());
  const item = (name, f, right, extra) => el("div", {class: "side-item", "aria-current": String(same(f))}, el("button", {onclick: extra?.open || (() => go("targets", f))}, el("span", {title: name}, name), right), extra?.del);
  const me = S.me.user.id;
  $("#side").replaceChildren(
    item("All targets", {}, el("span", {class: "soft num"}, String(S.board.tracked))),
    me != null ? item("Assigned to me", {assignee: String(me)}) : "",
    item("Founder owned, not sold", {ownership: ["founder"], hide_sold: "1"}),
    ...(S.views.length ? [el("h3", {}, "Saved views"), ...S.views.map(v => item(v.name, asText(v.filters), v.new ? el("span", {class: "count num", title: plural(v.new, "new match", "new matches")}, "+" + v.new) : el("span", {class: "soft num"}, String(v.total)), {
      open: guard(async () => { S.fresh = new Set((await api("/api/views/seen", {id: v.id})).new); await go("targets", asText(v.filters)); }),
      del: (v.mine || can("admin")) && el("button", {class: "del", "aria-label": "Delete view " + v.name, onclick: () => confirmBox("Delete this view?", `"${v.name}" goes away for everyone. The companies stay.`, "Delete", async () => { await api("/api/views/delete", {id: v.id}); await loadViews(); sidebar(); })}, "✕")}))] : []),
    ...(S.board.facets.tag.length ? [el("h3", {}, "Tags"), ...S.board.facets.tag.map(t => item(t.value, {tag: [t.value]}, el("span", {class: "soft num"}, String(t.n))))] : []));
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
  for (const [k, t] of [["hide_crm", "Not in our CRM"], ["hide_sold", "Not already sold"], ["has_memo", "Has a memo"]]) if (f[k]) add(t, {[k]: ""});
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
    el("div", {class: "checks"}, tick("hide_sold", "Hide already sold"), tick("hide_crm", "Hide companies in our CRM"), tick("has_memo", "Only with a memo")));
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
  return [el("div", {class: "bar-top"}, search, el("button", {class: "btn quiet", "aria-expanded": String(S.showFilters), onclick: () => { S.showFilters = !S.showFilters; render(); }}, "Filters" + (active ? ` (${active})` : "")),
      menu("Export", [el("a", {href: "/api/export?" + query({page: null})}, `Spreadsheet, ${plural(b.total, "company", "companies")}`), S.me.crm_formats.map(x => el("a", {href: "/api/export?" + query({page: null, format: x})}, "For " + (x === "hubspot" ? "HubSpot" : cap(x))))])),
    S.showFilters && filterPanel(), chips(), S.picked.size > 0 && bulkBar(),
    !b.rows.length ? el("div", {class: "empty"}, el("h2", {}, "No company matches"), el("p", {}, "Loosen a filter, or look for new companies of this kind."), el("button", {class: "btn quiet", onclick: () => go("targets", {})}, "Clear all filters")) :
      el("table", {class: "board"}, el("thead", {}, el("tr", {}, analyst && el("th", {class: "hide-s"}, el("input", {type: "checkbox", checked: !!all, "aria-label": "Select every company on this page", onchange: e => { b.rows.forEach(r => e.target.checked ? S.picked.add(r.id) : S.picked.delete(r.id)); render(); }})),
          head("name", "Company"), head("alpha", "Alpha", "", "Quality, discounted by how known the company already is to buyers"), head("score", "Score", "r hide-s hide-m"), head("revenue", "Revenue estimate", "r"),
          head("coverage", "Evidence", "r hide-s hide-m", "Share of the signals Levi has evidence for"), S.people.length ? el("th", {class: "hide-s hide-m"}, "Owner") : "", el("th", {class: "hide-s"}, "Status"))),
        el("tbody", {}, b.rows.map(r => el("tr", {"data-id": r.id, "aria-selected": String(S.open === r.id), onclick: () => openCo(r.id)},
          analyst && el("td", {class: "hide-s", onclick: e => e.stopPropagation()}, el("input", {type: "checkbox", checked: S.picked.has(r.id), "aria-label": "Select " + r.name, onchange: e => { e.target.checked ? S.picked.add(r.id) : S.picked.delete(r.id); render(); }})),
          el("td", {}, el("button", {class: "name"}, r.name), el("div", {class: "soft"}, [r.category, place(r)].filter(Boolean).join(" · ")), flags(r)),
          el("td", {}, el("div", {class: "alpha num"}, r.alpha.toFixed(1), bar(r.alpha))), el("td", {class: "r num hide-s hide-m"}, r.score.toFixed(1)),
          el("td", {class: "r num"}, r.rev_low ? usd(r.rev_low) + " – " + usd(r.rev_high) : el("span", {class: "soft"}, "n/a"), r.rev_low && el("div", {class: "soft"}, pct(r.rev_confidence) + " confident")),
          el("td", {class: "r num hide-s hide-m"}, pct(r.coverage)), S.people.length ? el("td", {class: "hide-s hide-m"}, r.assignee_name || "") : "", el("td", {class: "hide-s"}, statusPick(r.id, r.status, r.name)))))),
    b.total > b.page_size && el("div", {class: "pager num"}, el("span", {class: "soft"}, `${(b.page - 1) * b.page_size + 1} to ${Math.min(b.total, b.page * b.page_size)} of ${b.total.toLocaleString()}`),
      el("button", {class: "btn quiet", disabled: b.page <= 1, onclick: () => refine({page: b.page - 1})}, "Previous"), el("button", {class: "btn quiet", disabled: b.page >= last, onclick: () => refine({page: b.page + 1})}, "Next"))];
}
function bulkBar() {
  const ids = [...S.picked], done = async (body, text) => { await api("/api/bulk", {ids, ...body}); say(text); S.picked.clear(); await load(); };
  return el("div", {class: "selected"}, el("b", {}, plural(ids.length, "company", "companies") + " selected"),
    el("select", {"aria-label": "Move to", onchange: guard(e => done({status: e.target.value}, "Moved to " + e.target.value))}, option("", "Move to"), S.me.statuses.map(s => option(s))),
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
function findCompanies() {
  if (!S.me.ai) return dialog("Finding companies needs an AI model", "None is set up on the server yet. Whoever runs it can log in to Codex, or set OPENAI_API_KEY or ANTHROPIC_API_KEY, and restart Levi. Until then you can import lists, add companies and use every free check.", el("div", {class: "end", style: {marginTop: "16px"}}, el("button", {class: "btn", onclick: closing}, "OK")));
  const d = dialog("Find companies", "Levi searches the web, scores every company it finds, then researches the best ones. It runs in the background.", el("form", {onsubmit: submit(async v => {
    await api("/api/jobs/add", {kind: "run", params: v}); d.close(); say("Searching. Follow it under Activity"); await go("activity", {}); })},
    field("What kind of company?", thesisInput("", true)),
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
  const stages = S.me.statuses.filter(s => s !== "new"), rows = S.pipe;
  if (!rows.length) return el("div", {class: "empty"}, el("h2", {}, "Nothing in the pipeline yet"), el("p", {}, "Change a company's status in Targets and it appears here."), el("button", {class: "btn quiet", onclick: () => go("targets", {})}, "Go to targets"));
  return el("div", {class: "cols"}, stages.map(s => { const mine = rows.filter(r => r.status === s);
    return el("section", {"aria-label": cap(s)}, el("h3", {}, cap(s) + " ", el("span", {class: "soft num"}, String(mine.length))), mine.map(r => el("div", {class: "card"}, el("button", {class: "name", onclick: () => openCo(r.id)}, r.name),
      el("div", {class: "soft num"}, "Alpha " + r.alpha.toFixed(1) + (r.rev_low ? " · " + usd(r.rev_low) + " – " + usd(r.rev_high) : "")), r.assignee_name && el("div", {class: "soft"}, r.assignee_name), el("div", {}, flags(r)), el("div", {style: {marginTop: "6px"}}, statusPick(r.id, r.status, r.name))))); }));
}
function week(d) {
  const sec = (t, items, f, sub) => items.length ? [el("h3", {}, t, sub && el("span", {class: "soft", style: {fontWeight: 400}}, " " + sub)), el("ul", {class: "lines"}, items.map(i => el("li", {}, f(i))))] : [];
  const co = (id, name) => el("button", {class: "name", onclick: () => openCo(id)}, name), tells = Object.entries(d.tells);
  return el("div", {class: "page"}, el("h2", {}, "The last 7 days"), sec("Follow up", d.follow_ups, f => [co(f.id, f.name), " ", el("span", {class: "soft"}, f.why)]),
    sec("Best first calls", d.first_calls, r => [co(r.id, r.name), " ", el("span", {class: "soft num"}, "Alpha " + r.alpha + ". " + r.reasons.join("; "))]),
    tells.map(([k, items]) => sec(d.kinds[k][0], items, e => [co(e.company_id, e.name), " ", link(e.title, e.url), " ", el("span", {class: "soft"}, day(e.ts))], d.kinds[k][1])),
    sec("Movers", d.movers, m => [co(m.id, m.name), " ", el("span", {class: "num"}, (m.delta > 0 ? "up " : "down ") + Math.abs(m.delta) + " to " + m.alpha), " ", m.warning && el("span", {class: "flag"}, cap(m.warning))]),
    sec("New this week", d.new, r => [co(r.id, r.name), " ", el("span", {class: "soft num"}, "Alpha " + r.alpha)]),
    el("p", {class: "soft", style: {marginTop: "20px"}}, tells.length ? "Headlines are sorted by rules and can be misread. Open the link before acting on one." : ["No news or hiring signals this week. ", can("analyst") && el("button", {class: "link", onclick: act(() => startJob("watch", {}, "Checking every company for news"))}, "Check for fresh ones now")]));
}

/* ---------- activity: jobs and schedules ---------- */
async function startJob(kind, params, text) { await api("/api/jobs/add", {kind, params}); say(text + ". You can keep working"); await loadJobs(); watchJobs(); if (S.page === "activity") render(); }
const STATE = {waiting: "Waiting", running: "Working", stopping: "Stopping", done: "Done", failed: "Did not work", stopped: "Stopped", interrupted: "Interrupted"};
const live = j => ["waiting", "running", "stopping"].includes(j.status);
function activity() {
  const J = S.jobs, analyst = can("analyst"), admin = can("admin");
  const when = s => (s.every === "day" ? "Every day" : "Every " + WEEKDAYS[s.weekday]) + " at " + String(s.hour).padStart(2, "0") + ":00";
  return el("div", {class: "page"}, el("div", {class: "top"}, el("h2", {}, "Activity"), analyst && menu("Start", [
      el("button", {onclick: act(() => startJob("watch", {}, "Refreshing signals and news"))}, "Refresh signals and news"), el("button", {onclick: act(() => startJob("owner", {top: 500}, "Checking who owns the top companies"))}, "Check who owns the top 500 (free)"), el("button", {onclick: act(() => startJob("sites", {top: 500}, "Looking for missing websites"))}, "Find missing websites (free)"),
      S.me.hubspot && el("button", {onclick: act(() => startJob("hubspot", {}, "Syncing with HubSpot"))}, "Sync with HubSpot: read its companies, add our pipeline"),
      J.ai && el("button", {onclick: act(() => startJob("fill", {top: 20}, "Filling missing facts"))}, "Fill missing facts for the top 20"), admin && el("button", {onclick: act(() => startJob("backup", {}, "Backing up"))}, "Back up the database")])),
    !J.working && el("p", {class: "notice"}, "Background work is off: another copy of Levi is using this folder, or it stopped. Restart the server."),
    !J.jobs.length && el("p", {class: "soft", style: {padding: "20px 0"}}, "Nothing has run yet."),
    J.jobs.map(j => el("div", {class: "job"}, el("div", {class: "top"}, el("div", {}, el("b", {}, j.label), j.about && ": " + words(j.about), el("div", {class: "soft num"},
        el("span", {class: j.status === "failed" ? "bad" : j.status === "done" ? "good" : ""}, STATE[j.status]), " · " + j.who + " · " + moment(j.created) + (j.finished && j.started ? " · took " + took(j.finished - j.started) : "") + (j.calls ? " · " + plural(j.calls, "AI call") : ""))),
        el("div", {class: "row"}, el("button", {class: "btn quiet", "aria-expanded": String(S.logs.has(j.id)), onclick: guard(async () => { S.logs.has(j.id) ? S.logs.delete(j.id) : S.logs.add(j.id); await loadLogs(); render(); })}, S.logs.has(j.id) ? "Hide log" : "Log"),
          live(j) && analyst && el("button", {class: "btn quiet", disabled: j.status === "stopping", onclick: act(async () => { await api("/api/jobs/stop", {id: j.id}); say("It stops after the step it is on"); await loadJobs(); render(); })}, "Stop"))),
      j.status === "running" && j.tail && el("div", {class: "soft"}, j.tail.trim().split("\n").at(-1).slice(9)), j.result && el("div", {class: "prose", style: {whiteSpace: "pre-wrap", marginTop: "4px"}}, S.logs.has(j.id) || j.result.length < 400 ? j.result : j.result.slice(0, 400) + "…"),
      S.logs.has(j.id) && el("pre", {class: "log", tabindex: 0}, S.logText?.[j.id] || "Nothing logged yet."))),
    el("h2", {}, "Schedules"), el("p", {}, "Runs by itself, on the server's clock. Levi also backs up its database once a day."),
    J.schedules.length ? el("table", {class: "simple"}, el("thead", {}, el("tr", {}, ["What", "When", "Next", ""].map(h => el("th", {}, h)))), el("tbody", {}, J.schedules.map(s => el("tr", {}, el("td", {}, s.label + (s.params.thesis ? ": " + words(s.params.thesis) : "")), el("td", {}, when(s)), el("td", {class: "num"}, moment(s.next_run)),
      el("td", {class: "r"}, admin && el("button", {class: "link", onclick: () => confirmBox("Remove this schedule?", s.label + " will no longer run by itself.", "Remove", async () => { await api("/api/schedules/delete", {id: s.id}); await loadJobs(); render(); })}, "Remove")))))) : el("p", {class: "soft"}, "None yet. A weekly refresh is a good first one: it is free, and it is how Levi notices growth and news."),
    admin && el("div", {style: {marginTop: "14px"}}, el("button", {class: "btn quiet", onclick: addSchedule}, "Add a schedule")));
}
const took = s => s < 90 ? Math.round(s) + " s" : s < 5400 ? Math.round(s / 60) + " min" : (s / 3600).toFixed(1) + " h";
function addSchedule() {
  const kinds = Object.entries(S.jobs.kinds).filter(([k, v]) => ["watch", "run", "owner", "digest", "sites", S.me.hubspot && "hubspot"].includes(k) && (!v.ai || S.jobs.ai));
  const d = dialog("Add a schedule", null, el("form", {onsubmit: submit(async v => { const params = v.kind === "owner" ? {top: 500, thesis: v.thesis} : {thesis: v.thesis};
    await api("/api/schedules/add", {kind: v.kind, params, every: v.every, weekday: v.weekday, hour: v.hour}); d.close(); say("Scheduled"); await loadJobs(); render(); })},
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
  return el("div", {class: "page"}, team, mine, log, el("p", {class: "soft", style: {marginTop: "40px"}}, "Levi " + S.me.version));
}

/* ---------- one company ---------- */
const openCo = guard(async id => { if (S.open !== id) S.tab = "overview"; const d = await api("/api/company?id=" + id); S.open = id; S.detail = d; writeHash(); render(); $("#detail").scrollTop = 0; });
function shut() { const id = S.open; S.open = S.detail = null; writeHash(); render(); $(`tr[data-id="${id}"] .name`)?.focus(); }
const reload = async () => { await load(); };

function chart(h) { // one point per day, last reading wins
  const pts = [...new Map(h.map(p => [new Date(p.ts * 1000).toDateString(), p])).values()];
  if (pts.length < 2) return null;
  const W = 400, H = 96, NS = "http://www.w3.org/2000/svg", t0 = pts[0].ts, t1 = pts.at(-1).ts, vs = pts.map(p => Math.round(p.alpha * 10) / 10), lo = Math.max(0, Math.floor(Math.min(...vs) - 4)), hi = Math.min(100, Math.ceil(Math.max(...vs) + 4));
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
  return [el("div", {class: "top"}, el("div", {}, el("h2", {}, name), el("p", {class: "soft"}, [c.category, place(c)].filter(Boolean).join(" · ")),
      c.website && el("p", {}, link(c.website.replace(/^https?:\/\/(www\.)?|\/$/g, ""), /^http/.test(c.website) ? c.website : "https://" + c.website))),
      el("div", {class: "row noprint"}, menu("More", [el("a", {href: "/api/report?id=" + id}, "Download the report"), el("button", {onclick: () => print()}, "Print"), analyst && el("button", {onclick: () => editCompany(d)}, "Edit details"), analyst && S.me.hubspot && el("button", {onclick: act(() => startJob("hubspot", {company: id}, "Sending " + name + " to HubSpot"))}, "Send to HubSpot"),
        can("admin") && el("button", {class: "bad", onclick: () => confirmBox("Delete " + name + "?", "Its scores, notes and history go too. This cannot be undone. To keep it but hide it, use the status Passed.", "Delete for good", async () => { await api("/api/company/delete", {id}); S.open = S.detail = null; writeHash(); say(name + " deleted"); await load(); })}, "Delete")]), el("button", {class: "btn quiet", onclick: shut}, "Close"))),
    d.hooks.already_in_crm && el("p", {}, el("span", {class: "flag"}, "Already in your CRM: " + d.hooks.already_in_crm)),
    flagged && el("div", {class: "notice"}, el("b", {}, sale.label), sale.evidence.map(e => el("p", {}, e.buyer + (e.backing ? ` (owned by ${e.backing})` : "") + ": " + e.says + (e.why ? ". Not proven: " + e.why : "") + " ", e.url && link("Source", e.url))),
      analyst && el("button", {class: "link", onclick: () => { const x = dialog("This company was not sold", "Levi puts the score back and will not raise the same page again.", el("form", {onsubmit: submit(async v => { await api("/api/company/not-sold", {id, reason: v.reason}); x.close(); await reload(); })}, field("How do you know?", el("input", {name: "reason", required: true, maxlength: 500, autofocus: true, placeholder: "Spoke to the owner; same name, different company"})), buttons("Clear the flag"))); }}, "This is wrong")),
    news.map(w => el("p", {}, el("span", {class: "flag"}, d.kinds[w.kind]), " ", link(w.title, w.url))),
    el("div", {class: "big num"}, el("div", {}, el("b", {}, s.levi_alpha ?? "n/a"), "Alpha"), el("div", {}, el("b", {}, s.levi_score ?? "n/a"), "Score"), el("div", {}, el("b", {}, pct(s.coverage)), "Evidence")),
    el("div", {class: "row", style: {marginTop: "12px"}}, statusPick(id, c.status, name), S.people.length ? el("select", {"aria-label": "Owner on our team", disabled: !analyst, value: d.assignee == null ? "" : String(d.assignee), onchange: guard(async e => { await api("/api/bulk", {ids: [id], assignee: e.target.value || null}); say("Owner changed"); await reload(); })}, option("", "No owner"), S.people.map(p => option(String(p.id), p.name))) : "",
      d.tags.map(t => el("span", {class: "chip"}, t, analyst && el("button", {"aria-label": "Remove tag " + t, onclick: guard(async () => { await api("/api/bulk", {ids: [id], untag: t}); await reload(); })}, "✕"))),
      analyst && el("form", {onsubmit: submit(async v => { await api("/api/bulk", {ids: [id], tag: v.tag}); await reload(); })}, el("input", {name: "tag", size: 9, required: true, maxlength: 40, placeholder: "Add tag", "aria-label": "Add tag"}), el("button", {class: "btn", hidden: true}, "Add"))),
    analyst && el("div", {class: "row noprint", style: {marginTop: "10px"}}, ai("enrich", "Research", "Researching"), ai("fill", "Fill missing facts", "Filling facts for"), el("button", {class: "btn quiet", disabled: !!busyWith(id, "owner"), onclick: act(() => startJob("owner", {company: id, ai: S.me.ai}, "Checking who owns " + name).then(render))}, busyWith(id, "owner") ? "Working…" : "Check ownership")),
    el("div", {class: "tabs noprint", role: "tablist", onkeydown: move}, tabs.map(([k, t]) => el("button", {role: "tab", "aria-selected": String(S.tab === k), tabindex: S.tab === k ? 0 : -1, onclick: () => { S.tab = k; render(); }}, t))),
    el("div", {role: "tabpanel"}, {overview, evidence, memo, notes}[S.tab](d))];
}
const busyWith = (id, kind) => S.jobs?.jobs.find(j => live(j) && j.kind === kind && j.params.company === id);

function overview(d) {
  const e = d.explain, s = d.score || {}, f = d.financials || {}, moves = (t, items) => items.length ? [el("h3", {}, t), el("div", {class: "kv num"}, items.map(i => [el("b", {}, (i.impact > 0 ? "+" : "") + i.impact), el("span", {}, i.name)]))] : null;
  const P = {love: "Customer love", heat: "Brand heat", discover: "Discoverability", velocity: "Operating velocity", moat: "Product and moat", dealability: "Deal-ability", financial: "Financial fit", risk: "Clean of risk"};
  const p = f.indicative_pnl;
  return [el("h3", {}, "Ownership"), el("p", {}, words(d.company.ownership?.replaceAll("_", " ") || "unknown") + ". ", el("span", {class: "soft"}, !d.sale ? "Not checked against known buyers yet." : d.sale.verdict === "none" ? `No sale found on the pages of ${d.sale.checked.buyers} buyers, as of ${day(d.sale.ts)}. That does not prove it is independent.` : ""), d.sale?.claim && el("span", {class: "soft"}, ` Its website says: "${d.sale.claim}"`)),
    f.mid && [el("h3", {}, "Revenue estimate"), el("p", {class: "num"}, el("b", {}, usd(f.low) + " – " + usd(f.high)), ` (${pct(f.confidence)} confident)`),
      el("p", {class: "soft num"}, `EBITDA ${usd(p.ebitda_range[0])} – ${usd(p.ebitda_range[1])}, from an industry margin, not reported by the company.`), p.filed_net_income != null && el("p", {class: "num"}, el("b", {}, `Its own filing shows a net ${p.filed_net_income < 0 ? "loss" : "income"} of ${usd(Math.abs(p.filed_net_income))}.`), " Trust that over the industry figure.")],
    s.pillars && [el("h3", {}, "Pillars"), el("div", {class: "pillars num"}, Object.entries(P).map(([k, n]) => [el("span", {}, n), s.pillars[k] == null ? el("span", {class: "soft"}, "No evidence yet") : bar(s.pillars[k]), el("span", {style: {textAlign: "right"}}, s.pillars[k] == null ? "" : String(Math.round(s.pillars[k])))]))],
    chart(d.history), moves("Lifting alpha", e.helping), moves("Holding it back", e.hurting),
    lines("Find out next", e.next.slice(0, 4), n => [el("b", {}, n.name), " ", el("span", {class: "soft num"}, `Alpha would land between ${n.if_bad} and ${n.if_good}. ${n.how}`)]),
    lines("Reasons to call now", d.hooks.hooks, h => [link(h.hook, h.source), h.date && el("span", {class: "soft"}, " " + h.date)]),
    [["pe_angle", "Why it could work"], ["red_flags", "Red flags"], ["buzz", "What people are saying"], ["growth_evidence", "Growth evidence"]].map(([k, t]) => d.about[k] && d.about[k].length !== 0 && [el("h3", {}, t), Array.isArray(d.about[k]) ? el("ul", {class: "lines"}, d.about[k].map(x => el("li", {}, String(x)))) : el("p", {}, String(d.about[k]))]),
    lines("Similar companies", d.similar, x => [el("button", {class: "name", onclick: () => openCo(x.id)}, x.name), " ", el("span", {class: "soft"}, x.category || "")])];
}
function evidence(d) {
  const f = d.financials || {}, fd = d.fdd;
  const reg = d.register, dir = d.directory, out = [dir && [el("h3", {}, "Payroll record"), el("p", {}, `${dir.legal}, ${dir.city}, ${dir.state}: ${dir.jobs || "an unknown number of"} people and about ${usd(dir.payroll)} payroll in ${dir.year}${dir.capped ? " or more" : ""}. `, link("Small Business Administration", dir.url)), dir.odd ? el("p", {class: "soft"}, "The headcount looks wrong for this payroll.") : "", el("p", {class: "soft"}, "Worked back from its pandemic loan. Matched by name and place, so check that it is the same company.")], d.site_proof && [el("h3", {}, "Website"), el("p", {}, "Found by trying its name. The page " + d.site_proof + ".")], reg && [el("h3", {}, "Official register"), el("p", {}, `${reg.locations} registered locations in ${reg.state}, as ${reg.legal_name}. `, link("Registration", reg.url)), el("p", {class: "soft"}, "The register keeps old addresses, so the real number may be lower. No score uses it.")], lines("Checked facts", d.checked.added, i => [el("b", {}, cap(i.text)), i.as_of && el("span", {class: "soft"}, " " + i.as_of), el("br"), link("“" + i.quote + "”", i.url)]),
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
    el("p", {class: "soft", style: {margin: "18px 0"}}, "Written by AI from Levi's evidence. Check a claim against its source before relying on it."), go);
}
function notes(d) {
  return [can("analyst") && el("form", {class: "noprint", style: {marginTop: "16px"}, onsubmit: submit(async (v, form) => { await api("/api/note", {id: d.id, ...v}); form.reset(); say("Note saved"); await reload(); })},
      el("textarea", {name: "text", required: true, maxlength: 5000, "aria-label": "Note", placeholder: "What happened, or what to remember"}), el("div", {class: "line"}, el("select", {name: "kind", "aria-label": "Kind"}, ["note", "call", "email", "meeting"].map(k => option(k))), el("label", {class: "tick"}, "Follow up on", el("input", {name: "follow_up", type: "date"})), el("button", {class: "btn"}, "Save note"))),
    d.touches.length ? el("ul", {class: "lines", style: {marginTop: "14px"}}, d.touches.map(t => el("li", {}, el("span", {class: "soft"}, [day(t.ts), cap(t.kind), t.who, t.due && "follow up " + day(t.due)].filter(Boolean).join(" · ")), el("div", {style: {whiteSpace: "pre-wrap"}}, t.body)))) : el("p", {class: "soft", style: {marginTop: "14px"}}, "No notes yet.")];
}
function editCompany(d) {
  const x = dialog("Edit " + d.company.name, null, el("form", {onsubmit: submit(async v => { await api("/api/company/edit", {id: d.id, ...v}); x.close(); say("Saved"); await reload(); })}, companyFields(d.company), buttons("Save")));
}

/* ---------- drawing and loading ---------- */
function render() {
  if (!$("#list")) return;
  document.querySelectorAll("nav button").forEach(b => { b.dataset.page === S.page ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current");
    if (b.dataset.page === "activity") { const n = (S.jobs?.jobs || []).filter(live).length; b.replaceChildren("Activity", ...(n ? [" ", el("span", {class: "count num"}, String(n))] : [])); } });
  const page = {targets, directory, pipeline, week: () => week(S.digest), activity, settings}[S.page], box = $("#list"), top = box.scrollTop, f = document.activeElement, typing = f?.id === "find" && [f.value, f.selectionStart];
  const withSide = S.page === "targets" && S.board.tracked > 0, side = $("#side"); side.hidden = !withSide; if (withSide) sidebar();
  box.replaceChildren(...[page()].flat(9).filter(Boolean)); box.scrollTop = top;
  if (typing) { const n = $("#find"); if (n) { n.value = typing[0]; n.focus(); n.setSelectionRange(typing[1], typing[1]); } }
  const pane = $("#detail"), showing = !!S.detail; pane.hidden = !showing;
  const draft = pane.querySelector("textarea")?.value, was = pane.scrollTop, whose = pane.dataset.id;
  if (showing) { pane.replaceChildren(...[company(S.detail)].flat(9).filter(Boolean)); pane.dataset.id = S.detail.id; if (whose == S.detail.id) { pane.scrollTop = was; const t = pane.querySelector("textarea"); if (t && draft) t.value = draft; } }
  $("#body").className = "body" + (withSide ? "" : " wide") + (showing ? " open" : "");
  document.title = (S.detail ? S.detail.company.name + " · " : "") + "Levi";
}
const loadViews = async () => { S.views = (await api("/api/views")).views; };
async function loadLogs() { S.logText = Object.fromEntries(await Promise.all([...S.logs].map(async id => [id, (await api("/api/job?id=" + id)).log]))); }
async function loadJobs() {
  const before = new Map((S.jobs?.jobs || []).map(j => [j.id, j])); S.jobs = await api("/api/jobs"); if (S.logs.size) await loadLogs();
  return S.jobs.jobs.filter(j => !live(j) && before.has(j.id) && live(before.get(j.id)));
}
let loading = 0;
async function load() {
  const turn = ++loading, page = S.page, want = [api("/api/board?" + (page === "targets" ? query() : ""))];
  if (page === "directory") want.push(api("/api/directory?" + query()));
  if (page === "pipeline") want.push(allRows());
  if (page === "week") want.push(api("/api/digest?days=7"));
  if (page === "settings") want.push(Promise.all([can("admin") ? api("/api/users") : {users: []}, S.me.user.id != null ? api("/api/tokens") : {tokens: []}, can("admin") ? api("/api/audit") : {entries: []}, api("/api/me")]));
  const [[board, more], people, , , detail] = await Promise.all([Promise.all(want), api("/api/people"), loadViews(), loadJobs(), S.open ? api("/api/company?id=" + S.open) : null]);
  if (turn !== loading) return; // a newer click already asked for something else
  S.board = board; S.people = people.people; S.detail = detail;
  if (page === "directory") { S.market = more; S.marketF = S.f; }
  if (page === "pipeline") S.pipe = more;
  if (page === "week") S.digest = more;
  if (page === "settings") { S.set = {users: more[0].users, tokens: more[1].tokens, audit: more[2].entries}; S.me = more[3]; }
  render(); watchJobs();
}
async function allRows() { const out = []; for (let p = 1; ; p++) { const b = await api("/api/board?status=watching|contacted|pipeline|passed&page=" + p); out.push(...b.rows); if (p * b.page_size >= b.total) return out; } }

/* look again every 3 s while something runs, and refresh the screen when it is done */
let jobTimer;
function watchJobs() {
  clearTimeout(jobTimer); if (!S.jobs?.jobs.some(live)) return;
  jobTimer = setTimeout(guard(async () => { const done = await loadJobs(); if (!S.me) return;
    if (done.length) { const j = done[0]; say(`${j.label}${j.about ? " (" + words(j.about) + ")" : ""}: ${STATE[j.status].toLowerCase()}`); if (document.querySelector("dialog[open]")) watchJobs(); else await load(); }
    else { if (S.page === "activity" || S.page === "directory" && !S.market?.loaded) render(); watchJobs(); } }), document.hidden ? 15000 : 3000);
}

addEventListener("popstate", guard(async () => { if (S.me) { readHash(); S.picked.clear(); await load(); } }));
addEventListener("keydown", e => {
  if (!S.me || document.querySelector("dialog[open]") || e.metaKey || e.ctrlKey || e.altKey) return;
  const typing = /INPUT|TEXTAREA|SELECT/.test(e.target.tagName);
  if (e.key === "Escape" && S.open && !typing) shut();
  if (e.key === "/" && !typing && $("#find")) { e.preventDefault(); $("#find").focus(); }
  if ((e.key === "j" || e.key === "k") && !typing && S.page === "targets" && S.board?.rows.length) { const ids = S.board.rows.map(r => r.id), i = ids.indexOf(S.open), n = ids[i < 0 ? 0 : i + (e.key === "j" ? 1 : -1)]; if (n) openCo(n).then(() => $(`tr[data-id="${n}"]`)?.scrollIntoView({block: "nearest"})); }
});
const start = guard(async () => { if (S.me.user.must_change) return firstPassword(); if (S.me.user.must_2fa) return firstTwoFactor(); readHash(); frame(); await load(); });
guard(async () => { S.me = await api("/api/me"); await start(); })();
