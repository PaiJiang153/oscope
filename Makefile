PYTHON ?= python3
.PHONY: run doctor top lint test check bench
run:
	$(PYTHON) -m oscope run
doctor:
	$(PYTHON) -m oscope doctor
top:
	$(PYTHON) -m oscope top
lint:
	$(PYTHON) -m compileall -q oscope scripts
test:
	$(PYTHON) -m pytest -q
check: lint test
bench:
	$(PYTHON) -m scripts.bench_overhead
	$(PYTHON) -m scripts.bench_detectors
