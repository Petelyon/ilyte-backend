#!/usr/bin/env bash
# Verifies wallet transfers are safe under real concurrent load — i.e.
# that the SELECT ... FOR UPDATE locking in app/services/wallet_ops.py
# actually prevents overdrawing a wallet, not just "looks correct" in
# code review.
#
# This CANNOT be verified meaningfully with SQLite (no real row
# locking) or with pytest's TestClient (doesn't reliably simulate true
# concurrent transactions). It must run against a real Postgres and a
# real running server. Run this before every deploy that touches
# app/services/wallet_ops.py or the endpoints that use it.
#
# This exact script caught a real bug during development: SQLAlchemy's
# identity map was returning stale, already-loaded wallet objects even
# after with_for_update() correctly acquired the database-level lock —
# the fix was adding .populate_existing() to the locked queries. See
# the comment in wallet_ops.py for the full explanation.
#
# Usage:
#   1. Have a Postgres instance and the app running against it
#      (DATABASE_URL=postgresql://... uvicorn app.main:app ...)
#   2. ./scripts/verify_concurrent_transfers.sh [base_url]

set -euo pipefail
BASE="${1:-http://127.0.0.1:8000}"
SUFFIX=$(date +%s%N)
EMAIL_A="concurrency_check_a_${SUFFIX}@example.com"
EMAIL_B="concurrency_check_b_${SUFFIX}@example.com"
STARTING_BALANCE=1000
TRANSFER_AMOUNT=200
NUM_REQUESTS=8   # deliberately more than STARTING_BALANCE / TRANSFER_AMOUNT allows

echo "== Setting up two fresh accounts against $BASE =="
curl -s -o /dev/null -w "signup A: %{http_code}\n" -X POST "$BASE/auth/signup" \
  -H "Content-Type: application/json" -d "{\"full_name\":\"Check A\",\"email\":\"$EMAIL_A\",\"password\":\"password123\"}"
curl -s -o /dev/null -w "signup B: %{http_code}\n" -X POST "$BASE/auth/signup" \
  -H "Content-Type: application/json" -d "{\"full_name\":\"Check B\",\"email\":\"$EMAIL_B\",\"password\":\"password123\"}"

TOKEN_A=$(curl -s -X POST "$BASE/auth/login" -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=$EMAIL_A&password=password123" | python3 -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
TOKEN_B=$(curl -s -X POST "$BASE/auth/login" -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=$EMAIL_B&password=password123" | python3 -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

curl -s -o /dev/null -X POST "$BASE/wallet/deposit" -H "Authorization: Bearer $TOKEN_A" \
  -H "Content-Type: application/json" -d "{\"amount\":$STARTING_BALANCE}"

echo "== Firing $NUM_REQUESTS concurrent transfers of ₦$TRANSFER_AMOUNT from a ₦$STARTING_BALANCE wallet =="
echo "   (only $((STARTING_BALANCE / TRANSFER_AMOUNT)) should succeed — the rest MUST be rejected, never silently overdraw)"
STATUSES_FILE=$(mktemp)
for i in $(seq 1 "$NUM_REQUESTS"); do
  curl -s -o /dev/null -w "%{http_code}\n" -X POST "$BASE/wallet/transfer" \
    -H "Authorization: Bearer $TOKEN_A" -H "Content-Type: application/json" \
    -d "{\"recipient_email\":\"$EMAIL_B\",\"amount\":$TRANSFER_AMOUNT}" >> "$STATUSES_FILE" &
done
wait

SUCCESS_COUNT=$(grep -c "^200$" "$STATUSES_FILE" || true)
rm -f "$STATUSES_FILE"

BAL_A=$(curl -s "$BASE/wallet/me" -H "Authorization: Bearer $TOKEN_A" | python3 -c "import sys,json;print(json.load(sys.stdin)['balance'])")
BAL_B=$(curl -s "$BASE/wallet/me" -H "Authorization: Bearer $TOKEN_B" | python3 -c "import sys,json;print(json.load(sys.stdin)['balance'])")

EXPECTED_SUCCESSES=$((STARTING_BALANCE / TRANSFER_AMOUNT))
EXPECTED_BAL_A=$((STARTING_BALANCE - EXPECTED_SUCCESSES * TRANSFER_AMOUNT))
EXPECTED_BAL_B=$((EXPECTED_SUCCESSES * TRANSFER_AMOUNT))

echo
echo "Successful transfers: $SUCCESS_COUNT (expected: $EXPECTED_SUCCESSES)"
echo "Wallet A balance: $BAL_A (expected: $EXPECTED_BAL_A)"
echo "Wallet B balance: $BAL_B (expected: $EXPECTED_BAL_B)"

if [ "$SUCCESS_COUNT" -eq "$EXPECTED_SUCCESSES" ] && \
   [ "$(python3 -c "print(int(float('$BAL_A')))")" -eq "$EXPECTED_BAL_A" ] && \
   [ "$(python3 -c "print(int(float('$BAL_B')))")" -eq "$EXPECTED_BAL_B" ]; then
  echo "PASS: wallet locking held under concurrent load."
  exit 0
else
  echo "FAIL: balances don't reconcile — concurrent transfers are not safely serialized."
  exit 1
fi
