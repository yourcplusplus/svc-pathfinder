#!/bin/bash
# Fetch 91 Cloud-OpsBench Service Routing metadata + process-label milestones.
# jsDelivr is the primary mirror; the GitHub contents API is a fallback for files
# jsDelivr rejects (e.g. trainticket/37 exceeds the 50 MB package limit).
set -u
ROOT="${1:-/home/haoliang26/projects/refs/Cloud-OpsBench-labels}"
mkdir -p "$ROOT"

fetch_one() {
  local sys=$1 id=$2 kind=$3 path=$4 out=$5
  mkdir -p "$(dirname "$out")"
  for attempt in 1 2 3; do
    curl -sL --max-time 30 -o "$out" "https://cdn.jsdelivr.net/gh/LLM4Ops/Cloud-OpsBench@main/$path"
    if python3 -I -c "import json,sys;json.load(open(sys.argv[1]))" "$out" 2>/dev/null; then
      return 0
    fi
    sleep 2
  done
  # API fallback
  curl -s --max-time 30 -o /tmp/v2_api_tmp.json \
    "https://api.github.com/repos/LLM4Ops/Cloud-OpsBench/contents/$path?ref=main"
  python3 -I - "$out" <<'EOF'
import base64, json, sys
try:
    d = json.load(open("/tmp/v2_api_tmp.json"))
    open(sys.argv[1], "wb").write(base64.b64decode(d["content"]))
except Exception as exc:
    print(f"FAILED {sys.argv[1]}: {exc}")
EOF}

for system in boutique trainticket; do
  case "$system" in
    boutique) n=54 ;;
    trainticket) n=37 ;;
  esac
  for i in $(seq 1 "$n"); do
    d="$ROOT/$system/$i"
    fetch_one "$system" "$i" metadata \
      "benchmark/$system/service/$i/metadata.json" "$d/metadata.json"
    fetch_one "$system" "$i" milestone \
      "process-label/$system/service/$i/milestone.json" "$d/milestone.json"
  done
done

echo "metadata=$(find "$ROOT" -name metadata.json | wc -l) milestones=$(find "$ROOT" -name milestone.json | wc -l)"
