; VEGA Network Monitor — Production Inno Setup Script
#ifndef MyAppVersion
  #define MyAppVersion "2.0.0-beta.1"
#endif
#ifndef MyNumericVersion
  #define MyNumericVersion "2.0.0.0"
#endif

#define MyAppName "VEGA Network Monitor"
#define MyAppPublisher "VEGA"
#define MyAppExeName "VEGA.exe"

[Setup]
AppId={{7B2E4C9A-4D12-4F8B-9C1E-6A3D2F5E8B01}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppMutex=VEGANetworkMonitorMutex
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
VersionInfoVersion={#MyNumericVersion}
VersionInfoTextVersion={#MyAppVersion}
UninstallDisplayName={#MyAppName}
DefaultDirName={autopf}\VEGA
DefaultGroupName=VEGA
OutputDir=..\dist\release
OutputBaseFilename=Vega-Setup-{#MyAppVersion}
SetupIconFile=..\src\resources\vega.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
CloseApplications=yes
CloseApplicationsFilter=VEGA.exe
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\VEGA\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\VEGA"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
; Runs after both interactive and silent (/SILENT) update installations so VEGA restarts cleanly
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall
