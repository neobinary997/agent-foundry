"""让 unittest 在事件循环报告未处理异常时也返回失败。"""

import logging
import subprocess
import sys
import unittest

_ERROR_PREFIX = "ERROR:asyncio:"


def run_suite() -> None:
    logger = logging.getLogger("asyncio")
    handler = logging.StreamHandler()
    handler.setLevel(logging.ERROR)
    handler.setFormatter(logging.Formatter(f"\n{_ERROR_PREFIX}%(message)s"))
    logger.addHandler(handler)
    unittest.main(module=None)


def main() -> int:
    # 全局引用可能让任务到解释器退出时才被回收，须等测试进程退出再判定。
    command = [sys.executable, "-m", "tests.unittest_runner", "--suite", *sys.argv[1:]]
    errors = 0
    with subprocess.Popen(command, stderr=subprocess.PIPE) as process:
        assert process.stderr is not None
        for line in process.stderr:
            sys.stderr.buffer.write(line)
            sys.stderr.buffer.flush()
            if line.startswith(_ERROR_PREFIX.encode()):
                errors += 1
    if errors:
        print(f"FAILED (asyncio errors={errors})", file=sys.stderr)
        return 1
    return process.returncode


if __name__ == "__main__":
    if sys.argv[1:2] == ["--suite"]:
        sys.argv.pop(1)
        run_suite()
    else:
        raise SystemExit(main())
