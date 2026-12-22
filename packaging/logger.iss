; Windows installer (Inno Setup 6).  Built by packaging\build_windows.ps1.
; Installs for the current user, so it never asks for an administrator.
#ifndef AppVersion
  #error Pass /DAppVersion=x.y.z
#endif

[Setup]
; Never change AppId: it is how an upgrade finds the installed copy.
AppId={{6B7E0C52-3C0B-4C55-9D5E-2B7A0C6F4E11}
AppName=Logger
AppVersion={#AppVersion}
AppPublisher=Sephonia Studios
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\Logger
DefaultGroupName=Logger
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=Logger-{#AppVersion}-Windows-x64-Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\Logger.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
; Clear the previous version's program files.  Journals are not kept here.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Logger\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{autoprograms}\Logger"; Filename: "{app}\Logger.exe"
Name: "{autodesktop}\Logger"; Filename: "{app}\Logger.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Logger.exe"; Description: "{cm:LaunchProgram,Logger}"; Flags: nowait postinstall skipifsilent

[Messages]
ConfirmUninstall=Remove Logger from this computer?%n%nYour journal is kept, in case you come back. It is in the Logger folder of your application data.
