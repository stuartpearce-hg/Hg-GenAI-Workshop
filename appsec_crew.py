import argparse

from crewai import Crew

from agents.appsec_agents import AppSecAgents
from tasks.appsec_tasks import AppSecTasks


class AppSecCrew:
    def __init__(self, allow_writes: bool = False) -> None:
        self.allow_writes = allow_writes

    def run(self):
        agents = AppSecAgents()
        tasks = AppSecTasks(allow_writes=self.allow_writes)

        architect_agent = agents.architect()
        senior_engineer_agent = agents.senior_engineer()
        quality_agent = agents.quality_assurance()
        appsec_engineer = agents.appsec_engineer()

        # code_review_task = tasks.code_review(appsec_engineer)
        assign_ticket_task = tasks.get_ticket_to_fix(senior_engineer_agent)
        # tickets_task = tasks.raise_tickets(senior_engineer_agent)
        # create_branch_task = tasks.create_branch(appsec_engineer)
        fix_issues_task = tasks.fix_issues(appsec_engineer)
        # create_pr_task = tasks.create_PR(appsec_engineer)
        review_task = tasks.review(architect_agent)

        crew = Crew(
            agents=[architect_agent, senior_engineer_agent, quality_agent],
            tasks=[assign_ticket_task, fix_issues_task, review_task],
            verbose=True,
        )

        result = crew.kickoff()
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--allow-writes",
        action="store_true",
        help="Enable write tools; each write still requires per-call interactive approval.",
    )
    args = parser.parse_args()

    print("## Welcome to GenAI Software AppSec Crew")
    print("-------------------------------")

    appsec_crew = AppSecCrew(allow_writes=args.allow_writes)
    result = appsec_crew.run()
    print("\n\n########################")
    print("## Here is the Report")
    print("########################\n")
    print(result)
