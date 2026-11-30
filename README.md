# Clearpath Franka API client

A Python client for the core Franka Desk REST API: status, control tokens,
joint locking, operating modes, and FCI. It does not implement motion, safety
recovery, configuration, software updates, or other administrative endpoints.

## Installation

Requires Python 3.10 or later. Create a virtual environment and install the
package in editable mode:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

Activate `.venv` in each new shell before using the client. Run the mocked
tests with `python -m unittest discover -s tests`.

## Command line

Provide the IP address, username, and password as command-line options:

```bash
read -rs -p "Desk password: " desk_password; printf '\n'
franka-api --ip 192.168.132.40 --username Administrator --password "$desk_password" status system
franka-api --ip 192.168.132.40 --username Administrator --password "$desk_password" status joints
franka-api --ip 192.168.132.40 --username Administrator --password "$desk_password" enable
franka-api --ip 192.168.132.40 --username Administrator --password "$desk_password" mode programming
franka-api --ip 192.168.132.40 --username Administrator --password "$desk_password" disable
unset desk_password
```

Command-line passwords may be visible in process listings. Avoid typing the
password directly into shell history. Use `franka-api --help` for commands and
response formats, and `franka-api COMMAND --help` for command-specific
arguments. Status responses are JSON on stdout; diagnostics go to stderr.

Control commands that need a token acquire one and attempt to release it even
if an operation fails. If the acquisition times out, the CLI may not receive
the token and cannot release it. A timeout can leave the operation's outcome
unknown, and release can also fail; check Desk before retrying. Locking joints
alone does not acquire a token. The `mode` command only changes the operating
mode; it does not activate FCI.

HTTPS verification is disabled by default, as for the library. Use `--verify`
for the system trust store or `--ca-bundle PATH` for a trusted CA bundle.

## Python usage

Construct a client with a username, password, and robot IP address. Status
methods return the JSON data from the robot. Control methods perform one API
operation each; they do not automatically take or release control.

```python
import os

from clearpath_franka_api_client import FrankaClient

with FrankaClient(
    os.environ["FRANKA_USERNAME"],
    os.environ["FRANKA_PASSWORD"],
    "192.168.132.40",
) as robot:
    print(robot.get_system_state())
    print(robot.get_joint_states())

    robot.take_control()
    robot.unlock_joints()
    robot.activate_fci()
    robot.release_control()
```

These commands affect a physical robot. Follow the robot's operating and
safety procedures. The client does not bypass safety checks or retry actions.
Releasing control happens only when explicitly requested, and closing the
client does not release it. If an operation fails or times out, check the
robot's Desk state before retrying: the operation might have completed despite
the timeout. `has_control_token` reflects only local state; a robot reboot or
another user can invalidate the token. If you have verified that the token is
no longer valid, `discard_control_token()` clears it locally without contacting
the robot.

### Methods

| Method | Description |
| --- | --- |
| `get_system_state()`, `get_system_version()` | System status and image version |
| `get_arm_info()`, `get_joint_states()`, `get_arm_warnings()` | Arm status |
| `get_control_token_info()` | Current token owner and requester |
| `take_control()`, `release_control()` | Acquire and release the control token |
| `lock_joints()`, `unlock_joints()` | Lock and unlock the arm joints |
| `get_operating_mode()`, `set_operating_mode(mode)` | Read or set `Execution` or `Programming` |
| `get_fci_state()`, `activate_fci()`, `deactivate_fci()` | Read or change FCI state |

Unlocking, changing mode, activating FCI, and deactivating FCI require a token
acquired by this client. Locking joints does not require one according to the
API specification. To wait for a token, the request specifies a four-second
server-side timeout and a five-second connection/read timeout. Joint requests
use a five-second connection timeout and a 60-second read timeout. Mode and
FCI requests use a five-second connection timeout and no read timeout.
Other requests use five-second connection and read timeouts.

HTTP errors raise `DeskAPIError` (a `requests.HTTPError`), with `status_code`,
`code`, `details`, and `response` attributes. In particular, HTTP 424 may
include information about the system state in `details`. Malformed successful
responses raise `DeskProtocolError`; connection and timeout failures propagate
as `requests` exceptions.

## HTTPS certificates

Certificate verification is **disabled by default** for robots with
self-signed certificates. This leaves credentials and commands vulnerable to
interception; use it only on a trusted network. To enable verification before
making requests, set `robot.verify = True` for the system trust store, or set
`robot.verify` to the path of a trusted CA bundle.

## API reference

The robot serves the interactive documentation at
`https://<robot-ip>/deskapi/` and its OpenAPI specification at
`https://<robot-ip>/api/deskapi.json`. The available endpoints may differ
between system versions. The local `deskapi.json` is a reference captured from
a robot, not a guarantee of compatibility with other versions.
