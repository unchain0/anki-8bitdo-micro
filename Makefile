.PHONY: test lint format package clean

test:
	python3 -m unittest discover -s tests -p 'test_*.py' -v

lint:
	ruff check --select E,F,I --ignore E501 anki_8bitdo_micro tests
	ruff format --check anki_8bitdo_micro tests

format:
	ruff format anki_8bitdo_micro tests

package:
	./package.sh

clean:
	rm -rf dist .ruff_cache .pytest_cache
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
