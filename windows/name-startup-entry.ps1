# Points the startup entries that run one tool through Python at the tool's own program, so
# Windows' Startup apps shows its name and icon. `scripts/deploy.py` runs it once per tool.
#
# An entry is a value of the user's Run key or a shortcut in their Startup folder. It keeps its
# name, which is what Windows remembers a switched-off entry by, and its arguments. None is
# added: a tool the owner does not start with Windows stays that way.
#
# ASCII only: Windows PowerShell 5 reads a file without a BOM as ANSI.
param(
    [Parameter(Mandatory)][string]$Module,
    [Parameter(Mandatory)][string]$Program,
    [string]$RunKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run',
    [string]$Startup = [Environment]::GetFolderPath('Startup')
)
$ErrorActionPreference = 'Stop'

$python = '^\s*(?:"[^"]*\\pythonw?\.exe"|[^"\s]*\\pythonw?\.exe)\s+-m\s+' +
    [regex]::Escape($Module) + '(?:\s+(?<rest>.*))?$'

if (Test-Path -LiteralPath $RunKey) {
    $run = Get-Item -LiteralPath $RunKey
    foreach ($name in $run.GetValueNames()) {
        if ([string]$run.GetValue($name) -match $python) {
            $command = ('"' + $Program + '" ' + $Matches['rest']).Trim()
            Set-ItemProperty -LiteralPath $RunKey -Name $name -Value $command
            "named $name"
        }
    }
}

if ($Startup -and (Test-Path -LiteralPath $Startup)) {
    $shell = New-Object -ComObject WScript.Shell
    foreach ($file in Get-ChildItem -LiteralPath $Startup -Filter *.lnk) {
        $link = $shell.CreateShortcut($file.FullName)
        if (('"' + $link.TargetPath + '" ' + $link.Arguments) -match $python) {
            $link.TargetPath = $Program
            $link.Arguments = ([string]$Matches['rest']).Trim()
            $link.Save()
            "named $($file.Name)"
        }
    }
}
