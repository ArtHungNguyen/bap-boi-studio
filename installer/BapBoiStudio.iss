#define MyAppName "Bối Bắp Studio"
#define MyAppVersion "2.0.0"
#define MyAppPublisher "Bối Bắp Channel"
#define MyAppExeName "BapBoiStudio.exe"

[Setup]
AppId={{7B6E8E4A-2E7B-4B9E-8F1D-9E6D3B1A4C01}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\BapBoiStudio
DefaultGroupName={#MyAppName}
DisableDirPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=BapBoiStudio_Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\build_stage\BapBoiStudio\*"; DestDir: "{app}"; Excludes: "\.env"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\build_stage\BapBoiStudio\.env.example"; DestDir: "{app}"; DestName: ".env"; Flags: onlyifdoesntexist

[Dirs]
Name: "{app}\episodes"
Name: "{app}\assets\characters"
Name: "{app}\assets\bgm"
Name: "{app}\assets\fonts"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
