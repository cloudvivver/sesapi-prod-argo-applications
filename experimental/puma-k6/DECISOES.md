# Decisões ENG-03 — Onda 2

Antes da implementação: entregar script por ConfigMap imutável com nome derivado do SHA256 e montagem read-only. Preparação passa obrigatoriamente por gate.py no fluxo local autorizado; produzir bundle não é autorizar aplicação. Não existe enforcement de admission/IAM: quem possui kubectl pode contornar este fluxo. A aprovação de imagem continua institucional e não é comprovada por anotação editável.

Interrupção: ler Job por transporte injetado, conferir namespace/nome/UID/round e gerar DELETE com preconditions.uid. A interface é testável com mocks; não há chamada Kubernetes real nesta onda. Foreground não prova cessação imediata de requisições: medir parada após ensaio autorizado.

Métricas measure: declarar thresholds dos subgrupos para materializá-los no resumo; separar warmup; valores ausentes tornam o relatório inconclusivo. Aprovação de imagem, gate operacional, schema k6 e validação dinâmica permanecem pendentes. Nenhum build/publicação/Job/ConfigMap real.

Revisão local adicional: o gate também recusa formato de imagem sem @sha256, taxa fracionária (constant-arrival-rate exige inteiro), ambiente fora da allowlist, override de executável e segundo container; recusa script já montado para não duplicar volumes. Checks funcionais agora têm threshold rate==1; thresholds triviais de materialização não são SLOs de latência. Resumo sem campos ou sem requests/iterations medidos é inconclusivo. Não há adaptador Kubernetes real: interrupt.sh falha fechado; interrupt.py só opera por transporte injetado em mocks. Isso não é interrupção operacional validada.

Referências consultadas para o desenho, sem executar k6: https://grafana.com/docs/k6/latest/using-k6/thresholds/ ; https://grafana.com/docs/k6/latest/results-output/end-of-test/custom-summary/ ; https://kubernetes.io/docs/reference/kubernetes-api/definitions/delete-options-v1-meta/ .

## Onda 6 (17/12/2026): duracao renomeada para BENCH_DURATION

O ensaio dinamico local com k6 2.4.0 mostrou que K6_DURATION (por -e ou pelo ambiente, como no Job) e lido como opcao do k6 e substitui os cenarios do script: o benchmark nao iniciava. A inspecao estatica nao detectava. K6_MODE, K6_PATH, K6_RATE e K6_WARMUP nao colidem. Hash do bench.js: 35d723a0539c48635d18baa1d064b448057533f55ac7e261349dd02b5923a7d8 -> 21dd135d26a387618d974aeccb4d51b7b169fc3e58e47f4e6196904fa3b398d6. PINNED_TEMPLATE recalculado. O hash novo exige nova revisao antes de qualquer uso em homologacao.
