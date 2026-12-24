// Uses the web app the way a team would, in a real browser. Run: node tests/e2e/app.js  (needs Playwright and Python)
// Set SHOTS=<folder> to keep screenshots.
const {chromium} = require("playwright"), {spawn, execFileSync} = require("child_process");
const fs = require("fs"), os = require("os"), path = require("path"), assert = require("assert");
const root = path.resolve(__dirname, "../.."), home = fs.mkdtempSync(path.join(os.tmpdir(), "levi-e2e-"));
const env = {...process.env, LEVI_HOME: home, LEVI_BACKEND: "none", PYTHONPATH: root};
const levi = (...a) => execFileSync("python", ["-m", "levi.cli", ...a], {env, cwd: root, encoding: "utf8"});
const SHOTS = process.env.SHOTS, PW = "correct horse 42 staple";

(async () => {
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
  const signIn = async (p, email, pw) => { await p.goto(url); await p.fill("[name=email]", email); await p.fill("[name=password]", pw); await p.click("button:has-text('Sign in')"); };
  const newPassword = async (p, old, pw) => { await p.fill("[name=old]", old); await p.fill("[name=new]", pw); await p.fill("[name=again]", pw); await p.click("button:has-text('Change password')"); };
  const said = (p, text) => p.waitForFunction(t => !document.querySelector("#say").hidden && document.querySelector("#say").textContent.includes(t), text);
  const rows = (p, lo, hi) => p.waitForFunction(([lo, hi]) => { const n = document.querySelectorAll(".board tbody tr").length; return n >= lo && n <= hi; }, [lo, hi]);
  try {
    const p = await open();
    await step("wrong password, then a first sign-in that sets a password", async () => {
      await signIn(p, "ana@fund.test", "nope nope nope"); await p.waitForSelector("text=do not match"); await shot(p, "signin");
      await p.fill("[name=password]", first); await p.click("button:has-text('Sign in')");
      await newPassword(p, first, PW); await p.waitForSelector(".board"); await shot(p, "targets");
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
      await p.waitForSelector("#detail h2:has-text('Lone Star Vets')"); await p.click("#detail button:has-text('Close')"); await p.waitForSelector("#side .count:has-text('+1')");
      await p.click("#side >> text=Texas"); await p.waitForSelector("#side .count", {state: "detached"}); await p.waitForSelector("tr:has-text('Lone Star Vets') .tag.new");
    });
    await step("tag several at once", async () => {
      await p.click("text=All targets"); await rows(p, 30, 100);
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
      await p.click("nav >> text=Pipeline"); await p.waitForSelector(".cols .card"); await shot(p, "pipeline"); await p.click("nav >> text=This week"); await p.waitForSelector("text=The last 7 days"); await shot(p, "week");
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
      await p.click("header button:has-text('Ana')"); await p.click(".menu >> text=Settings"); await p.click("text=Add a person"); await p.fill("dialog [name=email]", "vic@fund.test"); await p.fill("dialog [name=name]", "Vic"); await p.selectOption("dialog [name=role]", "viewer");
      await p.click("dialog button:has-text('Add person')"); const pw = await p.textContent(".secret"); await p.click("text=I have copied it"); await p.waitForSelector("td:has-text('vic@fund.test')"); await shot(p, "settings");
      const v = await open(); await signIn(v, "vic@fund.test", pw); await newPassword(v, pw, PW + "!");
      await v.waitForSelector(".board"); assert.equal(await v.locator("text=Find companies").count(), 0); assert.ok(await v.locator(".board tbody select").first().isDisabled());
      assert.equal(await v.evaluate(() => fetch("/api/bulk", {method: "POST", headers: {"Content-Type": "application/json"}, body: '{"ids":[1],"status":"passed"}'}).then(r => r.status)), 403);
      await v.context().close();
    });
    await step("phone and dark", async () => {
      const storageState = await p.context().storageState();
      for (const [name, opts] of [["phone", {viewport: {width: 390, height: 844}}], ["dark", {colorScheme: "dark"}]]) {
        const q = await open({...opts, storageState}); await q.goto(url); await q.waitForSelector(".board"); await shot(q, name);
        const wide = await q.evaluate(() => document.documentElement.scrollWidth <= innerWidth ? [] : [...document.querySelectorAll("body *")].filter(n => n.getBoundingClientRect().right > innerWidth + 1).map(n => n.tagName + "." + n.className + " " + n.textContent.slice(0, 30)).slice(0, 8));
        assert.deepEqual(wide, [], name + " scrolls sideways");
        await q.click(".board tbody tr:nth-child(2) .name"); await q.waitForSelector("#detail >> text=Pillars"); await shot(q, name + "-company");
        assert.ok(await q.evaluate(() => { const d = document.querySelector("#detail"); return d.scrollWidth <= d.clientWidth; }), name + " company scrolls sideways"); await q.context().close();
      }
    });
    await step("sign out", async () => { await p.click("header button:has-text('Ana')"); await p.click("text=Sign out"); await p.waitForSelector("[name=email]"); assert.equal((await p.request.get(url + "/api/board")).status(), 401); });
    assert.deepEqual(problems, []); assert.ok(!/^error |Traceback/m.test(log), log);
    console.log("all good");
  } catch (e) { console.error(e, "\n", problems, log.slice(-2000)); process.exitCode = 1; }
  finally { await browser.close(); server.kill(); await new Promise(r => server.exitCode === null ? server.once("exit", r) : r()); fs.rmSync(home, {recursive: true, force: true}); }
})();
