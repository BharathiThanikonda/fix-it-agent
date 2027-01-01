"""Quick checks of the agent's loop, with a pretend model."""

import pytest

import agent
import settings
import tools
import tracing
from llm_gemini import Reply, ToolCall


class EndlessChat:
    """A model that asks for one more tool every time, until its tools are taken away."""

    def __init__(self, instructions, tools):
        self.tokens = {"total": 0}
        self.waited = 0
        self.requests = 0

    def ask(self, message):
        self.requests += 1
        return Reply(tool_calls=[ToolCall(None, "no_such_tool", {})])

    send_tool_results = ask

    def send_last_results(self, results):
        self.requests += 1
        return Reply(text="My final answer")


@pytest.fixture(autouse=True)
def pretend_model(monkeypatch, tmp_path):
    monkeypatch.setattr(tracing, "FOLDER", tmp_path)
    chats = []

    def make_chat(*args):
        chats.append(EndlessChat(*args))
        return chats[-1]

    monkeypatch.setattr(agent, "Chat", make_chat)
    monkeypatch.setattr(agent, "check_login", lambda: None)
    return chats


def test_agent_stops_and_still_answers(pretend_model):
    assert agent.investigate("test", ask=lambda question: False) == "My final answer"
    assert pretend_model[0].requests == settings.MAX_STEPS


def test_without_its_own_login_the_agent_never_starts(pretend_model, monkeypatch, tmp_path):
    monkeypatch.setattr(agent, "check_login", tools.check_login)
    monkeypatch.setattr(settings, "AGENT_LOGIN", tmp_path / "missing")
    with pytest.raises(tools.ToolError, match="no login file"):
        agent.investigate("test", ask=lambda question: False)
    assert pretend_model == []  # no model requests used
