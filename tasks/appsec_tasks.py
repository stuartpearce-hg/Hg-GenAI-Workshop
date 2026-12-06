from textwrap import dedent
from typing import Any

from crewai import Task

from tools.scoped_tools import (
    READ_ONLY_GITHUB_MODES,
    READ_ONLY_JIRA_MODES,
    UNTRUSTED_CONTENT_NOTICE,
    Approver,
    approved_write_tool,
    console_approver,
    read_only_tools,
)
from workshop.integration import get_github_toolkit, get_jira_toolkit


class AppSecTasks:
    def __init__(
        self, allow_writes: bool = False, approver: Approver = console_approver
    ) -> None:
        self.allow_writes = allow_writes
        self.approver = approver
        self.jira_toolkit = get_jira_toolkit()
        self.github_toolkit = get_github_toolkit()

    def _description(self, text: str) -> str:
        return dedent(text).strip() + "\n\n" + UNTRUSTED_CONTENT_NOTICE

    def _write_description(self, enabled: str, disabled: str) -> str:
        return self._description(enabled if self.allow_writes else disabled)

    def _jira_read_tools(self):
        return read_only_tools(self.jira_toolkit, READ_ONLY_JIRA_MODES)

    def _github_read_tools(self):
        return read_only_tools(self.github_toolkit, READ_ONLY_GITHUB_MODES)

    def _jira_write_tools(self, *modes: str) -> list[Any]:
        if not self.allow_writes:
            return []
        return [
            approved_write_tool(self.jira_toolkit, mode, approver=self.approver)
            for mode in modes
        ]

    def _github_write_tools(self, *modes: str) -> list[Any]:
        if not self.allow_writes:
            return []
        return [
            approved_write_tool(self.github_toolkit, mode, approver=self.approver)
            for mode in modes
        ]

    def code_review(self, agent):
        return Task(
            description=self._description(
                """
                Review the code in the repository's base branch for application
                security vulnerabilities. Describe each vulnerability and recommend
                how to fix it.
                """
            ),
            expected_output="A summary of vulnerabilities found and recommendations.",
            agent=agent,
            tools=self._github_read_tools(),
        )

    def get_ticket_to_fix(self, agent):
        return Task(
            description=self._description(
                "Search project AC for Bug issues assigned to you."
            ),
            expected_output="A summary of each ticket number and issue description.",
            agent=agent,
            tools=self._jira_read_tools(),
        )

    def raise_tickets(self, agent):
        return Task(
            description=self._write_description(
                "Create new Jira Bug issues in project AC for each vulnerability.",
                "For each vulnerability, describe a proposed Jira Bug issue for "
                "project AC instead of creating it.",
            ),
            expected_output="A summary of created issues or proposed issue details.",
            agent=agent,
            tools=self._jira_read_tools() + self._jira_write_tools("create_issue"),
        )

    def create_branch(self, agent):
        return Task(
            description=self._write_description(
                "Create a new branch to use for work on this ticket.",
                "Describe a proposed branch for this ticket instead of creating it.",
            ),
            expected_output="The branch created or a proposed branch name.",
            agent=agent,
            tools=self._github_read_tools() + self._github_write_tools("create_branch"),
        )

    def fix_issues(self, agent):
        return Task(
            description=self._write_description(
                "Review the source code and update it to resolve the described issues.",
                "Review the source code and describe proposed changes to resolve the "
                "issues instead of making them.",
            ),
            expected_output="A summary of the applied changes or proposed code changes.",
            agent=agent,
            tools=self._github_read_tools()
            + self._github_write_tools("create_branch", "create_file", "update_file"),
        )

    def create_PR(self, agent):
        return Task(
            description=self._write_description(
                "Raise a pull request for the changes developed.",
                "Describe a proposed pull request for the changes instead of creating it.",
            ),
            expected_output="The created pull request or its proposed title and summary.",
            agent=agent,
            tools=self._github_read_tools()
            + self._github_write_tools("create_pull_request"),
        )

    def review(self, agent):
        return Task(
            description=self._write_description(
                "Review open pull requests and add a comment with feedback for the "
                "developer.",
                "Review open pull requests and describe proposed feedback instead of "
                "posting a comment.",
            ),
            expected_output="A review summary and posted or proposed developer feedback.",
            agent=agent,
            tools=self._github_read_tools()
            + self._github_write_tools("comment_on_issue"),
        )
