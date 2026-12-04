PY ?= python3

.PHONY: test judge demo eval bench queries screenshots

test:
	$(PY) -m pytest -q

# What a judge does: a fresh virtual environment, install, the demo, the shipped store.
judge:
	sh scripts/judge.sh

demo:
	clearance demo

eval:
	$(PY) eval/run_e1.py

bench:
	$(PY) eval/bench.py --synthetic 20000

# Rebuild the shipped session and its documented query output.
queries:
	clearance demo --headless --export demo/session.rl --seed demo/session.cypher
	$(PY) demo/make_queries.py
