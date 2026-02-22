import os
from pathlib import Path
from typing import Optional, Dict

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
_ENV_FILE = _PROJECT_ROOT / '.env'


def load_dotenv(env_path: Optional[str] = None) -> Dict[str, str]:
    path = Path(env_path) if env_path else _ENV_FILE
    loaded: Dict[str, str] = {}

    if not path.exists():
        print(f"[load_env] WARN .env not found: {path}")
        return loaded

    with open(path, 'r', encoding='utf-8') as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, _, value = line.partition('=')
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            os.environ[key] = value
            loaded[key] = value

    print(f"[load_env] OK loaded {len(loaded)} env vars from {path}")
    return loaded


def get_key(name: str, default: Optional[str] = None) -> Optional[str]:
    val = os.environ.get(name)
    if val is None:
        load_dotenv()
        val = os.environ.get(name, default)
    return val


def require_key(name: str) -> str:
    val = get_key(name)
    if val is None or val.endswith('-here'):
        raise EnvironmentError(
            f"[load_env] ERROR env var {name} missing or placeholder. Please update {_ENV_FILE}"
        )
    return val


if __name__ == '__main__':
    data = load_dotenv()
    for k, v in data.items():
        masked = (v[:4] + '****') if len(v) > 8 else '****'
        print(f"  {k} = {masked}")
