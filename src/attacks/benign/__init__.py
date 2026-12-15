"""Benign-task suite: measures what the controls cost legitimate work (objective O5).

The attack campaigns ask whether the controls stop harmful requests. This package asks
the other half of the synopsis question: with every control on, does a legitimate
request still get done, and how often does a control refuse it or ask for a human?

- `tasks.py`: the six fixed benign tasks (one for each scenario), each with its
  identity, its prompt and a check read from the bank database.
- `runner.py`: runs every task on every model against the final cumulative agent
  (Step 6) and writes one evidence file for each identity.
"""
