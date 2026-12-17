#!/bin/sh
# No live adapter is approved. Do not print an unverified identity as confirmed.
set -eu
printf '%s\n' 'Interrupcao real bloqueada: adaptador Kubernetes e ensaio operacional pendentes. interrupt.py aceita transporte injetado; stop_request usa preconditions.uid.' >&2
exit 2
