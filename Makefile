.PHONY: help install test lint format check deploy destroy

# The code reads Textract and S3 in Tokyo (src/receipt_kakeibo/receipt_images.py)
REGION := ap-northeast-1
STACK ?= ReceiptKakeibo
# The Claude Code MCP registration (user scope) that points at the ReceiptKakeibo gateway
MCP_NAME := kakeibo-aws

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

deploy: ## AWS にスタックをデプロイする（STACK=HelloGateway で別のスタック）
	@aws sts get-caller-identity > /dev/null 2>&1 || (echo "AWS credentials are missing or expired. Run: aws sso login" && exit 1)
	cd infra && AWS_REGION=$(REGION) npx cdk deploy $(STACK)
	@if [ "$(STACK)" = "ReceiptKakeibo" ]; then scripts/update-mcp-config.sh; fi
	@echo
	@echo "Next: create a user to sign in with (run again to reset the password)"
	@echo "  EMAIL=<メールアドレス> STACK=$(STACK) scripts/create-test-user.sh"

destroy: ## AWS のスタックを削除する（確認が出る）。消えたら MCP の登録も消す
	cd infra && AWS_REGION=$(REGION) npx cdk destroy $(STACK)
	@# Answering "n" to the prompt keeps the stack, so check that it is really gone
	@if aws cloudformation describe-stacks --stack-name $(STACK) --region $(REGION) > /dev/null 2>&1; then \
		echo "$(STACK) still exists; kept the MCP registration"; \
	elif [ "$(STACK)" = "ReceiptKakeibo" ]; then \
		claude mcp remove $(MCP_NAME) -s user || echo "No MCP registration named $(MCP_NAME)"; \
	fi
