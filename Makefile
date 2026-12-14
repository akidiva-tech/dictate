# Makefile for dictate

.PHONY: check lint type imports test install uninstall run doctor clean

# Run all checks
check: lint type imports test

# Lint with ruff
lint:
	ruff check src tests
	ruff format --check src tests

# Type check with mypy
type:
	mypy --strict

# Architecture rules: the core must never import platform adapters
imports:
	lint-imports

# Run tests
test:
	pytest

# Run tests with hardware (excluded by default)
test-hardware:
	pytest -m hardware tests/hardware -v

# Install package in development mode
install:
	pip install -e '.[all,dev]'

# Uninstall package
uninstall:
	pip uninstall -y dictate

# Run the daemon
run:
	python -m dictate.cli run

# Run one fake session end to end (no microphone or keyboard needed)
simulate:
	python -m dictate.cli run --simulate

# Run doctor
doctor:
	python -m dictate.cli doctor

# Clean build artifacts
clean:
	rm -rf build dist *.egg-info .pytest_cache .mypy_cache .ruff_cache
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete

# Install pre-commit hooks
pre-commit-install:
	pre-commit install

# Run pre-commit on all files
pre-commit:
	pre-commit run --all-files

# Generate lock file (if using uv)
lock:
	uv lock

# Sync dependencies from lock file
sync:
	uv sync