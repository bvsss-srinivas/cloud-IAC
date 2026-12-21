#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/../backend"
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -c "from checkov.main import Checkov; print('Checkov Python package is available')"
[ -f .env ] || cp .env.example .env
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
