"""Package the HTTP backend for a SQLite deployment without local data."""
import argparse
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config.runtime import require_python_310


def main():
    require_python_310()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='Path of the new ZIP file')
    output = parser.parse_args().output
    tracked = subprocess.check_output(
        ['git', 'ls-files', '-z', '--', 'apps', 'config', 'templates'], cwd=ROOT,
    ).decode('utf-8').split('\0')
    files = [name for name in tracked if name]
    files.extend(['manage.py', '.python-version', '.env.example', 'requirements-sqlite.txt', 'docs/PYTHONANYWHERE_SQLITE.md'])

    # Validate all paths before creating the ZIP. An incomplete checkout should fail.
    for name in files:
        source = ROOT / name
        if not source.is_file() or not source.resolve().is_relative_to(ROOT):
            raise SystemExit(f'Archivo de código ausente o fuera del proyecto: {name}')

    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, 'x', compression=ZIP_DEFLATED) as archive:
        for name in files:
            archive.write(ROOT / name, name)
    print(f'{output} · {output.stat().st_size / 1024:.0f} KiB · {len(files)} archivos')


if __name__ == '__main__':
    main()
