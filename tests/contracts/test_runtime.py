from agent_foundry.framework.interfaces.runtime import Runtime
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPlan
from tests.contracts import runtime_contract


class SimulatedRuntimeContract(runtime_contract.RuntimeContract):
    def create_runtime(self, *, failing: bool = False) -> Runtime:
        if failing:
            return SimulatedRuntime(SimulationPlan(chunks=("合成",), failure="模拟执行失败"))
        return SimulatedRuntime(SimulationPlan(chunks=("合成", "报告"), reply="合成报告"))
