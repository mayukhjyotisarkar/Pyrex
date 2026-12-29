<#
.SYNOPSIS
    Starts Pyrex's local single-node MongoDB replica set (rs0) on 127.0.0.1:27018
    using portable workspace-relative paths and idempotently initiates the replica set
    so multi-document ACID transactions work identically to MongoDB Atlas.
#>
param(
    [int]$Port = 27018,
    [string]$ReplSet = "rs0",
    [switch]$Foreground
)

$ErrorActionPreference = "Stop"
$BackendDir = Split-Path -Parent $PSScriptRoot
$DataDir = Join-Path $BackendDir ".mongodb-rs0"
$LogPath = Join-Path $DataDir "mongod.log"
$ConfigPath = Join-Path $BackendDir "mongod.rs0.conf"
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) { $PythonExe = "python" }

New-Item -ItemType Directory -Force -Path $DataDir | Out-Null

# Locate mongod.exe dynamically on PATH or standard Program Files install
$MongodExe = (Get-Command mongod -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1)
if (-not $MongodExe) {
    $Candidates = Get-ChildItem "C:\Program Files\MongoDB\Server" -Recurse -Filter "mongod.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending
    if ($Candidates) { $MongodExe = $Candidates[0].FullName }
}
if (-not $MongodExe) {
    throw "mongod.exe not found on PATH or under C:\Program Files\MongoDB\Server."
}

$AlreadyListening = $false
try {
    $tcp = New-Object System.Net.Sockets.TcpClient
    $tcp.Connect("127.0.0.1", $Port)
    $tcp.Close()
    $AlreadyListening = $true
} catch {
    $AlreadyListening = $false
}

if (-not $AlreadyListening) {
    Write-Host "Starting local MongoDB replica set '$ReplSet' on 127.0.0.1:$Port using $MongodExe ..."
    $MongodArgs = @(
        "--config", $ConfigPath,
        "--dbpath", $DataDir,
        "--logpath", $LogPath,
        "--logappend",
        "--port", "$Port",
        "--replSet", $ReplSet
    )
    if ($Foreground) {
        & $MongodExe @MongodArgs
        exit $LASTEXITCODE
    }
    # Start-Process joins ArgumentList into one command line. Quote paths because
    # the workspace directory can contain spaces (for example, `PYREX 😺`).
    $MongodArgLine = '--config "{0}" --dbpath "{1}" --logpath "{2}" --logappend --port {3} --replSet "{4}"' -f `
        $ConfigPath, $DataDir, $LogPath, $Port, $ReplSet
    Start-Process -FilePath $MongodExe -ArgumentList $MongodArgLine -WindowStyle Hidden

    $Deadline = [DateTime]::UtcNow.AddSeconds(30)
    do {
        $tcp = $null
        try {
            $tcp = New-Object System.Net.Sockets.TcpClient
            $tcp.Connect("127.0.0.1", $Port)
            $AlreadyListening = $true
        } catch {
            Start-Sleep -Milliseconds 500
        } finally {
            if ($tcp) { $tcp.Dispose() }
        }
    } while (-not $AlreadyListening -and [DateTime]::UtcNow -lt $Deadline)
    if (-not $AlreadyListening) {
        throw "mongod.exe did not start listening on 127.0.0.1:$Port within 30 seconds. Check $LogPath."
    }
} else {
    Write-Host "MongoDB is already listening on 127.0.0.1:$Port."
}

# Initiate replica set idempotently and wait for PRIMARY election
$InitScript = @"
import sys, time
from pymongo import MongoClient
from pymongo.errors import OperationFailure

client = MongoClient("mongodb://127.0.0.1:$Port/?directConnection=true", serverSelectionTimeoutMS=10000)
try:
    status = client.admin.command("replSetGetStatus")
    print(f"Replica set already initialized: {status.get('set')} (myState={status.get('myState')})")
except OperationFailure:
    print("Initiating single-node replica set '$ReplSet'...")
    client.admin.command(
        "replSetInitiate",
        {"_id": "$ReplSet", "members": [{"_id": 0, "host": "127.0.0.1:$Port"}]},
    )

deadline = time.time() + 30
while time.time() < deadline:
    hello = client.admin.command("hello")
    if hello.get("isWritablePrimary") and hello.get("setName") == "$ReplSet":
        print("Replica set '$ReplSet' is PRIMARY and ready for ACID transactions on 127.0.0.1:$Port.")
        sys.exit(0)
    time.sleep(0.5)

print("Timed out waiting for replica set PRIMARY.", file=sys.stderr)
sys.exit(1)
"@

$InitScript | & $PythonExe -
if ($LASTEXITCODE -ne 0) {
    throw "Failed to initialize replica set '$ReplSet'."
}
