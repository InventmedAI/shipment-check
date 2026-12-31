PYTHON ?= python
.PHONY: ai-status ai-check ai-before ai-after ai-map
ai-status ai-check ai-before ai-after:
	$(PYTHON) -I .inventmed-ai/assist.py $(patsubst ai-%,%,$@)
ai-map:
	$(PYTHON) -I .inventmed-ai/assist.py map --write
