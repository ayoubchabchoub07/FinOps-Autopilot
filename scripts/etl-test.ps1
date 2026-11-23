$ErrorActionPreference = 'Stop'
& python "$PSScriptRoot/etl.py" test
exit $LASTEXITCODE
