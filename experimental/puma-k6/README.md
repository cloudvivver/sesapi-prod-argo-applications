# Executor experimental k6 — fluxo local controlado

O único fluxo de preparação suportado é `gate.py`: ele lê job.yaml e bench.js, valida os controles e produz bundle local. Não chama kubectl, cria objetos ou executa k6. O template permanece com imagem PENDING_APPROVAL/digest zerado/aprovação false; portanto a preparação real permanece bloqueada.

Uma aprovação institucional deve identificar repositório, digest e evidência do responsável. A anotação true é apenas uma declaração local verificável pelo gate, não assinatura ou autorização institucional. Quem tem kubectl pode contornar o fluxo; não há enforcement IAM/admission implementado e nenhum privilégio foi ampliado.

Após autorização específica e registro de imagem aprovada, a preparação gera ConfigMap immutable=true com nome derivado do hash e montagem read-only, junto do Job da rodada. Os bytes montados são os mesmos usados no hash. O bundle não autoriza aplicação e ainda exige quota/rede/identidade do alvo e observabilidade verificadas. Nunca aplicar job.yaml isoladamente: ele é template incompleto sem a entrega gerada do script.

O gate aceita somente health/login, modos explícitos e env da allowlist; taxa é inteira positiva, sem default de carga. Não aceita command/args substitutos, segundo container, init extra, namespace diferente ou script já montado. O limite dessa validação é o fluxo local e o script/hash aprovado, não um sandbox para código JavaScript arbitrário.

`interrupt.py` aceita um transporte injetado: lê Job, valida namespace/nome/UID/round, só então emite delete_job com DeleteOptions.preconditions.uid. Os testes usam mocks, nunca Kubernetes real. `interrupt.sh` falha fechado, sem adaptador real aprovado. Foreground/UID não provam cessação instantânea das requisições; essa medição depende de ensaio operacional separado.

## Verificação local, sem rede/aplicação

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -p 'test_*.py' -v
node test_http.cjs
sh -n interrupt.sh
```

As respostas HTTP e operações Kubernetes são fixtures/mocks. Não é k6 real, benchmark, validação de schema da imagem ou homologação de interrupção. A suíte não contém jobs contra Redis ou banco.

## Resumo e limitações de métricas

Thresholds com subgrupos phase:measure materializam as séries separadas do warmup. Os thresholds não negativos não definem SLO de latência; checks rate==1 impede aceitar checks funcionais inválidos como sucesso de processo. JSON de summary distingue cobertura completa e checks HTTP. Campos faltantes/vazios e zero requests/iterations medidos não são evidência completa. A compatibilidade do schema e emissão de métricas (inclusive dropped_iterations quando não há drops) precisa de validação na imagem aprovada; não substituir ausência por zero. Taxas brutas do resumo precisam ser reconciliadas com a duração efetiva da fase antes de alegar throughput medido.

Não seguir redirects nem retry; timeout HTTP30s; health exige status/banco/migrations ok; login exige200/formulário/senha. Não confundir esse modo smoke do executor com o smoke funcional original por TCP/port-forward, que segue autorização separada.

Decisões anteriores à implementação e limitações adicionais em DECISOES.md. RED/GREEN e diff local estão nos registros Onda2 do programa CuidarPI. Nenhum build, publicação, aplicação, exclusão real, commit, push ou sync foi executado.

## Onda 4

A CLI emite um List apenas após validação. APPROVED_IMAGES e APPROVED_LOAD estão vazios. O fingerprint PINNED_TEMPLATE cobre o Job inteiro com image substituída por string vazia e aprovação true, incluindo o hash do script. Recalcular somente em revisão explícita. Os mocks injetam autorização efêmera. Para taxa usar measured_rates com limites monotônicos externos da fase em ms, sem usar o rate global do summary. O fixture sintético está reservado a runner descartável isolado, sem aprovação para execução nesta etapa.
