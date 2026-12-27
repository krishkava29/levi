// Uses the web app the way a team would, in a real browser. Run: node tests/e2e/app.js  (needs Playwright and Python)
// Set SHOTS=<folder> to keep screenshots.
const {chromium} = require("playwright"), {spawn, execFileSync} = require("child_process");
const fs = require("fs"), os = require("os"), path = require("path"), assert = require("assert");
const root = path.resolve(__dirname, "../.."), home = fs.mkdtempSync(path.join(os.tmpdir(), "levi-e2e-"));
const env = {...process.env, LEVI_HOME: home, LEVI_BACKEND: "none", PYTHONPATH: root};
const levi = (...a) => execFileSync("python", ["-m", "levi.cli", ...a], {env, cwd: root, encoding: "utf8"});
const http = require("http"), crypto = require("crypto");
const code = (key, ahead = 0) => {  // what an authenticator app shows
  const bits = [...key].map(c => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join(""), n = Buffer.alloc(8); n.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000) + ahead));
  const h = crypto.createHmac("sha1", Buffer.from(bits.match(/.{8}/g).map(b => parseInt(b, 2)))).update(n).digest(), at = h[19] & 15;
  return String((h.readUInt32BE(at) & 0x7fffffff) % 1e6).padStart(6, "0");
};
const SHOTS = process.env.SHOTS, PW = "correct horse 42 staple";

(async () => {
  let nonce, who = "ana@fund.test";  // a sign-in provider on another site
  const idp = http.createServer((q, r) => { const u = new URL(q.url, env.LEVI_OIDC_ISSUER), json = o => r.end(JSON.stringify(o)), me = env.LEVI_OIDC_ISSUER;
    if (u.pathname === "/auth") { nonce = u.searchParams.get("nonce"); r.writeHead(302, {Location: `${u.searchParams.get("redirect_uri")}?code=c&state=${u.searchParams.get("state")}`}); return r.end(); }
    if (u.pathname === "/token") return json({id_token: "x." + Buffer.from(JSON.stringify({iss: me, aud: "levi", exp: Date.now() / 1000 + 300, nonce, email: who, email_verified: true})).toString("base64url") + ".y"});
    json({issuer: me, authorization_endpoint: me + "/auth", token_endpoint: me + "/token"}); });
  await new Promise(r => idp.listen(0, "127.0.0.1", r)); Object.assign(env, {LEVI_OIDC_ISSUER: `http://127.0.0.1:${idp.address().port}`, LEVI_OIDC_CLIENT_ID: "levi", LEVI_OIDC_CLIENT_SECRET: "x", HUBSPOT_TOKEN: "not-a-real-token"});
  levi("import", ...fs.readdirSync(root + "/data/seeds").filter(f => f.endsWith(".json")).map(f => "data/seeds/" + f)); levi("score");
  const first = levi("user", "add", "ana@fund.test", "--name", "Ana", "--role", "admin").match(/password: (\S+)/)[1];
  const port = 18000 + process.pid % 2000, url = `http://localhost:${port}`;
  const server = spawn("python", ["-m", "levi.cli", "serve", "--port", port, "--public-url", url], {env, cwd: root});
  let log = ""; server.stderr.on("data", d => log += d);
  await new Promise(r => server.stdout.once("data", r));
  const browser = await chromium.launch(), problems = [];
  const open = async (opts = {}) => {
    const c = await browser.newContext({viewport: {width: 1440, height: 900}, ...opts}), p = await c.newPage(); p.setDefaultTimeout(8000);
    // the browser itself reports refused requests; the steps below expect those
    p.on("console", m => { if (["error", "warning"].includes(m.type()) && !/status of 40[013]/.test(m.text())) problems.push(m.text()); });
    p.on("pageerror", e => problems.push(e.message)); return p;
  };
  const shot = (p, n) => SHOTS && p.screenshot({path: `${SHOTS}/${n}.png`});
  const step = async (name, f) => { const t = Date.now(); await f(); console.log(`ok  ${name} (${Date.now() - t} ms)`); };
  const signIn = async (p, email, pw) => { await p.goto(url); await p.fill("[name=email]", email); await p.fill("[name=password]", pw); await p.click("button:text-is('Sign in')"); };
  const newPassword = async (p, old, pw) => { await p.fill("[name=old]", old); await p.fill("[name=new]", pw); await p.fill("[name=again]", pw); await p.click("button:has-text('Change password')"); };
  const said = (p, text) => p.waitForFunction(t => !document.querySelector("#say").hidden && document.querySelector("#say").textContent.includes(t), text);
  const rows = (p, lo, hi) => p.waitForFunction(([lo, hi]) => { const n = document.querySelectorAll(".board tbody tr").length; return n >= lo && n <= hi; }, [lo, hi]);
  try {
    const p = await open();
    await step("wrong password, then a first sign-in that sets a password", async () => {
      await signIn(p, "ana@fund.test", "nope nope nope"); await p.waitForSelector("text=do not match"); await shot(p, "signin");
      await p.fill("[name=password]", first); await p.click("button:text-is('Sign in')");
      await newPassword(p, first, PW); await p.waitForSelector(".composer"); await shot(p, "home"); await p.click("nav >> text=Targets"); await p.waitForSelector(".board"); await shot(p, "targets");
    });
    await step("search, filter, share the link", async () => {
      await p.fill("#find", "heating"); await rows(p, 1, 9);
      assert.equal(await p.evaluate(() => document.activeElement.id), "find", "typing keeps its place");
      await p.reload(); await p.waitForSelector(".board"); assert.equal(await p.inputValue("#find"), "heating");
      await p.click("text=Clear all"); await rows(p, 30, 100);
      await p.click("button:has-text('Filters')"); await p.selectOption(".filters label:has-text('State') select", "TX"); await p.waitForSelector(".chip:has-text('TX')"); await shot(p, "filters");
    });
    await step("save a view and see new matches in it", async () => {
      await p.click("text=Save as a view"); await p.fill("dialog [name=name]", "Texas"); await p.click("dialog button:has-text('Save view')"); await p.waitForSelector("#side >> text=Texas");
      await p.click("header button:has-text('Add')"); await p.click("text=One company"); await p.fill("dialog [name=name]", "Lone Star Vets"); await p.fill("dialog [name=state]", "tx"); await p.click("dialog button:has-text('Add company')");
      await p.waitForSelector("#detail h2:has-text('Lone Star Vets')"); await p.click("#detail [aria-label=Close]"); await p.waitForSelector("#side .count:has-text('+1')");
      await p.click("#side >> text=Texas"); await p.waitForSelector("#side .count", {state: "detached"}); await p.waitForSelector("tr:has-text('Lone Star Vets') .tag.new");
    });
    await step("browse the directory and track two companies from it", async () => {
      await p.click("nav >> text=Directory"); await p.waitForSelector("button:has-text('Load the directory')");
      const cols = "ProcessingMethod,BorrowerName,BorrowerCity,BorrowerState,BorrowerZip,FranchiseName,ProjectCity,ProjectState,ProjectZip,NAICSCode,JobsReported,CurrentApprovalAmount,BusinessType,NonProfit";
      const csv = path.join(home, "loans.csv"); fs.writeFileSync(csv, [cols, ...[...Array(12).keys()].map(i => `PPP,ZZ HEATING ${"ABCDEFGHIJKL"[i]} LLC,,,,,WACO,TX,76701,238220,${30 + i},${400000 + i},Corporation,`), "PPP,ZZ VETS INC,,,,,TULSA,OK,74103,541940,30,400000,Corporation,"].join("\n"));
      assert.match(levi("directory", "--load", csv), /13 companies/); await p.reload(); await rows(p, 13, 13); await shot(p, "directory");
      await p.fill("#trade", "hvac"); await p.waitForSelector(".suggest button"); await p.keyboard.press("Enter"); await rows(p, 12, 12); await p.fill("[aria-label='People from']", "40"); await p.keyboard.press("Tab"); await rows(p, 2, 2);
      await p.check("[aria-label='Select all on this page']"); await p.click("button:has-text('Add to targets')"); await p.fill("dialog [name=thesis]", "waco heating"); await p.uncheck("dialog [name=sites]"); await p.click("dialog button:has-text('Add to targets')");
      await said(p, "2 companies added"); await rows(p, 2, 2); await p.click(".board .name"); await p.waitForSelector("#detail h2"); await p.click("#detail [role=tab]:has-text('Evidence')"); await p.waitForSelector("text=Payroll record");
      await p.click("#detail [aria-label=Close]"); await p.click("nav >> text=Directory"); await p.waitForSelector(".board .tag:has-text('Tracked')"); await p.click("nav >> text=Targets");
    });
    await step("ask in plain words, jump with the keyboard, change colours", async () => {
      await p.click("nav >> text=Home"); await p.fill("#ask", "Heating companies in Texas"); await p.keyboard.press("Enter"); await p.waitForSelector(".chip:has-text('Plumbing')"); await rows(p, 12, 12);
      assert.equal(await p.inputValue(".filters label:has-text('State') input"), "TX");
      await p.keyboard.press("Control+k"); await p.waitForSelector("dialog.palette"); await p.keyboard.type("summer moon"); await p.waitForSelector("#found [aria-selected=true]:has-text('Summer Moon Coffee')"); await shot(p, "palette"); await p.keyboard.press("Enter"); await p.waitForSelector("#detail h2:has-text('Summer Moon Coffee')");
      await p.keyboard.press("Control+k"); await p.keyboard.type("dark"); await p.waitForSelector("#found [aria-selected=true]:has-text('dark')"); await p.keyboard.press("Enter"); assert.equal(await p.evaluate(() => document.documentElement.style.colorScheme), "dark"); await p.reload(); await p.waitForSelector("#detail h2");
      assert.equal(await p.evaluate(() => document.documentElement.style.colorScheme), "dark"); await p.click("button.who"); await p.click(".seg >> text=System"); await p.keyboard.press("Escape"); await p.click("#detail [aria-label=Close]");
    });
    await step("newer head counts from staff plans", async () => {
      execFileSync("python3", ["-c", `import csv,io,sys,zipfile
sys.path.insert(0,${JSON.stringify(root)})
from pathlib import Path
from levi import plans as P
home=Path(${JSON.stringify(home)}); files=[]
for year,rows in ((2020,[("ZZ HEATING A LLC","111111111",30),("ZZ HEATING L LLC","222222222",41)]),(2025,[("ZZ HEATING A LLC","111111111",55)])):
    c=P.FORMS["F_5500_SF"]; f=io.StringIO(); w=csv.writer(f); w.writerow([x for i,x in enumerate(c) if i!=7])
    for n,e,k in rows: w.writerow([n,"","WACO","TX","76701",e,"1",k,k,"0",f"{year}-12-31","2545550142",""])
    p=home/f"p{year}.zip"
    with zipfile.ZipFile(p,"w") as z: z.writestr("a.csv",f.getvalue())
    files.append((p,"F_5500_SF",year==2020))
P.build(home,files)`]);
      await p.click("nav >> text=Directory"); await p.waitForSelector("tr:has-text('ZZ Heating a') :text('55 in 2025')"); await p.waitForSelector("tr:has-text('ZZ Heating L') :text('plan ended by 2024')"); await p.waitForSelector("text=people in its staff plan"); await shot(p, "plans"); await p.click("nav >> text=Targets");
    });
    await step("start the whole search from the directory", async () => {
      await p.click("nav >> text=Directory"); await p.waitForSelector("button:has-text('Find who to call')"); assert.ok(await p.isDisabled("button:has-text('Find who to call')"));
      await p.fill("#trade", "hvac"); await p.waitForSelector(".suggest button"); await p.keyboard.press("Enter"); await rows(p, 12, 12); await p.fill(".filters label:has-text('State') input", "TX"); await p.keyboard.press("Tab");
      await p.waitForSelector("button:has-text('Find who to call'):not([disabled])"); await p.fill("[aria-label='Revenue from, $M']", "1"); await p.keyboard.press("Tab"); await p.waitForFunction(() => location.href.includes("min_revenue=1000000")); await shot(p, "hunt-start");
      let sent; await p.route("**/api/jobs/add", r => { sent = r.request().postDataJSON(); return r.fulfill({json: {id: 1}}); });  // the job itself would visit real websites
      await p.click("button:has-text('Find who to call')"); await p.selectOption("dialog [name=only]", "hvac"); await p.fill("dialog [name=top]", "50"); await shot(p, "hunt"); await p.click("dialog button:has-text('Start')"); await p.waitForSelector("h2:has-text('Schedules')");
      await p.unroute("**/api/jobs/add"); assert.equal(sent.kind, "hunt"); assert.deepEqual([sent.params.industry, sent.params.state, sent.params.top, sent.params.only, sent.params.min_revenue], ["238220", "TX", 50, "hvac", 1e6]); await p.click("nav >> text=Targets"); await p.waitForSelector(".board");
    });
    await step("compare markets before a search", async () => {
      await p.click("nav >> text=Directory"); await p.click("text=Clear all"); await rows(p, 13, 13); await p.click("button:text-is('Compare states')"); await p.waitForSelector("text=Choose an industry, and Levi compares the states");
      await p.fill("#trade", "hvac"); await p.waitForSelector(".suggest button"); await p.keyboard.press("Enter"); await rows(p, 1, 1); await p.waitForSelector(".markets tbody tr:has-text('Texas') td:has-text('12')");
      await p.waitForSelector(".notice", {state: "detached"}); await p.waitForSelector(".markets tbody td:has-text('Too few')"); await p.waitForSelector("li:has-text('whose plan ended')"); await shot(p, "markets");
      await p.focus("[data-sort=growth]"); await p.keyboard.press("Enter"); await p.waitForSelector("th[aria-sort=descending] [data-sort=growth]"); await p.keyboard.press("Enter"); await p.waitForSelector("th[aria-sort=ascending] [data-sort=growth]");
      assert.equal(await p.evaluate(() => document.activeElement.dataset.sort), "growth", "sorting keeps the keyboard's place"); await p.reload(); await p.waitForSelector("th[aria-sort=ascending] [data-sort=growth]");
      await p.selectOption("#compare", "industry"); await p.waitForSelector("text=Choose a state"); await p.fill(".filters label:has-text('State') input", "TX"); await p.keyboard.press("Tab"); await rows(p, 1, 1); await p.fill("[aria-label='Revenue from, $M']", "1"); await p.keyboard.press("Tab"); await p.waitForFunction(() => location.href.includes("min_revenue=1000000")); await rows(p, 1, 1);
      const n = await p.textContent(".markets tbody td.num"); await p.setViewportSize({width: 390, height: 844}); assert.ok(await p.evaluate(() => { const l = document.querySelector("#list"); return l.scrollWidth <= l.clientWidth; }), "only the table scrolls sideways"); await shot(p, "markets-phone"); await p.setViewportSize({width: 1440, height: 900});
      await p.focus(".markets tbody .name"); await p.keyboard.press("Enter"); await p.waitForSelector(".chip:has-text('Middle of the revenue estimate')"); assert.equal(await p.textContent(".market .big"), n); assert.equal(await p.inputValue(".filters label:has-text('State') input"), "TX"); await p.waitForSelector("button:has-text('Find who to call'):not([disabled])");
      await p.click("text=Clear all"); await rows(p, 13, 13); await p.click("nav >> text=Targets"); await p.waitForSelector(".board");
    });
    await step("tag several at once", async () => {
      await rows(p, 30, 100);
      for (const i of [1, 2, 3]) await p.check(`.board tbody tr:nth-child(${i}) input[type=checkbox]`);
      await shot(p, "bulk"); await p.fill(".selected [name=tag]", "Q1 calls"); await p.click(".selected form button"); await said(p, "Tagged"); await p.waitForSelector("#side >> text=Q1 calls");
    });
    await step("one company: note, owner, tabs, keyboard", async () => {
      await p.click(".board tbody tr:nth-child(1) .name"); await p.waitForSelector("#detail >> text=Pillars"); await shot(p, "company");
      await p.selectOption("#detail [aria-label='Owner on our team']", {label: "Ana"}); await said(p, "Owner changed");
      await p.click("#detail [role=tab]:has-text('Notes')"); await p.fill("#detail textarea", "Spoke to the founder. <b>Keen</b>"); await p.click("button:has-text('Save note')");
      await p.waitForSelector("#detail li:has-text('<b>Keen</b>')"); assert.match(await p.textContent("#detail li:has-text('Keen')"), /Ana/);
      await p.focus(".tabs [aria-selected=true]"); await p.keyboard.press("ArrowLeft"); await p.waitForSelector("text=No memo yet"); await p.click("#detail [role=tab]:has-text('Evidence')"); await shot(p, "evidence");
      const was = await p.textContent("#detail h2"); await p.click("#detail h2"); await p.keyboard.press("j"); await p.waitForFunction(w => document.querySelector("#detail h2").textContent !== w, was);
      await p.keyboard.press("Escape"); await p.waitForSelector("#detail", {state: "hidden"});
    });
    await step("pipeline and this week", async () => {
      await p.selectOption(".board tbody tr:nth-child(1) td:last-child select", "contacted"); await said(p, "contacted");
      await p.click("nav >> text=Pipeline"); await p.waitForSelector(".cols .card"); await shot(p, "pipeline");
      await p.dragAndDrop(".card", "section[aria-label=Pipeline]"); await said(p, "is now pipeline"); await p.waitForSelector("section[aria-label=Pipeline] .card"); await p.click("nav >> text=Home"); await p.waitForSelector("text=The last 7 days"); await shot(p, "week");
    });
    await step("call list, learning, outreach, add-ons", async () => {
      const add = `import json,time
from levi.pipeline import Levi
from levi.config import Settings
l=Levi(Settings(), log=print)
c=l.db.upsert_company({"name":"Waco Comfort","city":"Waco","state":"TX","category":"plumbing","website":"https://waco-comfort.example"})
l.score_company(c)
u="https://waco-comfort.example/about"
l.db.snap(c,"_site",None,raw={"facts":[{"kind":"family","text":"Says it is family owned","value":"family owned","quote":"Family owned since 1978","url":u},{"kind":"since","text":"In business since 1978","value":1978,"quote":"Family owned since 1978","url":u}],"pages":[u],"phone":"(254) 555-0100","ts":time.time()},source="website")
m=l.db.upsert_company({"name":"Waco Maybe","city":"Waco","state":"TX","website":"https://waco-maybe.example"})
l.db.snap(m,"_site",None,raw={"facts":[],"pages":[],"phone":"(254) 555-0101","ts":time.time()},source="website")
l.db.snap(m,"_owner",None,raw={"verdict":"possible","evidence":[{"kind":"name only","buyer":"Big Buyer","backing":"","url":"https://buyer.example/deal","says":"x","sure":False}],"claim":None,"checked":{"buyers":1,"of":1},"ts":time.time()},source="owner")
l.score_company(m)`;
      execFileSync("python", ["-c", add], {env, cwd: root});
      await p.click("nav >> text=Call list"); await p.waitForSelector("tr:has-text('Waco Comfort') >> text=(254) 555-0100"); await shot(p, "calls");
      assert.equal(await p.getAttribute("tr:has-text('Waco Maybe') a.flag", "href"), "https://buyer.example/deal"); assert.match(await p.innerText(".board tbody tr:last-child"), /Waco Maybe/);
      const [sheet] = await Promise.all([p.waitForEvent("download"), p.click("a:has-text('Download')")]); assert.match(fs.readFileSync(await sheet.path(), "utf8"), /Possibly sold to Big Buyer: https:\/\/buyer.example\/deal/);
      const paper = async (from, click, heads, pages) => {  // opens in its own tab, under its own rules, and prints one page each on both sizes of paper
        await from(); const [t] = await Promise.all([p.waitForEvent("popup"), p.click(click)]); await t.waitForSelector("h1"); t.on("console", m => problems.push(m.text()));
        assert.deepEqual(await t.locator("h1").allTextContents(), heads); assert.equal(await t.evaluate(() => getComputedStyle(document.querySelector(".strip")).display), "grid", "its style sheet is allowed"); await shot(t, "brief");
        for (const format of ["Letter", "A4"]) assert.equal(((await t.pdf({format, preferCSSPageSize: true})).toString("latin1").match(/\/Type\s*\/Page\b/g) || []).length, pages, format);
        await t.close();
      };
      await paper(() => p.click("button:has-text('Print call pack')"), ".menu a:has-text('All')", ["Call pack", "Waco Comfort", "Waco Maybe"], 3);
      await p.click("tr:has-text('Waco Comfort') .name"); await p.waitForSelector("#detail h2:has-text('Waco Comfort')"); await paper(() => p.click("#detail [aria-label=More]"), "text=Print brief", ["Waco Comfort"], 1); await p.click("#detail [aria-label=Close]");
      await p.click("tr:has-text('Waco Comfort') button:has-text('Write')"); assert.match(await p.inputValue("dialog [name=body]"), /in business since 1978/); await shot(p, "compose");
      await p.click("dialog button:has-text('I sent it')"); await said(p, "Waco Comfort is contacted"); await p.waitForSelector(".board tr:has-text('Waco Comfort')", {state: "detached"});
      await p.click("nav >> text=Outreach"); await p.waitForSelector("text=Waiting for an answer (1)"); await shot(p, "outreach");
      await p.click("button:has-text('They answered')"); await p.check("dialog [value=no]"); await p.click("dialog button:has-text('Save')"); await p.waitForSelector("text=Answered (1)");
      await p.click("nav >> text=Targets"); await p.selectOption(".board tbody tr:nth-child(2) td:last-child select", "passed"); await p.waitForSelector("dialog >> text=Too small"); await shot(p, "why");
      await p.check("dialog [value=too_small]"); await p.fill("dialog [name=note]", "Two vans"); await p.click("dialog button:has-text('Pass')"); await said(p, "is now passed");
      await p.click("nav >> text=Add-ons"); await p.click("button:has-text('Choose a company')"); await p.fill("dialog [type=search]", "waco comfort"); await p.click("dialog button:has-text('Waco Comfort')");
      await p.waitForSelector(".map svg .dot"); assert.ok(await p.locator(".map .land").count() > 0); await p.hover(".map .dot >> nth=0"); await p.waitForSelector(".tip:not([hidden])"); await shot(p, "addons");
      await p.click("nav >> text=Targets"); await p.waitForSelector(".board");
    });
    await step("record how calls went, with the keyboard and from a spreadsheet", async () => {
      const more = `import time
from levi.pipeline import Levi
from levi.config import Settings
l=Levi(Settings(), log=print)
for n in range(3):
    c=l.db.upsert_company({"name":f"Call Air {n}","city":"Waco","state":"TX","website":f"https://call{n}.example"})
    l.db.snap(c,"_site",None,raw={"facts":[{"kind":"family","text":"Says it is family owned","value":"family owned","quote":"Family owned","url":"https://x.example"}],"pages":[],"phone":f"(254) 555-020{n}","ts":time.time()},source="website")
    l.score_company(c)`;
      execFileSync("python", ["-c", more], {env, cwd: root});
      await p.click("nav >> text=Call list"); const row = n => `.board tr:has-text('Call Air ${n}')`; await p.waitForSelector(row(2));
      const [sheet] = await Promise.all([p.waitForEvent("download"), p.click("a:has-text('Download')")]), text = fs.readFileSync(await sheet.path(), "utf8"); assert.match(text.split("\n")[0], /result,result note/);
      await p.focus(row(0) + " .log"); await p.keyboard.press("Enter"); await p.waitForSelector("dialog >> text=How did the call to Call Air 0 go?"); await p.click("dialog button:has-text('Save')"); assert.ok(await p.isVisible("dialog"), "a result must be chosen");
      await p.focus("dialog [value=good]"); await p.keyboard.press("Space"); await p.keyboard.press("Tab"); await p.keyboard.type("Wants to talk in May"); await shot(p, "call-result"); await p.keyboard.press("Enter"); await said(p, "under Called");
      await p.waitForSelector(row(0), {state: "detached"}); assert.ok(await p.evaluate(() => document.activeElement.classList.contains("log")), "the next company's button has the focus");
      await p.click(row(1) + " .log"); await p.check("dialog [value=no_answer]"); await p.click("dialog button:has-text('Save')"); await said(p, "stays on the list"); await p.waitForSelector(row(1) + " .said:has-text('No answer')"); await shot(p, "calls-said");
      await p.click(".seg >> text=Called"); await p.waitForSelector(row(0) + " .said:has-text('Wants to talk in May')"); await p.waitForSelector("text=A share is shown from 10 companies reached"); await p.click("summary"); await p.waitForSelector("text=Possible sale flagged");
      const filled = text.split("\n").map(l => /Call Air 1/.test(l) ? l.replace(/,,\r?$/, ",not HVAC,") : /Call Air 2/.test(l) ? l.replace(/,,\r?$/, ",hm,") : l).join("\n"), send = async () => { await p.click("button:has-text('Read results from a file')"); await p.setInputFiles("dialog [name=file]", {name: "c.csv", mimeType: "text/csv", buffer: Buffer.from(filled)}); await p.click("dialog button:has-text('Read it')"); await p.waitForSelector("dialog >> text=Some lines need a look"); };
      await send(); await p.waitForSelector("dialog >> text=1 result recorded, 0 recorded before."); assert.match(await p.innerText("dialog li"), /Call Air 2: “hm”/); await shot(p, "call-import"); await p.click("dialog button:has-text('Done')"); await p.waitForSelector(row(1) + " .said:has-text('Wrong trade')");
      await send(); await p.waitForSelector("dialog >> text=0 results recorded, 1 recorded before."); await p.click("dialog button:has-text('Done')");
      await p.click(row(1) + " .log"); await p.click("dialog button:has-text('Take it back')"); await p.waitForSelector(row(1) + " .said:has-text('No answer')"); await p.reload(); await p.waitForSelector(row(0)); await p.click("summary"); await shot(p, "calls-called");
      await p.click(".seg >> text=To call"); await p.waitForSelector(row(2)); await p.click("nav >> text=Targets"); await p.waitForSelector(".board");
    });
    await step("import a list, export it", async () => {
      await p.click("header button:has-text('Add')"); await p.click("text=A list (CSV)"); await p.setInputFiles("dialog [name=file]", {name: "l.csv", mimeType: "text/csv", buffer: Buffer.from("Company,Website,State\nZed Plumbing,zed.test,TX\n")});
      await p.fill("dialog [name=source]", "Show list"); await p.click("dialog .end .btn:not(.quiet)"); await said(p, "1 added");
      await p.click("nav >> text=Targets"); await p.click("button:has-text('Export')"); const [d] = await Promise.all([p.waitForEvent("download"), p.click("text=Spreadsheet")]); assert.match(fs.readFileSync(await d.path(), "utf8"), /Zed Plumbing/);
    });
    await step("start a job, add a schedule", async () => {
      await p.click("nav >> text=Activity"); await p.waitForSelector("h2:has-text('Schedules')"); await p.click("#list button:has-text('Start')"); await p.click(".menu button:has-text('Back up the database')");
      await p.waitForFunction(() => document.querySelectorAll(".job .good").length >= 2);
      await p.click("text=Add a schedule"); await p.click("dialog button:has-text('Add schedule')"); await p.waitForSelector("text=Every Monday at 06:00"); await shot(p, "activity");
    });
    await step("invite a viewer, who cannot change anything", async () => {
      await p.click("button.who:has-text('Ana')"); await p.click(".menu >> text=Settings"); await p.click("text=Add a person"); await p.fill("dialog [name=email]", "vic@fund.test"); await p.fill("dialog [name=name]", "Vic"); await p.selectOption("dialog [name=role]", "viewer");
      await p.click("dialog button:has-text('Add person')"); const pw = await p.textContent(".secret"); await p.click("text=I have copied it"); await p.waitForSelector("td:has-text('vic@fund.test')"); await shot(p, "settings");
      const v = await open(); await signIn(v, "vic@fund.test", pw); await newPassword(v, pw, PW + "!"); await v.click("nav >> text=Targets");
      await v.waitForSelector(".board"); assert.equal(await v.locator("text=Find companies").count(), 0); assert.ok(await v.locator(".board tbody select").first().isDisabled());
      assert.equal(await v.evaluate(() => fetch("/api/bulk", {method: "POST", headers: {"Content-Type": "application/json"}, body: '{"ids":[1],"status":"passed"}'}).then(r => r.status)), 403);
      await v.click("nav >> text=Call list"); await v.waitForSelector(".board tr:has-text('Call Air 1') .said"); assert.equal(await v.locator(".log").count(), 0); await v.click(".seg >> text=Called"); await v.waitForSelector("tr:has-text('Call Air 0')"); assert.equal(await v.locator("text=Read results from a file").count(), 0);
      await v.context().close();
    });
    await step("let an AI assistant in, and end it", async () => {
      const back = "http://localhost:9/callback", verifier = "v".repeat(50), r = await (await p.request.post(url + "/oauth/register", {data: {client_name: "Claude", redirect_uris: [back]}})).json();
      const q = new URLSearchParams({response_type: "code", client_id: r.client_id, redirect_uri: back, state: "s", code_challenge: crypto.createHash("sha256").update(verifier).digest("base64url"), code_challenge_method: "S256"});
      const v = await open(); let code; await v.route(back + "**", x => { code = new URL(x.request().url()).searchParams.get("code"); return x.fulfill({body: "done"}); });
      await v.goto(url + "/oauth/authorize?" + q); await v.fill("[name=email]", "ana@fund.test"); await v.fill("[name=password]", PW); await v.click("button:text-is('Sign in')");
      await v.waitForSelector("text=Connect Claude?"); await shot(v, "connect"); assert.ok(!await v.isChecked("[name=ai]")); await v.click("button:text-is('Allow')"); await v.waitForSelector("text=done"); await v.context().close();
      const t = await (await p.request.post(url + "/oauth/token", {form: {grant_type: "authorization_code", code, client_id: r.client_id, redirect_uri: back, code_verifier: verifier}})).json();
      const ask = () => p.request.post(url + "/mcp", {headers: {Authorization: "Bearer " + t.access_token}, data: {jsonrpc: "2.0", id: 1, method: "tools/call", params: {name: "levi_top", arguments: {limit: 1}}}});
      assert.equal((await (await ask()).json()).result.isError, false);
      const m = await p.context().newPage(); await m.goto(url + "/#targets"); await m.waitForSelector(".board"); const firm = (await m.textContent(".board tbody .name")).trim();
      const memo = await (await p.request.post(url + "/mcp", {headers: {Authorization: "Bearer " + t.access_token}, data: {jsonrpc: "2.0", id: 2, method: "tools/call", params: {name: "levi_save_memo", arguments: {company: firm, headline: "Loved by its customers", thesis: "Strong reviews and steady growth.", key_risks: ["Depends on its founder"]}}}})).json(); assert.equal(memo.result.isError, false, JSON.stringify(memo));
      await m.click(".board tbody .name"); await m.click("#detail [role=tab]:has-text('Memo')"); await m.waitForSelector("text=/Written by Ana.* \\(Claude\\)/"); await shot(m, "memo"); await m.close();
      const w = await open(); await w.goto(url + "/oauth/authorize?" + q); await w.click("text=Sign in with your work account"); await w.waitForSelector("text=Connect Claude?"); await w.click("button:text-is('Cancel')"); await w.waitForURL(/error=access_denied/).catch(() => {}); await w.context().close();
      await p.reload(); await p.waitForSelector("h2:has-text('AI assistants')"); await p.locator("h2:has-text('AI assistants')").scrollIntoViewIfNeeded(); await shot(p, "assistants");
      await p.click("button:text-is('Disconnect')"); await p.click("dialog .btn:has-text('Disconnect')"); await p.waitForFunction(() => ![...document.querySelectorAll("button")].some(b => b.textContent === "Disconnect")); assert.equal((await ask()).status(), 401);
    });
    await step("two-factor: turn on, sign in with a code, sign in with a work account", async () => {
      await p.click("button:has-text('Turn on')"); const key = (await p.textContent("dialog .secret")).replace(/\s/g, ""); await shot(p, "two-factor");
      await p.fill("dialog [name=code]", "000"); await p.click("dialog .btn:has-text('Turn on')"); await p.waitForSelector("text=not right");
      await p.fill("dialog [name=code]", code(key)); await p.click("dialog .btn:has-text('Turn on')"); await p.waitForSelector("text=Keep these recovery codes"); const spare = (await p.textContent("dialog pre")).split("\n"); assert.equal(spare.length, 10); await shot(p, "recovery");
      await p.click("text=I have saved them"); await p.waitForSelector("button:has-text('Turn off')");
      const v = await open(); await signIn(v, "ana@fund.test", PW); await v.waitForSelector("text=enter the code"); await shot(v, "signin-code"); await v.fill("[name=code]", spare[3]); await v.click("button:text-is('Sign in')"); await v.waitForSelector(".composer"); await v.context().close();
      const w = await open(); await w.goto(url); await w.click("text=Sign in with your work account"); await w.waitForSelector(".composer");
      await w.click("button.who:has-text('Ana')"); await w.click("text=Sign out"); await w.waitForSelector("[name=email]"); who = "stranger@fund.test"; await w.click("text=Sign in with your work account"); await w.waitForSelector("text=nobody has added it here"); await shot(w, "stranger"); await w.context().close();
      await p.click("header button:has-text('Add')"); await p.click("text=Groups from the health-care register"); await p.waitForSelector("dialog [name=sector]"); await shot(p, "register"); await p.keyboard.press("Escape");
      await p.click("nav >> text=Activity"); await p.click("#list button:has-text('Start')"); await p.waitForSelector(".menu >> text=Sync with HubSpot"); await p.keyboard.press("Escape"); await p.click("nav >> text=Targets"); await p.waitForSelector(".board");
    });
    await step("phone and dark", async () => {
      const storageState = await p.context().storageState();
      for (const [name, opts] of [["phone", {viewport: {width: 390, height: 844}}], ["dark", {colorScheme: "dark"}]]) {
        const q = await open({...opts, storageState}); await q.goto(url); await q.waitForSelector(".stats"); await shot(q, name + "-home"); await q.goto(url + "/#targets"); await q.waitForSelector(".board"); await shot(q, name);
        const wide = await q.evaluate(() => document.documentElement.scrollWidth <= innerWidth ? [] : [...document.querySelectorAll("body *")].filter(n => n.getBoundingClientRect().right > innerWidth + 1).map(n => n.tagName + "." + n.className + " " + n.textContent.slice(0, 30)).slice(0, 8));
        assert.deepEqual(wide, [], name + " scrolls sideways");
        for (const [at, n] of [["#calls", "-calls"], ["#calls?called=1", "-called"]]) { await q.goto(url + "/" + at); await q.waitForSelector(".board .log"); if (n === "-called") await q.click("summary"); await shot(q, name + n); assert.ok(await q.evaluate(() => { const l = document.querySelector("#list"); return l.scrollWidth <= l.clientWidth; }), name + n + " scrolls sideways"); }
        await q.click(".board .log >> nth=0"); await q.waitForSelector("dialog >> text=How did the call"); await shot(q, name + "-call-result"); await q.keyboard.press("Escape"); await q.goto(url + "/#targets"); await q.waitForSelector(".board tbody tr:nth-child(2) .alpha");
        await q.click(".board tbody tr:nth-child(2) .name"); await q.waitForSelector("#detail >> text=Pillars"); await shot(q, name + "-company");
        assert.ok(await q.evaluate(() => { const d = document.querySelector("#detail"); return d.scrollWidth <= d.clientWidth; }), name + " company scrolls sideways"); await q.context().close();
      }
    });
    await step("sign out", async () => { await p.click("button.who:has-text('Ana')"); await p.click("text=Sign out"); await p.waitForSelector("[name=email]"); assert.equal((await p.request.get(url + "/api/board")).status(), 401); });
    assert.deepEqual(problems, []); assert.ok(!/^error |Traceback/m.test(log), log);
    console.log("all good");
  } catch (e) { console.error(e, "\n", problems, log.slice(-2000)); process.exitCode = 1; }
  finally { idp.close(); await browser.close(); server.kill(); await new Promise(r => server.exitCode === null ? server.once("exit", r) : r()); fs.rmSync(home, {recursive: true, force: true}); }
})();
