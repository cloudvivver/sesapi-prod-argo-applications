#!/bin/bash
# Coleta local ao pod puma-bench. Nao consulta banco de producao.
# Checkout do ActiveRecord nao e medido aqui: Rails 4.2.10 nao expoe
# essa espera em pg_stat_activity. Registrar a limitacao no relatorio.
set -euo pipefail
TOKEN="${PUMA_CONTROL_TOKEN:?}"
echo "==== puma stats ===="
curl -fsS "http://127.0.0.1:9293/stats?token=${TOKEN}"
echo
echo "==== cgroup ===="
cat /sys/fs/cgroup/cpu.stat
echo
cat /sys/fs/cgroup/memory.current /sys/fs/cgroup/memory.max
echo "==== pss por pid ===="
for pid in $(pgrep -f 'puma' || true); do
  awk -v pid="$pid" '/^Pss:/ {s+=$2} END {printf "pid=%s pss_kB=%d\n", pid, s}' "/proc/${pid}/smaps"
done
