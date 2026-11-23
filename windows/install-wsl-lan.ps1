param(
    [Parameter(Mandatory=$true)]
    [string]$InterfaceAlias,
    [ValidateRange(1,65535)]
    [int[]]$Ports = @(9118,8090,9120,9121),
    [string]$ResultPath
)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not (New-Object Security.Principal.WindowsPrincipal($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this script as Administrator: Windows port forwarding and firewall rules require elevation.'
}
try {
    $addresses = @(Get-NetIPAddress -InterfaceAlias $InterfaceAlias -AddressFamily IPv4 | Where-Object { $_.AddressState -eq 'Preferred' -and $_.IPAddress -notlike '169.254.*' })
    if ($addresses.Count -ne 1) { throw 'Select an interface with exactly one preferred IPv4 address.' }
    $address = $addresses[0]
    $listen = $address.IPAddress
    $bytes = [Net.IPAddress]::Parse($listen).GetAddressBytes()
    if (-not ($bytes[0] -eq 10 -or ($bytes[0] -eq 172 -and $bytes[1] -ge 16 -and $bytes[1] -le 31) -or ($bytes[0] -eq 192 -and $bytes[1] -eq 168))) {
        throw 'Only a private home/LAN IPv4 interface can be published.'
    }
    $network = for ($i=0; $i -lt 4; $i++) {
        $bits = [Math]::Max(0,[Math]::Min(8,$address.PrefixLength-8*$i))
        $mask = if ($bits -eq 0) { 0 } else { 256-[int][Math]::Pow(2,8-$bits) }
        [int]$bytes[$i] -band $mask
    }
    $subnet = ($network -join '.') + '/' + $address.PrefixLength
    $registry = 'HKLM:\SYSTEM\CurrentControlSet\Services\PortProxy\v4tov4\tcp'
    foreach ($port in $Ports) {
        $entry = $listen + '/' + $port
        $existing = Get-ItemPropertyValue -LiteralPath $registry -Name $entry -ErrorAction SilentlyContinue
        if ($existing -and $existing -ne ('127.0.0.1/'+$port)) { throw "Port $port has a different existing forwarding rule; no overwrite allowed." }
    }
    Start-Service iphlpsvc
    foreach ($port in $Ports) {
        # Bind only the selected LAN address. A wildcard would capture loopback
        # and could recurse; WSL's localhost relay remains independently owned.
        & netsh interface portproxy add v4tov4 "listenaddress=$listen" "listenport=$port" 'connectaddress=127.0.0.1' "connectport=$port" protocol=tcp | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Failed to forward port $port" }
    }
    $ruleName = 'HomeCinema-WSL-HomeLAN'
    $rule = Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue
    if ($rule) {
        $rule | Set-NetFirewallRule -Enabled True -Direction Inbound -Action Allow -Profile Any -InterfaceAlias $InterfaceAlias
        $rule | Get-NetFirewallPortFilter | Set-NetFirewallPortFilter -Protocol TCP -LocalPort $Ports
        $rule | Get-NetFirewallAddressFilter | Set-NetFirewallAddressFilter -LocalAddress $listen -RemoteAddress $subnet
    } else {
        New-NetFirewallRule -Name $ruleName -DisplayName 'HomeCinema: home LAN to WSL' -Group 'HomeCinema LAN' `
            -Direction Inbound -Action Allow -Enabled True -Protocol TCP -LocalPort $Ports `
            -LocalAddress $listen -RemoteAddress $subnet -InterfaceAlias $InterfaceAlias -Profile Any | Out-Null
    }
    $result = @{ok=$true;address=$listen;subnet=$subnet;ports=$Ports;target='127.0.0.1'}
} catch {
    $result = @{ok=$false;error=$_.Exception.Message}
}
if ($ResultPath) { $result | ConvertTo-Json | Set-Content -LiteralPath $ResultPath -Encoding UTF8 }
$result | ConvertTo-Json
if (-not $result.ok) { exit 1 }
