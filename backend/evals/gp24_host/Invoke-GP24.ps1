param([ValidateSet('StaticCheck','Execute')][string]$Mode='StaticCheck',[string]$ApprovedManifestSha256='',[string]$ApprovedAuthorizationSha256='')
$ErrorActionPreference='Stop'
$root=$PSScriptRoot
function Read-Json($path){Get-Content -LiteralPath $path -Raw -Encoding UTF8|ConvertFrom-Json}
function Sha($path){(Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()}
$manifestPath=Join-Path $root 'PACKAGE_MANIFEST.json'
$manifest=Read-Json $manifestPath;$manifestSha=Sha $manifestPath
function Verify-Files {
  foreach($entry in $manifest.files.PSObject.Properties){
    $path=[IO.Path]::GetFullPath((Join-Path $root $entry.Name))
    if(!$path.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase) -or !(Test-Path -LiteralPath $path) -or (Sha $path) -cne $entry.Value){throw 'PACKAGE_HASH_MISMATCH'}
  }
  foreach($entry in $manifest.references){if(!(Test-Path -LiteralPath $entry.path) -or (Sha $entry.path) -cne $entry.sha256){throw 'REFERENCE_HASH_MISMATCH'}}
}
Verify-Files
$c=Read-Json (Join-Path $root 'CONTRACT.json');$auth=Read-Json (Join-Path $root 'EXECUTION_AUTH.json')
$plan=Read-Json (Join-Path $root 'PLAN.json')
if($c.root -cne $root -or $c.run_id -notmatch '^noie-gp24-web-20261120-[a-f0-9]{8}$' -or $c.run_directory -cne (Join-Path $root "runs\$($c.run_id)")){throw 'NAMESPACE_MISMATCH'}
if($c.origin -cne "http://127.0.0.1:$($c.port)" -or $c.port -ne 19524){throw 'ORIGIN_MISMATCH'}
if($c.headless -ne $true -or $c.chromium_sandbox -ne $true -or @($c.extra_launch_args).Count -ne 0){throw 'BROWSER_OPTIONS_CHANGED'}
if($c.overall_timeout_seconds -ne 600 -or $c.outer_wait_seconds -ne 630 -or $c.launch_timeout_ms -ne 15000 -or $c.page_timeout_seconds -ne 20){throw 'TIMEOUT_MISMATCH'}
if($c.execution_count -ne 1 -or $c.retries -ne 0 -or $auth.execution_count -ne 1 -or $auth.retries -ne 0){throw 'SINGLE_RUN_MISMATCH'}
if($auth.resources.localhost_servers -ne 1 -or $auth.resources.browser_sessions -ne 1 -or $auth.resources.Docker -ne 0 -or $auth.resources.Native -ne 0 -or ($auth.resources.ports -join ',') -cne '19524'){throw 'RESOURCE_SCOPE_MISMATCH'}
if($auth.manifest_sha256 -cne $manifestSha -or $auth.run_id -cne $c.run_id -or $auth.result_path -cne $c.run_directory -or $auth.product_commit -cne $c.product_commit){throw 'AUTH_BINDING_MISMATCH'}
if(($auth.case_ids -join ',') -cne (($plan.cases|ForEach-Object {$_.case_id}) -join ',')){throw 'CASE_SCOPE_MISMATCH'}
$now=[DateTimeOffset]::UtcNow
if($now -lt [DateTimeOffset]::Parse($auth.issued_utc) -or $now -ge [DateTimeOffset]::Parse($auth.expires_utc)){throw 'AUTH_EXPIRED_OR_NOT_VALID'}
if((Test-Path -LiteralPath (Join-Path $root 'execution.used.json')) -or (Test-Path -LiteralPath $c.run_directory)){throw 'ALREADY_USED_NO_RETRY'}
if((Get-Item -LiteralPath $c.browser_path).VersionInfo.FileVersion -cne $c.browser_version){throw 'BROWSER_VERSION_CHANGED'}
if($Mode -eq 'StaticCheck'){
  @{status='READY_FOR_SINGLE_USER_HOST_EXECUTION';manifest_sha256=$manifestSha;run_id=$c.run_id;result_path=$c.run_directory;actual_sessions=0}|ConvertTo-Json -Compress
  exit 0
}
if($ApprovedManifestSha256 -cne $manifestSha){throw 'APPROVED_MANIFEST_MISMATCH'}
if($ApprovedAuthorizationSha256 -cne (Sha (Join-Path $root 'EXECUTION_AUTH.json'))){throw 'APPROVED_AUTHORIZATION_MISMATCH'}
$stream=[IO.File]::Open((Join-Path $root 'execution.used.json'),[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
try{
  $nonceSha=[Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($auth.nonce))
  $used=@{run_id=$c.run_id;manifest_sha256=$manifestSha;authorization_sha256=$ApprovedAuthorizationSha256;nonce_sha256=([BitConverter]::ToString($nonceSha)).Replace('-','').ToLowerInvariant();consumed_utc=$now.ToString('o');attempts=1;retries=0}
  $bytes=[Text.Encoding]::UTF8.GetBytes(($used|ConvertTo-Json));$stream.Write($bytes,0,$bytes.Length);$stream.Flush()
}finally{$stream.Dispose()}
foreach($name in @('results','logs','tmp','screenshots')){[void][IO.Directory]::CreateDirectory((Join-Path $c.run_directory $name))}
$begin=[DateTime]::UtcNow;$proc=$null;$started=$false;$exitCode=1
try{
  if(@([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()|Where-Object Port -eq $c.port).Count -ne 0){throw 'SELECTED_PORT_OCCUPIED_NO_FALLBACK'}
  $start=[Diagnostics.ProcessStartInfo]::new();$start.FileName=$c.backend_python
  $start.Arguments='-I -u -B "'+(Join-Path $root 'host_session.py')+'" --supervisor'
  $start.UseShellExecute=$false;$start.CreateNoWindow=$true;$start.RedirectStandardOutput=$true;$start.RedirectStandardError=$true
  $start.EnvironmentVariables['PYTHONDONTWRITEBYTECODE']='1'
  $proc=[Diagnostics.Process]::new();$proc.StartInfo=$start
  Write-Host ('GP24_HOST_START run='+$c.run_id)
  [void]$proc.Start();$started=$true;$stdout=$proc.StandardOutput.ReadToEndAsync();$stderr=$proc.StandardError.ReadToEndAsync()
  if(!$proc.WaitForExit(630000)){
    $file=Join-Path $c.run_directory 'results\SUPERVISOR_IDENTITY.json'
    if(Test-Path -LiteralPath $file){
      $id=Read-Json $file;$owned=Get-Process -Id $id.pid -ErrorAction SilentlyContinue
      if($id.run_id -eq $c.run_id -and $owned -and $owned.Path -eq $id.process_image -and $owned.StartTime.ToUniversalTime().ToFileTimeUtc() -eq [long]$id.created_filetime -and $owned.StartTime.ToUniversalTime() -ge $begin){$owned.Kill();[void]$owned.WaitForExit(3000)}
    }
    throw 'HOST_TIMEOUT_NO_RETRY_CLEANUP_UNCONFIRMED'
  }
  $stdout.Result|Set-Content -LiteralPath (Join-Path $c.run_directory 'logs\host-stdout-safe.log') -Encoding UTF8
  $stderr.Result|Set-Content -LiteralPath (Join-Path $c.run_directory 'logs\host-stderr-safe.log') -Encoding UTF8
  $diagnostic=Read-Json (Join-Path $c.run_directory 'results\DIAGNOSTIC_RESULT.json');$child=$diagnostic.child_result
  Verify-Files
  $passed=$proc.ExitCode -eq 0 -and $diagnostic.cleanup_verified -and $child.GP24 -eq 'PASS' -and $child.port_released
  $exitCode=if($passed){0}else{1}
  $answer=@{status=$(if($passed){'PASS_GP24_HTTP_WEB_PENDING_EVIDENCE_AUDIT'}else{'HOLD'});run_id=$c.run_id;supervisor_exit=$proc.ExitCode;counts=$child.counts;cleanup_verified=$diagnostic.cleanup_verified;port_released=$child.port_released;product_integrity=$true;retries=0;Native='NOT_RUN';GP24='REQUIRES_FINAL_EVIDENCE_REVIEW'}
  $answer|ConvertTo-Json -Depth 8|Set-Content -LiteralPath (Join-Path $c.run_directory 'results\HOST_RESULT.json') -Encoding UTF8
  $answer|ConvertTo-Json -Depth 8 -Compress|Write-Host
}catch{
  $failure=@{status='HOLD';run_id=$c.run_id;stage='POWERSHELL_HOST';error_type=$_.Exception.GetType().Name;error_code=$(if($_.Exception.Message -match '^[A-Z_]+$'){$_.Exception.Message}else{'REDACTED'});cleanup='UNKNOWN_UNLESS_DIAGNOSTIC_PROVES';retries=0}
  $failure|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $c.run_directory 'results\HOST_FAILURE.json') -Encoding UTF8
  $failure|ConvertTo-Json -Compress|Write-Host
}finally{
  $observer=@{run_id=$c.run_id;observed_supervisor_exit=$(if($proc -and $started -and $proc.HasExited){$proc.ExitCode}else{$null});wrapper_return_code=$exitCode;wrapper_return_is_code_path_not_external_observation=$true;started_utc=$begin.ToString('o');ended_utc=[DateTime]::UtcNow.ToString('o');automatic_retries=0}
  $observer|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $c.run_directory 'results\POWERSHELL_RESULT.json') -Encoding UTF8
  if($proc){$proc.Dispose()}
}
exit $exitCode
