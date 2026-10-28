param([ValidateSet('inspect','prepare','publish')][string]$Action='inspect')
$ErrorActionPreference='Stop'
$credential=Import-Clixml -LiteralPath (Join-Path $env:LOCALAPPDATA 'PersonalSite\deploy\cloudflare.xml')
if($credential.UserName -ne 'my1ab.fyi'){throw 'Unexpected credential scope'}
$pointer=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($credential.Password)
$info=[Diagnostics.ProcessStartInfo]::new()
$info.FileName=(Get-Command node).Source
$info.Arguments='"'+(Join-Path $PSScriptRoot 'cloudflare_guandan.mjs')+'" '+$Action
$info.UseShellExecute=$false;$info.CreateNoWindow=$true
$info.RedirectStandardInput=$true;$info.RedirectStandardOutput=$true;$info.RedirectStandardError=$true
$child=[Diagnostics.Process]::new();$child.StartInfo=$info
try{
  $null=$child.Start()
  $out=$child.StandardOutput.ReadToEndAsync();$err=$child.StandardError.ReadToEndAsync()
  $child.StandardInput.WriteLine((@{token=[Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)}|ConvertTo-Json -Compress))
  $child.StandardInput.Close();$child.WaitForExit()
  Write-Output $out.GetAwaiter().GetResult()
  if($child.ExitCode){Write-Output $err.GetAwaiter().GetResult();throw 'Cloudflare helper failed'}
}finally{[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer);$credential=$null;$child.Dispose()}
