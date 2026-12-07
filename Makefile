.PHONY: evaluate evaluate-fast backend-test frontend-test e2e

evaluate:
	backend/.venv/bin/python tools/evaluation/run_judge.py

evaluate-fast:
	backend/.venv/bin/python tools/evaluation/run_judge.py --fast

backend-test:
	cd backend && .venv/bin/ruff check app tests && .venv/bin/mypy app && .venv/bin/pytest -q

frontend-test:
	cd frontend && npm run check:tokens && npm run format:check && npm run lint && npm run build && CI=1 npm test

e2e:
	cd frontend && CI=1 npx playwright test
