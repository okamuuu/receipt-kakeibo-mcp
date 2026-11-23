.PHONY: help install test lint format check

help: ## コマンドの一覧を表示する
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-10s %s\n", $$1, $$2}'

install: ## 依存をインストールする
	uv sync

test: ## テストを実行する
	uv run pytest

lint: ## Lint、書式、型のチェックを行う
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

format: ## 書式を整え、自動修正できる指摘を直す
	uv run ruff format .
	uv run ruff check --fix .

check: lint test ## CI と同じチェックをまとめて行う
