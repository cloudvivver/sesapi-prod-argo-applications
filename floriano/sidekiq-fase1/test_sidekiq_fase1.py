#!/usr/bin/env python3
"""Fase 1 do Sidekiq Floriano. Não fala com Redis nem com o pod de produção."""

import os
import subprocess
import textwrap
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
FLORIANO = ROOT / "floriano"
DEPLOY = FLORIANO / "sidekiq-deployment.yaml"
QUOTA = FLORIANO / "resourcequota.yaml"
CONFIGMAP = FLORIANO / "env-configmap.yaml"
KEDA = FLORIANO / "keda-sdkq.yaml"
WEB = FLORIANO / "web-deployment.yaml"
KEDA_WEB = FLORIANO / "keda.yaml"

DIGEST = (
    "961341521437.dkr.ecr.sa-east-1.amazonaws.com/"
    "saude-publica-web@sha256:fe598e0e33cac166032e35a17eef510cbb2db5051e60a0d2be21ddaf0a8a7709"
)

# Comando que estava em produção antes desta fase. Caracterização, não o manifesto novo.
OLD_BOOT = "bundle exec sidekiq -C config/sidekiq.yml"
SIDEKIQ_TIMEOUT_SECONDS = 30
OLD_GRACE_SECONDS = 30


def load(path):
    with path.open() as handle:
        return yaml.safe_load(handle)


def sidekiq_container():
    deploy = load(DEPLOY)
    containers = deploy["spec"]["template"]["spec"]["containers"]
    return deploy, next(item for item in containers if item["name"] == "sidekiq")


def boot_script():
    _, container = sidekiq_container()
    return container["args"][0]


def effective_concurrency(yaml_production, cli_c, rails_max_threads, env_sidekiq_concurrency):
    """Ordem do Sidekiq 4.2.10 em cli.rb: YAML, depois -c por cima.

    SIDEKIQ_CONCURRENCY não entra. RAILS_MAX_THREADS só se a concorrência
    continuar ausente. O initializer desta fase não mexe em concorrência.
    """
    del env_sidekiq_concurrency
    concurrency = yaml_production
    if cli_c is not None:
        concurrency = cli_c
    if not concurrency and rails_max_threads:
        concurrency = int(rails_max_threads)
    return concurrency


class RedCharacterization(unittest.TestCase):
    def test_comando_antigo_nao_passa_concorrencia_e_fica_em_25(self):
        self.assertNotIn("-c", OLD_BOOT.split())
        self.assertEqual(
            effective_concurrency(25, None, "4", "5"),
            25,
        )

    def test_variavel_isolada_nao_governa_o_processo(self):
        self.assertEqual(effective_concurrency(25, None, "4", "5"), 25)
        self.assertEqual(effective_concurrency(25, None, "4", "3"), 25)

    def test_pool_compartilhado_e_20(self):
        data = load(CONFIGMAP)["data"]
        self.assertEqual(data["DATABASE_POOL"], "20")

    def test_grace_antigo_nao_tem_margem_sobre_o_timeout(self):
        self.assertLessEqual(OLD_GRACE_SECONDS, SIDEKIQ_TIMEOUT_SECONDS)


class GreenManifest(unittest.TestCase):
    def test_ca01_cli_5_vence_yaml_25(self):
        _, container = sidekiq_container()
        script = boot_script()
        env = {item["name"]: item["value"] for item in container["env"]}
        self.assertEqual(env["SIDEKIQ_CONCURRENCY"], "5")
        self.assertIn('-c "$SIDEKIQ_CONCURRENCY"', script)
        self.assertIn("exec bundle exec sidekiq -C config/sidekiq.yml", script)
        self.assertEqual(effective_concurrency(25, 5, "4", env["SIDEKIQ_CONCURRENCY"]), 5)

    def test_ca04_pool_8_so_no_sidekiq(self):
        _, container = sidekiq_container()
        env = {item["name"]: item["value"] for item in container["env"]}
        self.assertEqual(env["DATABASE_POOL"], "8")
        self.assertEqual(load(CONFIGMAP)["data"]["DATABASE_POOL"], "20")
        web = load(WEB)
        app = next(
            item
            for item in web["spec"]["template"]["spec"]["containers"]
            if item["name"] == "floriano"
        )
        names = [item["name"] for item in app.get("env", [])]
        self.assertNotIn("DATABASE_POOL", names)
        self.assertNotIn("SIDEKIQ_CONCURRENCY", names)

    def test_ca09_filas_pendentes_fora_do_comando_e_do_keda(self):
        script = boot_script()
        self.assertNotIn("bi_processamento", script)
        self.assertNotIn("verificacao_leitos", script)
        self.assertNotIn("-q", script)
        trigger = load(KEDA)["spec"]["triggers"][0]["metadata"]
        self.assertEqual(trigger["listName"], "queue:default")
        text = KEDA.read_text()
        self.assertNotIn("bi_processamento", text)
        self.assertNotIn("verificacao_leitos", text)

    def test_ca12_digest_de_producao(self):
        _, container = sidekiq_container()
        self.assertEqual(container["image"], DIGEST)
        self.assertNotIn("master-257", container["image"])

    def test_ca13_keda_inalterado(self):
        spec = load(KEDA)["spec"]
        self.assertEqual(spec["minReplicaCount"], 1)
        self.assertEqual(spec["maxReplicaCount"], 3)
        self.assertEqual(spec["triggers"][0]["metadata"]["listLength"], "10")

    def test_ca14_web_e_configmap_de_concorrencia_compartilhada(self):
        web_text = WEB.read_text()
        keda_web = KEDA_WEB.read_text()
        self.assertNotIn("SIDEKIQ_CONCURRENCY", web_text)
        self.assertNotIn("terminationGracePeriodSeconds", web_text)
        self.assertNotIn("sidekiq", keda_web)
        data = load(CONFIGMAP)["data"]
        self.assertEqual(data["WEB_CONCURRENCY"], "2")
        self.assertEqual(data["RAILS_MAX_THREADS"], "4")
        self.assertEqual(data["DATABASE_POOL"], "20")

    def test_recursos_e_grace_aprovados(self):
        deploy, container = sidekiq_container()
        resources = container["resources"]
        self.assertEqual(resources["requests"]["cpu"], "100m")
        self.assertEqual(resources["requests"]["memory"], "1Gi")
        self.assertEqual(resources["limits"]["cpu"], "500m")
        self.assertEqual(resources["limits"]["memory"], "2Gi")
        grace = deploy["spec"]["template"]["spec"]["terminationGracePeriodSeconds"]
        self.assertEqual(grace, 60)
        self.assertGreater(grace, SIDEKIQ_TIMEOUT_SECONDS)

    def test_ca10_cota_cobre_o_surge(self):
        hard = load(QUOTA)["spec"]["hard"]
        self.assertEqual(hard["pods"], "12")
        self.assertEqual(hard["requests.memory"], "18Gi")
        self.assertEqual(hard["limits.memory"], "42Gi")
        pods_during_surge = 10
        self.assertLessEqual(pods_during_surge, int(hard["pods"]))
        # 14528Mi em uso hoje, troca o request do sidekiq de 512Mi por 1Gi
        # e soma outro 1Gi enquanto o pod antigo ainda existe.
        request_during_surge_mi = 14528 - 512 + 1024 + 1024
        quota_mi = 18 * 1024
        self.assertLess(request_during_surge_mi, quota_mi)


class BootScript(unittest.TestCase):
    def run_boot(self, value, present=True):
        env = os.environ.copy()
        env.pop("SIDEKIQ_CONCURRENCY", None)
        if present:
            env["SIDEKIQ_CONCURRENCY"] = value
        env["PATH_RECORD"] = str(Path(self.id()).name)
        script = boot_script().replace("sleep 15", "sleep 0")
        record = Path(os.environ.get("TMPDIR", "/tmp")) / f"sidekiq-boot-{os.getpid()}-{self.id().split('.')[-1]}"
        if record.exists():
            record.unlink()
        env["BOOT_RECORD"] = str(record)
        fake_bin = record.parent / f"bin-{record.name}"
        fake_bin.mkdir(exist_ok=True)
        bundle = fake_bin / "bundle"
        bundle.write_text(
            textwrap.dedent(
                """\
                #!/bin/bash
                printf '%s\\n' "$$" > "$BOOT_RECORD.pid"
                printf '%s\\n' "$*" > "$BOOT_RECORD.args"
                exit 0
                """
            )
        )
        bundle.chmod(0o755)
        env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
        completed = subprocess.run(
            ["bash", "-c", script],
            env=env,
            text=True,
            capture_output=True,
            timeout=5,
        )
        args = Path(str(record) + ".args")
        pidfile = Path(str(record) + ".pid")
        recorded = args.read_text().strip() if args.exists() else ""
        child_pid = pidfile.read_text().strip() if pidfile.exists() else ""
        return completed, recorded, child_pid

    def test_ca02_ausente(self):
        completed, recorded, _pid = self.run_boot("", present=False)
        self.assertEqual(completed.returncode, 1)
        self.assertEqual(recorded, "")
        self.assertIn("ausente", completed.stderr)

    def test_ca03_vazia_nao_numerica_zero_e_negativa(self):
        for value in ("", "abc", "0", "-1", "5s"):
            with self.subTest(value=value):
                completed, recorded, _pid = self.run_boot(value)
                self.assertEqual(completed.returncode, 1, completed.stderr)
                self.assertEqual(recorded, "")

    def test_ca01_e_ca05_exec_substitui_o_shell(self):
        env = os.environ.copy()
        env["SIDEKIQ_CONCURRENCY"] = "5"
        script = boot_script().replace("sleep 15", "sleep 0")
        record = Path(os.environ.get("TMPDIR", "/tmp")) / f"sidekiq-pid-{os.getpid()}"
        env["BOOT_RECORD"] = str(record)
        fake_bin = record.parent / f"bin-{record.name}"
        fake_bin.mkdir(exist_ok=True)
        bundle = fake_bin / "bundle"
        bundle.write_text(
            "#!/bin/bash\nprintf '%s\\n' \"$$\" > \"$BOOT_RECORD.pid\"\n"
            "printf '%s\\n' \"$*\" > \"$BOOT_RECORD.args\"\nsleep 30\n"
        )
        bundle.chmod(0o755)
        env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
        process = subprocess.Popen(
            ["bash", "-c", script],
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            for _ in range(50):
                if Path(str(record) + ".pid").exists():
                    break
                if process.poll() is not None:
                    break
                subprocess.run(["sleep", "0.05"], check=False)
            recorded_pid = Path(str(record) + ".pid").read_text().strip()
            recorded_args = Path(str(record) + ".args").read_text().strip()
            self.assertEqual(recorded_pid, str(process.pid))
            self.assertIn("exec sidekiq -C config/sidekiq.yml -c 5", recorded_args)
            self.assertNotIn("bi_processamento", recorded_args)
            ps = subprocess.run(
                ["ps", "-o", "args=", "-p", str(process.pid)],
                text=True,
                capture_output=True,
                check=True,
            )
            self.assertIn("bundle", ps.stdout)
            self.assertNotIn("bash -c", ps.stdout)
        finally:
            process.kill()
            process.wait(timeout=5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
