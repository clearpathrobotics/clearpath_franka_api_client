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
read -rs -p "Desk password: " desk_password; printf '\n'
franka-api --ip 192.168.132.40 --username Administrator --password "$desk_password" status system
franka-api --ip 192.168.132.40 --username Administrator --password "$desk_password" log events
franka-api --ip 192.168.132.40 --username Administrator --password "$desk_password" log system --output system-log.bin
franka-api --ip 192.168.132.40 --username Administrator --password "$desk_password" enable
franka-api --ip 192.168.132.40 --username Administrator --password "$desk_password" mode programming
franka-api --ip 192.168.132.40 --username Administrator --password "$desk_password" disable
unset desk_password
```

`enable` unlocks the joints and activates FCI. `disable` deactivates FCI and
locks the joints. `mode` changes the operating mode without activating FCI.

Use `franka-api --help` for all commands and `franka-api status --help` for
available status queries. Use `franka-api log --help` for safety, cyclic,
events, and encrypted system logs. By default, logs are saved in the current
directory as `log_<kind>.txt` for text or `log_<kind>.bin` for binary.
Use `--output FILE` to choose another path. Output files must not already exist.

## Python usage

```python
from getpass import getpass

from clearpath_franka_api_client import FrankaClient

with FrankaClient("Administrator", getpass("Desk password: "), "192.168.132.40") as robot:
    print(robot.get_system_state())
    print(robot.get_event_logs())
```

For control operations in Python, call `robot.take_control()` first and
`robot.release_control()` when finished. Closing the client does not release control.

## Important

- These commands control a physical robot. Follow its safety procedures.
- If an operation fails or times out, check Desk before retrying; the operation
  may have completed or control may still be held.
- Passwords passed to the CLI may be visible in process listings.
- Certificate verification is disabled by default; use only a trusted network.
  In Python, set `robot.verify = True` or provide a trusted CA bundle path.

The robot's API documentation is available at `https://<robot-ip>/deskapi/`.
