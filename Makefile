.PHONY: dev docker-up docker-down migrate fresh logs psql seed

dev:
	docker compose up -d postgres redis
	@echo "Waiting for postgres..."
	@until docker exec taip-farm-postgres pg_isready -U taip -d taip_farm > /dev/null 2>&1; do sleep 1; printf "."; done
	@echo " ready."
	alembic upgrade head
	uvicorn app.main:app --host 0.0.0.0 --port 3001 --reload

seed:
	python -m app.seed

docker-up:
	docker compose up -d --build

docker-down:
	docker compose down

migrate:
	alembic upgrade head

fresh:
	docker compose down -v
	docker compose up -d --build

logs:
	docker compose logs -f taip-farm-api

psql:
	docker exec -it taip-farm-postgres psql -U taip -d taip_farm
