# Dev3 code review agent — make eval / make reindex / make demo (brief §5.1)
# Without make on Windows, use .\make.bat with the same targets (see CLAUDE.md)

PY ?= .venv/Scripts/python.exe

.PHONY: eval eval-one eval-failed reindex demo webhook test

eval:
	$(PY) -m eval.harness

eval-one:           # make eval-one PR=pr_003
	$(PY) -m eval.harness --only $(PR)

eval-failed:        # only the cases that failed last time (brief §9.2)
	$(PY) -m eval.harness --failed

reindex:            # corpus → Chroma hot swap (one command)
	$(PY) -m src.ingestion

demo:
	$(PY) -m streamlit run app/streamlit_app.py

webhook:
	$(PY) -m src.adapters.webhook_adapter

test:
	$(PY) -m pytest tests/ -q
