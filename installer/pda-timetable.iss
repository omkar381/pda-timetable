; Inno Setup script — Windows installer for the Timetable Management System.
; Build with:  ISCC.exe installer\pda-timetable.iss   (after desktop\build_exe.ps1 has built dist\PDA-Timetable)

#define AppName "PDA Timetable Management System"
#define AppVersion "2.10.0"
#define AppPublisher "Department of CSE, PDA College of Engineering, Kalaburagi"
#define AppExe "PDA-Timetable.exe"

[Setup]
AppId={{6F2A9C1E-5B7D-4E8A-9C3F-2D1B0A9E7C51}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppCopyright=Developed by Omkar Padashetty, B.E. CSE 5th Semester, Section B
DefaultDirName={localappdata}\Programs\PDA Timetable
DefaultGroupName=PDA Timetable
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=Output
OutputBaseFilename=PDA-Timetable-Setup-{#AppVersion}
SetupIconFile=..\static\brand\pda.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
VersionInfoVersion={#AppVersion}
VersionInfoCompany={#AppPublisher}
VersionInfoDescription={#AppName} Setup

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Files]
Source: "..\dist\PDA-Timetable\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\PDA Timetable"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{group}\Uninstall PDA Timetable"; Filename: "{uninstallexe}"
Name: "{autodesktop}\PDA Timetable"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start PDA Timetable now"; Flags: nowait postinstall skipifsilent

[Messages]
WelcomeLabel2=This will install [name/ver] on your computer.%n%nThe application works without internet. All data is stored on this computer in %LOCALAPPDATA%\PDA Timetable\data.%n%nDefault accounts: super admin "omkar" and HOD admin "hod_cse" — change the passwords after the first login.
