"""Stable, non-sensitive diagnostics for execution events.

Never reflect exception messages: input records, credentials and provider bodies
may be embedded in them. The existing journal error type remains compatible.
"""
from .contracts import BudgetError, ConfigError, Denied, PipelineError, TransientError


def error_detail(exc: BaseException) -> dict:
    rules = (
        (TimeoutError, 'EXECUTION_TIMEOUT', 'execution', False, 'Operation timed out.', 'Review the node and workflow time limits.'),
        (Denied, 'PERMISSION_DENIED', 'permissions', False, 'Operation denied by policy.', 'Review explicitly granted permissions and resource scope.'),
        (BudgetError, 'BUDGET_EXCEEDED', 'execution', False, 'A resource limit was exceeded.', 'Review configured record, byte, request and token limits.'),
        (ConfigError, 'CONFIG_INVALID', 'configuration', False, 'Configuration failed validation.', 'Validate the workflow and provider settings.'),
        (TransientError, 'TRANSIENT_FAILURE', 'network', True, 'A temporary operation failed.', 'Review connectivity and retry policy; never blindly replay side effects.'),
        (OSError, 'IO_FAILURE', 'storage', False, 'A file or operating system operation failed.', 'Check workspace permissions, free disk space and file availability.'),
        (PipelineError, 'PIPELINE_FAILURE', 'execution', False, 'The operation failed an execution check.', 'Inspect the failing node and its input and output contracts.'),
    )
    for kind, code, category, retryable, message, suggestion in rules:
        if isinstance(exc, kind): break
    else:
        code, category, retryable, message, suggestion = ('UNEXPECTED_FAILURE', 'execution', False, 'Unexpected execution failure.', 'Inspect the node configuration and reproduce with synthetic data.')
    safe_messages = {'Invalid JSONL record', 'Malformed row', 'Missing or duplicate headers', 'Invalid CSV header or field exceeds limit', 'Invalid CSV record or field exceeds limit', 'JSON contains an isolated Unicode surrogate', 'Join produced no matches', 'Unsafe or non-portable path characters (including colon and backslash)'}
    if type(exc) in (PipelineError, ConfigError, Denied) and str(exc) in safe_messages:
        message = str(exc)
    return {'schema_version': 1, 'error': type(exc).__name__, 'code': code,
            'category': category, 'severity': 'error', 'retryable': retryable,
            'message': message, 'suggestion': suggestion}
