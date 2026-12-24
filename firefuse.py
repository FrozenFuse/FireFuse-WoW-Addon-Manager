"""FireFuse | Windows WoW Retail add-on updater. Run with --help for usage."""
import argparse, datetime, hashlib, json, os, re, shutil, sqlite3, subprocess, tempfile, uuid
from pathlib import Path

def check(ok, msg):
    if not ok:
        raise RuntimeError(msg)

def closed():
    out = subprocess.check_output(['tasklist.exe', '/FI', 'IMAGENAME eq Wow.exe', '/FO', 'CSV'])
    check(b'"wow.exe"' not in out.lower(), 'Close WoW first')

def plain(p):
    check(not getattr(p.lstat(), 'st_file_attributes', 0) & 1024 and (not p.is_symlink()), f'Link blocked: {p}')

def digest(p):
    plain(p)
    h = hashlib.sha256()
    for f in sorted(p.rglob('*')):
        plain(f)
        if f.is_file():
            h.update(str(f.relative_to(p)).encode() + b'\x00')
            h.update(hashlib.sha256(f.read_bytes()).digest())
    return h.digest()

def version(p):
    for suffix in ('_Mainline', '-Mainline', '', '_Retail', '-Retail'):
        f = p / (p.name + suffix + '.toc')
        if f.is_file():
            m = re.search('(?im)^\\s*##\\s*Version\\s*:\\s*([^\\r\\n]+)', f.read_text('utf-8-sig', errors='replace'))
            return m[1].strip() if m else '?'
    return '?'
sources = {'dbm-core': 'github:DeadlyBossMods/DeadlyBossMods', 'dbm-challenges': 'github:DeadlyBossMods/DBM-Dungeons', 'details': 'github:Tercioo/Details-Damage-Meter', 'simulationcraft': 'github:simulationcraft/simc-addon', 'plumber': 'github:Peterodox/Plumber', 'raiderio': 'github:RaiderIO/raiderio-addon', 'elvui': 'tukui:elvui', 'personalloothelper': 'github:voidzone/PersonalLootHelper'}

def ids(p):
    for suffix in ('_Mainline', '-Mainline', '_Retail', '-Retail', ''):
        f = p / (p.name + suffix + '.toc')
        if f.is_file():
            data = f.read_text('utf-8-sig', errors='replace')
            for name, scheme, pattern in [('Curse-Project-ID', 'curse', '\\d+'), ('Wago-ID', 'wago', '[a-zA-Z0-9]+'), ('WoWI-ID', 'wowi', '\\d+')]:
                m = re.search('(?im)^[ \\t]*##[ \\t]*X-' + name + ':[ \\t]*(' + pattern + ')[ \\t]*$', data)
                if m:
                    yield (scheme + ':' + m[1])
            break

def fetch(exe, profile, stage, chosen):

    def run(args):
        print('STAGING ONLY:', *args, flush=True)
        rc = subprocess.run([exe, '-p', profile] + args, stdin=subprocess.DEVNULL).returncode
        if rc:
            print('Source unavailable or partial result:', rc)
    for scheme in ('github', 'tukui', 'curse', 'wago', 'wowi'):
        have = {p.name.casefold() for p in stage.iterdir()}
        refs = set()
        for k, p in chosen.items():
            if k in have:
                continue
            for ref in [sources.get(k, '')] + list(ids(p)):
                if ref.startswith(scheme + ':'):
                    refs.add(ref)
        if refs:
            run(['install'] + sorted(refs))
    have = {p.name.casefold() for p in stage.iterdir()}
    if chosen.keys() - have:
        for k, p in chosen.items():
            if k not in have:
                shutil.copytree(p, stage / p.name)
        run(['reconcile', '--auto'])

def number(s):
    for kind, rx in [('rio', '(\\d+(?:\\.\\d+)*) \\(v(\\d{12})\\)'), ('details', '#Details\\.(\\d{8}\\.\\d+\\.\\d+)'), ('rev', 'r(\\d+)'), ('sim', '(\\d+\\.\\d+\\.\\d+)-(\\d+)')]:
        match = re.fullmatch(rx, s)
        if match:
            return (kind,) + tuple(map(int, '.'.join(match.groups()).split('.')))
    if re.fullmatch('[vV]?\\d+(?:\\.\\d+)*', s):
        return ('numeric',) + tuple(map(int, s.lstrip('vV').split('.')))

def compare(a, b, key=''):
    if key == 'plumber':
        pattern = '[vV]?(\\d+\\.\\d+\\.\\d+)(?:[ -]([a-z]))?'
        left, right = [re.fullmatch(pattern, v) for v in (a, b)]
        if left and right:
            if left[1] != right[1]:
                return compare(left[1], right[1])
            if left[2] != right[2]:
                return None
            return 0
    if a == b:
        return 0
    x, y = (number(a), number(b))
    if not x or not y or x[0] != y[0]:
        return None
    n = max(len(x), len(y))
    x += (0,) * (n - len(x))
    y += (0,) * (n - len(y))
    return (y > x) - (y < x)

def packages(profile, folder, exe):
    cmd = [exe, '-p', profile, 'list']
    h = subprocess.check_output(cmd + ['--help'])
    if b'json' in h:
        r = subprocess.run(cmd + ['--format', 'json'], capture_output=True)
        try:
            data = json.loads(r.stdout)
            groups = [[f['name'] if isinstance(f, dict) else f for f in item['folders']] for item in data]
            if groups:
                return groups
        except (ValueError, TypeError, KeyError):
            pass
    for base in [folder, Path(os.environ['LOCALAPPDATA']) / 'instawow']:
        for f in base.rglob('*'):
            if profile not in f.parts or not f.is_file():
                continue
            with f.open('rb') as fp:
                if fp.read(16) != b'SQLite format 3\x00':
                    continue
            db = sqlite3.connect(f.as_uri() + '?mode=ro', uri=True)
            try:
                cols = {row[1] for row in db.execute('pragma table_info(pkg_folder)')}
                if {'name', 'pkg_source', 'pkg_id'} <= cols:
                    groups = {}
                    for n, s, i in db.execute('select name,pkg_source,pkg_id from pkg_folder'):
                        groups.setdefault((s, i), []).append(n)
                    if groups:
                        return list(groups.values())
            finally:
                db.close()
    raise RuntimeError('Cannot verify package ownership. No live changes.')

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--only', action='append', help='Restrict deployment to package containing this enabled folder')
    parser.add_argument('--retail', type=Path, required=True, help='Path to _retail_')
    parser.add_argument('--realm', required=True)
    parser.add_argument('--character', required=True)
    args = parser.parse_args()
    apply = args.apply
    root = args.retail.resolve(strict=True)
    check(root.name.lower() == '_retail_', 'Select the _retail_ directory')
    live = root / 'Interface' / 'AddOns'
    for part in (args.realm, args.character):
        check(part and part not in ('.', '..') and (Path(part).name == part) and (':' not in part), 'Invalid selector')
    closed()
    exe = shutil.which('instawow.exe') or str(Path.home() / '.local/bin/instawow.exe')
    cfgs = [p for p in (root / 'WTF/Account').glob('*/*/*/AddOns.txt') if p.parent.name.casefold() == args.character.casefold() and p.parent.parent.name.casefold() == args.realm.casefold()]
    check(len(cfgs) == 1, 'Expected exactly one matching character')
    config = cfgs[0]
    original = config.read_bytes()
    flags = {}
    for line in original.decode('utf-8-sig').splitlines():
        if ':' in line:
            name, state = line.split(':', 1)
            flags[name.strip().casefold()] = state.strip().lower()
    for p in (root, live.parent, live):
        plain(p)
    dirs = {p.name.casefold(): p for p in live.iterdir() if p.is_dir()}
    chosen = {k: dirs[k] for k, v in flags.items() if v == 'enabled' and (not k.startswith('blizzard_')) and (k in dirs)}
    check(chosen, 'No eligible folders')
    print('FireFuse | Eligible:', len(chosen), '|', 'APPLY' if apply else 'PREVIEW', flush=True)
    profiles = Path(os.environ['APPDATA']) / 'instawow/profiles'
    settings = json.loads((profiles / 'retail/config.json').read_text('utf-8-sig'))
    check(Path(settings['addon_dir']).resolve() == live.resolve(), 'Wrong retail profile')
    profile = 'ff' + uuid.uuid4().hex[:12]
    folder = profiles / profile
    with tempfile.TemporaryDirectory(dir=root.parent, prefix='ff-check-') as tmp:
        stage = Path(tmp) / '_retail_/Interface/AddOns'
        stage.mkdir(parents=True)
        before = {}
        for k, p in chosen.items():
            before[k] = digest(p)
        settings.update(profile=profile, addon_dir=str(stage))
        folder.mkdir()
        try:
            (folder / 'config.json').write_text(json.dumps(settings), encoding='utf-8')
            selected = {v.casefold() for v in args.only or []}
            check(selected <= chosen.keys(), 'Requested folder missing or not enabled')
            focused = bool(selected) and selected <= {'plumber', 'personalloothelper'}
            if focused:
                refs = sorted((sources[k] for k in selected))
                subprocess.run([exe, '-p', profile, 'install'] + refs, stdin=subprocess.DEVNULL, check=True)
            else:
                fetch(exe, profile, stage, chosen)
            groups = packages(profile, folder, exe)
            staged = {p.name.casefold(): p for p in stage.iterdir() if p.is_dir()}
            seen = set()
            todo = []
            for group in groups:
                keys = [n.casefold() for n in group]
                check(len(set(keys)) == len(keys) and (not seen.intersection(keys)), 'Ambiguous ownership')
                seen.update(keys)
                if 'raiderio' in keys and all((k == 'raiderio' or re.fullmatch('raiderio_db_(cn|us|eu|kr|tw)_[fmr]', k) for k in keys)):
                    eu = {'raiderio', 'raiderio_db_eu_f', 'raiderio_db_eu_m', 'raiderio_db_eu_r'}
                    if eu <= set(keys) and eu <= chosen.keys() and (eu <= staged.keys()) and (len({version(staged[k]) for k in eu}) == 1):
                        keys = sorted(eu)
                if focused and (not set(keys) <= selected):
                    print('SKIP outside selection:', group)
                    continue
                if not set(keys) <= chosen.keys() or not set(keys) <= staged.keys():
                    print('SKIP mixed or incomplete:', ', '.join(group))
                    continue
                changes = []
                lines = []
                scores = []
                for k in keys:
                    a, b = (chosen[k], staged[k])
                    changed = digest(b) != before[k]
                    old, new = (version(a), version(b))
                    lines.append(f'{a.name} {old} -> {new}')
                    if changed:
                        changes.append(k)
                        scores.append(None if '?' in (old, new) else compare(old, new, k))
                if any((k.startswith('dbm-') for k in keys)) and any((compare(version(chosen[k]), version(staged[k])) == -1 for k in keys)):
                    status = 'SKIP older DBM'
                elif not changes:
                    status = 'IDENTICAL'
                elif -1 in scores:
                    status = 'SKIP older'
                elif None in scores:
                    status = 'SKIP unknown version'
                elif 1 not in scores:
                    status = 'SKIP same version, different files'
                else:
                    status = 'NEWER'
                    if not args.only or any((name.casefold() in keys for name in args.only)):
                        todo.extend(changes)
                    else:
                        status += ' (not selected)'
                print(status, ', '.join(lines))
            for k in sorted((selected if focused else chosen.keys()) - seen):
                print('UNMATCHED', chosen[k].name)
            print('Newer package folders to replace:', len(todo))
            if not apply or not todo:
                return
            closed()
            check(config.read_bytes() == original, 'Character settings changed')
            backup = root.parent / 'FireFuse-Backups' / datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
            backup.mkdir(parents=True)
            print('Backup:', backup, flush=True)
            for k in todo:
                p = chosen[k]
                shutil.copytree(p, backup / p.name)
                check(digest(backup / p.name) == before[k], 'Backup mismatch')
            closed()
            moved = []
            try:
                for k in todo:
                    p = chosen[k]
                    check(digest(p) == before[k], 'Live files changed')
                    p.rename(backup / (p.name + '.original'))
                    moved.append(k)
                    staged[k].rename(p)
            except BaseException:
                for k in reversed(moved):
                    p = chosen[k]
                    if p.exists():
                        p.rename(Path(tmp) / ('failed-' + k))
                    (backup / (p.name + '.original')).rename(p)
                raise
            print('UPDATED', len(moved))
            for k in moved:
                shutil.rmtree(backup / (chosen[k].name + '.original'))
        finally:
            shutil.rmtree(folder, ignore_errors=True)
if __name__ == '__main__':
    main()
