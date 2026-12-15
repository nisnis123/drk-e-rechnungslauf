import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

// Only release packages know the repository that published this exact source archive.
export function resolveAppRelease(frontendDir = fileURLToPath(new URL('../', import.meta.url))) {
  const metadataFile = join(frontendDir, 'app-version.json');
  if (!existsSync(metadataFile)) {
    return { appVersion: localVersion(frontendDir), appSourceUrl: '' };
  }
  const { version, development, repository } = JSON.parse(readFileSync(metadataFile, 'utf8'));
  const appVersion = development && !version.endsWith('-dev') ? `${version}-dev` : version;
  const hasSource = development === false && typeof repository === 'string'
    && /^[a-z\d][a-z\d-]{0,38}\/(?!\.{1,2}$)[a-z\d_.-]{1,100}$/i.test(repository)
    && /^\d{4}\.\d{2}\.\d{2}-[a-f\d]{12}$/.test(version);
  const appSourceUrl = hasSource
    ? `https://github.com/${repository}/releases/download/v${version}/rechnungen-source.zip`
    : '';
  return { appVersion, appSourceUrl };
}

function localVersion(frontendDir) {
  try {
    const options = { cwd: frontendDir, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] };
    const [date, commit] = execFileSync('git', ['show', '-s', '--format=%cs %H', 'HEAD'], options).trim().split(' ');
    const dirty = execFileSync('git', ['status', '--porcelain'], options).trim();
    return `${date.replaceAll('-', '.')}-${commit.slice(0, 12)}${dirty ? '-dev' : ''}`;
  }
  catch {
    // Direct Docker builds have neither Git nor release metadata.
    return `build-${new Date().toISOString().replace(/\D/g, '').slice(0, 14)}`;
  }
}
