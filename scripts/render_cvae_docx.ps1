$ErrorActionPreference = "Stop"
$pythonPath = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
$renderScript = Join-Path $env:USERPROFILE ".codex\plugins\cache\openai-primary-runtime\documents\26.805.11740\skills\documents\render_docx.py"
$documentPath = "\\wsl.localhost\Ubuntu-22.04\home\shiqiany\AIagent\GlassCrewAgent\MatOptAgent_current_hierarchical_CVAE_rewrite_v3.docx"
$outputPath = "\\wsl.localhost\Ubuntu-22.04\home\shiqiany\AIagent\GlassCrewAgent\rendered_cvae_v3"
& $pythonPath $renderScript $documentPath --output_dir $outputPath --emit_pdf --verbose
