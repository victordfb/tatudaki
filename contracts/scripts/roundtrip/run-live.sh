#!/usr/bin/env sh
# Live round trip against a Confluent-compatible registry (Apicurio 3 in CI).
# Needs TATUDAKI_SCHEMA_REGISTRY_URL (the /apis/ccompat/v7 root), a Python with
# confluent-kafka[protobuf] and protobuf (PYTHON, default python3) and the generated stubs
# (TATUDAKI_STUBS_DIR, default cava/build/generated).
set -eu
cd "$(dirname "$0")/../.."

: "${TATUDAKI_SCHEMA_REGISTRY_URL:?TATUDAKI_SCHEMA_REGISTRY_URL is not set}"
export REQUIRE_REGISTRY="${REQUIRE_REGISTRY:-true}"
PYTHON="${PYTHON:-python3}"
URL="${TATUDAKI_SCHEMA_REGISTRY_URL%/}"
OUT=build/roundtrip
SUBJECTS="tatudaki.purchase-requests-value tatudaki.quote-requests-value tatudaki.cava.buy-plans-value tatudaki.cava.quotes-value tatudaki.cava.purchases-recorded-value"

echo "waiting for the registry (60 s)"
i=0
until curl -fsS "$URL/subjects" >/dev/null 2>&1; do
  i=$((i + 1))
  [ "$i" -ge 30 ] && { echo "registry not reachable at the configured URL" >&2; exit 1; }
  sleep 2
done

state() {
  curl -fsS "$URL/subjects"
  for s in $SUBJECTS; do curl -fsS "$URL/subjects/$s/versions"; done
}

rm -rf "$OUT"
mkdir -p "$OUT"

echo "== register"
./gradlew registerSchemas -PrequireRegistry=true
state >"$OUT/state-after-register.json"

echo "== register again (idempotent)"
./gradlew registerSchemas -PrequireRegistry=true
state >"$OUT/state-after-second-register.json"
cmp "$OUT/state-after-register.json" "$OUT/state-after-second-register.json"

echo "== incompatible change is refused and nothing changes"
rm -rf build/incompat
mkdir -p build/incompat
cp -R proto build/incompat/proto
sed -i.bak 's/string pay_now = /int32 pay_now = /' build/incompat/proto/tatudaki/contracts/v1/buy_plan.proto
cmp -s proto/tatudaki/contracts/v1/buy_plan.proto build/incompat/proto/tatudaki/contracts/v1/buy_plan.proto && {
  echo "the incompatible copy equals the original: adjust the sed expression" >&2
  exit 1
}
if ./gradlew registerSchemas -PrequireRegistry=true -PprotoDir=build/incompat/proto; then
  echo "the registry accepted an incompatible schema" >&2
  exit 1
fi
state >"$OUT/state-after-refusal.json"
cmp "$OUT/state-after-register.json" "$OUT/state-after-refusal.json"

echo "== JVM writes"
./gradlew registryRoundTrip -ProundtripPhase=write

echo "== Python writes and reads"
"$PYTHON" -I scripts/roundtrip/live_python.py write "$OUT"
"$PYTHON" -I scripts/roundtrip/live_python.py read "$OUT"

echo "== JVM reads"
./gradlew registryRoundTrip -ProundtripPhase=read

echo "live round trip passed"
