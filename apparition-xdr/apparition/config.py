import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from apparition.errors import ConfigError

PACKAGE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_ROOT.parent
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
DEFAULT_PORT = 8741
DEFAULT_MAX_BYTES = 100 * 1024 * 1024
DEFAULT_BACKUPS = 9
DEFAULT_DB_ROWS = 400_000


def is_loopback(host: str) -> bool:
    return host.strip().lower() in LOOPBACK_HOSTS


def _parse_int(env: dict, key: str, default: int, low: int, high: int) -> int:
    raw = env.get(key, "")
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = int(str(raw).strip())
    except ValueError as exc:
        raise ConfigError(f"{key} must be an integer") from exc
    if value < low or value > high:
        raise ConfigError(f"{key} must be between {low} and {high}")
    return value


def _load_dotenv(path: Path, env: dict) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        if not key.startswith("APPARITION_"):
            continue
        value = value.strip().strip('"').strip("'")
        if value == "" or env.get(key, "") != "":
            continue
        env[key] = value


def _validate_webhook(url: str) -> str:
    if not url:
        return ""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ConfigError("APPARITION_WEBHOOK_URL must be an http or https URL with a host")
    if parts.username or parts.password:
        raise ConfigError("APPARITION_WEBHOOK_URL must not contain credentials")
    return url


def _require_inside_repo(path: Path) -> Path:
    """Keep databases and logs inside the project, even if a path uses .. or a symlink."""
    resolved = path.resolve()
    try:
        resolved.relative_to(REPO_ROOT.resolve())
    except ValueError as exc:
        raise ConfigError(
            "APPARITION_DATA_DIR must stay inside this project folder. "
            f"{resolved} is outside {REPO_ROOT.resolve()}."
        ) from exc
    return resolved


def _validate_syslog_host(host: str) -> str:
    if not host:
        return ""
    if len(host) > 253 or any(char.isspace() for char in host) or "://" in host:
        raise ConfigError("APPARITION_SYSLOG_HOST must be a hostname or IP address")
    return host


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    data_dir: Path
    telemetry_max_bytes: int
    telemetry_backups: int
    telemetry_db_max_rows: int
    webhook_url: str
    syslog_host: str
    syslog_port: int
    sim_delay_ms: int
    allow_remote_bind: bool
    session_hours: int

    def __post_init__(self) -> None:
        if not is_loopback(self.host) and not self.allow_remote_bind:
            raise ConfigError(
                f"Refusing to bind to {self.host}. Apparition listens on 127.0.0.1 only. "
                "Set APPARITION_ALLOW_REMOTE_BIND=1 to allow another address. That exposes "
                "the console and the published demo passwords on the network."
            )
        if self.telemetry_max_bytes < 256:
            raise ConfigError("telemetry_max_bytes must be at least 256")
        if self.telemetry_backups < 1:
            raise ConfigError("telemetry_backups must be at least 1")

    @property
    def db_path(self) -> Path:
        return self.data_dir / "apparition.db"

    @property
    def telemetry_path(self) -> Path:
        return self.data_dir / "telemetry.jsonl"

    @property
    def loopback(self) -> bool:
        return is_loopback(self.host)

    @property
    def forwarding_enabled(self) -> bool:
        return bool(self.webhook_url or self.syslog_host)

    @classmethod
    def from_env(
        cls,
        environ: dict | None = None,
        dotenv_path: Path | None | object = ...,
        cli_host: str | None = None,
        cli_port: int | None = None,
    ) -> "Settings":
        if environ is None:
            env = dict(os.environ)
        else:
            env = dict(environ)
        if dotenv_path is ...:
            dotenv_path = REPO_ROOT / ".env"
        if dotenv_path is not None:
            _load_dotenv(Path(dotenv_path), env)

        allow_flag = env.get("APPARITION_ALLOW_REMOTE_BIND", "")
        if allow_flag not in {"", "0", "1"}:
            raise ConfigError("APPARITION_ALLOW_REMOTE_BIND must be unset or 1")
        allow_remote = allow_flag == "1"

        host = (cli_host if cli_host is not None else env.get("APPARITION_HOST") or "127.0.0.1")
        host = host.strip() or "127.0.0.1"
        if cli_port is not None:
            if cli_port < 1 or cli_port > 65535:
                raise ConfigError("--port must be between 1 and 65535")
            port = cli_port
        else:
            port = _parse_int(env, "APPARITION_PORT", DEFAULT_PORT, 1, 65535)

        raw_dir = env.get("APPARITION_DATA_DIR", "").strip()
        if raw_dir:
            data_dir = Path(raw_dir).expanduser()
            if not data_dir.is_absolute():
                data_dir = REPO_ROOT / data_dir
        else:
            data_dir = REPO_ROOT / "data"
        data_dir = _require_inside_repo(data_dir)

        webhook = _validate_webhook(env.get("APPARITION_WEBHOOK_URL", "").strip())
        syslog_host = _validate_syslog_host(env.get("APPARITION_SYSLOG_HOST", "").strip())

        return cls(
            host=host,
            port=port,
            data_dir=data_dir,
            telemetry_max_bytes=_parse_int(
                env, "APPARITION_TELEMETRY_MAX_BYTES", DEFAULT_MAX_BYTES, 4096, 200 * 1024 * 1024
            ),
            telemetry_backups=_parse_int(env, "APPARITION_TELEMETRY_BACKUPS", DEFAULT_BACKUPS, 1, 19),
            telemetry_db_max_rows=_parse_int(
                env, "APPARITION_TELEMETRY_DB_MAX_ROWS", DEFAULT_DB_ROWS, 100, 2_000_000
            ),
            webhook_url=webhook,
            syslog_host=syslog_host,
            syslog_port=_parse_int(env, "APPARITION_SYSLOG_PORT", 514, 1, 65535),
            sim_delay_ms=_parse_int(env, "APPARITION_SIM_DELAY_MS", 450, 0, 3000),
            allow_remote_bind=allow_remote,
            session_hours=_parse_int(env, "APPARITION_SESSION_HOURS", 12, 1, 72),
        )

    @classmethod
    def for_tests(cls, data_dir: Path, **overrides) -> "Settings":
        values = dict(
            host="127.0.0.1",
            port=DEFAULT_PORT,
            data_dir=data_dir,
            telemetry_max_bytes=DEFAULT_MAX_BYTES,
            telemetry_backups=DEFAULT_BACKUPS,
            telemetry_db_max_rows=DEFAULT_DB_ROWS,
            webhook_url="",
            syslog_host="",
            syslog_port=514,
            sim_delay_ms=0,
            allow_remote_bind=False,
            session_hours=12,
        )
        values.update(overrides)
        return cls(**values)
