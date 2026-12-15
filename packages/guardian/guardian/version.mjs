import fs from 'node:fs';

// One authoritative release version, from the installed package metadata.
export const GUARDIAN_VERSION = JSON.parse(fs.readFileSync(new URL('../package.json', import.meta.url), 'utf8')).version;
