PYTHON ?= python
export PYTHONPATH := packages

bootstrap:
	$(PYTHON) -m pip install -r requirements.txt

start:
	$(PYTHON) manage.py migrate
	$(PYTHON) manage.py runserver 8000

demo: export INVENTMED_FIXTURES=1
demo:
	$(PYTHON) manage.py migrate && $(PYTHON) manage.py runserver 8000

test:
	$(PYTHON) manage.py test tests

check:
	$(PYTHON) manage.py check
	$(PYTHON) manage.py test tests
	$(PYTHON) scripts/check_rules_version.py

smoke:
	$(PYTHON) scripts/smoke.py

deploy:
	@echo "Training copy: request a release draft from the operator."
	@exit 1
