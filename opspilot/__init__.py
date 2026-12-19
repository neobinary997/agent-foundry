from typing import Protocol


class AgentError(Exception):
    """The investigation could not produce a report."""


class Agent(Protocol):
    def investigate(self, question: str, evidence: str) -> str: ...
