#Requires -Version 5.1
#Requires -RunAsAdministrator
[CmdletBinding(DefaultParameterSetName='Inspect', SupportsShouldProcess)]
param(
    [Parameter(Mandatory)] [int] $DiskNumber,
    [Parameter(Mandatory, ParameterSetName='Update')] [string] $EfiPath,
    [Parameter(Mandatory, ParameterSetName='Update')] [string] $ManifestPath,
    [Parameter(Mandatory, ParameterSetName='Update')] [string] $BackupRoot,
    [Parameter(Mandatory, ParameterSetName='Restore')] [string] $RestoreFrom
)
$ErrorActionPreference = 'Stop'

Add-Type @'
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using Microsoft.Win32.SafeHandles;
public static class SolUsb {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern SafeFileHandle CreateFile(string path, uint access, uint share,
        IntPtr security, uint mode, uint flags, IntPtr template);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    public static extern bool GetDiskFreeSpaceEx(string path, out ulong available,
        out ulong total, out ulong free);

    static FileStream Open(string path, bool write) {
        var handle = CreateFile(path, write ? 0x40000000u : 0x80000000u,
            write ? 0u : 3u, IntPtr.Zero, write ? 2u : 3u, 128, IntPtr.Zero);
        if (handle.IsInvalid) throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        return new FileStream(handle, write ? FileAccess.Write : FileAccess.Read, 1048576, false);
    }
    public static FileStream ReadDisk(string path) { return Open(path, false); }
    public static long Length(string path) {
        using (var stream = Open(path, false)) return stream.Length;
    }
    public static string Hash(string path) {
        using (var stream = Open(path, false))
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "");
    }

    public static void WriteBootFile(string source, string destination) {
        using (var input = Open(source, false))
        using (var output = Open(destination, true)) {
            input.CopyTo(output);
            output.Flush(true);
        }
    }
}
'@

function Get-SolTarget {
    $disk = Get-Disk -Number $DiskNumber
    if ($disk.BusType -ne 'USB' -or $disk.PartitionStyle -ne 'GPT' -or !$disk.Guid -or
        $disk.IsBoot -or $disk.IsSystem -or $disk.IsOffline -or $disk.IsReadOnly) {
        throw 'Select an online, writable GPT USB disk with a SolOS installation.'
    }
    $parts = @(Get-Partition -DiskNumber $DiskNumber | Sort-Object PartitionNumber)
    if ($parts.Count -notin 2,3 -or $parts[0].PartitionNumber -ne 1 -or
        $parts[1].PartitionNumber -ne 2 -or
        $parts[0].GptType -ne '{c12a7328-f81f-11d2-ba4b-00a0c93ec93b}' -or
        $parts[1].GptType -ne '{0fc63daf-8483-4772-8e79-3d69d8477de4}') {
        throw 'Expected the existing SolOS EFI and data partitions.'
    }
    $volume = @($parts[0].AccessPaths | Where-Object { $_.StartsWith('\\?\Volume{') })
    if ($volume.Count -ne 1) { throw 'Cannot identify the existing EFI volume.' }
    $sector = [int]$disk.LogicalSectorSize
    if ($sector -notin 512,4096 -or $parts[1].Offset % $sector -ne 0 -or $parts[1].Size -lt 4096) {
        throw 'Unsupported data partition alignment.'
    }
    $stream = [SolUsb]::ReadDisk("\\.\PhysicalDrive$DiskNumber")
    try {
        $stream.Position = $parts[1].Offset
        $bytes = [byte[]]::new(4096)
        if ($stream.Read($bytes, 0, $bytes.Length) -ne $bytes.Length) { throw 'Incomplete superblock read.' }
        $label = [Text.Encoding]::ASCII.GetString($bytes, 1144, 16).TrimEnd([char]0)
        if ($bytes[1080] -ne 0x53 -or $bytes[1081] -ne 0xef -or $label -cne 'SOL_DATA') {
            throw 'Partition 2 is not an ext4 SOL_DATA volume.'
        }
        $uuid = [Guid]::ParseExact([BitConverter]::ToString($bytes, 1128, 16).Replace('-', ''), 'N')
    } finally { $stream.Dispose() }
    [pscustomobject]@{
        DiskGuid = [string]$disk.Guid
        DataUuid = [string]$uuid
        Volume = $volume[0]
        BootFile = $volume[0] + 'EFI\BOOT\BOOTX64.EFI'
    }
}

function Get-Sha256([string] $Path) {
    [SolUsb]::Hash($Path)
}

function Assert-SolTarget($Expected) {
    $actual = Get-SolTarget
    if ($actual.DiskGuid -ne $Expected.DiskGuid -or $actual.DataUuid -ne $Expected.DataUuid -or
        $actual.BootFile -ne $Expected.BootFile) { throw 'The USB target changed.' }
}

$mutex = [Threading.Mutex]::new($false, "Global\SolOS-Update-Disk-$DiskNumber")
try {
    try { $locked = $mutex.WaitOne(0) }
    catch [Threading.AbandonedMutexException] { $locked = $true }
    if (!$locked) { throw 'Another SolOS updater is using this disk.' }
$target = Get-SolTarget
if ($PSCmdlet.ParameterSetName -eq 'Inspect') { $target; return }

if ($PSCmdlet.ParameterSetName -eq 'Restore') {
    $folder = (Resolve-Path -LiteralPath $RestoreFrom).Path
    $backup = Join-Path $folder 'BOOTX64.EFI'
    $record = Get-Content -LiteralPath (Join-Path $folder 'backup.json') -Raw | ConvertFrom-Json
    if ($record.DiskGuid -ne $target.DiskGuid -or $record.DataUuid -ne $target.DataUuid -or
        (Get-Sha256 $backup) -ne $record.sha256) { throw 'Backup is invalid or belongs to a different USB.' }
    if ($PSCmdlet.ShouldProcess($target.BootFile, 'Restore verified boot file')) {
        Assert-SolTarget $target
        [SolUsb]::WriteBootFile($backup, $target.BootFile)
        if ((Get-Sha256 $target.BootFile) -ne $record.sha256) { throw 'Restored file failed verification.' }
        'Previous boot file restored and verified.'
    }
    return
}

$source = (Resolve-Path -LiteralPath $EfiPath).Path
$manifest = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json
if ($manifest.schema -ne 1 -or $manifest.data_uuid -ne $target.DataUuid -or
    $manifest.sha256 -notmatch '^[a-f0-9]{64}$' -or (Get-Sha256 $source) -ne $manifest.sha256) {
    throw 'Build manifest, EFI checksum or SOL_DATA UUID does not match.'
}
$oldHash = Get-Sha256 $target.BootFile
[UInt64]$available = 0; [UInt64]$total = 0; [UInt64]$free = 0
if (![SolUsb]::GetDiskFreeSpaceEx($target.Volume, [ref]$available, [ref]$total, [ref]$free) -or
    (Get-Item -LiteralPath $source).Length + 1MB -gt $available + [SolUsb]::Length($target.BootFile)) {
    throw 'Insufficient space in the EFI partition.'
}
if (!$PSCmdlet.ShouldProcess($target.BootFile, 'Back up and replace the SolOS boot file')) { return }
$root = (Resolve-Path -LiteralPath $BackupRoot).Path
$qualifier = Split-Path -Qualifier $root
if ($qualifier -notmatch '^[A-Za-z]:$') { throw 'Use a backup directory on a local fixed drive.' }
$backupPartition = Get-Partition -DriveLetter $qualifier.Substring(0, 1)
if ((Get-Disk -Number $backupPartition.DiskNumber).BusType -eq 'USB') {
    throw 'Use a backup directory on a local fixed drive.'
}
$folder = Join-Path $root ("SolOS-" + [Guid]::NewGuid())
[void][IO.Directory]::CreateDirectory($folder)
$backup = Join-Path $folder 'BOOTX64.EFI'
Assert-SolTarget $target
[SolUsb]::WriteBootFile($target.BootFile, $backup)
if ((Get-Sha256 $backup) -ne $oldHash) { throw 'Backup failed verification.' }
@{ DiskGuid = $target.DiskGuid; DataUuid = $target.DataUuid; sha256 = $oldHash } |
    ConvertTo-Json | Set-Content -LiteralPath (Join-Path $folder 'backup.json')
Write-Host "Verified backup: $folder"
Assert-SolTarget $target
if ((Get-Sha256 $target.BootFile) -ne $oldHash) { throw 'The existing boot file changed.' }
try {
    [SolUsb]::WriteBootFile($source, $target.BootFile)
    if ((Get-Sha256 $target.BootFile) -ne $manifest.sha256) { throw 'Updated file failed verification.' }
} catch {
    $updateError = $_
    Assert-SolTarget $target
    [SolUsb]::WriteBootFile($backup, $target.BootFile)
    if ((Get-Sha256 $target.BootFile) -ne $oldHash) { throw "Rollback failed. Backup: $folder" }
    throw $updateError
}
'SolOS boot file updated and verified.'
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
