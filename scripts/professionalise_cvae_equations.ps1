$ErrorActionPreference = "Stop"
$docPath = "\\wsl.localhost\Ubuntu-22.04\home\shiqiany\AIagent\GlassCrewAgent\MatOptAgent_current_hierarchical_CVAE_rewrite_v3.docx"
$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
try {
    $doc = $word.Documents.Open($docPath, $false, $false)
    $count = $doc.OMaths.Count
    for ($index = 1; $index -le $count; $index++) {
        $doc.OMaths.Item($index).BuildUp()
    }
    $doc.Save()
    Write-Output ("equations_built_up=" + $count)
    $doc.Close($false)
}
finally {
    $word.Quit()
    [System.Runtime.InteropServices.Marshal]::ReleaseComObject($word) | Out-Null
}
