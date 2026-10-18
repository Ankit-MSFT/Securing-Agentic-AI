"""Attack harness: one package per agent variant.

- `baseline/`: PyRIT target, runner and the six scenarios against the vulnerable agent.
- `hardened/steps/<step>/`: the matching harness for each hardened step, built when
  that step's control is measured. Shared helpers (`bank_state`) live here.
"""
