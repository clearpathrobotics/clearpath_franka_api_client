"""Command-line access to the core Franka Desk API."""

import argparse
import json
import sys
from collections.abc import Callable, Sequence

import requests

from .client import DeskAPIError, DeskProtocolError, FrankaClient


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Inspect and control one physical Franka robot.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
Control commands print "Done." on success; diagnostics and errors go to stderr.
Use COMMAND --help for command-specific arguments.
""",
    )
    parser.add_argument("--ip", required=True, help="robot IP address")
    parser.add_argument("--username", required=True, help="Desk username")
    parser.add_argument(
        "--password", required=True, help="Desk password (visible in process arguments)"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser(
        "status",
        help="read robot status as JSON",
        description="Read robot status as JSON.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
Responses:
  system   : system status, operating mode, serial number, cloud state
  version  : system image version (osVersion)
  arm      : connection status and, when available, arm type
  joints   : joint numbers and brake statuses
  warnings : active arm warnings
  control  : control-token owner, requester, and token ID
  mode     : current operating mode
  fci      : current FCI state
""",
    )
    status.add_argument(
        "kind",
        choices=("system", "version", "arm", "joints", "warnings", "control", "mode", "fci"),
    )
    log = commands.add_parser(
        "log",
        help="retrieve robot logs",
        description="Retrieve text logs or the encrypted binary system log.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
Responses:
  safety : safety log (text)
  cyclic : cyclic system information (text)
  events : system events (text)
  system : encrypted system log (binary)
""",
    )
    log.add_argument("kind", choices=("safety", "cyclic", "events", "system"))
    log.add_argument(
        "--output", metavar="FILE",
        help="save to a new file (default: log_<kind>.txt or log_<kind>.bin)",
    )
    commands.add_parser("lock", help="lock the joints")
    commands.add_parser("unlock", help="unlock the joints")
    commands.add_parser("enable", help="unlock the joints and activate FCI")
    commands.add_parser("disable", help="deactivate FCI and lock the joints")
    commands.add_parser("mode", help="change the operating mode").add_argument(
        "mode", choices=("execution", "programming")
    )
    commands.add_parser("fci", help="change the FCI state").add_argument(
        "action", choices=("activate", "deactivate")
    )
    return parser


def _with_control(
    client: FrankaClient,
    operations: Sequence[Callable[[], None]],
    *,
    report_fci_status: bool = False,
) -> None:
    print("Taking control.", file=sys.stderr)
    client.take_control()
    try:
        for operation in operations:
            print(f"Executing operation: {operation.__name__}", file=sys.stderr)
            operation()
        if report_fci_status:
            print(
                f"FCI before releasing control: {json.dumps(client.get_fci_state())}",
                file=sys.stderr,
            )
    finally:
        original_error = sys.exc_info()[1]
        print("Releasing control.", file=sys.stderr)
        try:
            client.release_control()
        except (requests.RequestException, DeskProtocolError, RuntimeError) as exc:
            if original_error is None:
                raise
            print(f"Failed to release control: {exc}. Check Desk.", file=sys.stderr)
    if report_fci_status:
        print(
            f"FCI after releasing control: {json.dumps(client.get_fci_state())}",
            file=sys.stderr,
        )


def _run(client: FrankaClient, args: argparse.Namespace) -> None:
    if args.command == "status":
        status = {
            "system": client.get_system_state,
            "version": client.get_system_version,
            "arm": client.get_arm_info,
            "joints": client.get_joint_states,
            "warnings": client.get_arm_warnings,
            "control": client.get_control_token_info,
            "mode": client.get_operating_mode,
            "fci": client.get_fci_state,
        }
        print(json.dumps(status[args.kind](), indent=2))
    elif args.command == "log":
        logs = {
            "safety": client.get_safety_log,
            "cyclic": client.get_cyclic_logs,
            "events": client.get_event_logs,
            "system": client.get_system_log,
        }
        data = logs[args.kind]()
        extension = "txt" if isinstance(data, str) else "bin"
        filename = args.output if args.output is not None else f"log_{args.kind}.{extension}"
        with open(filename, "xb") as output:
            output.write(data.encode("utf-8") if isinstance(data, str) else data)
        print(f"Log saved to {filename}.", file=sys.stderr)
    elif args.command == "lock":
        client.lock_joints()
    elif args.command == "unlock":
        _with_control(client, [client.unlock_joints])
    elif args.command == "enable":
        _with_control(
            client, [client.unlock_joints, client.activate_fci], report_fci_status=True
        )
    elif args.command == "disable":
        _with_control(client, [client.deactivate_fci, client.lock_joints])
    elif args.command == "mode":
        mode = "Execution" if args.mode == "execution" else "Programming"
        _with_control(client, [lambda: client.set_operating_mode(mode)])
    elif args.command == "fci":
        operation = client.activate_fci if args.action == "activate" else client.deactivate_fci
        _with_control(client, [operation], report_fci_status=args.action == "activate")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if not args.ip or not args.username or not args.password:
            raise ValueError("--ip, --username and --password must not be empty.")
        with FrankaClient(args.username, args.password, args.ip) as client:
            _run(client, args)
            if args.command not in ("status", "log"):
                print("Done.")
    except DeskAPIError as exc:
        print(f"Desk API error: {exc}", file=sys.stderr)
        if exc.details is not None:
            print(f"Details: {json.dumps(exc.details)}", file=sys.stderr)
        print("Check Desk before retrying.", file=sys.stderr)
        return 1
    except (requests.RequestException, DeskProtocolError, ValueError, RuntimeError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        print("Check Desk before retrying if a request was sent.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted. Check Desk before retrying.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
