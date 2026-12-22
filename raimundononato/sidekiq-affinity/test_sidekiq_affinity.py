#!/usr/bin/env python3
"""Manifesto do Sidekiq de Sao Raimundo Nonato. Não fala com o cluster."""

import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "raimundononato" / "sidekiq-deployment.yaml"
WEB = ROOT / "raimundononato" / "web-deployment.yaml"
IMAGE = "961341521437.dkr.ecr.sa-east-1.amazonaws.com/saude-publica-web:master-267"


class UniqueKeyLoader(yaml.SafeLoader):
    pass


def _no_duplicate_keys(loader, node):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node)
        if key in mapping:
            raise yaml.constructor.ConstructorError(
                "chave duplicada",
                key_node.start_mark,
                str(key),
                key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node)
    return mapping


UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _no_duplicate_keys,
)


def load(path):
    with path.open() as handle:
        return yaml.load(handle, Loader=UniqueKeyLoader)


def sidekiq():
    deploy = load(DEPLOY)
    containers = deploy["spec"]["template"]["spec"]["containers"]
    return deploy, next(item for item in containers if item["name"] == "sidekiq")


class SidekiqAffinityTest(unittest.TestCase):
    def test_yaml_sem_chave_duplicada(self):
        load(DEPLOY)

    def test_affinity_e_preferencial(self):
        deploy, _container = sidekiq()
        affinity = deploy["spec"]["template"]["spec"]["affinity"]["podAffinity"]
        self.assertNotIn("requiredDuringSchedulingIgnoredDuringExecution", affinity)
        preferred = affinity["preferredDuringSchedulingIgnoredDuringExecution"]
        self.assertEqual(preferred[0]["weight"], 100)
        term = preferred[0]["podAffinityTerm"]
        self.assertEqual(term["topologyKey"], "kubernetes.io/hostname")
        self.assertEqual(term["labelSelector"]["matchLabels"]["app"], "raimundononato")

    def test_fase1_concorrencia_pool_e_grace(self):
        deploy, container = sidekiq()
        script = container["args"][0]
        env = {item["name"]: item["value"] for item in container["env"]}
        self.assertEqual(deploy["spec"]["replicas"], 1)
        self.assertEqual(container["image"], IMAGE)
        self.assertEqual(env["SIDEKIQ_CONCURRENCY"], "5")
        self.assertEqual(env["DATABASE_POOL"], "8")
        self.assertIn("exec bundle exec sidekiq -C config/sidekiq.yml -c", script)
        self.assertEqual(container["resources"]["requests"]["cpu"], "500m")
        self.assertEqual(container["resources"]["requests"]["memory"], "1024Mi")
        self.assertEqual(container["resources"]["limits"]["memory"], "2048Mi")
        self.assertEqual(deploy["spec"]["template"]["spec"]["terminationGracePeriodSeconds"], 60)
        config = load(ROOT / "raimundononato" / "env-configmap.yaml")
        self.assertEqual(config["data"]["DATABASE_POOL"], "30")
        web = WEB.read_text()
        self.assertNotIn("SIDEKIQ_CONCURRENCY", web)

    def test_web_nao_ganha_a_affinity_do_sidekiq(self):
        self.assertNotIn("podAffinity:", WEB.read_text())


if __name__ == "__main__":
    unittest.main()
