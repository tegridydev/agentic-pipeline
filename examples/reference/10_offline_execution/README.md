# Offline Execution

Validation mode: `python_network_guard`. Synthetic inputs are generated in a disposable workspace and output is checked byte-for-byte against independent expected values. Run from the checkout:

```sh
python examples/reference/runner.py --case 10_offline_execution
```

Mock provider and offline classifier cases are not evidence of real LLM compatibility.
