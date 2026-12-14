# language: pt
Funcionalidade: Estabilização do Sidekiq Floriano — fase 1
  A concorrência, o pool e o encerramento do Sidekiq passam a ser os do container,
  sem mudar o ConfigMap compartilhado, o web, o KEDA nem as filas consumidas.
  Timeout efetivo do Sidekiq permanece 30s, definido pelo initializer já em produção.
  Nenhum cenário depende do Redis de produção.

  Cenário: CA01 CLI com concorrência 5 prevalece sobre YAML de produção com 25
    Dado um config/sidekiq.yml cuja seção production define concurrency 25
    E a variável SIDEKIQ_CONCURRENCY igual a "5" somente no container sidekiq
    Quando o processo sobe com exec bundle exec sidekiq -C config/sidekiq.yml -c "$SIDEKIQ_CONCURRENCY"
    Então a concorrência efetiva é 5
    E o valor 25 do YAML não é o que o processo usa

  Cenário: CA02 variável ausente impede inicialização
    Dado o comando de boot do deployment sidekiq
    Quando SIDEKIQ_CONCURRENCY não está definida
    Então o script termina com código 1
    E bundle exec sidekiq não é executado

  Cenário: CA03 variável vazia, não numérica ou zero impede inicialização
    Dado o comando de boot do deployment sidekiq
    Quando SIDEKIQ_CONCURRENCY é "" ou "abc" ou "0" ou "-1"
    Então o script termina com código 1
    E bundle exec sidekiq não é executado

  Cenário: CA04 pool exclusivo do Sidekiq não altera o pool do web
    Dado o ConfigMap env com DATABASE_POOL "20"
    E o container sidekiq com env DATABASE_POOL "8"
    E o deployment floriano sem env DATABASE_POOL próprio
    Então o web continua com o pool 20 do ConfigMap
    E só o container sidekiq recebe 8

  Cenário: CA05 Sidekiq executa como PID 1
    Dado o script de boot com exec antes de bundle exec sidekiq
    Quando o bash interpreta esse script como processo principal
    Então a imagem do processo principal passa a ser o executável do bundle
    E não permanece bash

  Cenário: CA06 job curto conclui durante shutdown controlado
    Dado Sidekiq 4.2.10 com timeout efetivo de 30 segundos
    E terminationGracePeriodSeconds 60
    Quando o pod recebe SIGTERM e o job em execução termina antes de 30 segundos
    Então o job conclui
    E o kubelet não envia SIGKILL antes do término do timeout do Sidekiq

  Cenário: CA07 job longo interrompido na versão efetiva
    Dado Sidekiq 4.2.10, que retira o job da lista com BRPOP antes de executar
    E o initializer mantém o timeout de shutdown em 30 segundos
    Quando o job ainda está em execução ao fim desses 30 segundos
    Então o processo é interrompido
    E esse job em voo não volta para a fila
    E um job que o BRPOP ainda não retirou permanece na fila

  Cenário: CA08 job ainda na fila permanece disponível após shutdown
    Dado um job na lista Redis que nenhum worker retirou
    Quando o pod encerra dentro do grace period de 60 segundos
    Então o job continua na mesma lista
    E não é apagado pelo rollout

  Cenário: CA09 filas pendentes não entram nos consumidores
    Dado config/sidekiq.yml sem bi_processamento e sem verificacao_leitos
    E o comando de boot sem argumentos -q
    Então o deployment não adiciona essas filas
    E o ScaledObject não passa a observá-las

  Cenário: CA10 rollout respeita ResourceQuota
    Dado a cota preparada com 12 pods, 18Gi de requests.memory e 42Gi de limits.memory
    E um surge de 1 pod sidekiq com request de 1Gi enquanto o pod antigo ainda existe
    Então pods usados ficam em no máximo 10 diante do teto 12
    E requests.memory do surge ficam abaixo de 18Gi
    E a cota não é aplicada ao cluster por este repositório sozinho

  Cenário: CA11 zero OOMKilled em soak de 48 horas
    Dado concorrência 5, limit de memória 2Gi e CPU limit 500m
    Quando um soak de 48 horas roda em homologação, sem Redis de produção
    Então o container sidekiq não registra OOMKilled
    E este cenário permanece pendente até esse soak existir

  Cenário: CA12 imagem permanece a de produção
    Dado o container sidekiq em produção na tag master-256
    Então o manifesto usa o digest sha256:fe598e0e33cac166032e35a17eef510cbb2db5051e60a0d2be21ddaf0a8a7709
    E não usa a tag master-257 que estava só no arquivo

  Cenário: CA13 KEDA permanece inalterado
    Dado o ScaledObject sidekiq-floriano-scaledobject
    Então listName continua queue:default
    E minReplicaCount 1 e maxReplicaCount 3

  Cenário: CA14 configuração web permanece inalterada
    Dado os manifestos do deployment floriano, do ConfigMap env e do KEDA web
    Então DATABASE_POOL do ConfigMap continua "20"
    E o deployment web não ganha SIDEKIQ_CONCURRENCY, pool 8 nem o comando do sidekiq
