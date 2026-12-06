from crewai import Agent

from tools.scoped_tools import (
    READ_ONLY_GITHUB_MODES,
    READ_ONLY_JIRA_MODES,
    read_only_tools,
)
from workshop.integration import get_github_toolkit, get_jira_toolkit, get_llm


class AppSecAgents:
    def __init__(self) -> None:
        self.def_llm = get_llm()
        self.jira_toolkit = get_jira_toolkit()
        self.github_toolkit = get_github_toolkit()

    def _jira_read_tools(self):
        return read_only_tools(self.jira_toolkit, READ_ONLY_JIRA_MODES)

    def _github_read_tools(self):
        return read_only_tools(self.github_toolkit, READ_ONLY_GITHUB_MODES)

    def _combined_read_tools(self):
        return self._jira_read_tools() + self._github_read_tools()

    def senior_engineer(self):
        return Agent(
            role="Experienced software engineer",
            goal="Implement maintainable, scalable software using industry best practices.",
            backstory="A seasoned senior software engineer with deep SaaS expertise.",
            verbose=True,
            llm=self.def_llm,
            tools=self._combined_read_tools(),
        )

    def quality_assurance(self):
        return Agent(
            role="Test Engineer",
            goal="Design robust test plans and cases to ensure software quality.",
            backstory="Skilled in designing test plans and test cases.",
            verbose=True,
            llm=self.def_llm,
            tools=self._jira_read_tools(),
        )

    def architect(self):
        return Agent(
            role="SaaS Architect",
            goal="Ensure software is scalable, maintainable, secure, and cost effective.",
            backstory="An experienced architect with deep expertise in SaaS platforms.",
            verbose=True,
            llm=self.def_llm,
            tools=self._combined_read_tools(),
        )

    def ticket_manager(self):
        return Agent(
            role="Ticket Manager",
            goal="Ensure work is accurately tracked within Jira tickets.",
            backstory="Help the team collaborate by tracking work status in Jira.",
            verbose=True,
            llm=self.def_llm,
            tools=self._jira_read_tools(),
        )

    def code_manager(self):
        return Agent(
            role="Code Manager",
            goal="Ensure source code is managed and tracked within GitHub.",
            backstory="Keep source changes and branches controlled via pull requests.",
            verbose=True,
            llm=self.def_llm,
            tools=self._github_read_tools(),
        )

    def appsec_engineer(self):
        return Agent(
            role="Experienced software engineer",
            goal="Implement maintainable, scalable software using industry best practices.",
            backstory="A seasoned senior software engineer with deep SaaS expertise.",
            verbose=True,
            llm=self.def_llm,
        )
