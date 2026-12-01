"""Small, non-executable dotenv loader and optional desktop keyring access."""
import os
from pathlib import Path

PROVIDER = "football-data.org"
ENV_KEY = "FOOTBALL_DATA_API_KEY"
API_FOOTBALL_ENV_KEY = "API_FOOTBALL_API_KEY"
BIG_BALLS_ENV_KEY = "BIG_BALLS_DATA_API_KEY"
ROOT = Path(__file__).resolve().parent.parent


def load_env(path=None):
    if path is None:
        from .desktop import config_dir
        # Process environment wins; installed config wins over a source checkout.
        for candidate in (config_dir() / "credentials.env", ROOT / ".env"):
            load_env(candidate)
        return
    path = Path(path)
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if sep and key.strip() in {ENV_KEY, API_FOOTBALL_ENV_KEY, BIG_BALLS_ENV_KEY, "FOOTY_COMPETITIONS"}:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            os.environ.setdefault(key.strip(), value)


class Credentials:
    """Never persist keys in preferences/cache. A missing keyring is nonfatal."""
    def __init__(self):
        self.session = None
        try:
            import gi
            gi.require_version("Secret", "1")
            from gi.repository import Secret
            self.secret = Secret
            self.schema = Secret.Schema.new("io.github.footywidget.Provider", Secret.SchemaFlags.NONE,
                                            {"provider": Secret.SchemaAttributeType.STRING})
        except (ImportError, ValueError):
            self.secret = None

    def get(self):
        token = os.environ.get(ENV_KEY, "").strip() or self.session
        if not token and self.secret:
            try:
                token = self.secret.password_lookup_sync(self.schema, {"provider": PROVIDER}, None)
            except Exception:
                pass  # Locked/unavailable keyring: use the explicitly supplied session key.
        return token

    def set(self, token, remember=False):
        if not isinstance(token, str) or not token.strip() or len(token) > 512 or any(c.isspace() for c in token):
            raise ValueError("Enter a valid provider token")
        self.session = token
        if remember and self.secret:
            try:
                return self.secret.password_store_sync(self.schema, {"provider": PROVIDER},
                    self.secret.COLLECTION_DEFAULT, "Footy Widget · football-data.org", token, None)
            except Exception:
                pass
        return False


def state_path(provider):
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    return str(base / "footy-widget" / f"{provider}.sqlite3")
