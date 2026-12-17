"""Recusa a execucao experimental enquanto a imagem ou o script nao estiverem aprovados."""

import hashlib
import re
import json

APPROVED_IMAGES = frozenset()
# Exact (round, image, mode, path, rate, duration, warmup) approvals only.
APPROVED_LOAD = frozenset()
PINNED_TEMPLATE = "c22051757501f1783fc7b4fcc5640c4d2982cb07f7533e01c1348fae79bfbe1b"


def measured_rates(requests, iterations, start_ms, end_ms):
    """Only externally observed monotonic phase boundaries, never total runtime."""
    if (any(type(v) is not int or v < 0 for v in (requests, iterations, start_ms, end_ms))
            or end_ms <= start_ms):
        raise ValueError("invalid measure window")
    seconds = (end_ms - start_ms) / 1000
    return requests / seconds, iterations / seconds


AUTHORIZED = "http://puma-bench.saude-homolog.svc:3000/"
PLACEHOLDER_DIGEST = "0" * 64


def execution_blockers(job, script_text, env):
    reasons = []
    image = job["spec"]["template"]["spec"]["containers"][0]["image"]
    annotations = job["metadata"]["annotations"]
    if image not in APPROVED_IMAGES or "PENDING_APPROVAL" in image:
        reasons.append("imagem")
    digest = image.split("@sha256:")[-1]
    if not re.fullmatch(r"[^\s@]+@sha256:[0-9a-f]{64}", image):
        reasons.append("imagem-format")
    if digest == PLACEHOLDER_DIGEST or not re.fullmatch(r"[0-9a-f]{64}", digest):
        reasons.append("digest")
    if annotations.get("cuidarp.image-approved") != "true":
        reasons.append("aprovacao")
    actual = "sha256:" + hashlib.sha256(script_text.encode()).hexdigest()
    if annotations.get("cuidarp.k6-script-sha256") != actual:
        reasons.append("hash")
    urls = set(re.findall(r"https?://[^\"'\s]+", script_text))
    if urls != {AUTHORIZED}:
        reasons.append("destino")
    if "K6_RATE" in env:
        try:
            rate = float(env["K6_RATE"])
            if not 0 < rate < float("inf") or not rate.is_integer():
                reasons.append("taxa")
        except (ValueError, TypeError):
            reasons.append("taxa")
    mode = env.get("K6_MODE")
    if mode not in ("smoke", "calibration", "benchmark"):
        reasons.append("modo")
    if mode in ("calibration", "benchmark") and not env.get("K6_RATE"):
        reasons.append("taxa")
    if env.get("K6_PATH", "health") not in ("health", "login"):
        reasons.append("caminho")
    return reasons


def prepare_bundle(job, script_text, env, round_id):
    """Prepare only; caller still needs operational authorization. Never contacts Kubernetes."""
    import copy
    reasons = execution_blockers(job, script_text, env)
    allowed_environment = {'K6_MODE', 'K6_PATH', 'K6_RATE', 'BENCH_DURATION', 'K6_WARMUP'}
    if not set(env).issubset(allowed_environment) or any(not isinstance(v, str) for v in env.values()):
        reasons.append('environment')
    if job.get('apiVersion') != 'batch/v1' or job.get('kind') != 'Job':
        reasons.append('job-kind')
    pod_spec = job['spec']['template']['spec']
    containers = pod_spec.get('containers', [])
    if (len(containers) != 1 or pod_spec.get('initContainers') or
        containers[0].get('command') or
        containers[0].get('args') != ['run', '--address', '', '/scripts/bench.js']):
        reasons.append('exec-command')
    if any(v.get('name') == 'script' for v in pod_spec.get('volumes', [])) or any(
        v.get('name') == 'script' or v.get('mountPath', '').startswith('/scripts')
        for c in containers for v in c.get('volumeMounts', [])
    ):
        reasons.append('script-mount')
    if (pod_spec.get('hostNetwork') is not False or pod_spec.get('hostPID') is not False or
        pod_spec.get('hostIPC') is not False or pod_spec.get('automountServiceAccountToken') is not False or
        pod_spec.get('restartPolicy') != 'Never' or job['spec'].get('backoffLimit') != 0 or
        job['spec'].get('parallelism') != 1 or job['spec'].get('completions') != 1):
        reasons.append('job-isolation')
    if job['metadata'].get('namespace') != 'saude-homolog':
        reasons.append('namespace')
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,40}', round_id):
        reasons.append('round')
    if round_id.endswith('-'):
        reasons.append('round')
    template = copy.deepcopy(job)
    image = template['spec']['template']['spec']['containers'][0]['image']
    template['spec']['template']['spec']['containers'][0]['image'] = ''
    if hashlib.sha256(json.dumps(template, sort_keys=True).encode()).hexdigest() != PINNED_TEMPLATE:
        reasons.append('template')
    mode = env.get('K6_MODE')
    if mode == 'smoke':
        if set(env) - {'K6_MODE', 'K6_PATH'}:
            reasons.append('smoke-env')
    elif 'environment' not in reasons:
        rate = env.get('K6_RATE', '')
        duration = env.get('BENCH_DURATION', '60s' if mode == 'benchmark' else '30s')
        warmup = env.get('K6_WARMUP', '30s' if mode == 'benchmark' else '0s')
        if ((round_id, image, mode, env.get('K6_PATH', 'health'), rate, duration, warmup)
                not in APPROVED_LOAD):
            reasons.append('load-approval')
        if (not re.fullmatch('[1-9][0-9]{0,5}', rate)
                or not re.fullmatch('[1-9][0-9]{0,2}s', duration)
                or (mode == 'benchmark' and not re.fullmatch('[1-9][0-9]{0,2}s', warmup))
                or (mode != 'benchmark' and 'K6_WARMUP' in env)
                or int(duration[:-1]) + int(warmup[:-1]) + 30 >= 900):
            reasons.append('budget')
    if reasons:
        raise ValueError(','.join(reasons))
    digest = hashlib.sha256(script_text.encode()).hexdigest()
    name = 'puma-k6-script-' + hashlib.sha256((round_id + ':' + digest).encode()).hexdigest()[:40]
    config = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'immutable': True,
              'metadata': {'name': name, 'namespace': 'saude-homolog', 'labels': {'cuidarp.round': round_id}},
              'data': {'bench.js': script_text}}
    result = copy.deepcopy(job)
    result['metadata'].setdefault('labels', {})['cuidarp.round'] = round_id
    result['spec']['template'].setdefault('metadata', {}).setdefault('labels', {})['cuidarp.round'] = round_id
    pod = result['spec']['template']['spec']
    pod.setdefault('volumes', []).append({'name': 'script', 'configMap': {'name': name}})
    container = pod['containers'][0]
    container.setdefault('volumeMounts', []).append({'name': 'script', 'mountPath': '/scripts', 'readOnly': True})
    container['env'] = [{'name': k, 'value': str(v)} for k, v in env.items()]
    return [config, result]


def stop_request(job, name, uid, round_id):
    """Validate fetched identity and return API DELETE body; no deletion here."""
    meta = job['metadata']
    if (not uid or not round_id or not name.startswith('puma-k6-') or
        meta.get('namespace') != 'saude-homolog' or meta.get('name') != name or
        meta.get('uid') != uid or meta.get('labels', {}).get('cuidarp.round') != round_id):
        raise ValueError('identidade divergente')
    return {'apiVersion': 'v1', 'kind': 'DeleteOptions', 'propagationPolicy': 'Foreground',
            'preconditions': {'uid': uid}}


if __name__ == '__main__':
    import argparse
    import json
    from pathlib import Path
    import yaml
    parser = argparse.ArgumentParser(description='Prepara bundle local; nao aplica recursos.')
    parser.add_argument('--round', required=True)
    parser.add_argument('--mode', choices=['smoke', 'calibration', 'benchmark'], required=True)
    parser.add_argument('--path', choices=['health', 'login'], default='health')
    parser.add_argument('--rate')
    args = parser.parse_args()
    root = Path(__file__).parent
    environment = {'K6_MODE': args.mode, 'K6_PATH': args.path}
    if args.rate:
        environment['K6_RATE'] = args.rate
    items = prepare_bundle(yaml.safe_load((root/'job.yaml').read_text()),
                                   (root/'bench.js').read_bytes().decode('utf-8'), environment, args.round)
    print(json.dumps({'apiVersion':'v1', 'kind':'List', 'items':items}))
