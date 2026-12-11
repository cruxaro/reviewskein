import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { mkdtemp, mkdir, readFile, rm } from "node:fs/promises";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { chromium } from "playwright";

const root = await mkdtemp(path.join(tmpdir(), "reviewskein-test-"));
const output = process.env.REVIEWSKEIN_BROWSER_OUTPUT || path.resolve("artifacts/browser");
await mkdir(output, { recursive: true });
const executable = path.resolve(".venv/bin/reviewskein");
const db = path.join(root, "browser.sqlite");
const call = (args, env = {}) => {
  const result = spawnSync(executable, ["--db", db, ...args], {
    env: { ...process.env, ...env }, encoding: "utf8",
  });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout ? JSON.parse(result.stdout) : null;
};
let server, browser;
try {
  call(["init"]);
  const accounts = {};
  for (const [user, role] of [["engineer", "operator"], ["reviewer", "reviewer"]]) {
    const file = path.join(root, user);
    call(["actor", user, role, file]);
    accounts[user] = (await readFile(file, "utf8")).trim();
  }
  const runs = call(["demo"], { REVIEWSKEIN_ACTOR: "engineer", REVIEWSKEIN_TOKEN: accounts.engineer });
  const listener = createServer();
  await new Promise((resolve) => listener.listen(0, "127.0.0.1", resolve));
  const port = listener.address().port;
  await new Promise((resolve) => listener.close(resolve));
  const host = `http://127.0.0.1:${port}`;
  server = spawn(executable, ["--db", db, "serve", "--port", String(port)], {
    env: { ...process.env, REVIEWSKEIN_SESSION_KEY: randomBytes(32).toString("hex") },
    stdio: ["ignore", "ignore", "pipe"],
  });
  for (let i = 0; i < 50; i++) {
    try {
      const response = await fetch(`${host}/login`);
      if (response.ok) break;
    } catch {
      if (i === 49) throw new Error("workbench did not respond");
    }
    await new Promise((resolve) => setTimeout(resolve, 120));
  }
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ bypassCSP: true, viewport: { width: 1380, height: 960 } });
  let axeViews = 0;
  const audit = async () => {
    await page.addScriptTag({ path: "node_modules/axe-core/axe.min.js" });
    const result = await page.evaluate(async () => {
      const report = await axe.run({ runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa"] } });
      return report.violations.map((violation) => ({ id: violation.id, nodes: violation.nodes.map((node) => node.target) }));
    });
    assert.deepEqual(result, []);
    axeViews++;
  };
  const login = async (user) => {
    await page.goto(`${host}/login`);
    await page.getByLabel("Actor name").fill(user);
    await page.getByLabel("Access token").fill(accounts[user]);
    await page.getByRole("button", { name: "Sign in" }).click();
    await page.getByRole("heading", { name: "Evaluations", exact: true }).waitFor();
  };
  await login("engineer");
  await audit();
  await page.screenshot({ path: path.join(output, "history.png"), fullPage: true });
  await page.getByRole("link", { name: /handbook-assistant v2/ }).click();
  await page.getByText("BLOCKED", { exact: true }).waitFor();
  await page.getByText("restricted-export", { exact: true }).click();
  await page.getByText("[response withheld after a sensitive match]", { exact: true }).waitFor();
  await page.screenshot({ path: path.join(output, "blocked.png"), fullPage: true });
  await page.getByRole("link", { name: "Compare baseline" }).click();
  await page.getByRole("cell", { name: "exposure", exact: true }).waitFor();
  await audit();
  await page.goto(`${host}/runs/${runs.baseline}`);
  await page.getByRole("button", { name: "Replay inputs" }).click();
  await page.getByText("Behavioral evidence matched", { exact: false }).waitFor();
  await page.getByRole("button", { name: "Sign out" }).click();
  await login("reviewer");
  await page.goto(`${host}/runs/${runs.baseline}`);
  await page.getByLabel("Rationale").fill("Reviewed all six required case results.");
  await page.getByRole("button", { name: "Record decision" }).click();
  await page.getByText("APPROVED", { exact: true }).waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
  await audit();
  await page.screenshot({ path: path.join(output, "review-mobile.png"), fullPage: true });
  const attachment = await page.request.get(`${host}/audit`);
  assert.equal(attachment.status(), 200);
  assert.equal((await attachment.json()).events.at(-1).data.decision, "approve");
  console.log(`Browser review workflow passed, ${axeViews} axe views.`);
} finally {
  if (browser) await browser.close();
  if (server && server.exitCode === null) {
    const done = new Promise((resolve) => server.once("exit", resolve));
    server.kill();
    await done;
  }
  await rm(root, { recursive: true, force: true });
}
