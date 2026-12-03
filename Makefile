PYTHON ?= python3
.PHONY: doctor top lint test check
doctor:
	$(PYTHON) -m oscope doctor
top:
	$(PYTHON) -m oscope top
lint:
	$(PYTHON) -m compileall -q oscope
test:
	$(PYTHON) -m unittest discover -s tests -v
check: lint test
