#!/bin/sh
opa run --server --addr 127.0.0.1:8181 policy &
python -m uvicorn engine.api:app --host 127.0.0.1 --port 8000 &
cd web && exec node node_modules/next/dist/bin/next start -H 0.0.0.0 -p 7860
