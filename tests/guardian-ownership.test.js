import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { gunzipSync } from 'node:zlib';

const root = path.resolve(import.meta.dirname, '..');
const read = (relativePath) => fs.readFileSync(path.join(root, relativePath), 'utf8');
const canonical = JSON.parse(read('ARL_TOOLCHAIN_VERSIONS.json')).guardian;
const source = path.join(root, 'packages/guardian');

test('Guardian has one canonical owner and one active public release', () => {
  const published = JSON.parse(read('public/downloads/arl-toolchain-release.json')).guardian;
  assert.deepEqual(published, canonical);
  assert.equal(canonical.canonicalRepository, 'emprex/agent-risk-layer');
  assert.equal(canonical.activeRelease, '0.3.0-rc.6');
  assert.equal(canonical.sourceStatus, 'canonical-source');
  assert.equal(canonical.activeArtifact, 'public/downloads/agentrisklayer-guardian-' + canonical.activeRelease + '.tgz');
  assert.equal(canonical.digestSidecar, canonical.activeArtifact + '.sha256');
  const actual = crypto.createHash('sha256').update(fs.readFileSync(path.join(root, canonical.activeArtifact))).digest('hex');
  const [declared, filename] = read(canonical.digestSidecar).trim().split(/\s+/);
  assert.equal(actual, declared);
  assert.equal(filename, path.basename(canonical.activeArtifact));
});

test('Guardian public pages advertise only the active RC and preserve the authority boundary', () => {
  const digest = read(canonical.digestSidecar).trim().split(/\s+/)[0];
  for (const page of ['public/guardian.html', 'site/guardian.html']) {
    const html = read(page);
    const links = html.match(/agentrisklayer-guardian-[\w.-]+\.tgz/g) ?? [];
    assert.ok(links.length >= 1, page);
    assert.ok(links.every((link) => link === path.basename(canonical.activeArtifact)), page);
    assert.ok(html.includes(digest), page);
    assert.match(html, /No LLM/);
    assert.match(html, /Guardian discovers\. AgentRiskLayer assesses\./);
    assert.match(html, /human review/i);
  }
});

test('Guardian canonical source exists and matches the active artifact', () => {
  const ownership = read('GUARDIAN_OWNERSHIP.md');
  assert.match(ownership, /canonical owner is the AgentRiskLayer repository/i);
  assert.ok(ownership.includes('packages/guardian'));
  assert.match(ownership, /reproducible packaging step/i);
  assert.ok(ownership.includes(canonical.activeRelease));
  const pkg = JSON.parse(fs.readFileSync(path.join(source, 'package.json'), 'utf8'));
  assert.equal(pkg.name, '@agentrisklayer/guardian');
  // Active public releases MUST match their packaged bytes exactly.
  // An unreleased development candidate may evolve only with an explicit
  // distinct package version; never silently replace the published RC6 tarball.
  if (pkg.version !== canonical.activeRelease) {
    assert.match(pkg.version, /^0\.3\.0-rc\.7-dev\.[1-9]\d*$/);
    assert.equal(canonical.activeRelease, '0.3.0-rc.6');
    for (const page of ['public/guardian.html', 'site/guardian.html']) {
      assert.ok(!read(page).includes('agentrisklayer-guardian-' + pkg.version + '.tgz'), page);
    }
    return;
  }
  assert.equal(pkg.version, canonical.activeRelease);
  assert.equal(pkg.bin['arl-guardian'], 'guardian/arl-guardian.mjs');
  assert.deepEqual(pkg.dependencies, {});
  // npm tarballs consist of regular ustar entries. Compare every packaged byte
  // with checked-in canonical source, without extracting or running the archive.
  const tar = gunzipSync(fs.readFileSync(path.join(root, canonical.activeArtifact)));
  const seen = new Set();
  for (let offset = 0; offset + 512 <= tar.length;) {
    const h = tar.subarray(offset, offset + 512);
    if (h.every((b) => b === 0)) break;
    const name = h.subarray(0, 100).toString().split('\0')[0];
    const size = Number.parseInt(h.subarray(124, 136).toString().replace(/\0/g, '').trim(), 8);
    assert.ok(Number.isSafeInteger(size) && size >= 0 && offset + 512 + size <= tar.length);
    assert.ok(h[156] === 0 || h[156] === 48, name);
    assert.ok(name.startsWith('package/') && !name.split('/').includes('..') && !seen.has(name), name);
    seen.add(name);
    assert.deepEqual(tar.subarray(offset + 512, offset + 512 + size), fs.readFileSync(path.join(source, name.slice(8))), name);
    offset += 512 + Math.ceil(size / 512) * 512;
  }
  for (const name of ['package.json', pkg.bin['arl-guardian'], 'tests/regression.test.mjs', 'inspector/guardian-capabilities.mjs']) {
    assert.ok(seen.has('package/' + name), name);
  }
  const expected = ['package.json', ...pkg.files.flatMap((entry) => {
    const item = path.join(source, entry);
    return fs.statSync(item).isDirectory()
      ? fs.readdirSync(item, { recursive: true }).filter((p) => fs.statSync(path.join(item, p)).isFile()).map((p) => entry + '/' + p.split(path.sep).join('/'))
      : [entry];
  })].map((p) => 'package/' + p).sort();
  assert.deepEqual([...seen].sort(), expected);
});

test('Guardian security regression suite passes from canonical source', () => {
  execFileSync(process.execPath, ['--test', 'tests/regression.test.mjs'], { cwd: source, timeout: 60000, stdio: 'pipe' });
});
