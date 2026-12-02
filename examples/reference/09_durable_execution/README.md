# Durable Execution

Validation mode: `recovery`. Synthetic inputs are generated in a disposable workspace and output is checked byte-for-byte against independent expected values. Run from the checkout:

```sh
python examples/reference/runner.py --case 09_durable_execution
```

Mock provider and offline classifier cases are not evidence of real LLM compatibility.
