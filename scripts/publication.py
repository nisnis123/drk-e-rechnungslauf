"""Shared source inventory and conservative publication checks (no Git history)."""
from pathlib import Path, PurePosixPath
import hashlib
import json
import re
from urllib.parse import unquote
import subprocess

from installer.github import repository_name

ROOT_FILES = {
    '.dockerignore', '.gitignore', 'README.md', 'LICENSE.md', 'CONTRIBUTING.md',
    'SECURITY.md', 'THIRD-PARTY-NOTICES.md', 'compose.local.yml', 'docker-compose.yml',
}
SOURCE_DIRS = {'backend', 'frontend', 'ocr-service', 'infra', 'installer', 'scripts', 'docs', '.github'}
RELEASE_FILES = frozenset({
    'rechnungen.zip', 'rechnungen.zip.sha256', 'rechnungen-source.zip',
    'rechnungen-source.zip.sha256', 'release.json', 'README.md',
})
ASSETS = json.loads(Path(__file__).with_name('public-assets.json').read_text())
TEXT_TYPES = {
    '.py', '.vue', '.ts', '.mjs', '.md', '.json', '.txt', '.css', '.sh',
    '.yml', '.yaml', '.js', '.properties', '.ini', '.mako', '.svg', '.html', '.dockerignore',
    '.ftl', '.mod', '.sum', '.cmake',
}
TEXT_NAMES = {'Dockerfile', 'README', 'LICENSE', '.env.example', '.dockerignore', '.gitignore', '.npmrc'}
PRIVATE_PARTS = {
    '.git', '.local', '.aws', '.codex', '.agents', '.venv', 'venv', 'node_modules',
    '__pycache__', '.nuxt', '.output', 'dist', 'coverage', 'testdata', 'uploads', 'output',
    'backups', 'secrets', '.ssh', '.idea', '.vscode', '.github-private', '.pytest_cache', 'logs',
}
REQUIRED = {
    'README.md', 'LICENSE.md', 'CONTRIBUTING.md', 'SECURITY.md', 'THIRD-PARTY-NOTICES.md',
    'docs/SCHNELLSTART.md', 'docs/BETRIEB.md', 'docs/ENTWICKLUNG.md',
    'docs/ARCHITEKTUR.md', 'docs/RELEASES.md', 'docs/INSTALLATION.md',
}
PRIVATE_REFERENCES = (
    re.compile(r'/(?:Users|home)/[A-Za-z0-9._-]+/'),
    re.compile(r'https?://gitlab\.rz\.', re.I),
    re.compile(r'-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY(?: BLOCK)?-----'),
    re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[A-Z0-9]{16}|'
               r'xox[baprs]-[A-Za-z0-9-]{15,}|AIza[\w-]{35}|sk-[A-Za-z0-9_-]{32,})\b'),
    re.compile(r'\beyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{12,}'),
    re.compile(r'(?i)\b(?:https?|postgres(?:ql)?(?:\+psycopg)?|mysql(?:\+pymysql)?)://[^:/\s]+:[\w.+%-]{6,}@'),
    re.compile(r'(?im)^\s*(?:_auth(?:token)?|//[^\s]+:_authToken)\s*=\s*[^\s$]'),
)
DOC_LINK = re.compile(r'(?:\[[^\]\n]*\]\(|<img\s+src=")(?P<target>[^\s)"]+)(?=\)|"|\s+")')


def frontend_metadata(version, *, development, repository):
    """Keep the installer and source build tied to the same GitHub release."""
    metadata = {'version': version, 'development': bool(development)}
    if repository is not None and not development:
        metadata['repository'] = repository_name(repository)
    return (json.dumps(metadata, sort_keys=True) + '\n').encode()


def source_names(root):
    """Include new reviewable files in development; reject private tracked paths."""
    root = Path(root)
    raw = subprocess.check_output([
        'git', '-C', str(root), 'ls-files', '--cached', '--others', '--exclude-standard', '-z',
    ]).decode()
    return sorted({name for name in raw.split('\0') if name and
                   ((root / name).exists() or (root / name).is_symlink())})


def private_path(name):
    p = PurePosixPath(name.casefold())
    return (not p.parts or p.is_absolute() or any(ord(c) < 32 for c in name)
            or (name not in ASSETS and PurePosixPath(name).name not in TEXT_NAMES and p.suffix not in TEXT_TYPES)
            or p.name in {'zugang.txt', 'access.json', 'credentials.json', 'acme.json', 'settings.local.json'}
            or name.casefold().endswith(('-realm.json', '.env.example.json'))
            or (p.name == '.npmrc' and name != 'frontend/.npmrc')
            or (p.name == '.env.example' and name != 'frontend/.env.example') or '..' in p.parts or '\\' in name
            or bool(set(p.parts) & PRIVATE_PARTS)
            or (p.name.startswith('.env') and p.name != '.env.example')
            or name.casefold() in {'frontend/app-version.json', 'source-manifest.json'}
            or name.casefold().startswith(('docs/audit/', 'frontend/public/pdf/', 'keycloak/realms/', '.github/modernize/'))
            or (p.parts[0] not in SOURCE_DIRS and name not in ROOT_FILES))


def inspect_sources(root, names=None, *, release=False):
    root = Path(root).resolve()
    names = set(source_names(root) if names is None else names)
    required = REQUIRED
    if 'scripts/publication.py' in names:
        required = REQUIRED | set(ASSETS) | {
            'scripts/public-assets.json', '.github/workflows/release.yml',
            'installer/rechnungen.sh', 'installer/github.py', 'installer/bootstrap.sh',
        }
    issues = [f'Erforderliche Datei fehlt: {name}' for name in sorted(required - names)]
    for name in sorted(names):
        source = root / name
        if private_path(name):
            issues.append(f'Nicht zur Veröffentlichung zugelassener Pfad: {name}')
            continue
        if source.is_symlink() or any(p.is_symlink() for p in source.parents):
            issues.append(f'Symbolischer Link statt Quelldatei: {name}')
            continue
        if not source.is_file():
            issues.append(f'Keine reguläre Quelldatei: {name}')
            continue
        data = source.read_bytes()
        if name in ASSETS:
            if hashlib.sha256(data).hexdigest() != ASSETS[name]:
                issues.append(f'Binärdatei geändert, Inhalt und Metadaten prüfen: {name}')
            continue
        try:
            text = data.decode('utf-8')
        except UnicodeDecodeError:
            issues.append(f'Unbekannte Binärdaten: {name}')
            continue
        if '\0' in text or text.startswith('version https://git-lfs.github.com/spec/'):
            issues.append(f'Ungeprüfte Binärdaten oder LFS-Verweis: {name}')
            continue
        for pattern in PRIVATE_REFERENCES:
            if pattern.search(text):
                issues.append(f'Privater Verweis oder Schlüsselmaterial: {name}')
                break
        if source.suffix == '.md':
            for target in DOC_LINK.findall(text):
                if target.startswith(('https://', 'http://', 'mailto:')):
                    continue
                path, _, anchor = unquote(target).partition('#')
                resolved = (source.parent / path).resolve() if path else source
                if not resolved.is_relative_to(root):
                    issues.append(f'Link außerhalb des Exports in {name}: {target}')
                    continue
                relative = resolved.relative_to(root).as_posix()
                if relative not in names and not any(n.startswith(relative + '/') for n in names):
                    issues.append(f'Fehlendes relatives Linkziel in {name}: {target}')
                elif anchor and resolved.suffix == '.md' and relative in names and not resolved.is_symlink():
                    headings = re.findall(r'^#{1,6} +(.+)$', resolved.read_text(), re.M)
                    anchors = {re.sub(r'[^\w -]', '', h.lower()).replace(' ', '-') for h in headings}
                    if anchor not in anchors:
                        issues.append(f'Fehlende Überschrift in {name}: {target}')
    license_file = root / 'LICENSE.md'
    if release and license_file.exists() and '**Entwurf ' in license_file.read_text():
        issues.append('Projektlizenz ist noch ein Entwurf; keine Releasefreigabe.')
    return issues


def checked_sources(root, *, release=False):
    names = source_names(root)
    issues = inspect_sources(root, names, release=release)
    if issues:
        raise ValueError('\n'.join(issues))
    return names
