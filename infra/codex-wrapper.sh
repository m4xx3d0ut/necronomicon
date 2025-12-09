#!/bin/bash
# Wrapper to invoke Codex CLI inside the container with the mounted package.
exec /usr/bin/nodejs /usr/local/lib/node_modules/@openai/codex/bin/codex.js "$@"
