"""Core operations for the Franka Desk REST API."""

import json
import math
import re
import sys
import time
import warnings
from functools import lru_cache
from importlib.resources import files
from ipaddress import ip_address as parse_ip_address
from typing import Any, Literal

import requests


@lru_cache(maxsize=1)
def _response_descriptions() -> tuple[dict[str, Any], dict[str, str]]:
    specification = json.loads(
        files("clearpath_franka_api_client").joinpath("deskapi.json").read_text(encoding="utf-8")
    )
    universal_responses = dict(
        re.findall(
            r"^\| __(\d{3})__ \| (.*?)\s*\|$",
            specification["info"]["description"],
            re.MULTILINE,
        )
    )
    return specification["paths"], universal_responses


def _report_response(method: str, path: str, status: int) -> None:
    paths, universal_responses = _response_descriptions()
    description = (
        paths.get(path, {}).get(method.lower(), {}).get("responses", {})
        .get(str(status), {}).get("description")
    )
    if description is None:
        description = universal_responses.get(
            str(status), "No endpoint-specific description in the Desk API specification."
        )
    print(f"Response: {method} {path}: HTTP {status}: {description}", file=sys.stderr)


class DeskAPIError(requests.HTTPError):
    """An unexpected HTTP response from the Desk API."""

    def __init__(self, response: requests.Response) -> None:
        self.status_code = response.status_code
        self.code: str | None = None
        self.details: Any = None
        message = f"Desk API returned HTTP {response.status_code}"
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            code = body.get("code")
            if isinstance(code, str):
                self.code = code
                message += f" ({code})"
            description = body.get("message")
            if isinstance(description, str):
                message += f": {description}"
            self.details = body.get("details")
        super().__init__(message, response=response)


class DeskProtocolError(RuntimeError):
    """A successful response did not match the expected API format."""


class FrankaClient:
    """Connect to one robot. Certificate verification is disabled by default."""

    def __init__(self, username: str, password: str, ip_address: str) -> None:
        if not username or not password:
            raise ValueError("Username and password must not be empty.")
        address = parse_ip_address(ip_address)
        host = f"[{address}]" if address.version == 6 else str(address)
        self._base_url = f"https://{host}"
        _response_descriptions()
        self._session = requests.Session()
        self._session.auth = (username, password)
        self._token: str | None = None
        self._token_id: int | None = None
        self.verify: bool | str = False

    @property
    def has_control_token(self) -> bool:
        """Whether this client holds a token locally, not whether it is still valid."""
        return self._token is not None

    def close(self) -> None:
        """Close HTTP connections without releasing the control token."""
        self._session.close()

    def __enter__(self) -> "FrankaClient":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def _request(
        self,
        method: str,
        path: str,
        expected_status: int,
        *,
        token_required: bool = False,
        payload: dict[str, Any] | None = None,
        data: str | bytes | None = None,
        timeout: tuple[float, float] = (5.0, 5.0),
        report_success: bool = True,
    ) -> requests.Response:
        headers = {"Accept": "*/*"}
        if token_required:
            if self._token is None:
                raise RuntimeError(
                    "This operation requires a control token; call take_control first."
                )
            headers["X-Control-Token"] = self._token
        request_data: dict[str, Any] = {
            "headers": headers,
            "timeout": timeout,
            "verify": self.verify,
            "allow_redirects": False,
        }
        if payload is not None:
            request_data["json"] = payload
        elif data is not None:
            request_data["data"] = data
        else:
            request_data["json"] = None
        url = f"{self._base_url}{path}"
        with warnings.catch_warnings():
            if self.verify is False:
                warnings.simplefilter(
                    "ignore", requests.packages.urllib3.exceptions.InsecureRequestWarning
                )
            try:
                response = self._session.request(method, url, **request_data)
            except requests.Timeout as exc:
                if method != "POST":
                    raise
                raise requests.Timeout(
                    f"{method} {path} timed out; the operation outcome is unknown. Check Desk."
                ) from exc
        if report_success or response.status_code != expected_status:
            _report_response(method, path, response.status_code)
        if response.status_code != expected_status:
            raise DeskAPIError(response)
        return response

    def _get_json(
        self, path: str, expected_type: type, *, timeout: tuple[float, float] = (5.0, 5.0),
        report_success: bool = True,
    ) -> Any:
        response = self._request("GET", path, 200, timeout=timeout, report_success=report_success)
        try:
            result = response.json()
        except ValueError as exc:
            raise DeskProtocolError(f"Desk API returned invalid JSON for {path}.") from exc
        if not isinstance(result, expected_type):
            raise DeskProtocolError(
                f"Desk API returned an unexpected JSON type for {path}."
            )
        return result

    def get_system_state(self) -> dict[str, Any]:
        return self._get_json("/api/system", dict)

    def get_system_version(self) -> dict[str, Any]:
        return self._get_json("/api/system/software/version", dict)

    def get_arm_info(self) -> dict[str, Any]:
        return self._get_json("/api/arm", dict)

    def get_joint_states(self) -> list[dict[str, Any]]:
        result = self._get_json("/api/arm/joints", list)
        if not all(isinstance(joint, dict) for joint in result):
            raise DeskProtocolError("Desk API returned invalid joint states.")
        return result

    def get_arm_warnings(self) -> dict[str, Any]:
        return self._get_json("/api/arm/warnings", dict)

    def get_control_token_info(self) -> dict[str, Any]:
        return self._get_json("/api/system/control-token", dict)

    def check_control(self) -> None:
        """Check ownership, forgetting the token only if Desk confirms it is no longer active."""
        if self._token_id is None:
            raise RuntimeError("No control token to check.")
        state = self._get_json("/api/system/control-token", dict, report_success=False)
        if "owner" not in state:
            raise DeskProtocolError("Desk did not report control ownership.")
        if state["owner"] is not None:
            token_id = state.get("tokenId")
            if (not isinstance(state["owner"], str) or type(token_id) is not int
                    or not 0 <= token_id <= 0xFFFFFFFF):
                raise DeskProtocolError("Desk returned an invalid control-token state.")
            if token_id == self._token_id:
                return
        self.discard_control_token()
        raise RuntimeError("Desk reports that this client no longer holds control.")

    def get_operating_mode(self) -> dict[str, Any]:
        return self._get_json("/api/system/operating-mode", dict)

    def get_fci_state(self) -> dict[str, Any]:
        return self._get_json("/api/fci", dict)

    def wait_for_fci_status(
        self,
        status: Literal["Active", "Inactive"],
        timeout: float = 30.0,
        interval: float = 0.5,
    ) -> dict[str, Any]:
        """Poll the FCI state until it reports status, raising TimeoutError otherwise."""
        if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(interval) or interval <= 0:
            raise ValueError("timeout and interval must be finite and positive.")
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            limit = min(5.0, remaining)
            try:
                state = self._get_json("/api/fci", dict, timeout=(limit, limit))
            except requests.Timeout as exc:
                if time.monotonic() < deadline:
                    raise
                raise TimeoutError(f"FCI was not confirmed {status} within {timeout:g} s.") from exc
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if state.get("status") == status:
                return state
            time.sleep(min(interval, remaining))
        raise TimeoutError(f"FCI was not confirmed {status} within {timeout:g} s.")

    def _get_log(self, path: str, content_type: str) -> bytes:
        response = self._request("GET", path, 200)
        actual_type = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
        if actual_type != content_type:
            raise DeskProtocolError(f"Desk API returned an unexpected content type for {path}.")
        return response.content

    def _get_text_log(self, path: str) -> str:
        content = self._get_log(path, "text/plain")
        try:
            return content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DeskProtocolError(f"Desk API returned invalid UTF-8 for {path}.") from exc

    def get_safety_log(self) -> str:
        """Return the safety log as UTF-8 text."""
        return self._get_text_log("/api/safety/log")

    def get_system_log(self) -> bytes:
        """Return the encrypted system log as bytes."""
        return self._get_log("/api/system/log", "application/octet-stream")

    def get_cyclic_logs(self) -> str:
        """Return the public cyclic system logs as UTF-8 text."""
        return self._get_text_log("/api/system/log/public/cyclic")

    def get_event_logs(self) -> str:
        """Return the public event system logs as UTF-8 text."""
        return self._get_text_log("/api/system/log/public/events")

    def take_control(self) -> None:
        """Acquire a control token, waiting up to four seconds on the robot."""
        if self._token is not None:
            raise RuntimeError("This client already holds a control token.")
        response = self._request(
            "POST",
            "/api/system/control-token:take",
            200,
            payload={"owner": "clearpath_franka_api_client", "timeout": 4.0},
        )
        try:
            result = response.json()
        except ValueError as exc:
            raise DeskProtocolError("Desk API returned invalid control-token JSON.") from exc
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("token"), str)
            or not result["token"]
        ):
            raise DeskProtocolError("Desk API did not return a valid control token.")
        self._token = result["token"]
        token_id = result.get("tokenId")
        if type(token_id) is not int or not 0 <= token_id <= 0xFFFFFFFF:
            self.release_control()
            raise DeskProtocolError("Desk API returned an invalid tokenId; released control.")
        self._token_id = token_id

    def release_control(self) -> None:
        """Release the control token; retain it locally if the request fails."""
        self._request(
            "POST", "/api/system/control-token:release", 204, token_required=True
        )
        self.discard_control_token()

    def discard_control_token(self) -> None:
        """Forget a token locally without contacting the robot."""
        self._token = None
        self._token_id = None

    def lock_joints(self) -> None:
        self._request("POST", "/api/arm/joints:lock", 204, timeout=(5.0, 60.0))

    def unlock_joints(self) -> None:
        self._request(
            "POST", "/api/arm/joints:unlock", 204,
            token_required=True, timeout=(5.0, 60.0),
        )

    def activate_fci(self) -> None:
        self._request(
            "POST", "/api/fci:activate", 204,
            token_required=True, data="", timeout=(5.0, 60.0),
        )

    def deactivate_fci(self) -> None:
        self._request(
            "POST", "/api/fci:deactivate", 204,
            token_required=True, data="", timeout=(5.0, 60.0),
        )

    def set_operating_mode(self, mode: Literal["Execution", "Programming"]) -> None:
        if mode not in ("Execution", "Programming"):
            raise ValueError("Mode must be 'Execution' or 'Programming'.")
        self._request(
            "POST", "/api/system/operating-mode:change", 204,
            token_required=True,
            payload={"desiredOperatingMode": mode},
            timeout=(5.0, 60.0),
        )
