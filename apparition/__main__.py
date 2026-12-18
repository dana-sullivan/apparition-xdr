import argparse
import sys
from urllib.parse import urlsplit

import uvicorn

from apparition.config import Settings, is_loopback
from apparition.errors import ConfigError
from apparition.main import create_app


def warn_if_exposed(settings: Settings) -> None:
    if not is_loopback(settings.host):
        print(
            f"WARNING: binding to {settings.host}, which is not localhost. "
            "The simulation console and the published demo passwords will be reachable "
            "on the network.",
            file=sys.stderr,
        )
    if settings.webhook_url:
        host = urlsplit(settings.webhook_url).hostname
        print(f"WARNING: webhook forwarding is ON ({host}).", file=sys.stderr)
    if settings.syslog_host:
        print(
            f"WARNING: syslog forwarding is ON ({settings.syslog_host}:{settings.syslog_port}).",
            file=sys.stderr,
        )


def print_banner(settings: Settings) -> None:
    base = f"http://{settings.host}:{settings.port}"
    print("Apparition XDR simulation")
    print(f"  UI    {base}/")
    print(f"  API   {base}/api/v1/health")
    print(f"  Docs  {base}/docs")
    print(f"  Logs  {settings.telemetry_path}")
    if settings.forwarding_enabled:
        print("  Forwarding is enabled. See the warnings above.")
    else:
        print("  No outbound forwarding is configured.")
    print("  Stop with Ctrl+C. This process does not install a service.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="apparition",
        description="Run the Apparition XDR simulation. It binds to 127.0.0.1 unless you opt in.",
    )
    parser.add_argument("--host", default=None, help="Bind address. Default 127.0.0.1.")
    parser.add_argument("--port", type=int, default=None, help="Port. Default 8741.")
    args = parser.parse_args(argv)
    try:
        settings = Settings.from_env(cli_host=args.host, cli_port=args.port)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    warn_if_exposed(settings)
    print_banner(settings)
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_level="info",
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
