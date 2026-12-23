; Gearshift's Windows installer (Inno Setup 6). Built by build.ps1, which passes AppVersion.
; Installs for the current user only: no administrator rights, no driver, no service.

#ifndef AppVersion
  #error Run packaging\windows\build.ps1 instead of compiling this directly
#endif

[Setup]
AppId={{6D1B5B0E-6B0C-4E0B-9C55-3B1B8E2F7A41}
AppName=Gearshift
AppVersion={#AppVersion}
AppVerName=Gearshift {#AppVersion}
AppPublisher=dmahringer
AppPublisherURL=https://github.com/dmahringer/gearshift
AppSupportURL=https://github.com/dmahringer/gearshift/issues
VersionInfoVersion={#AppVersion}
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\Gearshift
DisableProgramGroupPage=yes
DisableDirPage=auto
LicenseFile=..\..\LICENSE
SetupIconFile=..\..\build\windows\gearshift.ico
UninstallDisplayIcon={app}\Gearshift.exe
UninstallDisplayName=Gearshift
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=no
OutputDir=..\..\dist
OutputBaseFilename=Gearshift-{#AppVersion}-Windows-x64-Setup

[Tasks]
Name: autostart; Description: "Start Gearshift in the tray when I sign in (profiles only switch while it runs)"
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
; files of the version before, so none of them is left behind
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\Gearshift\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{userprograms}\Gearshift"; Filename: "{app}\Gearshift.exe"; AppUserModelID: "dmahringer.Gearshift"
Name: "{userdesktop}\Gearshift"; Filename: "{app}\Gearshift.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Gearshift"; ValueData: """{app}\Gearshift.exe"" --hidden"; Tasks: autostart

[Run]
Filename: "{app}\Gearshift.exe"; Description: "{cm:LaunchProgram,Gearshift}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\Gearshift.exe"; Parameters: "--quit"; RunOnceId: "Quit"

[Code]
{ An update replaces files the running app has open: ask it to close and give the devices back. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Result := '';
  if FileExists(ExpandConstant('{app}\Gearshift.exe')) then
    Exec(ExpandConstant('{app}\Gearshift.exe'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

{ The Run entry may come from the app's own menu instead of the installer: remove it either way. }
procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usPostUninstall then
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Gearshift');
end;
