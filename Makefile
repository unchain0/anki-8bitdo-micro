.PHONY: test lint format types complexity coverage e2e package clean check

UV ?= uv
TYPECHECK_PYTHON ?= /usr

test:
	$(UV) run pytest -q

lint:
	$(UV) run ruff check .
	$(UV) run ruff format --check .

format:
	$(UV) run ruff format .
	$(UV) run ruff check --fix .

types:
	$(UV) run ty check --python $(TYPECHECK_PYTHON) anki_8bitdo_micro tests

complexity:
	$(UV) run radon cc -s -n B anki_8bitdo_micro tests

coverage:
	$(UV) run coverage run -m pytest -q
	$(UV) run coverage report -m

e2e:
	python3 tests/e2e/test_e2e.py

package:
	$(UV) run python tools/build_package.py

clean:
	rm -rf dist .ruff_cache .pytest_cache
	find . -type d -name __pycache__ -prune -exec rm -rf {} +

check: lint complexity test
