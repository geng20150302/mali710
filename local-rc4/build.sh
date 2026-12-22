#!/bin/sh
# Run from repository root. Requires the upstream build prerequisites and RC4 notices.
set -eu
: "${PANVK_NOTICES:?Set PANVK_NOTICES to the actual RC4 copyright and license notices file}"
test -s "$PANVK_NOTICES"
export PANVK="$(pwd)/local-rc4/libvulkan_panfrost_rc4.so"
test -s "$PANVK"
export PANVK_NOTICES="$(realpath "$PANVK_NOTICES")"
export VERSION_NAME=0.11.0-rc4
export VERSION_CODE="${VERSION_CODE:-1}"
scripts/build-gpu.sh driver
scripts/build-apk.sh
