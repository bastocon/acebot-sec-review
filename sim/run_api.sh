#!/bin/bash
# Start the real search API (sanitised copy) on localhost with an empty, throwaway database.
set -euo pipefail
cd "$(dirname "$0")/runtime/api"
rm -f data/rag.db data/faiss.index
export KMP_DUPLICATE_LIB_OK=TRUE OMP_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false
export API_TOKEN=sim-search-token DB_PATH="$PWD/data/rag.db" SCHEMA_PATH="$PWD/schema.sql" \
       FAISS_INDEX_PATH="$PWD/data/faiss.index" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
exec ../../.venv/bin/uvicorn shim:app --host 127.0.0.1 --port 8000
