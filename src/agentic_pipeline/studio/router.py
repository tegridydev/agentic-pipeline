"""Explicit route registry; HTTP authentication remains in the transport."""
from ..contracts import ConfigError
from .routes import automations, executions, memory, models, storage, system, workflows

GET_ROUTES = {
    '/nodes': system.get_nodes,
    '/status': system.get_status,
    '/health': system.get_health,
    '/health/check': system.get_health_check,
    '/preferences': system.get_preferences,
    '/draft': workflows.get_draft,
    '/workflows': workflows.get_workflows,
    '/workflow-files': workflows.get_workflow_files,
    '/storage': storage.get_storage,
    '/managed-ai/status': models.get_managed_ai_status,
    '/local-ai': models.get_local_ai,
    '/models': models.get_models,
}

POST_ROUTES = {
    '/local-ai/probe': models.post_local_ai_probe,
    '/local-ai/llama-health': models.post_local_ai_llama_health,
    '/local-ai/connect': models.post_local_ai_connect,
    '/local-ai/test': models.post_local_ai_test,
    '/local-ai/lm-inventory': models.post_local_ai_lm_inventory,
    '/local-ai/lm-load': models.post_local_ai_lm_load,
    '/models/discover-local': models.post_models_discover_local,
    '/models/configure-local': models.post_models_configure_local,
    '/plan': workflows.post_plan,
    '/generate': workflows.post_generate,
    '/workflow-files/open': workflows.post_workflow_files_open,
    '/definitions/import': workflows.post_definitions_import,
    '/preferences': system.post_preferences,
    '/draft': workflows.post_draft,
    '/workflows': workflows.post_workflows,
    '/run': executions.post_run,
    '/resume': executions.post_resume,
    '/worker': executions.post_worker,
    '/storage': storage.post_storage,
    '/models': models.post_models,
    '/import': storage.post_import,
}

def dispatch(service, method, path, data):
    if service.closing.is_set():
        raise ConfigError('Studio is closing; reopen it to continue')
    if method == 'GET':
        handler = GET_ROUTES.get(path)
        if handler is not None:
            return handler(service, data)
        if path.startswith('/workflows/'):
            return workflows.get_saved(service, method, path, data)
    if method == 'POST':
        if path.startswith('/managed-ai/'):
            return models.manage(service, method, path, data)
        if service.managed.status()['busy'] and (path.startswith(('/local-ai/', '/models')) or path == '/generate'):
            raise ConfigError('Wait for local AI setup to finish')
        handler = POST_ROUTES.get(path)
        if handler is not None:
            return handler(service, data)
    if path.startswith('/automations'):
        return automations.request(service, method, path, data)
    if (method == 'GET' and (path in ('/runs', '/artifacts') or path.startswith(('/runs/', '/artifacts/')))) or (method == 'POST' and path in ('/storage/backup', '/control')):
        return storage.history(service, method, path, data)
    return memory.engine_request(service, method, path, data)
