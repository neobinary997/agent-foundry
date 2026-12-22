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
