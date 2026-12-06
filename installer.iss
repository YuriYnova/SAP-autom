[Setup]
AppId={{A239ABF7-4B77-43B0-9C80-B98AEC461E9C}
AppName=YNOVA SAP Automation Studio
AppVersion=0.1.0
AppPublisher=Ynova Consultoria e Treinamentos
DefaultDirName={localappdata}\Programs\Ynova\SAP Automation Studio
DefaultGroupName=YNOVA SAP Automation Studio
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=release
OutputBaseFilename=YNOVA_Automation_Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\YNOVA SAP Automation Studio.exe

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
Source: "dist\YNOVA SAP Automation Studio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\YNOVA SAP Automation Studio"; Filename: "{app}\YNOVA SAP Automation Studio.exe"

[Run]
Filename: "{app}\YNOVA SAP Automation Studio.exe"; Description: "Abrir YNOVA SAP Automation Studio"; Flags: postinstall nowait skipifsilent
