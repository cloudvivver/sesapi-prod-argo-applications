#!/bin/sh
# Confere a identidade e nao exclui nada.
set -eu
: "${JOB_NAME:?informe JOB_NAME}"
: "${JOB_UID:?informe JOB_UID}"
: "${JOB_NAMESPACE:?informe JOB_NAMESPACE}"
: "${ROUND_ID:?informe ROUND_ID}"

if [ "$JOB_NAMESPACE" != "saude-homolog" ]; then
  echo "namespace divergente" >&2
  exit 2
fi
case "$JOB_NAME" in
  puma-k6-*) ;;
  *)
    echo "nome divergente" >&2
    exit 2
    ;;
esac
printf 'identidade confirmada name=%s uid=%s namespace=%s round=%s\n' \
  "$JOB_NAME" "$JOB_UID" "$JOB_NAMESPACE" "$ROUND_ID"
printf 'exclusao nao executada\n'
