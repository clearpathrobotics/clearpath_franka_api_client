import io
import os
import unittest
from argparse import Namespace
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from unittest.mock import Mock, patch

import requests

from clearpath_franka_api_client import FrankaClient
from clearpath_franka_api_client.cli import _run


class ControlTest(unittest.TestCase):
    def setUp(self):
        self.robot = FrankaClient("user", "password", "127.0.0.1")
        self.addCleanup(self.robot.close)
        self.stderr = io.StringIO()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(redirect_stderr(self.stderr))
        stack.enter_context(redirect_stdout(io.StringIO()))

    def run_session(self, states, commands):
        acquired = Mock()
        acquired.json.return_value = {"token": "test-token", "tokenId": 7}
        with (
            patch.object(self.robot, "_request", return_value=acquired) as request,
            patch.object(self.robot, "_get_json", side_effect=states),
            patch("sys.stdin.isatty", return_value=False),
            patch("builtins.input", side_effect=commands),
        ):
            _run(self.robot, Namespace(command="session"))
        return [call.args[1] for call in request.call_args_list]

    def test_unreachable_desk_blocks_command_but_pending_request_is_not_takeover(self):
        paths = self.run_session(
            [requests.ConnectionError("offline"), {"owner": "client", "tokenId": 7,
                                                   "requester": "Desk"}],
            ["lock", "unlock", "exit"],
        )
        self.assertEqual(paths, ["/api/system/control-token:take", "/api/arm/joints:unlock",
                                 "/api/system/control-token:release"])
        self.assertIn("Cannot confirm control", self.stderr.getvalue())

    @unittest.skipUnless(os.name == "posix", "POSIX terminal polling")
    def test_forced_takeover_ends_idle_terminal_without_release_or_reacquisition(self):
        acquired = Mock()
        acquired.json.return_value = {"token": "test-token", "tokenId": 7}
        with (
            patch.object(self.robot, "_request", return_value=acquired) as request,
            patch.object(self.robot, "_get_json", return_value={"owner": "Desk", "tokenId": 8}),
            patch("sys.stdin.isatty", return_value=True),
            patch("select.select", return_value=([], [], [])),
            patch("builtins.input", side_effect=AssertionError("unexpected prompt")),
            self.assertRaisesRegex(RuntimeError, "no longer holds control"),
        ):
            _run(self.robot, Namespace(command="session"))
        self.assertFalse(self.robot.has_control_token)
        self.assertEqual([call.args[1] for call in request.call_args_list],
                         ["/api/system/control-token:take"])

    def test_poll_deadline_limits_sleep_and_prevents_extra_request(self):
        with (
            patch("time.monotonic", side_effect=[10, 10, 10.25, 11]),
            patch("time.sleep") as sleep,
            patch.object(self.robot, "_get_json", return_value={"status": "Inactive"}) as read,
            self.assertRaises(TimeoutError),
        ):
            self.robot.wait_for_fci_status("Active", timeout=1, interval=5)
        read.assert_called_once_with("/api/fci", dict, timeout=(1, 1))
        sleep.assert_called_once_with(0.75)

    def test_timed_out_control_command_is_not_retried(self):
        granted = Mock(status_code=200)
        granted.json.return_value = {"token": "test-token", "tokenId": 7}
        with (
            patch.object(self.robot._session, "request", side_effect=[granted, requests.ReadTimeout]) as send,
            self.assertRaisesRegex(requests.Timeout, "outcome is unknown"),
        ):
            self.robot.take_control()
            self.robot.activate_fci()
        self.assertEqual(send.call_count, 2)
        self.assertEqual(send.call_args.kwargs["timeout"], (5.0, 60.0))
