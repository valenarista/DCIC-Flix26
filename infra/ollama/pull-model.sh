#!/bin/sh
set -e
if ollama list | awk 'NR>1 {print $1}' | grep -qx "$LLM_MODEL"; then
  echo "Modelo $LLM_MODEL ya presente en el volumen"
else
  ollama pull "$LLM_MODEL"
fi
