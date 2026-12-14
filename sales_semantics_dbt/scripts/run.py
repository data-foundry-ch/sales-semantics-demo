"""Local dbt and MetricFlow wrapper (Snowflake Semantic View CI/CD lives in ../sales_semantics_snowflake)."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
CANONICAL_OSI_DIR = REPO_ROOT / 'osi'
PROJECTED_OSI_DIR = ROOT / 'osi'
DEFAULTS = {'database': 'SALES_ANALYTICS', 'schema': 'SALES_DEMO', 'authenticator': 'externalbrowser'}
FIELDS = ('account', 'user', 'role', 'warehouse', 'database', 'schema', 'authenticator')
OPTIONAL_FIELDS = ('token',)


def sync_osi_from_repo_root() -> None:
    """Project canonical repo-root osi/ contracts into sales_semantics_dbt/osi/ for dbt 1.12 auto-discovery.

    Filters multi-dialect overrides (e.g. DAX) down to dbt 1.12's supported Ossie 0.1.1 dialects.
    """
    if not CANONICAL_OSI_DIR.is_dir():
        return
    osi_scripts = CANONICAL_OSI_DIR / 'scripts'
    if osi_scripts.is_dir() and str(osi_scripts) not in sys.path:
        sys.path.insert(0, str(osi_scripts))
    from dialect_projection import project_for_consumer

    sources = {
        p.name: p
        for p in CANONICAL_OSI_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in ('.json', '.yml', '.yaml')
    }
    if not sources:
        return
    PROJECTED_OSI_DIR.mkdir(exist_ok=True)
    for name, src in sources.items():
        dst = PROJECTED_OSI_DIR / name
        raw_doc = yaml.safe_load(src.read_text(encoding='utf8'))
        projected = project_for_consumer(raw_doc, 'dbt')
        data = (json.dumps(projected, indent=2, ensure_ascii=False) + '\n').encode('utf8')
        if not dst.exists() or dst.read_bytes() != data:
            dst.write_bytes(data)
    for existing in PROJECTED_OSI_DIR.iterdir():
        if existing.is_file() and existing.suffix.lower() in ('.json', '.yml', '.yaml') and existing.name not in sources:
            existing.unlink()


def load_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding='utf8').splitlines():
        line = raw_line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        if line.startswith('export '):
            line = line[7:].strip()
        key, value = line.split('=', 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def settings():
    dotenv = load_dotenv(ROOT / '.env')
    path = ROOT / 'connections.yaml'
    config = yaml.safe_load(path.read_text(encoding='utf8'))['snowflake'] if path.exists() else {}

    def get_value(field: str, default=None):
        env_key = 'SNOWFLAKE_' + field.upper()
        for source in (os.environ, dotenv):
            if source.get(env_key):
                return source[env_key]
        return config.get(field, default)

    result = {k: get_value(k, DEFAULTS.get(k)) for k in FIELDS}
    for k, v in result.items():
        if not isinstance(v, str) or not v or v.startswith('YOUR_'):
            raise SystemExit(f'Configure Snowflake {k} in connections.yaml, .env, or SNOWFLAKE_{k.upper()}')
    for k in OPTIONAL_FIELDS:
        v = get_value(k)
        if v:
            if not isinstance(v, str) or v.startswith('YOUR_'):
                raise SystemExit(f'Configure Snowflake {k} in .env or SNOWFLAKE_{k.upper()}')
            result[k] = v
    if result['authenticator'] == 'programmatic_access_token' and 'token' not in result:
        raise SystemExit('Configure SNOWFLAKE_TOKEN in .env (or environment) for programmatic_access_token')
    for key in ('database', 'schema'):
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', result[key]):
            raise SystemExit(f'{key} must be a simple unquoted Snowflake identifier for this demo')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    dbt = sub.add_parser('dbt', help='Run dbt with local profile')
    dbt.add_argument('args', nargs=argparse.REMAINDER)
    mf = sub.add_parser('mf', help='Validate, list, explain, or query MetricFlow metrics')
    mf.add_argument('args', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    sync_osi_from_repo_root()
    if args.command == 'mf':
        from metricflow_cli import run_mf
        needs_conn = any(a == 'query' for a in args.args)
        return run_mf(args.args, ROOT, settings() if needs_conn else None)
    cfg = settings()
    env = dict(os.environ, **{'SNOWFLAKE_' + k.upper(): v for k, v in cfg.items()})
    # Invoke the dbt executable from the active virtual environment.
    executable = Path(sys.executable).with_name('dbt.exe' if os.name == 'nt' else 'dbt')
    return subprocess.call([str(executable), *args.args, '--profiles-dir', str(ROOT)], cwd=ROOT, env=env)


if __name__ == '__main__':
    sys.exit(main())
