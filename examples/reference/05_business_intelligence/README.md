# Business Intelligence

Validation mode: `deterministic`. Synthetic inputs are generated in a disposable workspace and output is checked byte-for-byte against independent expected values. Run from the checkout:

```sh
python examples/reference/runner.py --case 05_business_intelligence
```

Mock provider and offline classifier cases are not evidence of real LLM compatibility.
