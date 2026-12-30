; Inno Setup 6 Script for NATURALYN LABS ELN (Windows 10/11)
; Produces ONE single-file setup wizard:
;   dist_installer\NaturalynLabsELN_Setup_v1.1.0.exe
; Features:
;   - Installs to C:\LabELN with writable data/ and exports/ (users-modify)
;   - Preserves data/ and exports/ across upgrades & uninstalls
;   - Creates Desktop shortcut + Start Menu entries with NaturaLyn icon
;   - Automatically configures Windows Firewall TCP 8765 for Office Wi-Fi
;   - Launches LabELN.exe immediately upon finishing

#define MyAppName "NATURALYN LABS ELN"
#define MyAppVersion "1.1.0"
#define MyAppPublisher "NATURALYN LABS"
#define MyAppExeName "LabELN.exe"

[Setup]
AppId={{8E54B2B1-9A2F-4F8C-B7B2-6C5F0F91C101}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName=C:\LabELN
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
DisableWelcomePage=no
OutputDir=dist_installer
OutputBaseFilename=NaturalynLabsELN_Setup_v{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=assets\labeln.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
; One standard Windows UAC click lets us set the Office Wi-Fi firewall rule automatically,
; while Permissions: users-modify below keeps data/ and exports/ writable for normal users.
PrivilegesRequired=admin
CloseApplications=yes
CloseApplicationsFilter=LabELN.exe
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a Desktop shortcut (recommended)"; GroupDescription: "Shortcuts:"
Name: "firewall"; Description: "Enable Office Wi-Fi access for 2-3 laptops (TCP port 8765)"; GroupDescription: "Office Wi-Fi Setup:"

[Dirs]
Name: "{app}\data"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{app}\data\attachments"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{app}\exports"; Permissions: users-modify; Flags: uninsneveruninstall

[Files]
Source: "dist\LabELN\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "data\eln.db*,data\.secret_key,data\server.log"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Open Data Folder"; Filename: "{app}\data"
Name: "{group}\Open Exports Folder"; Filename: "{app}\exports"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "netsh"; Parameters: "advfirewall firewall delete rule name=""Naturalyn Labs ELN (Port 8765)"""; Flags: runhidden waituntilterminated; Tasks: firewall
Filename: "netsh"; Parameters: "advfirewall firewall add rule name=""Naturalyn Labs ELN (Port 8765)"" dir=in action=allow protocol=TCP localport=8765 profile=private"; Flags: runhidden waituntilterminated; Tasks: firewall; StatusMsg: "Configuring Windows Firewall for Office Wi-Fi..."
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName} now"; Flags: nowait postinstall skipifsilent

[Messages]
FinishedLabel=Setup has finished installing [name] on your PC.%n%nA molecule icon will appear in your system tray and your browser will open automatically.%n%nTo connect 2-3 chemists on the same office Wi-Fi, share the Wi-Fi URL shown in the top bar of the app.
