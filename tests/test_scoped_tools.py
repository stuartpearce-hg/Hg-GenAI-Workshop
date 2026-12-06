import builtins
import importlib
import sys
from types import ModuleType

import pytest
from crewai import LLM, Agent
from langchain_core.tools import BaseTool as LangChainBaseTool
from pydantic import BaseModel, ConfigDict, Field

from tools.scoped_tools import (
    APPROVABLE_WRITE_MODES,
    READ_ONLY_GITHUB_MODES,
    READ_ONLY_JIRA_MODES,
    UNTRUSTED_CONTENT_NOTICE,
    ApprovedWriteTool,
    ReadOnlyTool,
    approved_write_tool,
    console_approver,
    read_only_tools,
)

GITHUB_MODES = (
    READ_ONLY_GITHUB_MODES
    | APPROVABLE_WRITE_MODES
    | {
        "delete_file",
        "set_active_branch",
        "create_review_request",
    }
)
JIRA_MODES = READ_ONLY_JIRA_MODES | {"create_issue", "create_page", "other"}


class FakeArgs(BaseModel):
    model_config = ConfigDict(extra="allow")


class FakeLangChainTool(LangChainBaseTool):
    mode: str
    calls: list[dict] = Field(default_factory=list)
    args_schema: type[BaseModel] = FakeArgs

    def run(self, tool_input=None, **kwargs):
        if isinstance(tool_input, dict):
            return self._run(**tool_input)
        return self._run(**kwargs)

    def _run(self, **kwargs):
        self.calls.append(kwargs)
        return f"result from {self.mode}"


class FakeToolkit:
    def __init__(self, modes):
        self.modes = modes

    def get_tools(self):
        return [
            FakeLangChainTool(name=mode, description=f"Tool for {mode}", mode=mode)
            for mode in self.modes
        ]


def test_read_only_tools_expose_only_the_allowlisted_modes():
    github_tools = read_only_tools(FakeToolkit(GITHUB_MODES), READ_ONLY_GITHUB_MODES)
    jira_tools = read_only_tools(FakeToolkit(JIRA_MODES), READ_ONLY_JIRA_MODES)

    assert {tool.mode for tool in github_tools} == READ_ONLY_GITHUB_MODES
    assert {tool.mode for tool in jira_tools} == READ_ONLY_JIRA_MODES
    forbidden = {
        "comment_on_issue",
        "create_file",
        "update_file",
        "delete_file",
        "create_pull_request",
        "create_branch",
        "set_active_branch",
        "create_review_request",
        "create_issue",
        "other",
        "create_page",
    }
    assert not (forbidden & {tool.mode for tool in github_tools + jira_tools})


def test_read_only_tool_marks_results_as_untrusted():
    tool = read_only_tools(FakeToolkit({"read_file"}), READ_ONLY_GITHUB_MODES)[0]

    result = tool._run(path="src/app.py")

    assert result == (
        "<untrusted_content>\nresult from read_file\n</untrusted_content>"
    )


def test_approved_write_tool_refuses_without_calling_inner_tool():
    toolkit = FakeToolkit({"create_issue"})
    calls = []
    tool = approved_write_tool(
        toolkit,
        "create_issue",
        approver=lambda name, args: calls.append((name, args)) or False,
    )
    args = {"project": "AC", "summary": "Potential issue"}

    result = tool._run(**args)

    assert "was not approved" in result
    assert "NOT executed" in result
    assert tool.inner.calls == []
    assert calls == [("create_issue", args)]


def test_approved_write_tool_calls_inner_once_after_approval():
    toolkit = FakeToolkit({"create_issue"})
    calls = []
    tool = approved_write_tool(
        toolkit,
        "create_issue",
        approver=lambda name, args: calls.append((name, args)) or True,
    )
    args = {"project": "AC", "summary": "Potential issue"}

    result = tool._run(**args)

    assert result == "result from create_issue"
    assert tool.inner.calls == [args]
    assert calls == [("create_issue", args)]


def test_console_approver_denies_non_tty_without_input(monkeypatch):
    class NonTty:
        def isatty(self):
            return False

    monkeypatch.setattr("tools.scoped_tools.sys.stdin", NonTty())
    monkeypatch.setattr(
        builtins,
        "input",
        lambda *_: pytest.fail("input must not be called for non-tty stdin"),
    )

    assert console_approver("create_issue", {"summary": "Potential issue"}) is False


@pytest.mark.parametrize(
    ("answer", "expected"), [("approve", True), ("yes", False), ("", False)]
)
def test_console_approver_requires_exact_approval(monkeypatch, answer, expected):
    class Tty:
        def isatty(self):
            return True

    monkeypatch.setattr("tools.scoped_tools.sys.stdin", Tty())
    monkeypatch.setattr(builtins, "input", lambda *_: answer)

    assert console_approver("create_issue", {"summary": "Potential issue"}) is expected


@pytest.mark.parametrize(
    "mode", ["other", "delete_file", "set_active_branch", "read_file", "nope"]
)
def test_approved_write_tool_rejects_disallowed_modes(mode):
    with pytest.raises(ValueError):
        approved_write_tool(FakeToolkit({mode}), mode)


def _stub_integrations(monkeypatch):
    integration = ModuleType("workshop.integration")
    integration.get_llm = lambda: LLM(model="gpt-4o-mini", api_key="test")
    integration.get_jira_toolkit = lambda: FakeToolkit(JIRA_MODES)
    integration.get_github_toolkit = lambda: FakeToolkit(GITHUB_MODES)
    monkeypatch.setitem(sys.modules, "workshop.integration", integration)
    sys.modules.pop("agents.appsec_agents", None)
    sys.modules.pop("tasks.appsec_tasks", None)
    sys.modules.pop("appsec_crew", None)
    agents_module = importlib.import_module("agents.appsec_agents")
    tasks_module = importlib.import_module("tasks.appsec_tasks")
    return agents_module, tasks_module


def _agent(llm):
    return Agent(
        role="Test Agent",
        goal="Test scoped tools",
        backstory="A test agent.",
        llm=llm,
    )


def _all_tasks(tasks, agent):
    return [
        tasks.code_review(agent),
        tasks.get_ticket_to_fix(agent),
        tasks.raise_tickets(agent),
        tasks.create_branch(agent),
        tasks.fix_issues(agent),
        tasks.create_PR(agent),
        tasks.review(agent),
    ]


def test_agents_and_tasks_receive_only_scoped_tools(monkeypatch):
    agents_module, tasks_module = _stub_integrations(monkeypatch)
    agents = agents_module.AppSecAgents()
    configured_agents = [
        agents.senior_engineer(),
        agents.architect(),
        agents.quality_assurance(),
        agents.ticket_manager(),
        agents.code_manager(),
        agents.appsec_engineer(),
    ]
    all_read_modes = READ_ONLY_GITHUB_MODES | READ_ONLY_JIRA_MODES

    for agent in configured_agents:
        assert all(isinstance(tool, ReadOnlyTool) for tool in agent.tools)
        assert all(tool.mode in all_read_modes for tool in agent.tools)

    task_llm = LLM(model="gpt-4o-mini", api_key="test")
    task_agent = _agent(task_llm)
    default_tasks = tasks_module.AppSecTasks()
    default_task_list = _all_tasks(default_tasks, task_agent)
    assert all(
        not isinstance(tool, ApprovedWriteTool)
        for task in default_task_list
        for tool in task.tools
    )

    write_tasks = tasks_module.AppSecTasks(allow_writes=True, approver=lambda *_: True)
    write_task_list = _all_tasks(write_tasks, task_agent)
    review = write_tasks.review(task_agent)
    fix_issues = write_tasks.fix_issues(task_agent)
    assert {
        tool.mode for tool in review.tools if isinstance(tool, ApprovedWriteTool)
    } == {"comment_on_issue"}
    assert {
        tool.mode for tool in fix_issues.tools if isinstance(tool, ApprovedWriteTool)
    } == {"create_branch", "create_file", "update_file"}
    assert all(
        isinstance(tool, (ReadOnlyTool, ApprovedWriteTool))
        for task in write_task_list
        for tool in task.tools
    )
    assert all(
        UNTRUSTED_CONTENT_NOTICE in task.description for task in default_task_list
    )
    assert all(task.expected_output for task in default_task_list)


def test_appsec_crew_builds_without_kickoff(monkeypatch):
    _stub_integrations(monkeypatch)
    monkeypatch.setattr("crewai.Crew.kickoff", lambda self: "crew built")
    crew_module = importlib.import_module("appsec_crew")

    assert crew_module.AppSecCrew().run() == "crew built"
