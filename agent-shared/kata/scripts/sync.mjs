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
import { closeSync, cpSync, existsSync, lstatSync, mkdirSync, mkdtempSync, openSync, readFileSync, readdirSync, readlinkSync, realpathSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const KATA = join(dirname(fileURLToPath(import.meta.url)), "..");
const REPO = join(KATA, "..", "..");

export function matchComponent(path, inventory) {
  let best;
  for (const component of inventory.components) {
    const prefix = component.upstreamPath;
    if (prefix && (path === prefix || path.startsWith(`${prefix}/`)) &&
        (!best || prefix.length > best.upstreamPath.length)) best = component;
  }
  if (/^skills\/poteto-mode\/(?:playbooks|scripts)\//.test(path) && best?.upstreamPath !== path) return undefined;
  return best;
}

export function classifyPaths(paths, inventory) {
  const classified = [];
  const unclassified = [];
  const excludedChanged = [];
  for (const raw of paths) {
    const path = raw.startsWith("pstack/") ? raw.slice("pstack/".length) : raw;
    const best = matchComponent(path, inventory);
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
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return [path, ...walk(path)];
    return [path];
  });
}

// git のモードを展開前に検査し、tar を標準出力のバッファに載せない。
function extractArchive(cache, commit, destParent, label) {
  const entries = git(cache, ["ls-tree", "-rz", commit, "--", "pstack"]).split("\0").filter(Boolean);
  for (const entry of entries) {
    const tab = entry.indexOf("\t");
    const mode = entry.slice(0, 6);
    const entryPath = entry.slice(tab + 1);
    if (entryPath.startsWith("/") || entryPath.split("/").includes("..")) {
      throw new Error(`unsafe path in upstream archive: ${entryPath}`);
    }
    if (mode !== "100644" && mode !== "100755") {
      throw new Error(`link entry or submodule in upstream archive is not accepted: ${entryPath}`);
    }
  }
  const tarPath = join(destParent, `${label}.tar`);
  mkdirSync(destParent, { recursive: true });
  const fd = openSync(tarPath, "w");
  try {
    // 利用者の改行設定で変換されると、採用済みの写しと一致しなくなる。
    execFileSync("git", ["-C", cache, "-c", "core.autocrlf=false", "-c", "core.eol=lf", "archive", commit, "pstack"], { stdio: ["ignore", fd, "inherit"] });
  } finally {
    closeSync(fd);
  }
  const dest = join(destParent, label);
  mkdirSync(dest, { recursive: true });
  // GNU tar は「C:」をホスト名と解釈するので、パスを引数に渡さない。
  const input = openSync(tarPath, "r");
  try {
    execFileSync("tar", ["-xf", "-"], { cwd: dest, stdio: [input, "inherit", "inherit"] });
  } finally {
    closeSync(input);
  }
  rmSync(tarPath, { force: true });
  return join(dest, "pstack");
}

function treeMap(dir) {
  const map = new Map();
  if (!existsSync(dir)) return map;
  for (const path of walk(dir)) {
    const rel = path.slice(dir.length + 1).split("\\").join("/");
    if (rel === "UPSTREAM") continue;
    const st = lstatSync(path);
    if (st.isSymbolicLink()) {
      map.set(rel, { link: readlinkSync(path), exec: false });
    } else if (st.isDirectory()) {
      map.set(rel, { directory: true });
    } else if (st.isFile()) {
      const hash = createHash("sha256").update(readFileSync(path)).digest("hex");
      map.set(rel, { hash, exec: (st.mode & 0o111) !== 0 });
    } else {
      map.set(rel, { mode: st.mode });
    }
  }
  return map;
}

function compareTrees(wantDir, haveDir) {
  const want = treeMap(wantDir);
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

const readJson = (path) => JSON.parse(readFileSync(path, "utf8"));
const writeJson = (path, value) => writeFileSync(path, `${JSON.stringify(value, null, 2)}\n`);
const pinText = ({ repository, commit, version }) => `${repository.replace(/\.git$/, "")}/tree/${commit}/pstack\n${version}\n`;

function verifyCandidate(workParent, source, upstream, inventory) {
  const candidate = join(workParent, "candidate");
  const agentShared = join(candidate, "agent-shared");
  const kata = join(agentShared, "kata");
  mkdirSync(kata, { recursive: true });
  mkdirSync(join(agentShared, "bin"));
  cpSync(source, join(agentShared, "pstack"), { recursive: true });
  cpSync(join(REPO, "claude", "agents"), join(candidate, "claude", "agents"), { recursive: true });
  cpSync(join(REPO, "agent-shared", "bin", "pstack-plugin.mjs"), join(agentShared, "bin", "pstack-plugin.mjs"));
  for (const name of ["README.md", "adapters", "profiles.json", "scripts"]) {
    cpSync(join(KATA, name), join(kata, name), { recursive: true });
  }
  const nextMeta = join(kata, "upstream.json");
  const nextInventory = join(kata, "inventory.json");
  writeJson(nextMeta, upstream);
  writeJson(nextInventory, inventory);
  for (const command of ["build", "validate"]) {
    try {
      execFileSync(process.execPath, [join(kata, "scripts", `${command}.mjs`)], {
        cwd: candidate,
        stdio: "inherit",
      });
    } catch {
      throw new Error(`candidate ${command} failed. Fix the reported problems before updating the pin.`);
    }
  }
  return [nextMeta, nextInventory];
}

function adoptCandidate(files, checkTargets) {
  const changes = [];
  let preserveBackups = false;
  try {
    for (const [source, destination] of files) {
      const directory = mkdtempSync(join(dirname(destination), ".kata-sync-"));
      const staged = join(directory, "new");
      const backup = join(directory, "old");
      changes.push({ directory, destination, staged, backup, moved: false, installed: false });
      cpSync(source, staged, { recursive: true });
    }
    checkTargets();
    for (const change of changes) {
      renameSync(change.destination, change.backup);
      change.moved = true;
      renameSync(change.staged, change.destination);
      change.installed = true;
    }
  } catch (error) {
    for (const change of changes.toReversed()) {
      try {
        if (change.installed) renameSync(change.destination, change.staged);
        if (change.moved) renameSync(change.backup, change.destination);
      } catch (rollbackError) {
        preserveBackups = true;
        console.error(`FAIL restore ${change.destination} from ${change.backup}. ${rollbackError.message}`);
      }
    }
    throw error;
  } finally {
    if (!preserveBackups) {
      for (const { directory } of changes) rmSync(directory, { recursive: true, force: true });
    }
  }
}

function main() {
  const upstreamPath = resolve(process.env.KATA_UPSTREAM_JSON ?? join(KATA, "upstream.json"));
  const inventoryPath = resolve(process.env.KATA_INVENTORY_JSON ?? join(KATA, "inventory.json"));
  const pstackDir = resolve(process.env.KATA_PSTACK_DIR ?? join(REPO, "agent-shared", "pstack"));
  const cache = process.env.KATA_UPSTREAM_CACHE ??
    join(process.env.XDG_CACHE_HOME ?? join(process.env.HOME ?? "", ".cache"), "kata", "cursor-plugins");
  const originalMeta = readFileSync(upstreamPath, "utf8");
  const originalInventory = readFileSync(inventoryPath, "utf8");
  const upstreamMeta = JSON.parse(originalMeta);
  const url = process.env.KATA_UPSTREAM_URL ?? upstreamMeta.repository;
  const inventory = JSON.parse(originalInventory);
  const adopted = upstreamMeta.commit;
  if (inventory.upstream?.commit !== adopted || inventory.upstream?.version !== upstreamMeta.version) {
    console.log("FAIL inventory.json and upstream.json record different adopted versions.");
    process.exitCode = 2;
    return;
  }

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
  const diffText = git(cache, ["diff", "--name-only", "--no-renames", "-z", adopted, head, "--", "pstack"]);
  const changed = diffText.split("\0").filter(Boolean);
  const result = classifyPaths(changed, inventory);

  console.log(`adopted:  ${adopted} (version ${upstreamMeta.version})`);
  console.log(`upstream: ${head}`);
  console.log(`changed pstack files: ${changed.length} (classified ${result.classified.length}, excluded ${result.excludedChanged.length}, unclassified ${result.unclassified.length})`);
  for (const p of result.excludedChanged) console.log(`excluded-changed: ${p}`);
  for (const p of result.unclassified) console.log(`FAIL unclassified upstream change: ${p}`);
  const updatePin = process.argv.includes("--update-pin");
  const workParent = mkdtempSync(join(tmpdir(), "kata-sync-work-"));
  let lock;
  try {
    const extract = (commit, label) => {
      try {
        return extractArchive(cache, commit, workParent, label);
      } catch (error) {
        throw new Error(`upstream archive cannot be imported safely. ${error.message}`);
      }
    };
    const adoptedSource = extract(adopted, "adopted");
    const checkTargets = () => {
      const drift = compareTrees(adoptedSource, pstackDir);
      const pinPath = join(pstackDir, "UPSTREAM");
      if (!existsSync(pinPath) || !lstatSync(pinPath).isFile() || readFileSync(pinPath, "utf8") !== pinText(upstreamMeta)) {
        drift.push("differs UPSTREAM");
      }
      for (const change of drift) console.log(`FAIL vendored copy drift at adopted commit: ${change}`);
      if (drift.length > 0) throw new Error("restore the adopted source or save your edits before updating.");
      if (readFileSync(upstreamPath, "utf8") !== originalMeta || readFileSync(inventoryPath, "utf8") !== originalInventory) {
        throw new Error("the pin or inventory changed while sync was running. Retry after checking those edits.");
      }
    };
    checkTargets();
    if (result.unclassified.length > 0) throw new Error("add a policy to inventory.json for each unclassified change.");
    if (!updatePin || head === adopted) {
      console.log("sync check passed: no unclassified changes and the vendored copy matches the adopted commit.");
      return;
    }
    if (basename(pstackDir) !== "pstack" || !lstatSync(pstackDir).isDirectory() ||
        !lstatSync(upstreamPath).isFile() || !lstatSync(inventoryPath).isFile()) {
      throw new Error(`refusing to replace an unsafe target under ${dirname(pstackDir)}`);
    }
    const lockPath = `${pstackDir}.kata-update.lock`;
    mkdirSync(lockPath);
    lock = lockPath;
    checkTargets();
    const updated = extract(head, "updated");
    const version = readJson(join(updated, "plugin.json")).version;
    const nextUpstream = { ...upstreamMeta, commit: head, version };
    if (nextUpstream.generator) nextUpstream.generator = nextUpstream.generator.replace(adopted, head);
    const nextComponents = { ...inventory, upstream: { ...inventory.upstream, commit: head, version } };
    writeFileSync(join(updated, "UPSTREAM"), pinText(nextUpstream));
    const [nextMeta, nextInventory] = verifyCandidate(workParent, updated, nextUpstream, nextComponents);
    adoptCandidate([[updated, pstackDir], [nextMeta, upstreamPath], [nextInventory, inventoryPath]], checkTargets);
    console.log(`updated pin to ${head} (version ${version}) in ${pstackDir}`);
    console.log("Existing distributions still use the previous pin. Run the kata build and any other pstack generators you use, then run bash tests/kata.sh.");
  } catch (error) {
    console.log(`FAIL ${error.message}`);
    process.exitCode = 2;
  } finally {
    if (lock) rmSync(lock, { recursive: true, force: true });
    rmSync(workParent, { recursive: true, force: true });
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(realpathSync(process.argv[1])).href) {
  main();
}
