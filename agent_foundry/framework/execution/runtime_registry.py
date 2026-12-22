from agent_foundry.framework.interfaces.runtime import Runtime


class RuntimeRegistry:
    def __init__(self) -> None:
        self._runtimes: dict[str, Runtime] = {}

    def register(self, name: str, runtime: Runtime) -> None:
        if name in self._runtimes:
            raise ValueError(f"Runtime 已登记：{name}")
        self._runtimes[name] = runtime

    def protocols(self) -> dict[str, tuple[str, ...]]:
        return {
            name: tuple(sorted(runtime.capabilities.protocols))
            for name, runtime in self._runtimes.items()
        }

    def close(self) -> None:
        for runtime in self._runtimes.values():
            runtime.close()

    def resolve(self, name: str) -> Runtime:
        try:
            return self._runtimes[name]
        except KeyError:
            raise KeyError(f"未知 Runtime：{name}") from None

    def for_protocol(self, protocol: str) -> Runtime:
        for runtime in self._runtimes.values():
            if protocol in runtime.capabilities.protocols:
                return runtime
        raise LookupError("模型协议没有可用引擎")
