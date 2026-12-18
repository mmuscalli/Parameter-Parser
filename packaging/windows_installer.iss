; Inno Setup script for the Windows installer: RUMMAGED-<version>-windows-x64-setup.exe
; Built by packaging/build_windows.ps1 from dist\RUMMAGED\ (PyInstaller's folder):
;   ISCC.exe /DAppVersion=0.7.40 /DSourceDir=..\dist\RUMMAGED /DOutputDir=..\dist packaging\windows_installer.iss
;
; Installs for the current user only (no administrator rights; %LOCALAPPDATA%\Programs\RUMMAGED), adds a Start menu
; entry, and opens .rummagedpack / .rummagedflags files with the app. The user's data (packs, settings, runs) lives
; elsewhere and is kept by an uninstall. The file name holds "windows", which the app's update check looks for.

#ifndef AppVersion
  #error AppVersion is required (/DAppVersion=x.y.z)
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\RUMMAGED"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif
#ifndef InfoFile
  #define InfoFile "TESTER_NOTE_WINDOWS.txt"
#endif

[Setup]
; the AppId identifies the app to Windows across versions: never change it
AppId={{6C1E0A55-3F7B-4C1D-9B9E-5A2D7E1F4B21}
AppName=RUMMAGED
AppVersion={#AppVersion}
AppVerName=RUMMAGED {#AppVersion}
AppPublisher=RUMMAGED
AppPublisherURL=https://github.com/mmuscalli/Parameter-Parser
AppSupportURL=https://github.com/mmuscalli/Parameter-Parser/issues
AppUpdatesURL=https://github.com/mmuscalli/Parameter-Parser/releases
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\RUMMAGED
DefaultGroupName=RUMMAGED
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#OutputDir}
OutputBaseFilename=RUMMAGED-{#AppVersion}-windows-x64-setup
SetupIconFile=icons\app.ico
UninstallDisplayIcon={app}\RUMMAGED.exe
InfoBeforeFile={#InfoFile}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; an update closes a running copy first (Restart Manager) and opens the new one afterwards
CloseApplications=yes
RestartApplications=no
ChangesAssociations=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; an update replaces the whole program folder: no stale files from the previous version
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\RUMMAGED"; Filename: "{app}\RUMMAGED.exe"
Name: "{autodesktop}\RUMMAGED"; Filename: "{app}\RUMMAGED.exe"; Tasks: desktopicon

[Registry]
; .rummagedpack (a shared data pack) and .rummagedflags (a shared flag profile) open with the app
Root: HKA; Subkey: "Software\Classes\.rummagedpack"; ValueType: string; ValueName: ""; ValueData: "RUMMAGED.DataPack"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\RUMMAGED.DataPack"; ValueType: string; ValueName: ""; ValueData: "RUMMAGED data pack"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\RUMMAGED.DataPack\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\RUMMAGED.exe,0"
Root: HKA; Subkey: "Software\Classes\RUMMAGED.DataPack\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\RUMMAGED.exe"" ""%1"""
Root: HKA; Subkey: "Software\Classes\.rummagedflags"; ValueType: string; ValueName: ""; ValueData: "RUMMAGED.FlagProfile"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\RUMMAGED.FlagProfile"; ValueType: string; ValueName: ""; ValueData: "RUMMAGED flag profile"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\RUMMAGED.FlagProfile\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\RUMMAGED.exe,0"
Root: HKA; Subkey: "Software\Classes\RUMMAGED.FlagProfile\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\RUMMAGED.exe"" ""%1"""

[Run]
Filename: "{app}\RUMMAGED.exe"; Description: "{cm:LaunchProgram,RUMMAGED}"; Flags: nowait postinstall skipifsilent
