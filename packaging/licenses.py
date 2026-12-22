"""Collect the licenses of everything that ships into one text file.

    python packaging/licenses.py        (inside the build environment)
"""
import importlib.metadata as md
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = os.path.join(ROOT, 'static', 'licenses')
OUT = os.path.join(FOLDER, 'THIRD-PARTY.txt')
# Used to build the app, or to test it, but not part of it.
SKIP = {'pip', 'setuptools', 'wheel', 'altgraph', 'macholib', 'packaging', 'pyinstaller-hooks-contrib', 'pytest',
        'pluggy', 'iniconfig', 'pygments', 'pillow', 'fonttools', 'brotli', 'pefile', 'pywin32-ctypes', 'colorama'}


def texts(dist):
    for f in dist.files or []:
        name = os.path.basename(str(f)).lower()
        if '.dist-info' in str(f) and name.startswith(('license', 'licence', 'copying', 'notice')):
            with open(f.locate(), encoding='utf-8', errors='replace') as text:
                yield text.read().strip()


parts = ['Logger includes the following software, fonts and map data.\n']
seen = {}
for dist in sorted(md.distributions(), key=lambda d: d.metadata['Name'].lower()):
    name = dist.metadata['Name']
    if name.lower().replace('_', '-') in SKIP:
        continue
    kind = dist.metadata.get('License-Expression') or next(
        (c.split(' :: ')[-1] for c in dist.metadata.get_all('Classifier') or [] if c.startswith('License ::')), None
    ) or (dist.metadata.get('License') or 'see text').split('\n')[0][:80]
    body = '\n\n'.join(texts(dist)) or f'(No license file in the package. Its metadata says: {kind}. {dist.metadata.get("Home-page") or ""})'
    head = f'{name} {dist.version}: {kind}'
    if body in seen:                      # the pyobjc packages all carry the same text
        body = f'Same license text as {seen[body]}.'
    else:
        seen[body] = name
    parts.append(f'{"=" * 78}\n{head}\n{"=" * 78}\n\n{body}\n')

for name in ('LICENSE.txt', 'LICENSE'):
    for folder in (os.path.join(sys.base_prefix, 'lib', f'python{sys.version_info[0]}.{sys.version_info[1]}'), sys.base_prefix):
        path = os.path.join(folder, name)
        if os.path.exists(path) and not any('\nPython ' in p[:120] for p in parts):
            with open(path, encoding='utf-8', errors='replace') as f:
                parts.append(f'{"=" * 78}\nPython {sys.version.split()[0]}: Python Software Foundation License\n{"=" * 78}\n\n{f.read().strip()}\n')
for title, name in (('Leaflet 1.9.4: BSD 2-Clause', 'Leaflet.txt'), ('Lora: SIL Open Font License 1.1', 'OFL-Lora.txt'),
                    ('Raleway: SIL Open Font License 1.1', 'OFL-Raleway.txt'), ('Great Vibes: SIL Open Font License 1.1', 'OFL-GreatVibes.txt')):
    with open(os.path.join(FOLDER, name), encoding='utf-8') as f:
        parts.append(f'{"=" * 78}\n{title}\n{"=" * 78}\n\n{f.read().strip()}\n')
parts.append(f'{"=" * 78}\nNatural Earth map data and town list: public domain, naturalearthdata.com\nSQLite: public domain, sqlite.org\n{"=" * 78}\n')
with open(OUT, 'w', encoding='utf-8') as f:
    f.write('\n'.join(parts))
print(f'{OUT}: {len(parts)} parts')
