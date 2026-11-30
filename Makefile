PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)

.PHONY: test-gate serve
test-gate:
	$(PYTHON) -m pytest tests/ -q --no-cov
	cd mobile && npm run typecheck

serve:
	$(PYTHON) -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log --ws-max-size 524288
