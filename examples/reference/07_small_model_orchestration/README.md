# Small Model Orchestration

Validation mode: `mock_provider`. Synthetic inputs are generated in a disposable workspace and output is checked byte-for-byte against independent expected values. Run from the checkout:

```sh
python examples/reference/runner.py --case 07_small_model_orchestration
```

Mock provider and offline classifier cases are not evidence of real LLM compatibility.
