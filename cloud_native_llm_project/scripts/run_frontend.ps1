Set-Location "$PSScriptRoot\..\frontend"
if (!(Test-Path ".env")) { Copy-Item .env.example .env }
if (!(Test-Path "node_modules")) {
    Write-Host "Installing frontend dependencies..." -ForegroundColor Cyan
    npm install
}
Write-Host "Starting VGR-IaC Frontend on http://localhost:5173..." -ForegroundColor Green
npm run dev
