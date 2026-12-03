#!/bin/bash
# Test every 2.4 GHz channel.
# Extra options are passed on, e.g.: scripts/test-2ghz.sh --rounds 2
set -e
cd "$(dirname "$0")/.."

python main.py test-from-client \
  --iperf-host cosmo.lan \
  --unifi-host unifi-controller.noir.lan \
  --ap-id 5de8531246e0fb00f79da35c \
  --mode 2 \
  --nm-uuid HandsNet \
  --no-dfs \
  "$@"
