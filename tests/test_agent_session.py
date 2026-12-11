import unittest
from unittest.mock import patch

import agent
from openai import APITimeoutError


class SimulatedTimeout(APITimeoutError):
    def __init__(self):
        Exception.__init__(self, "Request timed out.")


class AgentSessionTests(unittest.TestCase):
    def run_with_risky_tool(self, verdict):
        calls = []

        def write_value(value):
            calls.append(value)
            return {"saved": True}

        responses = [
            '{"thought":"save the value","tool":"test_write","args":{"value":"original"}}',
            '{"thought":"finished","final":"complete"}',
        ]
        with (
            patch.dict(
                agent.TOOLS,
                {"test_write": (write_value, True, "write a test value")},
                clear=True,
            ),
            patch.object(agent, "call_llm", side_effect=responses),
            patch.object(agent, "log"),
        ):
            session = agent.run_agent_session("test task")
            request = next(session)
            self.assertEqual(request["tool"], "test_write")
            with self.assertRaises(StopIteration) as finished:
                session.send((verdict, {"value": "edited"}))
            result = finished.exception.value
        return calls, result

    def test_approved_action_uses_owner_edited_arguments(self):
        calls, result = self.run_with_risky_tool("yes")

        self.assertEqual(calls, ["edited"])
        self.assertEqual(result, "complete")

    def test_rejected_action_does_not_run(self):
        calls, result = self.run_with_risky_tool("no")

        self.assertEqual(calls, [])
        self.assertEqual(result, "complete")

    def test_timeout_pauses_and_can_retry_the_same_run(self):
        timeout = SimulatedTimeout()
        with (
            patch.object(
                agent,
                "call_llm",
                side_effect=[timeout, '{"thought":"done","final":"complete"}'],
            ),
            patch.object(agent, "log"),
        ):
            session = agent.run_agent_session("test task")
            event = next(session)
            self.assertEqual(event["type"], "timeout")
            with self.assertRaises(StopIteration) as finished:
                session.send("retry")

        self.assertEqual(finished.exception.value, "complete")

    def test_stopping_after_timeout_leaves_the_run_incomplete(self):
        with (
            patch.object(
                agent,
                "call_llm",
                side_effect=SimulatedTimeout(),
            ),
            patch.object(agent, "log"),
        ):
            session = agent.run_agent_session("test task")
            event = next(session)
            self.assertEqual(event["type"], "timeout")
            with self.assertRaises(StopIteration) as finished:
                session.send("stop")

        self.assertEqual(finished.exception.value, agent.REQUEST_TIMED_OUT)


if __name__ == "__main__":
    unittest.main()
