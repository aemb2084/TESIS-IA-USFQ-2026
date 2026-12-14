<#
.SYNOPSIS
  Autoriza el ejecutable de mcp-tia en la lista de permitidos de TIA Portal Openness V20.

.DESCRIPTION
  TIA Portal autoriza cada programa que usa Openness por su ruta, su fecha de modificacion y su
  hash. Cuando PlcMcp.Tia.exe se recompila, deja de coincidir y TIA Portal vuelve a mostrar el
  dialogo de acceso; sin nadie que responda, la sesion no abre.
  Este script escribe la misma entrada que crea el boton
  "Si a todos" de ese dialogo, para poder dejar corridas sin atender.

  Es un cambio de seguridad del equipo: lo ejecuta el autor, a mano y como administrador, despues
  de compilar. El agente y las pruebas nunca lo ejecutan.

.EXAMPLE
  dotnet build PlcMcp.slnx
  powershell -ExecutionPolicy Bypass -File scripts\allow-openness.ps1

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\allow-openness.ps1 -WhatIf
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    # Ejecutable que se autoriza. Por defecto, mcp-tia compilado en Debug.
    [string]$Executable = '',
    [string]$PortalVersion = '20.0'
)

$ErrorActionPreference = 'Stop'

if (-not $Executable) {
    $root = Split-Path -Parent $MyInvocation.MyCommand.Path
    $Executable = Join-Path $root '..\servers\tia\PlcMcp.Tia\bin\Debug\net48\PlcMcp.Tia.exe'
}

$file = Get-Item -LiteralPath $Executable
$modified = $file.LastWriteTimeUtc.ToString('yyyy/MM/dd HH:mm:ss.fff', [System.Globalization.CultureInfo]::InvariantCulture)

$sha = [System.Security.Cryptography.SHA256]::Create()
$stream = [System.IO.File]::OpenRead($file.FullName)
try {
    $hash = [System.Convert]::ToBase64String($sha.ComputeHash($stream))
}
finally {
    $stream.Dispose()
    $sha.Dispose()
}

$key = "HKLM:\SOFTWARE\Siemens\Automation\Openness\$PortalVersion\Whitelist\$($file.Name)\Entry"

Write-Host "Ejecutable:    $($file.FullName)"
Write-Host "Modificado:    $modified (UTC)"
Write-Host "Clave:         $key"

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -and -not $WhatIfPreference) {
    throw 'Hace falta una consola de PowerShell abierta como administrador.'
}

if ($PSCmdlet.ShouldProcess($key, 'Autorizar el ejecutable en TIA Portal Openness')) {
    New-Item -Path $key -Force | Out-Null
    Set-ItemProperty -Path $key -Name 'Path' -Value $file.FullName -Type String
    Set-ItemProperty -Path $key -Name 'DateModified' -Value $modified -Type String
    Set-ItemProperty -Path $key -Name 'FileHash' -Value $hash -Type String
    Write-Host 'Autorizado. Repita este script cada vez que recompile mcp-tia.'
}
