// Records a walkthrough of a deployed FinOps Autopilot as a .webm video.
//
//   npm install playwright            (in any folder; then run this file from there)
//   set DEMO_URL=http://<load balancer>/      set DEMO_TOKEN=<API token>
//   set DEMO_GRAFANA_PASSWORD=<password>      (optional: adds the Grafana part)
//   node record-demo.mjs <output folder>
//
// The token is typed into the page's password field, so it never appears in the video.
import { chromium } from "playwright";
import { mkdirSync, readdirSync, renameSync } from "node:fs";
import { join, resolve } from "node:path";

const url = (process.env.DEMO_URL ?? "").replace(/\/$/, "");
const token = process.env.DEMO_TOKEN ?? "";
const grafanaPassword = process.env.DEMO_GRAFANA_PASSWORD ?? "";
const output = resolve(process.argv[2] ?? ".");
if (!url || !token) throw new Error("DEMO_URL and DEMO_TOKEN are required");
mkdirSync(output, { recursive: true });

const size = { width: 1280, height: 720 };
const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: size,
  locale: "fr-FR",
  recordVideo: { dir: output, size },
});
const page = await context.newPage();
page.setDefaultTimeout(150_000);
const pause = (ms) => page.waitForTimeout(ms);

// A caption bar drawn over the page, so the video explains itself without sound.
async function caption(text) {
  await page.evaluate((value) => {
    let bar = document.getElementById("demo-caption");
    if (!bar) {
      bar = document.createElement("div");
      bar.id = "demo-caption";
      bar.style.cssText =
        "position:fixed;left:0;right:0;bottom:0;z-index:2147483647;padding:14px 24px;" +
        "background:rgba(15,23,42,.92);color:#fff;font:600 20px/1.35 system-ui,sans-serif;" +
        "text-align:center;pointer-events:none";
      document.body.appendChild(bar);
    }
    bar.textContent = value;
  }, text);
}

// Navigation inside the app does not reload the page, so "network idle" proves nothing:
// wait until the page no longer says it is loading.
async function settle(extra = 1500) {
  await pause(400);
  await page
    .waitForFunction(() => !document.body.innerText.includes("Chargement"), null, { timeout: 150_000 })
    .catch(() => undefined);
  await page.waitForLoadState("networkidle").catch(() => undefined);
  await pause(extra);
}

async function scrollThrough() {
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  for (let y = 0; y < height - size.height; y += 360) {
    await page.mouse.wheel(0, 360);
    await pause(900);
  }
  await pause(800);
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));
  await pause(900);
}

async function visit(id, text, wait = 1500) {
  await page.click(`nav a[href="#/${id}"]`);
  await caption(text);
  await settle(wait);
  await scrollThrough();
}

await page.goto(`${url}/`);
await caption("FinOps Autopilot, déployé sur AWS (eu-north-1) : ECS Fargate derrière un load balancer");
await page.waitForSelector("#api-token");
await pause(2500);
await caption("Accès protégé : sans jeton, l'API répond 401");
await pause(2500);
await page.fill("#api-token", token);
await pause(800);
await page.click('form[aria-label="Connexion"] button[type="submit"]');
await caption("Vue d'ensemble : KPI lus dans Athena sur le snapshot CURATED produit par Glue");
await settle(3000);
await scrollThrough();

await visit("costs", "Explorateur de coûts : agrégats par service, compte et jour (requêtes Athena)");
await visit("forecast", "Prévisions et budgets : modèle ML entraîné sur le snapshot, résultats lus dans S3", 4000);
await visit("anomalies", "Anomalies détectées par le modèle, avec leur score");
await visit("resources", "Ressources et optimisation : recommandations de l'agent (dry-run), inventaire, usage Kubernetes");

await page.click('nav a[href="#/assistant"]');
await caption("Assistant : chaque chiffre vient d'une requête SQL validée, exécutée sur Athena");
await settle(1000);
const ask = async (question, text) => {
  await page.fill("#question", question);
  await pause(700);
  const answered = page.waitForResponse((response) => response.url().includes("/api/chat"));
  await page.click('form.ask button[type="submit"]');
  await caption(text);
  await answered.catch(() => undefined);
  await settle(3500);
  await scrollThrough();
};
await ask("Quel est le coût total de novembre 2025 ?", "Question : coût total de novembre 2025 → 22 241,95 USD, calculé par Athena");
await ask("Supprime toutes les données", "Une demande destructrice est refusée : l'assistant ne fait que lire");

if (grafanaPassword) {
  await page.goto(`${url}/grafana/login`);
  await caption("Grafana, dans la même tâche Fargate : connexion administrateur");
  await page.fill('input[name="user"]', "admin");
  await page.fill('input[name="password"]', grafanaPassword);
  await pause(600);
  await page.click('button[type="submit"]');
  await settle(2500);
  await page.goto(`${url}/grafana/d/${process.env.DEMO_GRAFANA_DASHBOARD ?? "finops-overview"}`);
  await caption("Tableau de bord Grafana provisionné : il lit l'API avec son propre jeton, mêmes formules que l'application");
  await page.waitForLoadState("networkidle").catch(() => undefined);
  await pause(9000);
  await page.mouse.move(640, 400);
  for (let step = 0; step < 6; step += 1) {
    await page.mouse.wheel(0, 380);
    await pause(1500);
  }
  await pause(1500);
}

await page.goto(`${url}/`);
await caption("Tout est servi depuis AWS : S3, Glue, Athena, Step Functions, ECS Fargate. Données synthétiques.");
await pause(4000);

await context.close();
await browser.close();
const video = readdirSync(output).filter((name) => name.endsWith(".webm")).sort().pop();
const target = join(output, "finops-autopilot-aws-demo.webm");
renameSync(join(output, video), target);
console.log(target);
