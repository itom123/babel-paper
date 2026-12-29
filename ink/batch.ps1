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
    while ($null -ne ($line = [Console]::ReadLine())) {
        $request = $line | ConvertFrom-Json
        if ($request.list) {
            ConvertTo-Json -InputObject @($available.Keys | Sort-Object) -Compress
            continue
        }
        $ink = [Microsoft.Ink.Ink]::new()
        try {
            foreach ($stroke in $request.strokes) {
                $points = [Drawing.Point[]]::new($stroke.Count)
                for ($j = 0; $j -lt $stroke.Count; $j++) {
                    $points[$j] = [Drawing.Point]::new($stroke[$j][0], $stroke[$j][1])
                }
                $null = $ink.CreateStroke($points)
            }
            $results = @{}
            foreach ($lang in $request.languages) {
                if (-not $available.ContainsKey($lang)) { exit 3 }
                $context = $available[$lang].CreateRecognizerContext()
                try {
                    $context.Strokes = $ink.Strokes
                    $status = [Microsoft.Ink.RecognitionStatus]::NoError
                    $result = $context.Recognize([ref]$status)
                    if ($status -eq [Microsoft.Ink.RecognitionStatus]::NoError -and $null -ne $result) {
                        $results[$lang] = $result.TopString
                    }
                } catch { $results[$lang] = $null } finally { $context.Dispose() }
            }
            ConvertTo-Json -InputObject $results -Compress
        } finally { $ink.Dispose() }
    }
} catch { exit 2 }
