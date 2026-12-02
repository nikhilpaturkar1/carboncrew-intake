from crewai import Agent, Crew, Process, Task
from crewai.agents.agent_builder.base_agent import BaseAgent
from crewai.project import CrewBase, agent, crew, task

from my_first_flow.converters import RepairingConverter
from my_first_flow.llms import build_llm
from my_first_flow.rules import intake_guardrail
from my_first_flow.schemas import IntakeOutput


@CrewBase
class IntakeCrew:
    """Single-agent crew: interview answers -> IntakeOutput."""

    agents: list[BaseAgent]
    tasks: list[Task]

    agents_config = "config/agents.yaml"
    tasks_config = "config/tasks.yaml"

    @agent
    def intake_coordinator(self) -> Agent:
        return Agent(
            config=self.agents_config["intake_coordinator"],  # type: ignore[index]
            llm=build_llm("INTAKE_MODEL"),
            allow_delegation=False,
            max_iter=5,
            max_execution_time=300,
            verbose=True,
        )

    @task
    def intake_task(self) -> Task:
        return Task(
            config=self.tasks_config["intake_task"],  # type: ignore[index]
            output_pydantic=IntakeOutput,
            converter_cls=RepairingConverter,
            guardrail=intake_guardrail,
            guardrail_max_retries=2,
        )

    @crew
    def crew(self) -> Crew:
        return Crew(
            agents=self.agents,
            tasks=self.tasks,
            process=Process.sequential,
            verbose=True,
        )
