$ErrorActionPreference = "Stop"
$docPath = "\\wsl.localhost\Ubuntu-22.04\home\shiqiany\AIagent\GlassCrewAgent\MatOptAgent_current_hierarchical_CVAE_rewrite_v3.docx"
$pdfPath = "\\wsl.localhost\Ubuntu-22.04\home\shiqiany\AIagent\GlassCrewAgent\rendered_cvae_v3\MatOptAgent_current_hierarchical_CVAE_rewrite_v3.pdf"
$outputDir = Split-Path $pdfPath -Parent
New-Item -ItemType Directory -Path $outputDir -Force | Out-Null
$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
try {
    $doc = $word.Documents.Open($docPath, $false, $true)
    foreach ($story in $doc.StoryRanges) {
        try { $story.Fields.Update() | Out-Null } catch {}
    }
    $pages = $doc.ComputeStatistics(2)
    $words = $doc.ComputeStatistics(0)
    $doc.ExportAsFixedFormat($pdfPath, 17)
    Write-Output ("pages=" + $pages)
    Write-Output ("words=" + $words)
    Write-Output ("pdf=" + $pdfPath)
    $doc.Close($false)
}
finally {
    $word.Quit()
    [System.Runtime.InteropServices.Marshal]::ReleaseComObject($word) | Out-Null
}
