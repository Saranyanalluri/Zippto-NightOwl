// Run against a local Streamlit server. Uses Chromium DevTools without external packages.
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { performance } from "node:perf_hooks";

const started = performance.now();
const url = new URL(process.argv[2] || "http://127.0.0.1:8501");
if (url.hostname !== "127.0.0.1") throw new Error("Use the loopback dashboard");
const screenshots = path.resolve(process.env.DASHBOARD_SCREENSHOT_DIR || "reports/dashboard_screenshots");
await fs.mkdir(screenshots, { recursive: true });
const temporary = await fs.mkdtemp(path.join(tmpdir(), "zippto-p10-"));
const downloads = path.join(temporary, "downloads");
await fs.mkdir(downloads);
const candidates = [process.env.CHROME_PATH, "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"].filter(Boolean);
let executable;
for (const candidate of candidates) {
  try { await fs.access(candidate); executable = candidate; break; } catch {}
}
if (!executable) throw new Error("Set CHROME_PATH to local Chromium");
const browser = spawn(executable, ["--headless", "--no-sandbox", "--disable-gpu", "--disable-background-networking",
  "--disable-component-update", "--disable-sync", "--no-first-run", "--no-default-browser-check",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "--remote-debugging-port=0",
  "--user-data-dir=" + path.join(temporary, "profile"), "about:blank"], { stdio: "ignore", windowsHide: true });
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(label, condition, timeout = 22000) {
  const limit = performance.now() + timeout;
  let last;
  while (performance.now() < limit) {
    try { const result = await condition(); if (result) return result; } catch (error) { last = error.message; }
    await sleep(150);
  }
  throw new Error("Timed out: " + label + (last ? " (" + last + ")" : ""));
}
let socket;
let sequence = 0;
const pending = new Map();
const external = new Set();
let evalJs;
try {
  const port = await until("Chrome DevTools", async () =>
    (await fs.readFile(path.join(temporary, "profile", "DevToolsActivePort"), "utf8")).split(/\r?\n/)[0]);
  const target = (await (await fetch("http://127.0.0.1:" + port + "/json/list")).json())
    .find(item => item.type === "page");
  socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, { once: true });
    socket.addEventListener("error", reject, { once: true });
  });
  socket.addEventListener("message", event => {
    const message = JSON.parse(event.data);
    if (message.method === "Network.requestWillBeSent") {
      const value = new URL(message.params.request.url);
      if (/^https?:$/.test(value.protocol) && value.hostname !== "127.0.0.1") external.add(value.origin);
    }
    if (message.id && pending.has(message.id)) {
      pending.get(message.id)(message);
      pending.delete(message.id);
    }
  });
  const cdp = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++sequence;
    const timeout = setTimeout(() => {
      pending.delete(id);
      reject(new Error("DevTools timeout: " + method));
    }, 12000);
    pending.set(id, response => {
      clearTimeout(timeout);
      if (response.error) reject(new Error(response.error.message));
      else resolve(response.result);
    });
    socket.send(JSON.stringify({ id, method, params }));
  });
  evalJs = async expression => {
    const result = await cdp("Runtime.evaluate", { expression, returnByValue: true });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.text);
    return result.result.value;
  };
  const literal = JSON.stringify;
  const text = value => evalJs("document.body.innerText.includes(" + literal(value) + ")");
  const metric = index => evalJs("document.querySelectorAll('[data-testid=stMetricValue]')[" + index + "]?.innerText");
  const expect = (value) => until(value, () => text(value));
  const mouseClick = async ([x, y]) => {
    await cdp("Input.dispatchMouseEvent", {type: "mouseMoved", x, y});
    await cdp("Input.dispatchMouseEvent", {type: "mousePressed", x, y, button: "left", clickCount: 1});
    await cdp("Input.dispatchMouseEvent", {type: "mouseReleased", x, y, button: "left", clickCount: 1});
  };
  const clickText = async (selector, label) => {
    const point = await until(label, () => evalJs("(() => {const e=[...document.querySelectorAll(" +
      literal(selector) + ")].find(v=>v.textContent.trim()===" + literal(label) + "); if(!e)return false; e.scrollIntoView({block:'nearest',behavior:'instant'}); const r=e.getBoundingClientRect(); return [r.x+r.width/2,r.y+r.height/2]})()"));
    await mouseClick(point);
  };
  const viewport = () => evalJs("window.scrollTo(0,0); document.querySelector('[data-testid=stMain]')?.scrollTo(0,0); document.querySelector('[data-testid=stSidebarContent]')?.scrollTo(0,0)");
  const go = async (page, marker) => {
    await clickText("[data-testid=stRadio] label", page);
    await until(page, () => evalJs("document.querySelector('[data-testid=stMain] h1')?.textContent.trim()===" + literal(page)));
    await expect(marker);
    await until("no Streamlit exception", () => evalJs("!document.querySelector('[data-testid=stException]')"));
  };
  const save = async name => {
    await viewport();
    await sleep(320);
    const image = await cdp("Page.captureScreenshot", {format: "png", captureBeyondViewport: false});
    await fs.writeFile(path.join(screenshots, name + ".png"), Buffer.from(image.data, "base64"));
  };
  const select = async (key, label) => {
    const widget = {ops_city:"City", ops_store:"Store", ops_hour:"Placement hour (IST)", ops_week:"Week starting", ops_band:"Daypart",
      ops_arm:"Experiment group", scenario_response:"Fee demand response", scenario_refund:"Refund treatment"}[key];
    const locate = "[...document.querySelectorAll('[data-testid=stSelectbox]')].find(x=>x.querySelector('label')?.innerText.trim()===" + literal(widget) + ")";
    const point = await until("select " + key, () => evalJs("(() => {const e=(" + locate + ")?.querySelector('button:last-child'); if(!e)return false; e.scrollIntoView({block:'nearest',behavior:'instant'}); const r=e.getBoundingClientRect(); const x=r.x+r.width/2,y=r.y+r.height/2; return e.contains(document.elementFromPoint(x,y))?[x,y]:false})()"));
    await mouseClick(point);
    await until(label, () => evalJs("[...document.querySelectorAll('[role=option]')].some(e=>e.textContent.trim()===" + literal(label) + ")"));
    await clickText("[role=option]", label);
  };
  const changeSlider = async (key, value) => {
    const widget = {scenario_volume:"Order volume change (%)", scenario_fee:"Additional fee (INR/order)",
      scenario_aov:"AOV change (%)", scenario_rider:"Rider cost reduction (%)", scenario_fixed:"Fixed cost reduction (%)",
      scenario_demand:"Independent demand shock (%)"}[key];
    await until(key, () => evalJs("(() => {const box=[...document.querySelectorAll('[data-testid=stSlider]')].find(x=>x.querySelector('label')?.innerText.trim()===" + literal(widget) + "); const e=box?.querySelector('[role=slider], input[type=range]'); if(!e)return false; e.scrollIntoView({block:'center'}); e.focus(); return true})()"));
    await cdp("Input.dispatchKeyEvent", { type: "rawKeyDown", key: value, code: value, windowsVirtualKeyCode: value === "End" ? 35 : 39 });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: value, code: value, windowsVirtualKeyCode: value === "End" ? 35 : 39 });
  };
  await cdp("Page.enable");
  await cdp("Network.enable");
  await cdp("Emulation.setDeviceMetricsOverride", {width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false});
  await cdp("Page.setDownloadBehavior", {behavior: "allow", downloadPath: downloads});
  await cdp("Page.navigate", {url: url.href});
  await expect("Night overhead exceeds variable contribution");
  const firstRender = ((performance.now()-started)/1000).toFixed(2);
  await save("01_executive");
  await go("Operations", "Store and date drill-down");
  if (await metric(0) !== "29,343") throw new Error("Default operations order count differs");
  await expect("896 eligible store-nights");
  await select("ops_city", "Bengaluru");
  await until("Bengaluru count", async () => await metric(0) === "10,070");
  await select("ops_store", "SBEN01");
  await expect("SBEN01 · 56 store-date rows");
  await save("02_operations");
  await clickText("button", "Download filtered summary");
  const summary = await until("filtered download", async () => fs.readFile(path.join(downloads, "operations_summary.csv"), "utf8"));
  if (!summary.includes("Bengaluru,SBEN01,Night") || !summary.includes("after fixed")) throw new Error("Filtered download differs");
  const [fields, values] = summary.trim().split(/\r?\n/).map(line => line.split(","));
  if (values[fields.indexOf("fixed_paise")] !== "12880000" || values[fields.indexOf("eligible_store_nights")] !== "56") throw new Error("Filtered fixed ledger differs");
  await clickText("button", "Download store-date detail");
  const detail = await until("store-date download", async () => fs.readFile(path.join(downloads, "operations_store_dates.csv"), "utf8"));
  const rows = detail.trim().split(/\r?\n/);
  if (rows.length !== 57 || !rows.slice(1).every(row => row.startsWith("Bengaluru,SBEN01,"))) throw new Error("Store-date download differs");
  await select("ops_hour", "00:00");
  await expect("cannot receive defensible store-night overhead allocations");
  await select("ops_store", "SBEN04");
  await expect("No delivered orders match this selection");
  await clickText("button", "Reset filters");
  await until("reset", async () => await metric(0) === "29,343");
  await select("ops_week", "05 Oct");
  await until("one observed week", async () => await metric(0) === "3,766");
  await select("ops_band", "Day");
  await expect("The day selection carries no night overhead");
  await select("ops_arm", "control");
  await expect("cannot receive defensible store-night overhead allocations");
  await go("Experiment", "Relative night-order lift");
  await expect("14.85%");
  await save("03_experiment");
  await go("Customer Retention", "Night retention by first-order cohort");
  await expect("85.72%");
  await save("04_retention");
  await go("Decision Simulator", "100.0% pricing retention");
  const baseline = await metric(1);
  await changeSlider("scenario_volume", "End");
  await until("volume scenario changes contribution", async () => (await metric(1)) !== baseline);
  await changeSlider("scenario_fee", "End");
  await until("positive fee reduces retained demand", async () => !(await text("100.0% pricing retention")));
  await select("scenario_response", "high");
  await expect("54.7% pricing retention");
  await select("scenario_refund", "Full platform-funded refund");
  await expect("64.26 orders per eligible store-night");
  await save("05_simulator");
  for (const key of ["scenario_aov", "scenario_rider", "scenario_fixed", "scenario_demand"]) {
    const previous = await metric(1);
    await changeSlider(key, "End");
    await until(key + " changes contribution", async () => (await metric(1)) !== previous);
  }
  await go("Verified Answers and Data Quality", "Independent verification");
  const published = JSON.parse(await fs.readFile("reports/answer_table.json", "utf8"));
  await clickText("summary p", `Q01 · ${published.questions[0].question}`);
  await expect("COUNT(*)");
  await clickText("button", "Download official answers (CSV)");
  const csv = await until("verified download", async () => fs.readFile(path.join(downloads, "answer_table.csv")));
  const hash = bytes => createHash("sha256").update(bytes).digest("hex");
  if (hash(csv) !== hash(await fs.readFile("reports/answer_table.csv"))) throw new Error("Official download differs");
  await save("06_verified");
  if (external.size) throw new Error("External browser requests: " + [...external].join(", "));
  console.log("Browser smoke passed: six pages, city/store drill-down, weekly/day/group/hour filters, reset, empty state, filtered fixed costs, all eight scenario controls, and all three downloads.");
  console.log("Six desktop screenshots saved. No external HTTP requests. First chart " + firstRender + "s; total " + ((performance.now()-started)/1000).toFixed(2) + "s.");
} catch (error) {
  console.error(error.message);
  if (evalJs) {
    try {
      console.error((await evalJs("document.body.innerText")).slice(0, 1800));
      console.error(JSON.stringify(await evalJs("[...document.querySelectorAll('[data-testid=stSelectbox],[data-testid=stSlider]')].map(e=>[e.innerText,[...e.querySelectorAll('input,button,[role],label')].map(x=>[x.tagName,x.getAttribute('role'),x.className])])")));
    } catch {}
  }
  process.exitCode = 1;
} finally {
  if (socket) socket.close();
  browser.kill();
  const scope = path.relative(await fs.realpath(tmpdir()), await fs.realpath(temporary));
  if (scope.startsWith("zippto-p10-") && !scope.includes(path.sep)) {
    await sleep(400);
    try { await fs.rm(temporary, {recursive: true, force: true, maxRetries: 2}); } catch {}
  }
}
