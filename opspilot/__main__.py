import argparse
import sys

from opspilot import Agent, AgentError
from opspilot.codex import CodexAgent


def main(agent: Agent) -> int:
    parser = argparse.ArgumentParser(description="从标准输入读取脱敏证据并交给 Agent 初诊")
    parser.add_argument("question", help="故障问题")
    question = parser.parse_args().question.strip()
    if not question:
        parser.error("问题不能为空")
    evidence = sys.stdin.read().strip()
    if not evidence:
        parser.error("请通过标准输入提供脱敏证据")
    try:
        print(agent.investigate(question, evidence))
    except AgentError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(CodexAgent()))
