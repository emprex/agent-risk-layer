/** Bounded, passive reads of a stable local source snapshot. No subprocesses. */
import fs from 'node:fs';
import path from 'node:path';

const C = fs.constants;
const DIR_FLAGS = C.O_RDONLY | (C.O_DIRECTORY || 0) | (C.O_NOFOLLOW || 0);
const FILE_FLAGS = C.O_RDONLY | (C.O_NOFOLLOW || 0) | (C.O_NONBLOCK || 0);
const PROC_FD = process.platform === 'linux' && fs.existsSync('/proc/self/fd');
const GIT_METADATA_LIMIT = 1_000_000;

export function resolveScanRoot(input) {
  const resolved = path.resolve(input);
  if (!C.O_NOFOLLOW || !C.O_NONBLOCK || !C.O_DIRECTORY) {
    throw new Error('Guardian requires platform support for non-following, non-blocking local reads.');
  }
  try {
    const root = fs.realpathSync(resolved);
    if (!fs.lstatSync(root).isDirectory()) throw new Error('not a directory');
    return root;
  } catch {
    throw new Error(`Guardian target is not an accessible directory: ${resolved}`);
  }
}

function partsOf(relativePath) {
  if (relativePath === '') return [];
  const parts = relativePath.split('/');
  if (parts.some(part => !part || part === '.' || part === '..' || part.includes('\\') || part.includes('\0'))) {
    throw new Error('Unsafe relative path');
  }
  return parts;
}

function sameIdentity(a, b) {
  return a.dev === b.dev && a.ino === b.ino;
}

// Linux anchors each child lookup to its open parent descriptor. Elsewhere
// recheck every ancestor and its canonical path; require a stable snapshot.
function withDirectory(root, parts, fn) {
  let fd;
  let logical = root;
  try {
    const rootStat = fs.lstatSync(root);
    if (!rootStat.isDirectory() || fs.realpathSync(root) !== root) throw new Error('Unsafe root');
    fd = fs.openSync(root, DIR_FLAGS);
    if (!sameIdentity(rootStat, fs.fstatSync(fd))) throw new Error('Root changed');
    for (const part of parts) {
      const current = PROC_FD ? `/proc/self/fd/${fd}/${part}` : path.join(logical, part);
      logical = path.join(logical, part);
      const before = fs.lstatSync(current);
      if (!before.isDirectory() || before.dev !== rootStat.dev) throw new Error('Unsafe directory');
      if (!PROC_FD && fs.realpathSync(logical) !== logical) throw new Error('Unsafe directory path');
      const next = fs.openSync(current, DIR_FLAGS);
      try {
        if (!sameIdentity(before, fs.fstatSync(next))) throw new Error('Directory changed');
      } catch (error) { fs.closeSync(next); throw error; }
      fs.closeSync(fd);
      fd = next;
    }
    if (!PROC_FD && fs.realpathSync(logical) !== logical) throw new Error('Directory changed');
    return fn(PROC_FD ? `/proc/self/fd/${fd}` : logical, rootStat.dev);
  } finally {
    if (fd !== undefined) fs.closeSync(fd);
  }
}

export function readBoundedRegularFile(root, relativePath, maximum, expected = null) {
  try {
    const parts = partsOf(relativePath);
    const name = parts.pop();
    if (!name || !Number.isSafeInteger(maximum) || maximum < 0) return null;
    return withDirectory(root, parts, (parent, dev) => {
      const filename = path.join(parent, name);
      const before = fs.lstatSync(filename);
      if (!before.isFile() || before.dev !== dev || before.nlink !== 1 || before.size > maximum) return null;
      if (expected && (!sameIdentity(before, expected) || before.size !== expected.size || before.mtimeMs !== expected.mtimeMs || before.ctimeMs !== expected.ctimeMs)) return null;
      const fd = fs.openSync(filename, FILE_FLAGS);
      try {
        const stat = fs.fstatSync(fd);
        if (!stat.isFile() || stat.nlink !== 1 || !sameIdentity(before, stat) || stat.size !== before.size || stat.mtimeMs !== before.mtimeMs || stat.ctimeMs !== before.ctimeMs || stat.size > maximum) return null;
        // Fixed allocation and fixed read budget; never read an unbounded file.
        const buffer = Buffer.alloc(stat.size);
        let offset = 0;
        while (offset < buffer.length) {
          const count = fs.readSync(fd, buffer, offset, buffer.length - offset, offset);
          if (!count) return null;
          offset += count;
        }
        const after = fs.fstatSync(fd);
        if (after.size !== stat.size || after.mtimeMs !== stat.mtimeMs || after.ctimeMs !== stat.ctimeMs || after.nlink !== 1) return null;
        return { text: buffer.toString('utf8'), bytes: offset };
      } finally { fs.closeSync(fd); }
    });
  } catch { return null; }
}

export function discoverSourceFiles(root, limits, ignoredDirs, isCandidate) {
  const state = {
    files: [], totalBytes: 0, filesSkippedTooLarge: 0, filesSkippedLimit: 0,
    oversizeCandidates: [],
    entriesSkippedUnsafe: 0, entriesConsidered: 0, truncated: false,
  };
  const stack = [{ relative: '', depth: 0 }];
  let entryLimitReached = false;
  while (stack.length && !entryLimitReached) {
    const { relative, depth } = stack.pop();
    try {
      withDirectory(root, partsOf(relative), (directory, dev) => {
        const entries = [];
        const handle = fs.opendirSync(directory);
        try {
          let entry;
          while ((entry = handle.readSync()) !== null) {
            if (state.entriesConsidered >= limits.maxEntries) {
              state.truncated = true;
              entryLimitReached = true;
              break;
            }
            state.entriesConsidered++;
            entries.push(entry);
          }
        } finally { handle.closeSync(); }
        entries.sort((a, b) => a.name.localeCompare(b.name));
        for (const entry of entries) {
          if (entry.isDirectory() && ignoredDirs.has(entry.name)) continue;
          const rel = relative ? `${relative}/${entry.name}` : entry.name;
          if (entry.isSymbolicLink() || (!entry.isFile() && !entry.isDirectory()) || /[\\\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/.test(entry.name)) {
            state.entriesSkippedUnsafe++;
            state.truncated = true;
            continue;
          }
          if (entry.isFile() && !isCandidate(entry.name)) continue;
          let stat;
          try { stat = fs.lstatSync(path.join(directory, entry.name)); } catch { state.entriesSkippedUnsafe++; state.truncated = true; continue; }
          if (stat.dev !== dev || stat.isSymbolicLink() || (entry.isDirectory() && !stat.isDirectory()) || (entry.isFile() && (!stat.isFile() || stat.nlink !== 1))) {
            state.entriesSkippedUnsafe++;
            state.truncated = true;
            continue;
          }
          if (entry.isDirectory()) {
            if (depth >= limits.maxDepth) { state.entriesSkippedUnsafe++; state.truncated = true; }
            else stack.push({ relative: rel, depth: depth + 1 });
            continue;
          }
          if (stat.size > limits.maxReadableFileBytes) {
            state.filesSkippedTooLarge++;
            state.truncated = true;
            // Bounded metadata only; never read large source contents.
            if (state.oversizeCandidates.length < 20) {
              state.oversizeCandidates.push({ path: rel, bytes: stat.size });
            }
            continue;
          }
          if (state.files.length >= limits.maxFiles || state.totalBytes + stat.size > limits.maxTotalReadBytes) {
            state.filesSkippedLimit++;
            state.truncated = true;
            continue;
          }
          state.totalBytes += stat.size;
          state.files.push({ relativePath: rel, size: stat.size, dev: stat.dev, ino: stat.ino, mtimeMs: stat.mtimeMs, ctimeMs: stat.ctimeMs });
        }
      });
    } catch { state.entriesSkippedUnsafe++; state.truncated = true; }
  }
  state.files.sort((a, b) => a.relativePath.localeCompare(b.relativePath));
  state.oversizeCandidates.sort((a, b) => a.path.localeCompare(b.path));
  return state;
}

// Only read metadata inside a real .git directory. Never follow gitdir pointers,
// invoke Git, consult config, run filters/hooks, or claim a clean working tree.
export function readPassiveGitIdentity(root) {
  const unknown = { git_revision: null, git_dirty: null, git_identity_status: 'not_verified' };
  const head = readBoundedRegularFile(root, '.git/HEAD', 4096)?.text.trim();
  if (!head) return unknown;
  const validHash = /^(?:[a-f0-9]{40}|[a-f0-9]{64})$/i;
  if (validHash.test(head)) return { ...unknown, git_revision: head.toLowerCase(), git_identity_status: 'unverified_local_metadata' };
  const ref = head.match(/^ref: (refs\/[A-Za-z0-9._/-]+)$/)?.[1];
  if (!ref || ref.includes('..') || ref.split('/').some(segment => !segment || segment.startsWith('.') || segment.endsWith('.lock'))) return unknown;
  let revision = readBoundedRegularFile(root, `.git/${ref}`, 4096)?.text.trim();
  if (!revision) {
    const packed = readBoundedRegularFile(root, '.git/packed-refs', GIT_METADATA_LIMIT)?.text || '';
    for (const line of packed.split(/\r?\n/)) {
      const [hash, name] = line.split(' ');
      if (name === ref && validHash.test(hash)) { revision = hash; break; }
    }
  }
  return revision && validHash.test(revision) ? { ...unknown, git_revision: revision.toLowerCase(), git_identity_status: 'unverified_local_metadata' } : unknown;
}
