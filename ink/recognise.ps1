$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
try {
    Add-Type -Path "$env:CommonProgramFiles/Microsoft Shared/Ink/Microsoft.Ink.dll"
    $recognisers = [Microsoft.Ink.Recognizers]::new()
    $languages = @{'zh-Hans'=2052; 'zh-Hant'=1028; ja=1041; ko=1042; en=2057; 'en-US'=1033; de=1031}
    $available = @{}
    foreach ($item in $recognisers) {
        foreach ($key in $languages.Keys) {
            if ($item.Languages -contains $languages[$key]) { $available[$key] = $item }
        }
    }
    $request = [Console]::ReadLine() | ConvertFrom-Json
    if ($request.list) {
        ConvertTo-Json -InputObject @($available.Keys | Sort-Object) -Compress
        exit 0
    }
    if (-not $available.ContainsKey($request.language)) { exit 3 }
    $ink = [Microsoft.Ink.Ink]::new()
    try {
        foreach ($line in $request.strokes) {
            $points = [Drawing.Point[]]::new($line.Count)
            for ($j = 0; $j -lt $line.Count; $j++) {
                $points[$j] = [Drawing.Point]::new($line[$j][0], $line[$j][1])
            }
            $null = $ink.CreateStroke($points)
        }
        $context = $available[$request.language].CreateRecognizerContext()
        try {
            $context.Strokes = $ink.Strokes
            $status = [Microsoft.Ink.RecognitionStatus]::NoError
            $result = $context.Recognize([ref]$status)
            if ($status -ne [Microsoft.Ink.RecognitionStatus]::NoError -or $null -eq $result) { exit 4 }
            ConvertTo-Json -InputObject @{text=$result.TopString; language=$request.language} -Compress
        } finally { $context.Dispose() }
    } finally { $ink.Dispose() }
} catch { exit 2 }
