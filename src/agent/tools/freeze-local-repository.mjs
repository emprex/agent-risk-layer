import path from 'node:path';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';

const execFileAsync = promisify(execFile);

async function git(repositoryPath, args) {
  const { stdout } = await execFileAsync(
    'git',
    // Disable repository-configured filesystem monitor hooks during security inspection.
    // GIT_OPTIONAL_LOCKS prevents optional index writes on the target.
    ['-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-C', repositoryPath, ...args],
    {
      encoding: 'utf8',
      timeout: 15_000,
      maxBuffer: 1024 * 1024,
      env: { ...process.env, GIT_OPTIONAL_LOCKS: '0', GIT_TERMINAL_PROMPT: '0' }
    }
  );

  return stdout.trim();
}

export async function freezeLocalRepository(repositoryPath) {
  if (!repositoryPath) {
    throw new Error('repositoryPath is required');
  }

  const resolvedPath = path.resolve(repositoryPath);

  const insideWorkTree = await git(
    resolvedPath,
    ['rev-parse', '--is-inside-work-tree']
  );

  if (insideWorkTree !== 'true') {
    throw new Error(
      `Target is not a Git work tree: ${resolvedPath}`
    );
  }

  const revision = await git(
    resolvedPath,
    ['rev-parse', 'HEAD']
  );

  if (!/^[a-f0-9]{40}$/i.test(revision)) {
    throw new Error(
      `Could not resolve a full Git commit SHA for ${resolvedPath}`
    );
  }

  const repositoryRoot = await git(
    resolvedPath,
    ['rev-parse', '--show-toplevel']
  );

  const status = await git(
    repositoryRoot,
    ['status', '--porcelain']
  );

  return {
    type: 'frozen_target',
    source: 'local_git',
    repositoryPath: path.resolve(repositoryRoot),
    revision: revision.toLowerCase(),
    dirty: status.length > 0
  };
}


