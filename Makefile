RUN = uv run --locked --offline --no-env-file

.PHONY: check format-check lint typecheck test unit contracts integration openapi api

check: format-check lint typecheck test

openapi:
	$(RUN) python -m agent_foundry.channels.http.openapi

api: openapi
	cd frontend && $(if $(shell command -v bun),bun run,node --run) api

format-check:
	$(RUN) ruff format --check agent_foundry tests

lint:
	$(RUN) ruff check agent_foundry tests

typecheck:
	$(RUN) mypy --strict

test:
	$(RUN) python -m tests.unittest_runner discover -v -s tests -t .

unit contracts integration:
	$(RUN) python -m tests.unittest_runner discover -v -s tests/$@ -t .

# 本地联调，前后端只监听回环地址。进程和日志放在已忽略的 .lab/。
.PHONY: start stop restart status

BACKEND = -m agent_foundry --storage sqlite --sqlite-path .lab/development.sqlite \
	--require-persistent-audit --web --port 8765 --dev-login --retain-messages --retain-native-history
FRONTEND = node_modules/.bin/rsbuild dev --port 3000

# 除 PID 外还核对本仓库的绝对路径和启动参数，避免误停复用了 PID 的进程。
define dev_processes
set -eu; \
running() { \
	test -s ".lab/$$1.pid" && read -r pid < ".lab/$$1.pid" || return 1; \
	case "$$pid" in ''|0*|*[!0-9]*) return 1;; esac; \
	cmd=$$(ps -ww -p "$$pid" -o args=) || return 1; \
	case "$$1:$$cmd" in \
		backend:"$$PWD/.venv/bin/python"*' $(BACKEND)') return 0;; \
		frontend:node" $$PWD/frontend/$(FRONTEND)"*) return 0;; \
		*) return 1;; \
	esac; \
}; \
stop_service() { \
	running "$$1" || return 0; \
	kill -TERM "$$pid"; \
	for i in $$(seq 1 50); do \
		running "$$1" || return 0; \
		sleep 0.2; \
	done; \
	echo "$$1 未能正常退出" >&2; exit 1; \
}
endef

start:
	@$(dev_processes); \
	umask 077; mkdir -p .lab; \
	check_port() { \
		$(RUN) python -c 'import socket,sys; sys.exit(socket.socket().connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0)' "$$1" || \
			{ echo "端口 $$1 不可用，未停止其他进程" >&2; exit 1; }; \
	}; \
	ready() { \
		for i in $$(seq 1 60); do \
			sleep 0.25; \
			running "$$1" || break; \
			if curl --noproxy '*' -fs --max-time 1 "http://127.0.0.1:$$2/api/session" >/dev/null; then return 0; fi; \
		done; \
		echo "$$1 启动失败，请查看 .lab/$$1.log" >&2; return 1; \
	}; \
	running backend || check_port 8765; \
	if ! running frontend; then \
		check_port 3000; \
		(cd frontend && unset AGENT_FOUNDRY_CHANNEL_KEY && $(if $(shell command -v bun),bun run,node --run) api); \
	fi; \
	started=""; trap 'for service in $$started; do stop_service "$$service"; done' EXIT; \
	if ! running backend; then \
		$(RUN) python -c 'import os; from agent_foundry.__main__ import channel_key; channel_key(os.getenv("AGENT_FOUNDRY_CHANNEL_KEY")) or print("提示：AGENT_FOUNDRY_CHANNEL_KEY 缺失或无效，渠道凭据不可用。")'; \
		$(RUN) sh -c 'nohup "$$VIRTUAL_ENV/bin/python" $(BACKEND) </dev/null >>.lab/backend.log 2>&1 & echo $$! >.lab/backend.pid'; \
		started=backend; \
	fi; \
	ready backend 8765; \
	if ! running frontend; then \
		(cd frontend; unset AGENT_FOUNDRY_CHANNEL_KEY; \
			export CHOKIDAR_USEPOLLING=true CHOKIDAR_INTERVAL=1000 WATCHPACK_POLLING=1000; \
			nohup node "$$PWD"/$(FRONTEND) --strict-port --no-env </dev/null >>../.lab/frontend.log 2>&1 & echo $$! >../.lab/frontend.pid); \
		started="frontend $$started"; \
	fi; \
	ready frontend 3000; trap - EXIT
	@$(MAKE) --no-print-directory status

stop:
	@$(dev_processes); stop_service frontend; stop_service backend
	@echo '开发服务已停止'

restart:
	@$(MAKE) --no-print-directory stop
	@$(MAKE) --no-print-directory start

status:
	@$(dev_processes); \
	for service in backend frontend; do \
		if running "$$service"; then \
			case "$$service" in backend) port=8765;; frontend) port=3000;; esac; \
			echo "$$service  http://127.0.0.1:$$port/  PID $$pid"; \
		else echo "$$service  未运行"; fi; \
	done
