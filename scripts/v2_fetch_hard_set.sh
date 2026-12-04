#!/bin/bash
# Fetch the eight Pilot Coverage Set cases from Cloud-OpsBench at the frozen commit.
# Raw snapshots stay local-only under refs/; they are never committed.
set -u
ROOT="${1:-/home/haoliang26/projects/refs/Cloud-OpsBench-hard}"
COMMIT="a38ef39616e1d1dfaa497948eb140ce5d58223cc"
CASES=(
  "boutique/service/34"
  "boutique/service/36"
  "boutique/service/16"
  "boutique/service/9"
  "boutique/service/30"
  "trainticket/service/20"
  "trainticket/service/35"
  "trainticket/service/23"
)

mkdir -p "$ROOT"

fetch_json() {
  local path=$1
  local out=$2
  mkdir -p "$(dirname "$out")"
  for url in \
    "https://cdn.jsdelivr.net/gh/LLM4Ops/Cloud-OpsBench@$COMMIT/$path" \
    "https://raw.githubusercontent.com/LLM4Ops/Cloud-OpsBench/$COMMIT/$path"
  do
    for attempt in 1 2 3; do
      curl -sfL --max-time 60 -o "$out.tmp" "$url" && \
        python3 -I -c "import json,sys;json.load(open(sys.argv[1]))" "$out.tmp" 2>/dev/null && \
        mv "$out.tmp" "$out" && return 0
      sleep 2
    done
  done
  rm -f "$out.tmp"
  echo "MISSING $path"
  return 1
}

for case_id in "${CASES[@]}"; do
  bench="$ROOT/benchmark/$case_id"
  label="$ROOT/process-label/$case_id"
  fetch_json "benchmark/$case_id/metadata.json" "$bench/metadata.json"
  fetch_json "benchmark/$case_id/tool_cache.json" "$bench/tool_cache.json"
  fetch_json "benchmark/$case_id/raw_data/k8s_states.json" "$bench/raw_data/k8s_states.json" || true
  fetch_json "process-label/$case_id/milestone.json" "$label/milestone.json"
done

(
  cd "$ROOT"
  find benchmark process-label -type f -name '*.json' -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
)
echo "cases=$(find "$ROOT/benchmark" -name tool_cache.json | wc -l) k8s_states=$(find "$ROOT/benchmark" -name k8s_states.json | wc -l) labels=$(find "$ROOT/process-label" -name milestone.json | wc -l)"
