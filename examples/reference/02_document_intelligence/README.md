# Document Intelligence

Validation mode: `offline_classifier`. Synthetic inputs are generated in a disposable workspace and output is checked byte-for-byte against independent expected values. Run from the checkout:

```sh
python examples/reference/runner.py --case 02_document_intelligence
```

Mock provider and offline classifier cases are not evidence of real LLM compatibility.
