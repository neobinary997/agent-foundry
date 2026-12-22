RUN = uv run --locked --offline --no-env-file

.PHONY: check format-check lint typecheck test unit contracts integration

check: format-check lint typecheck test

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
