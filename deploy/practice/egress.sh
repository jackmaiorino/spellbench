#!/bin/sh
# For the single-NIC practice VM only. Refuse ambiguous routing.
set -eu
device=$(ip -4 route show default | awk '{for (i=1; i<NF; i++) if ($i=="dev") print $(i+1)}')
case "$device" in
    ''|lo|*[!a-zA-Z0-9_-]*) echo "Expected one external interface" >&2; exit 1 ;;
esac
tc qdisc replace dev "$device" root tbf rate 480kbit burst 256kb limit 1024kb
tc qdisc show dev "$device" | grep -E '^qdisc tbf .* root .*rate 480Kbit '
