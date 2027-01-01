"""Build the Microsoft Store package from dist/DesktopControlNexus (PyInstaller --onedir). Needs the Windows SDK.

The package comes out unsigned: the Store signs it. Set STORE_NAME, STORE_PUBLISHER and STORE_PUBLISHER_DISPLAY
to the values of Partner Center; the defaults are only good for tests.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent


def version() -> str:
    return re.search(r"^VERSION = '(\d+\.\d+\.\d+)'", (ROOT / 'nexus_remote_core.py').read_text(encoding='utf-8'), re.M)[1]


def manifest(env=os.environ) -> str:
    text = (ROOT / 'store' / 'AppxManifest.xml').read_text(encoding='utf-8')
    values = {
        'NAME': env.get('STORE_NAME') or 'NexusIA.DesktopControlNexus',
        'PUBLISHER': env.get('STORE_PUBLISHER') or 'CN=NexusStoreTest',
        'PUBLISHER_DISPLAY': env.get('STORE_PUBLISHER_DISPLAY') or 'Nexus IA by BeFree',
        'VERSION': version(),
    }
    for key, value in values.items():
        text = text.replace(f'@{key}@', escape(value, {'"': '&quot;'}))
    return text


def main() -> None:
    sdk = Path(os.environ['ProgramFiles(x86)']) / 'Windows Kits' / '10' / 'bin'
    makeappx = max(sdk.glob('10.*/x64/makeappx.exe'), key=lambda p: [int(x) for x in p.parts[-3].split('.')])
    stage = ROOT / 'dist' / 'msix'
    shutil.rmtree(stage, ignore_errors=True)
    shutil.copytree(ROOT / 'dist' / 'DesktopControlNexus', stage)
    shutil.copytree(ROOT / 'store' / 'Assets', stage / 'Assets')
    (stage / 'AppxManifest.xml').write_text(manifest(), encoding='utf-8')
    out = ROOT / 'dist' / f'DesktopControlNexus-{version()}-x64.msix'
    subprocess.run([str(makeappx), 'pack', '/o', '/d', str(stage), '/p', str(out)], check=True)
    print(out)


if __name__ == '__main__':
    main()
