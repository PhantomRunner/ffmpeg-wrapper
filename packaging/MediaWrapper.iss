; Compile through scripts/build_windows_installer.py after native payload checks.
#ifndef AppVersion
  #error AppVersion is required
#endif
#ifndef PayloadDir
  #error PayloadDir is required
#endif
#ifndef OutputBaseName
  #error OutputBaseName is required
#endif
#ifndef AppIcon
  #error AppIcon is required
#endif

[Setup]
AppId={{4F7D770D-E00A-4AA4-BA73-66369E11025A}
AppName=FFmpeg Wrapper
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\MediaWrapper
DefaultGroupName=FFmpeg Wrapper
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
DisableProgramGroupPage=yes
OutputBaseFilename={#OutputBaseName}
SetupIconFile={#AppIcon}
UninstallDisplayIcon={app}\MediaWrapper.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
RestartApplications=no
AppMutex=Local\MediaWrapper.FlatUI
Uninstallable=yes

[InstallDelete]
; The libraries of the previous version. Everything in this folder comes from the installer.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; Flags: unchecked

[Icons]
Name: "{autoprograms}\FFmpeg Wrapper"; Filename: "{app}\MediaWrapper.exe"
Name: "{autodesktop}\FFmpeg Wrapper"; Filename: "{app}\MediaWrapper.exe"; Tasks: desktopicon

[Registry]
; Offer the app in "Open with" without taking over any file association.
Root: HKCU; Subkey: "Software\Classes\Applications\MediaWrapper.exe"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\MediaWrapper.exe"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "FFmpeg Wrapper"
Root: HKCU; Subkey: "Software\Classes\Applications\MediaWrapper.exe\shell\open\command"; ValueType: string; ValueData: """{app}\MediaWrapper.exe"" ""%1"""
Root: HKCU; Subkey: "Software\Classes\Applications\MediaWrapper.exe\SupportedTypes"; ValueType: string; ValueName: ".mkv"; ValueData: ""
Root: HKCU; Subkey: "Software\Classes\Applications\MediaWrapper.exe\SupportedTypes"; ValueType: string; ValueName: ".mp4"; ValueData: ""
Root: HKCU; Subkey: "Software\Classes\Applications\MediaWrapper.exe\SupportedTypes"; ValueType: string; ValueName: ".mov"; ValueData: ""
Root: HKCU; Subkey: "Software\Classes\Applications\MediaWrapper.exe\SupportedTypes"; ValueType: string; ValueName: ".webm"; ValueData: ""

; Do not add UninstallDelete: only installer-owned files may be removed.
; User preferences, history, presets, sources, partials and outputs remain intact.

[Run]
; The program updates itself: it starts this setup, exits and is opened again.
Filename: "{app}\MediaWrapper.exe"; Flags: nowait; Check: IsUpdate

[Code]
function OpenProcess(Access: DWORD; Inherit: BOOL; ProcessId: DWORD): THandle;
  external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(Handle: THandle; Milliseconds: DWORD): DWORD;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): BOOL;
  external 'CloseHandle@kernel32.dll stdcall';

function UpdatedProcess: Integer;
begin
  Result := StrToIntDef(ExpandConstant('{param:UPDATE|0}'), 0);
end;

function IsUpdate: Boolean;
begin
  Result := UpdatedProcess <> 0;
end;

function InitializeSetup: Boolean;
var
  Process: THandle;
begin
  Result := True;
  if not IsUpdate then
    Exit;
  { Its files can be replaced only after the program has ended. }
  Process := OpenProcess($00100000 { SYNCHRONIZE }, False, UpdatedProcess);
  if Process <> 0 then
  begin
    WaitForSingleObject(Process, 30000);
    CloseHandle(Process);
  end;
end;
