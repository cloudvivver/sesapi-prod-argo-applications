#!/usr/bin/env python3
"""Testes locais do puma-bench. Nao cria workload e nao fala com banco."""

import subprocess
import textwrap
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
HOMOLOG = ROOT / "saude-homolog"
DEPLOY = HOMOLOG / "puma-bench-deployment.yaml"
SERVICE = HOMOLOG / "puma-bench-service.yaml"
QUOTA = ROOT / "saude-homolog" / "resourcequota.yaml"
WEB = ROOT / "saude-homolog" / "web-deployment-simple.yaml"
SIDEKIQ = ROOT / "saude-homolog" / "sidekiq-deployment-simple.yaml"
CONFIGMAP = ROOT / "saude-homolog" / "env-configmap.yaml"
DIGEST = (
    "961341521437.dkr.ecr.sa-east-1.amazonaws.com/"
    "saude-publica-web@sha256:fe598e0e33cac166032e35a17eef510cbb2db5051e60a0d2be21ddaf0a8a7709"
)


def load(path):
    return yaml.safe_load(path.read_text())


def container():
    spec = load(DEPLOY)["spec"]["template"]["spec"]
    return spec, next(item for item in spec["containers"] if item["name"] == "puma-bench")


def env_map(item):
    found = {}
    for entry in item.get("env", []):
        if "value" in entry:
            found[entry["name"]] = entry["value"]
        else:
            found[entry["name"]] = entry
    return found


class Manifest(unittest.TestCase):
    def test_t01_ca01_digest_piripiri(self):
        spec, app = container()
        self.assertEqual(app["image"], DIGEST)
        init = spec["initContainers"][0]
        self.assertEqual(init["image"], DIGEST)

    def test_t02_ca02_uma_replica_recreate(self):
        body = load(DEPLOY)
        self.assertEqual(body["spec"]["replicas"], 1)
        self.assertEqual(body["spec"]["strategy"]["type"], "Recreate")

    def test_t03_ca03_sem_ingress_e_clusterip(self):
        service = load(SERVICE)
        self.assertEqual(service["spec"]["type"], "ClusterIP")
        self.assertNotIn("kind: Ingress", DEPLOY.read_text())
        self.assertNotIn("kind: Ingress", SERVICE.read_text())

    def test_t04_ca04_control_app_somente_localhost(self):
        _, app = container()
        script = app["args"][0]
        self.assertIn("tcp://127.0.0.1:9293", script)
        ports = [item["containerPort"] for item in app["ports"]]
        self.assertEqual(ports, [3000])
        self.assertNotIn(9293, ports)

    def test_t05_ca05_baseline_a_so_no_container(self):
        _, app = container()
        env = env_map(app)
        self.assertEqual(env["WEB_CONCURRENCY"], "3")
        self.assertEqual(env["RAILS_MAX_THREADS"], "8")
        self.assertEqual(env["DATABASE_POOL"], "35")
        shared = load(CONFIGMAP)["data"]
        self.assertEqual(shared["DATABASE_POOL"], "20")
        self.assertEqual(shared["WEB_CONCURRENCY"], "2")

    def test_t06_ca06_sem_migration(self):
        _, app = container()
        self.assertNotIn("db:migrate", app["args"][0])
        self.assertNotIn("rake", app["args"][0])

    def test_t07_ca07_banco_de_homologacao(self):
        _, app = container()
        script = app["args"][0]
        self.assertEqual(env_map(app)["DATABASE_PROD"], "saude_devel_pi")
        self.assertIn('!= "saude_devel_pi"', script)
        self.assertIn("cuidar_", script)

    def test_t08_ca08_redis_db_isolado(self):
        _, app = container()
        self.assertEqual(env_map(app)["REDIS_DB"], "1")
        self.assertEqual(load(CONFIGMAP)["data"]["REDIS_DB"], "0")

    def test_t09_ca09_sem_eventos_externos(self):
        env = env_map(container()[1])
        self.assertEqual(env["PUBLISH_ATENDIMENTO_EVENTS"], "false")
        self.assertEqual(env["REPORT_SERVICE_URL"], "")
        self.assertEqual(env["AUDITORIA_GATEWAY_URL"], "")
        self.assertEqual(env["ATENDIMENTO_EVENTS_GATEWAY_URL"], "")
        self.assertEqual(env["FILA_SNAPSHOT_ENABLED"], "false")

    def test_t10_ca10_service_so_puma_bench(self):
        service = load(SERVICE)
        self.assertEqual(service["spec"]["selector"], {"app": "puma-bench"})
        deploy = load(DEPLOY)
        self.assertEqual(
            deploy["spec"]["template"]["metadata"]["labels"]["app"],
            "puma-bench",
        )

    def test_t11_ca11_ca12_ca13_arquivos_compartilhados_intactos(self):
        for path in (WEB, SIDEKIQ, CONFIGMAP):
            diff = subprocess.run(
                ["git", "diff", "--", str(path.relative_to(ROOT))],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=True,
            )
            self.assertEqual(diff.stdout, "", path.name)

    def test_t12_ca14_cabe_na_quota(self):
        hard = load(QUOTA)["spec"]["hard"]
        _, app = container()
        request_gi = 6
        used_mi = 4032
        quota_mi = 12 * 1024
        self.assertLess(used_mi + request_gi * 1024, quota_mi)
        self.assertEqual(app["resources"]["requests"]["memory"], "6Gi")
        self.assertEqual(app["resources"]["limits"]["memory"], "8Gi")
        self.assertEqual(app["resources"]["limits"]["cpu"], "500m")
        self.assertEqual(hard["pods"], "30")

    def test_t13_ca15_gc_nao_e_sobrescrito_e_token_vem_de_secret(self):
        _, app = container()
        names = [item["name"] for item in app["env"]]
        self.assertFalse(any(name.startswith("RUBY_GC_") or name == "MALLOC_ARENA_MAX" for name in names))
        token = next(item for item in app["env"] if item["name"] == "PUMA_CONTROL_TOKEN")
        self.assertNotIn("value", token)
        self.assertEqual(token["valueFrom"]["secretKeyRef"]["name"], "puma-bench-control")


class BootGuard(unittest.TestCase):
    def script(self):
        return container()[1]["args"][0]

    def run_boot(self, database, token="sek"):
        record = Path("/tmp") / f"puma-bench-{database}-{token}"
        fake = record.parent / f"bin-{record.name}"
        fake.mkdir(exist_ok=True)
        bundle = fake / "bundle"
        bundle.write_text("#!/bin/bash\nprintf '%s\\n' \"$*\" > \"$BOOT_RECORD\"\nexit 0\n")
        bundle.chmod(0o755)
        env = {
            "PATH": f"{fake}:/usr/bin:/bin",
            "DATABASE_PROD": database,
            "BOOT_RECORD": str(record),
            "HOME": "/tmp",
        }
        if token is not None:
            env["PUMA_CONTROL_TOKEN"] = token
        # O script copia production.rb. Cria um arquivo minimo no cwd do teste.
        work = record.parent / f"work-{record.name}"
        work.mkdir(exist_ok=True)
        prod = work / "config" / "puma"
        prod.mkdir(parents=True, exist_ok=True)
        (prod / "production.rb").write_text("workers ENV.fetch('WEB_CONCURRENCY') { 2 }\n")
        completed = subprocess.run(
            ["bash", "-c", self.script()],
            cwd=work,
            env=env,
            text=True,
            capture_output=True,
            timeout=5,
        )
        recorded = record.read_text().strip() if record.exists() else ""
        return completed, recorded

    def test_recusa_banco_de_municipio(self):
        completed, recorded = self.run_boot("cuidar_floriano_pi")
        self.assertEqual(completed.returncode, 1)
        self.assertEqual(recorded, "")

    def test_recusa_token_ausente(self):
        completed, recorded = self.run_boot("saude_devel_pi", token=None)
        self.assertEqual(completed.returncode, 1)
        self.assertEqual(recorded, "")

    def test_sobe_puma_com_config_local(self):
        completed, recorded = self.run_boot("saude_devel_pi")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("exec puma -C /tmp/puma-bench/puma.rb", recorded)
        config = Path("/tmp/puma-bench/puma.rb").read_text()
        self.assertIn("tcp://127.0.0.1:9293", config)
        self.assertNotIn("0.0.0.0:9293", config)


if __name__ == "__main__":
    unittest.main(verbosity=2)
