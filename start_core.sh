#!/usr/bin/env bash
# Helper to ensure run_stack.sh is executable and start both stacks at once.
set -e
BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
chmod +x "$BASE_DIR/run_stack.sh"
exec "$BASE_DIR/run_stack.sh" --stack both "$@"
