#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Instalador universal seguro do SolOS 1.0 para qualquer pendrive USB no Windows.
.EXAMPLE
    .\scripts\install-usb.ps1 -ListOnly
    .\scripts\install-usb.ps1 -DiskNumber 4 -ImagePath .\out\SolOS-1.0-cuda.img -ConfirmErase -CreateModelsPartition
#>
param(
    [switch] $ListOnly,
    [int] $DiskNumber = -1,
    [string] $ImagePath,
    [string] $ExpectedSha256,
    [switch] $ConfirmErase,
    [switch] $CreateModelsPartition
)
$ErrorActionPreference = 'Stop'

$usbDisks = @(Get-Disk | Where-Object {
    $_.BusType -eq 'USB' -and -not $_.IsBoot -and -not $_.IsSystem -and -not $_.IsReadOnly
})

if ($ListOnly -or $DiskNumber -lt 0) {
    Write-Host "Pendrives USB elegiveis:"
    if ($usbDisks.Count -eq 0) {
        Write-Host "  (nenhum pendrive USB encontrado)"
    } else {
        $usbDisks | Select-Object Number, FriendlyName, SerialNumber, @{N='SizeGB';E={[math]::Round($_.Size/1GB,2)}} | Format-Table -AutoSize
    }
    if ($ListOnly) { exit 0 }
    throw "Informe -DiskNumber N, -ImagePath <caminho.img> e -ConfirmErase para gravar."
}

$target = $usbDisks | Where-Object { $_.Number -eq $DiskNumber }
if (-not $target) {
    throw "Disco $DiskNumber nao e um pendrive USB elegivel (ou e disco de boot/sistema)."
}
if (-not $ConfirmErase) {
    throw "Operacao destrutiva bloqueada. Passe -ConfirmErase para confirmar que deseja apagar o Disco $DiskNumber ($($target.FriendlyName))."
}
if (-not $ImagePath -or -not (Test-Path -LiteralPath $ImagePath)) {
    throw "Imagem nao encontrada: $ImagePath"
}

$imgFull = (Resolve-Path -LiteralPath $ImagePath).Path
$imgInfo = Get-Item -LiteralPath $imgFull
if ($imgInfo.Length -gt $target.Size) {
    throw "Imagem ($($imgInfo.Length) bytes) maior que o pendrive ($($target.Size) bytes)."
}

if ($ExpectedSha256) {
    Write-Host "Verificando SHA-256 da imagem..."
    $actual = (Get-FileHash -LiteralPath $imgFull -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $ExpectedSha256.ToLowerInvariant()) {
        throw "SHA-256 divergente! Esperado=$ExpectedSha256 Obtido=$actual"
    }
}

Write-Host "Preparando Disco $DiskNumber ($($target.FriendlyName))..."
Clear-Disk -Number $DiskNumber -RemoveData -RemoveOEM -Confirm:$false -ErrorAction SilentlyContinue
Set-Disk -Number $DiskNumber -IsOffline $true

Add-Type -TypeDefinition @"
using System;
using System.IO;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
public static class RawUsbWriter {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern SafeFileHandle CreateFile(string path, uint access, int share, IntPtr sec, int mode, int flags, IntPtr tmpl);
    public static void WriteImage(string src, string dst) {
        using (var input = File.OpenRead(src))
        using (var h = CreateFile(dst, 0x40000000u, 0, IntPtr.Zero, 3, 0x20000000, IntPtr.Zero)) {
            if (h.IsInvalid) throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
            using (var output = new FileStream(h, FileAccess.Write, 4 * 1024 * 1024, false)) {
                byte[] buf = new byte[4 * 1024 * 1024];
                int read;
                while ((read = input.Read(buf, 0, buf.Length)) > 0) {
                    int aligned = ((read + 511) / 512) * 512;
                    if (aligned > read) Array.Clear(buf, read, aligned - read);
                    output.Write(buf, 0, aligned);
                }
                output.Flush(true);
            }
        }
    }
}
"@

try {
    Write-Host "Gravando $imgFull em \\.\PhysicalDrive$DiskNumber ..."
    [RawUsbWriter]::WriteImage($imgFull, "\\.\PhysicalDrive$DiskNumber")
} finally {
    Set-Disk -Number $DiskNumber -IsOffline $false
    Update-Disk -Number $DiskNumber
}

if ($CreateModelsPartition) {
    Start-Sleep -Seconds 2
    $diskNow = Get-Disk -Number $DiskNumber
    if ($diskNow.LargestFreeExtent -ge 1073741824) {
        Write-Host "Criando Particao 3 (SOL_MODELS, exFAT) no espaco livre..."
        $p3 = New-Partition -DiskNumber $DiskNumber -UseMaximumSize -AssignDriveLetter
        Format-Volume -Partition $p3 -FileSystem exFAT -NewFileSystemLabel 'SOL_MODELS' -Confirm:$false | Out-Null
        Write-Host "Particao SOL_MODELS criada em $($p3.DriveLetter):\"
    }
}

Write-Host "SolOS 1.0 gravado com sucesso no Disco $DiskNumber!"
