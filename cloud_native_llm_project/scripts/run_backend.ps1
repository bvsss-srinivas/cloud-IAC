Set-Location "$PSScriptRoot\..\backend"
if (!(Test-Path ".venv")) { 
    Write-Host "Creating virtual environment..." -ForegroundColor Cyan
    python -m venv --system-site-packages .venv 
}
.\.venv\Scripts\Activate.ps1
if (!(Test-Path ".env")) { Copy-Item .env.example .env }
Write-Host "Starting VGR-IaC Backend on http://localhost:8000..." -ForegroundColor Green
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
