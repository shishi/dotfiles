#!/usr/bin/env node
// kata の upstream 同期検出。
//
// 採用中のコミットと公式 upstream の HEAD を比較し、変更された構成要素を
// inventory.json の採用方針で分類する。未分類の変更があれば失敗し、
// 自動では有効化しない。--update-pin のときだけ、分類済みの変更を
// agent-shared/pstack の写しと採用記録へ取り込む。
// 通常の経路で LLM は起動しない。
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { closeSync, cpSync, existsSync, lstatSync, mkdirSync, openSync, readFileSync, readdirSync, readlinkSync, rmSync, writeFileSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const KATA = join(dirname(fileURLToPath(import.meta.url)), "..");
const REPO = join(KATA, "..", "..");

export function classifyPaths(paths, inventory) {
  const components = inventory?.components ?? [];
  const classified = [];
  const unclassified = [];
  const excludedChanged = [];
  for (const raw of paths) {
    const path = raw.startsWith("pstack/") ? raw.slice("pstack/".length) : raw;
    let best = null;
    for (const c of components) {
      if (!c.upstreamPath) continue;
      if (path === c.upstreamPath || path.startsWith(`${c.upstreamPath}/`)) {
        if (!best || c.upstreamPath.length > best.upstreamPath.length) best = c;
      }
    }
    if (!best) {
      unclassified.push(path);
    } else if (best.strategy === "exclude") {
      excludedChanged.push(path);
      classified.push({ path, id: best.id, strategy: best.strategy });
    } else if (best.strategy === "evaluate") {
      unclassified.push(path);
    } else {
      classified.push({ path, id: best.id, strategy: best.strategy });
    }
  }
  return { classified, unclassified, excludedChanged };
}

function git(cache, args, opts = {}) {
  return execFileSync("git", ["-C", cache, ...args], { encoding: "utf8", ...opts });
}

function walk(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    if (entry.name === ".DS_Store" || entry.name === "node_modules") return [];
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return walk(path);
    return [path];
  });
}

// git archive を一時ファイルへ流して展開する。バッファ上限に触れず、
// 展開前の目録で絶対パス・`..`・リンク項目を拒否する。
function extractArchive(cache, commit, destParent, label) {
  const tarPath = join(destParent, `${label}.tar`);
  mkdirSync(destParent, { recursive: true });
  const fd = openSync(tarPath, "w");
  try {
    execFileSync("git", ["-C", cache, "archive", commit, "pstack"], { stdio: ["ignore", fd, "inherit"] });
  } finally {
    closeSync(fd);
  }
  const names = execFileSync("tar", ["-tf", tarPath], { encoding: "utf8" }).split("\n").filter(Boolean);
  const listing = execFileSync("tar", ["-tvf", tarPath], { encoding: "utf8" }).split("\n").filter(Boolean);
  for (const [i, entryPath] of names.entries()) {
    const typeChar = (listing[i] ?? "").charAt(0);
    if (entryPath.startsWith("/") || entryPath.split("/").includes("..")) {
      throw new Error(`unsafe path in upstream archive: ${entryPath}`);
    }
    if (typeChar === "l" || typeChar === "h") {
      throw new Error(`link entry in upstream archive is not accepted: ${entryPath}`);
    }
  }
  const dest = join(destParent, label);
  mkdirSync(dest, { recursive: true });
  execFileSync("tar", ["-xf", tarPath, "-C", dest]);
  rmSync(tarPath, { force: true });
  return join(dest, "pstack");
}

function treeMap(dir, { excludeOut = false } = {}) {
  const map = new Map();
  if (!existsSync(dir)) return map;
  for (const path of walk(dir)) {
    const rel = path.slice(dir.length + 1).split("\\").join("/");
    if (rel === "UPSTREAM") continue;
    if (excludeOut && rel.endsWith(".out")) continue;
    const st = lstatSync(path);
    if (st.isSymbolicLink()) {
      map.set(rel, { link: readlinkSync(path), exec: false });
    } else {
      const hash = createHash("sha256").update(readFileSync(path)).digest("hex");
      map.set(rel, { hash, exec: (st.mode & 0o111) !== 0 });
    }
  }
  return map;
}

function compareTrees(wantDir, haveDir) {
  const want = treeMap(wantDir, { excludeOut: true });
  const have = treeMap(haveDir);
  const drift = [];
  for (const [rel, entry] of want) {
    const got = have.get(rel);
    if (!got) drift.push(`missing ${rel}`);
    else if (JSON.stringify(got) !== JSON.stringify(entry)) drift.push(`differs ${rel}`);
  }
  for (const rel of have.keys()) {
    if (!want.has(rel)) drift.push(`extra ${rel}`);
  }
  return drift;
}

function main() {
  const upstreamPath = process.env.KATA_UPSTREAM_JSON ?? join(KATA, "upstream.json");
  const inventoryPath = process.env.KATA_INVENTORY_JSON ?? join(KATA, "inventory.json");
  const pstackDir = resolve(process.env.KATA_PSTACK_DIR ?? join(REPO, "agent-shared", "pstack"));
  const cache = process.env.KATA_UPSTREAM_CACHE ??
    join(process.env.XDG_CACHE_HOME ?? join(process.env.HOME ?? "", ".cache"), "kata", "cursor-plugins");
  const upstreamMeta = JSON.parse(readFileSync(upstreamPath, "utf8"));
  const url = process.env.KATA_UPSTREAM_URL ?? upstreamMeta.repository;
  const inventory = JSON.parse(readFileSync(inventoryPath, "utf8"));
  const adopted = upstreamMeta.commit;

  if (!existsSync(join(cache, ".git"))) {
    mkdirSync(dirname(cache), { recursive: true });
    execFileSync("git", ["clone", "--quiet", url, cache], { stdio: "inherit" });
  } else {
    execFileSync("git", ["-C", cache, "fetch", "--quiet", url, "HEAD"], { stdio: "inherit" });
  }
  try {
    git(cache, ["cat-file", "-e", `${adopted}^{commit}`]);
  } catch {
    console.log(`FAIL adopted commit ${adopted} is not in the upstream clone at ${cache}`);
    process.exit(1);
  }
  let head;
  try {
    head = execFileSync("git", ["-C", cache, "rev-parse", "FETCH_HEAD"], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).trim();
  } catch {
    head = git(cache, ["rev-parse", "HEAD"]).trim();
  }
  const diffText = git(cache, ["diff", "--name-only", adopted, head, "--", "pstack"]);
  const changed = diffText.split("\n").filter(Boolean);
  const result = classifyPaths(changed, inventory);

  const workParent = join(dirname(cache), `kata-sync-work-${process.pid}`);
  let vendoredDrift;
  try {
    vendoredDrift = compareTrees(
      extractArchive(cache, adopted, workParent, "adopted"),
      pstackDir,
    );
  } catch (e) {
    rmSync(workParent, { recursive: true, force: true });
    console.log(`adopted:  ${adopted} (version ${upstreamMeta.version})`);
    console.log(`upstream: ${head}`);
    console.log(`changed pstack files: ${changed.length} (classified ${result.classified.length}, excluded ${result.excludedChanged.length}, unclassified ${result.unclassified.length})`);
    console.log(`FAIL upstream archive cannot be imported safely: ${e.message}`);
    process.exit(2);
  }

  console.log(`adopted:  ${adopted} (version ${upstreamMeta.version})`);
  console.log(`upstream: ${head}`);
  console.log(`changed pstack files: ${changed.length} (classified ${result.classified.length}, excluded ${result.excludedChanged.length}, unclassified ${result.unclassified.length})`);
  for (const p of result.excludedChanged) console.log(`excluded-changed: ${p}`);
  for (const p of result.unclassified) console.log(`FAIL unclassified upstream change: ${p}`);
  for (const d of vendoredDrift) console.log(`FAIL vendored copy drift at adopted commit: ${d}`);

  const updatePin = process.argv.includes("--update-pin");
  if (updatePin) {
    if (result.unclassified.length > 0) {
      rmSync(workParent, { recursive: true, force: true });
      console.log("FAIL --update-pin refused: unclassified changes exist. Add a policy to inventory.json first.");
      process.exit(2);
    }
    // 破壊的操作の宛先が pstack の写しらしい形をしていることだけ確かめる。
    if (basename(pstackDir) !== "pstack" ||
      !existsSync(join(pstackDir, "plugin.json")) ||
      !existsSync(join(pstackDir, "skills")) ||
      pstackDir === resolve(REPO) || pstackDir === "/") {
      rmSync(workParent, { recursive: true, force: true });
      console.log(`FAIL refusing to replace unsafe target: ${pstackDir}`);
      process.exit(1);
    }
    let updated;
    try {
      updated = extractArchive(cache, head, workParent, "updated");
    } catch (e) {
      rmSync(workParent, { recursive: true, force: true });
      console.log(`FAIL upstream archive cannot be imported safely: ${e.message}`);
      process.exit(2);
    }
    for (const p of walk(updated)) {
      if (p.endsWith(".out")) rmSync(p);
    }
    const version = JSON.parse(readFileSync(join(updated, "plugin.json"), "utf8")).version;
    rmSync(pstackDir, { recursive: true, force: true });
    mkdirSync(dirname(pstackDir), { recursive: true });
    cpSync(updated, pstackDir, { recursive: true });
    rmSync(workParent, { recursive: true, force: true });
    writeFileSync(join(pstackDir, "UPSTREAM"), `${url.replace(/\.git$/, "")}/tree/${head}/pstack\n${version}\n`);
    upstreamMeta.commit = head;
    upstreamMeta.version = version;
    writeFileSync(upstreamPath, `${JSON.stringify(upstreamMeta, null, 2)}\n`);
    inventory.upstream.commit = head;
    inventory.upstream.version = version;
    writeFileSync(inventoryPath, `${JSON.stringify(inventory, null, 2)}\n`);
    console.log(`updated pin to ${head} (version ${version}) in ${pstackDir}`);
    console.log("next: node agent-shared/bin/pstack-codex.mjs && node agent-shared/bin/pstack-antigravity.mjs && node agent-shared/kata/scripts/build.mjs && bash tests/kata.sh");
    return;
  }

  rmSync(workParent, { recursive: true, force: true });
  if (result.unclassified.length > 0 || vendoredDrift.length > 0) process.exit(2);
  console.log("sync check passed: no unclassified changes and the vendored copy matches the adopted commit.");
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main();
}
