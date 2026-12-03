<# 
.SYNOPSIS
    Jarvis Voice Assistant - PowerShell Launcher

.DESCRIPTION
    Starts Jarvis with virtual environment management and dependency installation.
#>

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "   Jarvis - Voice Assistant" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

# Check if virtual environment exists
if (-not (Test-Path "venv")) {
    Write-Host "Creating virtual environment..." -ForegroundColor Yellow
    python -m venv venv
    Write-Host ""
}

# Activate virtual environment
Write-Host "Activating virtual environment..." -ForegroundColor Yellow
& "venv\Scripts\Activate.ps1"

# Install/upgrade dependencies
Write-Host "Installing dependencies..." -ForegroundColor Yellow
python -m pip install --upgrade pip > $null 2>&1
pip install -r requirements.txt

Write-Host ""
Write-Host "Starting Jarvis..." -ForegroundColor Green
Write-Host "Wake word: `"Jarvis`"" -ForegroundColor Cyan
Write-Host "Press Ctrl+C to stop" -ForegroundColor Cyan
Write-Host ""

try {
    python jarvis.py
}
catch {
    Write-Host "Error: $_" -ForegroundColor Red
}
finally {
    Write-Host ""
    Write-Host "Jarvis stopped." -ForegroundColor Yellow
    Read-Host "Press Enter to exit"
}