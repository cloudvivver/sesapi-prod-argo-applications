"""Transport injected for testing; no real Kubernetes client is provided."""
from gate import stop_request

def interrupt(transport, name, uid, round_id):
    namespace = 'saude-homolog'
    job = transport.get_job(namespace, name)
    body = stop_request(job, name, uid, round_id)
    return transport.delete_job(namespace, name, body)
