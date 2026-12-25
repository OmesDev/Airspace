; The installer. Built by build.py, which passes the version in.
; Installs for the current user only, so Windows doesn't ask for an administrator.

[Setup]
AppId={{8F5B0C1E-6B1D-4B57-9E63-5C2A7D9A41F0}
AppName=Airspace
AppVersion={#Version}
AppVerName=Airspace
AppPublisher=OmesDev
AppPublisherURL=https://github.com/OmesDev/Airspace
VersionInfoVersion={#Version}
DefaultDirName={autopf}\Airspace
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
MinVersion=10.0.22000
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SourceDir=..
OutputDir=dist
OutputBaseFilename=AirspaceSetup
SetupIconFile=build\airspace.ico
UninstallDisplayIcon={app}\Airspace.exe
UninstallDisplayName=Airspace
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=force
RestartApplications=no

[Tasks]
Name: desktop; Description: "Put an icon on the desktop"
Name: startup; Description: "Start Airspace when I sign in to Windows"; Flags: unchecked

[InstallDelete]
; Leave nothing behind from an older version.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "build\app\Airspace\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Airspace"; Filename: "{app}\Airspace.exe"
Name: "{autodesktop}\Airspace"; Filename: "{app}\Airspace.exe"; Tasks: desktop
Name: "{userstartup}\Airspace"; Filename: "{app}\Airspace.exe"; Tasks: startup

[Run]
Filename: "{app}\Airspace.exe"; Description: "Open Airspace now"; Flags: postinstall nowait skipifsilent
; Airspace updating itself (updates.py): open it again without asking.
Filename: "{app}\Airspace.exe"; Flags: nowait; Check: IsUpdate

[UninstallRun]
Filename: "{app}\Airspace.exe"; Parameters: "--quit"; RunOnceId: "quit"

[Code]
function IsUpdate: Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

procedure CloseAirspace;
var Code: Integer;
begin
  if FileExists(ExpandConstant('{app}\Airspace.exe')) then
    Exec(ExpandConstant('{app}\Airspace.exe'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  CloseAirspace;
  Result := '';
end;

{ Your key and settings stay unless you say otherwise; a silent uninstall always keeps them. }
procedure CurUninstallStepChanged(Step: TUninstallStep);
var Data: String;
begin
  Data := ExpandConstant('{localappdata}\Airspace');
  if (Step = usPostUninstall) and DirExists(Data) and not UninstallSilent then
    if MsgBox('Also delete your Gemini key, settings and logs from this PC?', mbConfirmation,
              MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(Data, True, True, True);
end;
