#!/bin/bash
# Test every 5 GHz channel that does not need a radar check.
# Extra options are passed on, e.g.: scripts/test-5ghz.sh --rounds 2
set -e
cd "$(dirname "$0")/.."

python main.py test-from-client \
  --iperf-host cosmo.lan \
  --unifi-host unifi-controller.noir.lan \
  --ap-id 5de8531246e0fb00f79da35c \
  --mode 5 \
  --nm-uuid HandsNet5 \
  --no-dfs \
  "$@"
