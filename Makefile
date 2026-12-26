# One entry point for both workflows. Run `make help` for the list of targets.
SHELL := /bin/bash
UV := uv run --project backend
COMPOSE := docker compose

.DEFAULT_GOAL := help
.PHONY: help setup env migrate dev livekit api agent analytics web user org seed-agent demo-inventory phone phone-off secret-key test test-unit lint format typecheck openapi docker-up docker-dev docker-down docker-user docker-org docker-seed-agent

help: ## Show this help
	@grep -hE '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

# --- Local workflow (no Docker) ---------------------------------------------------------------

setup: env ## Install backend + frontend dependencies and the pinned LiveKit server
	uv sync --project backend
	npm --prefix frontend ci
	scripts/install-livekit.sh

env: ## Create .env from .env.example if it does not exist
	@test -f .env || (cp .env.example .env && echo "Created .env: fill in your provider API keys")

migrate: ## Apply database migrations
	$(UV) voice-platform migrate

dev: ## Run everything locally (LiveKit, API, agent, analytics, web) in one terminal
	$(UV) honcho -f Procfile.dev -e /dev/null start

livekit: ## Run only the LiveKit server
	scripts/with-env.sh scripts/run-livekit.sh
api: ## Run only the API (auto-reload)
	$(UV) voice-platform api --reload
agent: ## Run only the agent worker (auto-reload)
	$(UV) voice-platform agent dev
analytics: ## Run only the analytics worker
	$(UV) voice-platform analytics
web: ## Run only the web app
	scripts/with-env.sh scripts/run-web.sh

user: ## Create a platform admin: make user EMAIL=you@example.com
	$(UV) voice-platform create-user --platform-admin --email $(EMAIL)

org: ## Create an organization: make org NAME="Acme" SLUG=acme OWNER=you@example.com
	$(UV) voice-platform create-org --name "$(NAME)" --slug $(SLUG) --owner $(OWNER)

seed-agent: ## Create an organization's first agent from .env: make seed-agent ORG=acme NAME="Support agent"
	$(UV) voice-platform create-agent --org $(ORG) --name "$(NAME)"

# --- Quality ------------------------------------------------------------------------------------

test: ## Run all tests (backend integration tests need TEST_DATABASE_URL)
	cd backend && uv run pytest
	npm --prefix frontend test

lint: ## Lint and type-check everything
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy
	npm --prefix frontend run lint
	npm --prefix frontend run typecheck

format: ## Auto-format the backend
	cd backend && uv run ruff format . && uv run ruff check --fix .

demo-inventory: ## Demo store, its tools and an inventory agent: make demo-inventory ORG=default [MODELS_FROM="Default agent"]
	$(UV) voice-platform demo-inventory --org $(ORG) $(if $(MODELS_FROM),--models-from "$(MODELS_FROM)")

phone: ## Serve the local stack to your own devices over Tailscale (HTTPS); prints the .env lines
	scripts/with-env.sh scripts/phone-serve.sh

phone-off: ## Stop serving the local stack over Tailscale
	scripts/phone-serve.sh off

secret-key: ## Print a new key for SECRET_ENCRYPTION_KEY
	$(UV) voice-platform secret-key

openapi: ## Regenerate the API schema and the frontend's typed client
	$(UV) voice-platform openapi -o frontend/src/lib/api/openapi.json
	npm --prefix frontend run gen:api

# --- Docker workflow ----------------------------------------------------------------------------

docker-up: env ## Build and run the full stack in Docker
	$(COMPOSE) up --build -d
	@echo "Web: http://localhost:3000   API docs: http://localhost:8000/api/docs"
docker-dev: env ## Docker with hot reload (source mounted into the containers)
	$(COMPOSE) -f docker-compose.yml -f docker-compose.dev.yml up --build
docker-down: ## Stop the Docker stack
	$(COMPOSE) down
docker-user: ## Create a platform admin in Docker: make docker-user EMAIL=you@example.com
	$(COMPOSE) run --rm api create-user --platform-admin --email $(EMAIL)

docker-org: ## Create an organization in Docker: make docker-org NAME="Acme" SLUG=acme OWNER=you@example.com
	$(COMPOSE) run --rm api create-org --name "$(NAME)" --slug $(SLUG) --owner $(OWNER)

docker-seed-agent: ## Create an organization's first agent in Docker: make docker-seed-agent ORG=acme NAME="Support agent"
	$(COMPOSE) run --rm api create-agent --org $(ORG) --name "$(NAME)"
