param(
    [Parameter(Mandatory = $true)][string]$SubscriptionId,
    [Parameter(Mandatory = $true)][string]$BackendRef,
    [Parameter(Mandatory = $true)][string]$FrontendRef,
    [Parameter(Mandatory = $true)][string]$SshPublicKey,
    [string]$AzCommand = 'az',
    [string]$Location = 'eastus2',
    [string]$ResourceGroup = 'rg-finanzen-cloud',
    [string]$DnsLabel = 'finanzen-2620-9199',
    [string]$Size = 'Standard_B2s'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$outputDir = Join-Path $repoRoot 'reports/cloud'
New-Item -ItemType Directory -Force -Path $outputDir | Out-Null
if ($BackendRef -notmatch '^[a-f0-9]{40}$' -or $FrontendRef -notmatch '^[a-f0-9]{40}$') {
    throw 'Use published full Git commit SHA values.'
}
if ($DnsLabel -notmatch '^[a-z][a-z0-9-]{1,61}[a-z0-9]$') { throw 'Invalid DNS label.' }
if (!(Test-Path -LiteralPath $SshPublicKey)) { throw 'SSH public key file not found.' }
function Invoke-Azure {
    param([string[]]$Arguments)
    $result = & $AzCommand @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Azure command failed: $($Arguments[0..1] -join ' ')" }
    return $result
}
Invoke-Azure -Arguments @('account', 'set', '--subscription', $SubscriptionId)
$subscription = Invoke-Azure -Arguments @('rest', '--method', 'get', '--url', "https://management.azure.com/subscriptions/${SubscriptionId}?api-version=2022-12-01", '-o', 'json') | ConvertFrom-Json
if ($subscription.state -ne 'Enabled' -or $subscription.subscriptionPolicies.spendingLimit -ne 'On') {
    throw 'Expected an enabled credit subscription with its spending limit On.'
}
$domain = "$DnsLabel.$Location.cloudapp.azure.com"
$bootstrap = (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'cloud-init.sh') -Raw).Replace('__BACK_REF__', $BackendRef).Replace('__FRONT_REF__', $FrontendRef).Replace('__DOMAIN__', $domain)
$bootstrapPath = Join-Path $outputDir 'cloud-init.generated.sh'
[IO.File]::WriteAllText($bootstrapPath, $bootstrap.Replace("`r`n", "`n"), [Text.UTF8Encoding]::new($false))
$tags = @('project=FinanZen', 'purpose=academic-demo', 'owner=Rodrigo-Oblitas')
Invoke-Azure -Arguments (@('group', 'create', '--name', $ResourceGroup, '--location', $Location, '--tags') + $tags + @('-o', 'none'))
Invoke-Azure -Arguments @('network', 'nsg', 'create', '-g', $ResourceGroup, '-n', 'finanzen-nsg', '-l', $Location, '-o', 'none')
Invoke-Azure -Arguments @('network', 'nsg', 'rule', 'create', '-g', $ResourceGroup, '--nsg-name', 'finanzen-nsg', '-n', 'Allow-Web-HTTPS', '--priority', '100', '--direction', 'Inbound', '--access', 'Allow', '--protocol', 'Tcp', '--source-address-prefixes', '*', '--destination-port-ranges', '80', '443', '-o', 'none')
Invoke-Azure -Arguments @('network', 'vnet', 'create', '-g', $ResourceGroup, '-n', 'finanzen-vnet', '-l', $Location, '--address-prefixes', '10.42.0.0/16', '--subnet-name', 'finanzen-subnet', '--subnet-prefixes', '10.42.1.0/24', '-o', 'none')
Invoke-Azure -Arguments @('network', 'public-ip', 'create', '-g', $ResourceGroup, '-n', 'finanzen-ip', '-l', $Location, '--sku', 'Standard', '--allocation-method', 'Static', '--dns-name', $DnsLabel, '-o', 'none')
Invoke-Azure -Arguments @('network', 'nic', 'create', '-g', $ResourceGroup, '-n', 'finanzen-nic', '-l', $Location, '--vnet-name', 'finanzen-vnet', '--subnet', 'finanzen-subnet', '--network-security-group', 'finanzen-nsg', '--public-ip-address', 'finanzen-ip', '-o', 'none')
Invoke-Azure -Arguments (@('vm', 'create', '-g', $ResourceGroup, '-n', 'finanzen-vm', '-l', $Location, '--nics', 'finanzen-nic', '--image', 'Ubuntu2404', '--size', $Size, '--admin-username', 'finanzen', '--authentication-type', 'ssh', '--ssh-key-values', $SshPublicKey, '--custom-data', $bootstrapPath, '--storage-sku', 'StandardSSD_LRS', '--os-disk-size-gb', '32', '--security-type', 'Standard', '--tags') + $tags + @('-o', 'none'))
$inventory = Invoke-Azure -Arguments @('resource', 'list', '-g', $ResourceGroup, '--query', '[].{name:name,type:type,location:location}', '-o', 'json')
[IO.File]::WriteAllText((Join-Path $outputDir 'azure-resources.json'), ($inventory -join "`n"), [Text.UTF8Encoding]::new($false))
$state = [ordered]@{ resourceGroup = $ResourceGroup; location = $Location; vm = 'finanzen-vm'; domain = $domain; baseUrl = "https://$domain"; backendRef = $BackendRef; frontendRef = $FrontendRef }
$state | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $outputDir 'deployment.json') -Encoding UTF8
Write-Output "VM created. cloud-init continues installing Docker and starting FinanZen. URL: https://$domain"
