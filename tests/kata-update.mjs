import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { cpSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";
import { test } from "node:test";

const source = fileURLToPath(new URL("../agent-shared/", import.meta.url));
const git = (cwd, ...args) => execFileSync("git", ["-C", cwd, ...args], { encoding: "utf8" }).trim();
const readJson = (path) => JSON.parse(readFileSync(path, "utf8"));
const writeJson = (path, value) => writeFileSync(path, `${JSON.stringify(value, null, 2)}\n`);

function fixture(t) {
  const temp = mkdtempSync(join(tmpdir(), "kata-update-test-"));
  t.after(() => rmSync(temp, { recursive: true, force: true }));
  const remote = join(temp, "official");
  const checkout = join(temp, "checkout");
  const agentShared = join(checkout, "agent-shared");
  const kata = join(agentShared, "kata");
  const vendored = join(agentShared, "pstack");
  const upstreamMeta = join(kata, "upstream.json");
  const inventory = join(kata, "inventory.json");
  const dist = join(kata, "dist");
  mkdirSync(remote);
  mkdirSync(join(agentShared, "bin"), { recursive: true });
  mkdirSync(kata);
  cpSync(join(source, "pstack"), join(remote, "pstack"), { recursive: true });
  rmSync(join(remote, "pstack", "UPSTREAM"));
  cpSync(join(remote, "pstack"), vendored, { recursive: true });
  cpSync(join(source, "..", "claude", "agents"), join(checkout, "claude", "agents"), { recursive: true });
  cpSync(join(source, "bin", "pstack-plugin.mjs"), join(agentShared, "bin", "pstack-plugin.mjs"));
  for (const name of ["adapters", "scripts", "README.md", "inventory.json", "profiles.json", "upstream.json"]) {
    cpSync(join(source, "kata", name), join(kata, name), { recursive: true });
  }
  git(remote, "init", "-q");
  git(remote, "config", "user.email", "kata-test@example.invalid");
  git(remote, "config", "user.name", "kata-test");
  const commit = (description) => {
    git(remote, "add", "-f", "--", "pstack");
    git(remote, "commit", "--no-gpg-sign", "-qm", `test: ${description}`);
    const oid = git(remote, "rev-parse", "--verify", "HEAD");
    assert.match(oid, /^[0-9a-f]{40}$/);
    return oid;
  };
  const initial = commit("seed official pstack fixture");
  const meta = readJson(upstreamMeta);
  writeJson(upstreamMeta, { ...meta, commit: initial });
  const rules = readJson(inventory);
  rules.upstream.commit = initial;
  writeJson(inventory, rules);
  writeFileSync(join(vendored, "UPSTREAM"), `${meta.repository}/tree/${initial}/pstack\n${meta.version}\n`);

  const run = (name, ...args) => execFileSync(process.execPath, [join(kata, "scripts", `${name}.mjs`), ...args], {
    cwd: temp,
    encoding: "utf8",
    stdio: ["ignore", "pipe", "pipe"],
    env: { ...process.env, TMPDIR: temp, KATA_UPSTREAM_URL: remote, KATA_UPSTREAM_CACHE: join(temp, "cache") },
  });
  run("build");
  return { commit, dist, initial, inventory, profiles: join(kata, "profiles.json"), remote: join(remote, "pstack"), run, upstreamMeta, vendored, workflow: join(kata, "adapters", "workflow.md") };
}

test("validate rejects an empty workflow even when all generated copies match", (t) => {
  const f = fixture(t);
  assert.doesNotThrow(() => f.run("validate"));
  writeFileSync(f.workflow, "\n");
  f.run("build");
  assert.throws(() => f.run("validate"), (error) => {
    assert.equal(error.status, 1);
    assert.match(error.stdout + error.stderr, /workflow\.md is empty/);
    return true;
  });
});

function fingerprint(path) {
  const info = statSync(path);
  if (info.isDirectory()) return readdirSync(path).sort().map((name) => [name, fingerprint(join(path, name))]);
  return [info.mode, createHash("sha256").update(readFileSync(path)).digest("hex")];
}

function assertRefusal(f, diagnostic) {
  const targets = [f.upstreamMeta, f.inventory, f.vendored, f.dist];
  const before = targets.map(fingerprint);
  assert.throws(() => f.run("sync", "--update-pin"), (error) => {
    assert.equal(error.status, 2);
    assert.match(error.stdout + error.stderr, diagnostic);
    return true;
  });
  assert.deepEqual(targets.map(fingerprint), before);
}

test("sync rejects a classified candidate whose kata transform cannot run", (t) => {
  const f = fixture(t);
  const mode = join(f.remote, "skills/poteto-mode/SKILL.md");
  const contents = readFileSync(mode, "utf8");
  assert.match(contents, /Bakeoff → \*\*arena\*\*\. Contested design → \*\*interrogate\*\*\./);
  writeFileSync(mode, contents.replace("Contested design → **interrogate**.", "Changed upstream trigger."));
  f.commit("change the classified kata mode trigger");
  assertRefusal(f, /kata-mode trigger not found/);
});

test("sync refuses to overwrite a local edit to the adopted copy", (t) => {
  const f = fixture(t);
  writeFileSync(join(f.vendored, "skills/arena/SKILL.md"), "local edit\n");
  const manifest = join(f.remote, "plugin.json");
  writeJson(manifest, { ...readJson(manifest), version: "0.99.0" });
  f.commit("update the manifest");
  assertRefusal(f, /vendored copy drift at adopted commit: differs skills\/arena\/SKILL\.md/);
});

test("sync rejects an unclassified new skill", (t) => {
  const f = fixture(t);
  const added = join(f.remote, "skills/unclassified/SKILL.md");
  mkdirSync(join(added, ".."), { recursive: true });
  writeFileSync(added, "new source\n");
  f.commit("add an unclassified skill");
  assertRefusal(f, /unclassified upstream change: skills\/unclassified\/SKILL\.md/);
});

test("full context passes validation for all generated distributions", (t) => {
  const f = fixture(t);
  const profile = readJson(f.profiles);
  profile.context.default = "full";
  writeJson(f.profiles, profile);
  f.run("build");
  f.run("validate");
  for (const plugin of ["claude", "codex/plugins/kata"]) {
    assert.equal(readJson(join(f.dist, plugin, "policies/models.json")).context.default, "full");
  }
});

test("sync refuses a candidate with an invalid role model or effort", (t) => {
  const f = fixture(t);
  const profile = readJson(f.profiles);
  profile.models.roles.implementation = { harness: "codex", model: "not-a-model", reasoning: "impossible-effort" };
  writeJson(f.profiles, profile);
  const manifest = join(f.remote, "plugin.json");
  writeJson(manifest, { ...readJson(manifest), version: "0.99.0" });
  f.commit("update the manifest fixture");
  assertRefusal(f, /role implementation: unsupported codex model not-a-model\nFAIL role implementation: unsupported codex effort impossible-effort/);
});

test("sync rejects a symlink in the official archive", (t) => {
  const f = fixture(t);
  // Windows でも OS の権限なしで symlink を commit できるよう、index のモードで作る。
  const linked = join(f.remote, "skills/arena/linked.md");
  writeFileSync(linked, "SKILL.md");
  const oid = git(f.remote, "hash-object", "-w", linked);
  git(f.remote, "config", "core.symlinks", "false");
  git(f.remote, "update-index", "--add", "--cacheinfo", `120000,${oid},pstack/skills/arena/linked.md`);
  f.commit("add an unsupported archive symlink");
  assertRefusal(f, /cannot be imported safely.*link entry/);
});

test("sync adopts updates to a maintained skill, playbook, principle and their references", (t) => {
  const f = fixture(t);
  const skill = "skills/why/SKILL.md";
  const playbook = "skills/poteto-mode/playbooks/investigation.md";
  const principle = "skills/principle-explain-the-number/SKILL.md";
  const originalPrinciple = readFileSync(join(f.remote, principle), "utf8");
  assert.match(originalPrinciple, /\[benchmark-checklist\]\(\.\.\/benchmark-checklist\/SKILL\.md\)/);

  writeFileSync(join(f.remote, skill),
    readFileSync(join(f.remote, skill), "utf8") + "\nName the missing evidence when the record only supports an inference.\n");
  writeFileSync(join(f.remote, playbook),
    readFileSync(join(f.remote, playbook), "utf8") + "\nRecord the commit used for the investigation.\n");
  writeFileSync(join(f.remote, principle), originalPrinciple.replace(
    "For a performance number, run the [benchmark-checklist](../benchmark-checklist/SKILL.md) skill.",
    "Before interpreting a changed number, check the change history with the [why skill](../why/SKILL.md).",
  ));

  const next = f.commit("update maintained workflow guidance");
  assert.notEqual(next, f.initial);
  assert.match(f.run("sync", "--update-pin"), new RegExp(`updated pin to ${next}`));
  assert.equal(readJson(f.upstreamMeta).commit, next);
  assert.equal(readJson(f.inventory).upstream.commit, next);
  f.run("build");
  f.run("validate");
  for (const plugin of ["claude", "codex/plugins/kata"]) {
    const pluginRoot = join(f.dist, plugin);
    assert.equal(readJson(join(pluginRoot, "policies", "upstream.json")).commit, next);
    assert.match(readFileSync(join(pluginRoot, skill), "utf8"), /^Name the missing evidence when the record only supports an inference\.$/m);
    assert.match(readFileSync(join(pluginRoot, "skills/kata-mode/playbooks/investigation.md"), "utf8"), /^Record the commit used for the investigation\.$/m);
    const generatedPrinciple = readFileSync(join(pluginRoot, principle), "utf8");
    assert.match(generatedPrinciple, /Before interpreting a changed number, check the change history with the \[why skill\]\(\.\.\/why\/SKILL\.md\)\./);
    assert.doesNotMatch(generatedPrinciple, /\]\(\.\.\/benchmark-checklist\/SKILL\.md\)/);
  }
});

test("an excluded upstream skill stays in the adopted source and out of both plugins", (t) => {
  const f = fixture(t);
  const inventory = readJson(f.inventory);
  const skill = "skills/ignore-this-upstream-skill";
  const entry = inventory.components.find(({ id }) => id === "bugbot-triage");
  inventory.components.push({ ...entry, id: "ignore-this-upstream-skill", upstreamPath: skill, kind: "skill" });
  writeJson(f.inventory, inventory);
  mkdirSync(join(f.remote, skill));
  writeFileSync(join(f.remote, skill, "SKILL.md"), "---\nname: incompatible-name\n---\nUse `Task` here.\n");
  const next = f.commit("add an excluded skill");
  assert.notEqual(next, f.initial);
  const deployed = fingerprint(f.dist);
  assert.match(f.run("sync", "--update-pin"), new RegExp(`updated pin to ${next}`));
  assert.deepEqual(fingerprint(f.dist), deployed);
  assert.equal(readJson(f.upstreamMeta).commit, next);
  assert.equal(readJson(f.inventory).upstream.commit, next);
  assert.match(readFileSync(join(f.vendored, "UPSTREAM"), "utf8"), new RegExp(`/tree/${next}/pstack`));
  assert.equal(readFileSync(join(f.vendored, skill, "SKILL.md"), "utf8").includes("incompatible-name"), true);
  f.run("build");
  f.run("validate");
  for (const plugin of ["claude", "codex/plugins/kata"]) {
    assert.throws(() => statSync(join(f.dist, plugin, skill)), { code: "ENOENT" });
  }
});

test("role updates reach every distribution and the deployed Codex directory", (t) => {
  const f = fixture(t);
  const directory = join(f.vendored, "..", "..", "codex", "agents");
  assert.throws(() => statSync(join(directory, "kata-agent.toml")), {code:"ENOENT"});
  writeJson(f.profiles, { ...readJson(f.profiles), deployCodexAgents: true });
  mkdirSync(directory, { recursive: true });
  const source = join(f.vendored, "agents/comment-sicko.md");
  const unchanged = join(directory, "local.toml");
  writeFileSync(unchanged, 'name = "local"\n');
  writeFileSync(source, readFileSync(source, "utf8") + "\nRole update fixture.\n");
  f.run("build");
  for (const path of ["claude/agents", "codex/plugins/kata/agents", "opencode/agent", "antigravity/agents"]) {
    assert.match(readFileSync(join(f.dist, path, "comment-sicko.md"), "utf8"), /Role update fixture/);
  }
  const deployed = join(directory, "comment-sicko.toml");
  assert.match(readFileSync(deployed, "utf8"), /Role update fixture/);
  const stale = join(directory, "retired.toml");
  cpSync(deployed, stale);
  cpSync(deployed, join(f.dist, "codex/agents/retired.toml"));
  assert.throws(() => f.run("build", "--check"));
  f.run("build");
  assert.deepEqual(readdirSync(directory).sort(), ["comment-sicko.toml", "kata-agent.toml", "local.toml"]);
  assert.equal(readFileSync(unchanged, "utf8"), 'name = "local"\n');
});
