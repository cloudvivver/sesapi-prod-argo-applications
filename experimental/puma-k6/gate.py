"""Recusa a execucao experimental enquanto a imagem ou o script nao estiverem aprovados."""

import hashlib
import re

AUTHORIZED = "http://puma-bench.saude-homolog.svc:3000/"
PLACEHOLDER_DIGEST = "0" * 64


def execution_blockers(job, script_text, env):
    reasons = []
    image = job["spec"]["template"]["spec"]["containers"][0]["image"]
    annotations = job["metadata"]["annotations"]
    if "PENDING_APPROVAL" in image:
        reasons.append("imagem")
    digest = image.split("@sha256:")[-1]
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
    mode = env.get("K6_MODE")
    if mode not in ("smoke", "calibration", "benchmark"):
        reasons.append("modo")
    if mode in ("calibration", "benchmark") and not env.get("K6_RATE"):
        reasons.append("taxa")
    if env.get("K6_PATH", "health") not in ("health", "login"):
        reasons.append("caminho")
    return reasons
