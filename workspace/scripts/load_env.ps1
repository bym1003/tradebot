<# 
    MULTAGENT / OPENCLAW — PowerShell .env 載入腳本

    使用方式:
        . D:/multAgent/workspace/scripts/load_env.ps1
    
    之後就可以用 $env:OPENAI_API_KEY 等變數
#>

$envFile = Join-Path (Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent)) ".env"

if (-Not (Test-Path $envFile)) {
    Write-Warning "[load_env] .env 不存在: $envFile"
    return
}

$count = 0
Get-Content $envFile | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
        $parts = $line -split "=", 2
        $key = $parts[0].Trim()
        $val = $parts[1].Trim()
        # 移除引號
        if ($val.Length -ge 2 -and $val[0] -eq $val[-1] -and ($val[0] -eq '"' -or $val[0] -eq "'")) {
            $val = $val.Substring(1, $val.Length - 2)
        }
        [System.Environment]::SetEnvironmentVariable($key, $val, "Process")
        $count++
    }
}

Write-Host "[load_env] ✅ 已載入 $count 個環境變數 from $envFile" -ForegroundColor Green
