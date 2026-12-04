#!/usr/bin/env bash
# Fail when a directory holds something that looks like a credential. The SD image must carry none (REQ-DEP-009).
# usage: scan-secrets.sh <dir>...
set -u
status=0
pat=(
  '-----BEGIN [A-Z ]*PRIVATE KEY-----'
  'tskey-[A-Za-z0-9]'
  'MIA_API_KEY=mia_api_[0-9a-fA-F]{8,}'
  'MIA_SESSION_SECRET=[0-9a-fA-F]{16,}'
  '^[[:space:]]*(psk|password|passwd|WIFI_PSK|PASSWORD_HASH|SSH_AUTHORIZED_KEY)[[:space:]]*[:=][[:space:]]*"?[^[:space:]"]'
  'ssh-(rsa|ed25519)[[:space:]]+AAAA|ecdsa-sha2-[a-z0-9]+[[:space:]]+AAAA'
  '\$(5|6|y)\$[A-Za-z0-9./$]{20,}'
)
# key=value patterns are for data files; scripts legitimately name these keys in code
code=(--exclude='*.py' --exclude='*.sh')
for dir in "$@"; do
  for p in "${pat[@]}"; do
    case "$p" in '^[[:space:]]'*) ex=("${code[@]}") ;; *) ex=() ;; esac
    if out=$(grep -rIEn "${ex[@]}" -- "$p" "$dir" 2>/dev/null) && [ -n "$out" ]; then
      echo "$out" | sed "s|^|secret-scan: |"
      status=1
    fi
  done
done
[ "$status" -eq 0 ] && echo "secret-scan: clean ($*)"
exit "$status"
