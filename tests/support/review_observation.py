"""Observe host proof assertions separately from the actual SDK review view."""
from contextlib import contextmanager
from unittest.mock import patch


@contextmanager
def observe_review(client):
    observer = getattr(client, 'observe_host_review', None)
    if observer is None:
        yield
        return
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.publication import audit
    evaluate = PublicationService._evaluate_review
    failed = audit._failed
    client.review_failures = []

    def observe(service, request):
        try:
            observer(request)
        except Exception:
            import traceback
            traceback.print_exc()
            raise
        return evaluate(service, request)

    def failure(fallback, error, path):
        import traceback
        client.review_failures.append(''.join(traceback.format_exception(error)))
        return failed(fallback, error, path)

    with patch.object(PublicationService, '_evaluate_review', observe), patch.object(audit, '_failed', failure):
        yield
