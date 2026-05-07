from __future__ import annotations

import argparse
import sys

from .config import load_config
from .engine import ArbitrageMonitor, MonitorService, format_console_snapshot
from .server import serve


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="money-maker",
        description="Monitor on-chain and prediction-market arbitrage opportunities.",
    )
    parser.add_argument(
        "--config",
        default="config.example.json",
        help="Path to JSON config file. Defaults to config.example.json.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    snapshot = subparsers.add_parser("snapshot", help="Run one monitoring tick and print the result.")
    _add_subcommand_config(snapshot)

    monitor = subparsers.add_parser("monitor", help="Run continuous monitoring in the terminal.")
    _add_subcommand_config(monitor)
    monitor.add_argument(
        "--max-ticks",
        type=int,
        default=None,
        help="Stop after N ticks. Useful for smoke tests.",
    )

    server = subparsers.add_parser("serve", help="Start HTTP dashboard and API.")
    _add_subcommand_config(server)
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8765)
    return parser


def _add_subcommand_config(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--config",
        default=argparse.SUPPRESS,
        help="Path to JSON config file. Can be passed before or after the subcommand.",
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_config(args.config)
    monitor = ArbitrageMonitor(config)

    if args.command == "snapshot":
        snapshot = monitor.tick()
        print(format_console_snapshot(snapshot))
        return 0 if not snapshot.errors else 2

    if args.command == "monitor":
        try:
            monitor.run(
                callback=lambda snapshot: print(format_console_snapshot(snapshot), flush=True),
                max_ticks=args.max_ticks,
            )
            return 0
        except KeyboardInterrupt:
            return 130

    if args.command == "serve":
        serve(MonitorService(monitor), host=args.host, port=args.port)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
