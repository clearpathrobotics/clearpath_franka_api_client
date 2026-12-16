# Clearpath Franka API client

Check the status of a Franka robot and control its joints, operating mode, and FCI.

## Installation

Requires Python 3.10 or later. Create a virtual environment and install the
package in editable mode:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

Activate `.venv` in each new shell before using the client.

## Command line

Provide the IP address, username, and password as command-line options:

```bash
franka-api --ip "$desk_ip" --username "$desk_username" --password "$desk_password" status system
franka-api --ip "$desk_ip" --username "$desk_username" --password "$desk_password" log events
franka-api --ip "$desk_ip" --username "$desk_username" --password "$desk_password" log system --output system-log.bin
```

These one-time status and log commands close the client after execution.
`enable`, `disable`, `mode`, and `fci` must be run in an interactive session.
Standalone `unlock` takes and releases control for that command.
`enable` unlocks the joints and activates FCI. `disable` deactivates FCI and
locks the joints. `mode` changes the operating mode and then activates FCI.

To hold control across multiple commands, run:

```bash
franka-api --ip "$desk_ip" --username "$desk_username" --password "$desk_password" session
```

Enter commands such as `enable`, `mode execution`, `fci deactivate`, or
`status fci` at the prompt; enter `--help` to list interactive commands.
Enter `exit` or press Ctrl-C (or Ctrl-D) to release
control and exit; releasing control may disable the robot. An operation error
also ends the session and attempts release. The session checks the active token ID
before dispatching commands and every two seconds while waiting at a POSIX terminal.
A pending Desk request alone does not release control. Confirmed ownership loss
ends the session without releasing or retaking the token. If ownership cannot be
verified, commands are withheld. Abrupt process termination can leave control held.

Use `franka-api --help` for all commands and `franka-api status --help` for
available status queries. Use `franka-api log --help` for safety, cyclic,
events, and encrypted system logs. By default, logs are saved in the current
directory as `log_<kind>.txt` for text or `log_<kind>.bin` for binary.
Use `--output FILE` to choose another path. Output files must not already exist.

## Python usage

```python
import argparse
import json

from clearpath_franka_api_client import FrankaClient

parser = argparse.ArgumentParser(description="Read Franka system status and events.")
parser.add_argument("--ip", required=True, help="Robot IP address")
parser.add_argument("--username", required=True, help="Desk username")
parser.add_argument("--password", required=True, help="Desk password")
args = parser.parse_args()

with FrankaClient(ip_address=args.ip, username=args.username, password=args.password) as robot:
    print(json.dumps(robot.get_system_state(), indent=2))
    print(robot.get_event_logs())
```

```bash
python robot_status.py --ip "$desk_ip" --username "$desk_username" --password "$desk_password"
```

For control operations in Python, call `robot.take_control()` first and
`robot.release_control()` when finished. Closing the client does not release control.

## Important

- These commands control a physical robot. Follow its safety procedures.
- If an operation fails or times out, check Desk before retrying; the operation
  may have completed or control may still be held.
- FCI and mode-change commands use a five-second connect timeout and a
  60-second read timeout. The client does not retry timed-out commands.

The bundled specification describes Desk API 1.0; this is not a firmware
compatibility certification. Check the API documentation on your robot at
`https://<robot-ip>/deskapi/`.

## Licensing

The client code is [BSD-3-Clause](LICENSE). The bundled
[Desk API specification](src/clearpath_franka_api_client/deskapi.json) from
Franka Robotics is distributed under [Apache-2.0](LICENSE-Apache-2.0).
