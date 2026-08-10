$ErrorActionPreference = "Stop"
$pdftoppm = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\bin\override\pdftoppm.cmd"
$pdfPath = "\\wsl.localhost\Ubuntu-22.04\home\shiqiany\AIagent\GlassCrewAgent\rendered_cvae_v3\MatOptAgent_current_hierarchical_CVAE_rewrite_v3.pdf"
$prefix = "\\wsl.localhost\Ubuntu-22.04\home\shiqiany\AIagent\GlassCrewAgent\rendered_cvae_v3\page"
& $pdftoppm -png -r 150 $pdfPath $prefix
