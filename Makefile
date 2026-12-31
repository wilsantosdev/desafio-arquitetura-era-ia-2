.PHONY: up up-dev down eval gate unit-test

up:
	cp -n .env.example .env || true
	docker compose down -v
	docker compose up -d --build --wait

up-dev:
	cp -n .env.example .env || true
	APP_ENV=development docker compose up -d --build --wait

down:
	docker compose down -v

eval:
	python3 evals/suite.py

gate:
	python3 evals/gate.py

unit-test:
	PYTHONPATH=app python3 -m unittest discover -s app/tests -v
	python3 -m unittest discover -s evals -p "test_*.py" -v
