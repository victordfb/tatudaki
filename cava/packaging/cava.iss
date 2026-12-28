; Inno Setup script of the per-user Windows installer. Built in CI: iscc /DAppVersion=1.2.3 packaging\cava.iss
; The data folder %LOCALAPPDATA%\Cava is never touched by the installer or the uninstaller.
#ifndef AppVersion
  #define AppVersion "0.0.0-dev"
#endif

[Setup]
AppId={{E80E21D3-751D-4FB8-926D-4B4BAD2B3844}
AppName=Cava
AppVersion={#AppVersion}
AppPublisher=TatuDaki
DefaultDirName={autopf}\Cava
DefaultGroupName=Cava
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no
OutputDir=..\dist
OutputBaseFilename=Cava-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=Cava
UninstallDisplayIcon={app}\Cava.exe

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "autostart"; Description: "Iniciar o Cava com o Windows"; GroupDescription: "Inicialização:"; Flags: unchecked

[Files]
Source: "..\dist\Cava\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Cava"; Filename: "{app}\Cava.exe"
Name: "{autodesktop}\Cava"; Filename: "{app}\Cava.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Cava"; ValueData: """{app}\Cava.exe"" --background"; Tasks: autostart
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Cava"; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\Cava.exe"; Description: "Iniciar o Cava"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/im Cava.exe /f"; Flags: runhidden; RunOnceId: "StopCava"
