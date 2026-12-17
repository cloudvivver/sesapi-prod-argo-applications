#!/usr/bin/env python3
"""Validacao estatica do Job e do script k6. Nao fala com o cluster."""

import hashlib
import pathlib
import re
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parent
JOB = yaml.safe_load((ROOT / "job.yaml").read_text())
SCRIPT = (ROOT / "bench.js").read_text()
POD = JOB["spec"]["template"]["spec"]
CONTAINER = POD["containers"][0]

# Fotografia de 2026-12-14T21:48Z. Revalidar no cluster antes de executar.
QUOTA = {
    "requests.cpu": (1400, 6500),
    "limits.cpu": (4800, 12000),
    "requests.memory": (10176, 12288),
    "limits.memory": (16896, 20480),
    "pods": (5, 30),
}
ADD = {
    "requests.cpu": 1000,
    "limits.cpu": 2000,
    "requests.memory": 2048,
    "limits.memory": 3072,
    "pods": 1,
}


def cpu_m(value):
    if value.endswith("m"):
        return int(value[:-1])
    return int(value) * 1000


def mem_mi(value):
    if value.endswith("Mi"):
        return int(value[:-2])
    if value.endswith("Gi"):
        return int(value[:-2]) * 1024
    raise AssertionError(value)


class ManifestTests(unittest.TestCase):
    def test_resources(self):
        resources = CONTAINER["resources"]
        self.assertEqual(resources["requests"]["cpu"], "1000m")
        self.assertEqual(resources["requests"]["memory"], "2048Mi")
        self.assertEqual(resources["limits"]["cpu"], "2000m")
        self.assertEqual(resources["limits"]["memory"], "3072Mi")

    def test_quota_math(self):
        declared = {
            "requests.cpu": cpu_m(CONTAINER["resources"]["requests"]["cpu"]),
            "limits.cpu": cpu_m(CONTAINER["resources"]["limits"]["cpu"]),
            "requests.memory": mem_mi(CONTAINER["resources"]["requests"]["memory"]),
            "limits.memory": mem_mi(CONTAINER["resources"]["limits"]["memory"]),
            "pods": 1,
        }
        self.assertEqual(declared, ADD)
        for key, (used, hard) in QUOTA.items():
            self.assertLessEqual(used + ADD[key], hard, key)

    def test_security_and_no_exposure(self):
        self.assertEqual(POD["restartPolicy"], "Never")
        self.assertIs(POD["automountServiceAccountToken"], False)
        self.assertIs(POD["hostNetwork"], False)
        self.assertIs(POD["hostPID"], False)
        self.assertIs(POD["hostIPC"], False)
        self.assertIs(POD["securityContext"]["runAsNonRoot"], True)
        self.assertEqual(CONTAINER["securityContext"]["capabilities"]["drop"], ["ALL"])
        self.assertIs(CONTAINER["securityContext"]["allowPrivilegeEscalation"], False)
        self.assertNotIn("ports", CONTAINER)
        self.assertNotIn("persistentVolumeClaim", yaml.dump(JOB))
        kinds = yaml.safe_load_all((ROOT / "job.yaml").read_text())
        self.assertEqual([item["kind"] for item in kinds], ["Job"])

    def test_deadline_ttl_and_identity(self):
        spec = JOB["spec"]
        self.assertEqual(spec["parallelism"], 1)
        self.assertEqual(spec["completions"], 1)
        self.assertEqual(spec["backoffLimit"], 0)
        self.assertEqual(spec["activeDeadlineSeconds"], 900)
        self.assertEqual(spec["ttlSecondsAfterFinished"], 3600)
        self.assertTrue(JOB["metadata"]["generateName"].startswith("puma-k6-"))
        self.assertEqual(JOB["metadata"]["labels"]["cuidarp.experiment"], "puma-k6")

    def test_affinity_matches_bench_label(self):
        term = POD["affinity"]["podAntiAffinity"]["preferredDuringSchedulingIgnoredDuringExecution"][0]
        self.assertEqual(term["weight"], 100)
        self.assertEqual(term["podAffinityTerm"]["topologyKey"], "kubernetes.io/hostname")
        self.assertEqual(
            term["podAffinityTerm"]["labelSelector"]["matchLabels"],
            {"app": "puma-bench"},
        )
        self.assertNotIn("nodeSelector", POD)
        affinity = POD["affinity"]
        self.assertNotIn("requiredDuringSchedulingIgnoredDuringExecution", str(affinity))

    def test_image_pending(self):
        self.assertIn("PENDING_APPROVAL", CONTAINER["image"])
        self.assertNotIn(":latest", CONTAINER["image"])
        self.assertEqual(JOB["metadata"]["annotations"]["cuidarp.image-approved"], "false")

    def test_script_hash_and_target(self):
        digest = hashlib.sha256(SCRIPT.encode()).hexdigest()
        self.assertEqual(
            JOB["metadata"]["annotations"]["cuidarp.k6-script-sha256"],
            "sha256:" + digest,
        )
        urls = set(re.findall(r"https?://[^\"'\s]+", SCRIPT))
        self.assertEqual(urls, {"http://puma-bench.saude-homolog.svc:3000/"})

    def test_phases_and_open_model(self):
        self.assertIn("MODE === 'smoke'", SCRIPT)
        self.assertIn("MODE === 'calibration'", SCRIPT)
        self.assertIn("MODE === 'benchmark'", SCRIPT)
        self.assertIn("openArrival(rate, warmup, 'warmup')", SCRIPT)
        self.assertIn("openArrival(rate, measure, 'measure', warmup)", SCRIPT)
        self.assertIn("constant-arrival-rate", SCRIPT)
        self.assertIn("dropped_iterations", SCRIPT)
        self.assertNotIn("K6_RATE =", SCRIPT)
        self.assertNotRegex(SCRIPT, r"rate:\s*[1-9]")

    def test_no_credentials(self):
        blob = (ROOT / "job.yaml").read_text() + SCRIPT
        self.assertIsNone(
            re.search(r"(?i)(password|secret|api[_-]?token|AKIA|BEGIN PRIVATE)\s*[:=]", blob)
        )

    def test_interrupt_selector(self):
        self.assertEqual(JOB["metadata"]["labels"]["cuidarp.experiment"], "puma-k6")
        self.assertEqual(JOB["metadata"]["namespace"], "saude-homolog")

    def test_phase_metrics_are_named(self):
        for name in (
            "http_req_duration{phase:measure}",
            "http_reqs{phase:measure}",
            "http_req_failed{phase:measure}",
            "checks{phase:measure}",
            "dropped_iterations{phase:measure}",
            "iterations{phase:measure}",
        ):
            self.assertIn(name, SCRIPT)

    def test_gate_rejects_placeholder(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("puma_k6_gate", ROOT / "gate.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        blockers = module.execution_blockers(JOB, SCRIPT, {"K6_MODE": "benchmark"})
        self.assertIn("imagem", blockers)
        self.assertIn("digest", blockers)
        self.assertIn("aprovacao", blockers)
        self.assertIn("taxa", blockers)

    def test_interrupt_requires_identity(self):
        text = (ROOT / "interrupt.sh").read_text()
        self.assertNotIn("kubectl", text)
        self.assertIn("exit 2", text)
        self.assertIn("preconditions.uid", text)


class NomesReservadosK6(unittest.TestCase):
    """K6_DURATION e opcao do proprio k6 e substitui os cenarios do script (Onda 6)."""

    def test_duracao_usa_nome_proprio(self):
        gate = (ROOT / "gate.py").read_text()
        for text in (SCRIPT, gate):
            self.assertNotIn("K6_DURATION", text)
            self.assertIn("BENCH_DURATION", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
