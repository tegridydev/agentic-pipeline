# Model Evaluation

Validation mode: `offline_classifier`. Synthetic inputs are generated in a disposable workspace and output is checked byte-for-byte against independent expected values. Run from the checkout:

```sh
python examples/reference/runner.py --case 06_model_evaluation
```

Mock provider and offline classifier cases are not evidence of real LLM compatibility.
