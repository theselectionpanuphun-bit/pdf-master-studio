; Built by scripts/build_windows.py. Installs for the current user by default: no administrator rights needed.
#ifndef Version
  #define Version "1.0.0"
#endif
#define App "PDF Master Studio"

[Setup]
AppId={{6E0B6C1F-5B0B-4C39-9C55-6B1D0A8F3C27}
AppName={#App}
AppVersion={#Version}
DefaultDirName={autopf}\{#App}
DefaultGroupName={#App}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\..\dist\installer
OutputBaseFilename=PDF-Master-Studio-{#Version}-Setup
SetupIconFile=..\..\assets\icon.ico
UninstallDisplayIcon={app}\{#App}.exe
Compression=lzma2/normal
SolidCompression=yes
LZMANumBlockThreads=4
WizardStyle=modern
CloseApplications=yes
ChangesAssociations=yes

[Languages]
Name: "th"; MessagesFile: "compiler:Languages\Thai.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
th.OpenWith=เพิ่มในเมนู "เปิดด้วย" และให้เลือกเป็นโปรแกรมเริ่มต้นของไฟล์ PDF ได้
en.OpenWith=Add to "Open with" and allow choosing it as the default PDF program
th.AppInfo=แก้ไข สแกน OCR และจัดการไฟล์ PDF ในเครื่อง
en.AppInfo=Edit, scan, OCR and manage PDF files on this computer
th.KeepData=ต้องการลบเอกสารที่เก็บในโปรแกรม ประวัติการแก้ไข และไฟล์สำรองด้วยหรือไม่?%n%nเลือก "ไม่" เพื่อเก็บไว้
en.KeepData=Also delete the documents stored in the program, their history and backups?%n%nChoose "No" to keep them.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "openwith"; Description: "{cm:OpenWith}"

[InstallDelete]
; Files of an older version must not mix with the new one.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\{#App}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\{#App}"; Filename: "{app}\{#App}.exe"
Name: "{autodesktop}\{#App}"; Filename: "{app}\{#App}.exe"; Tasks: desktopicon

[Registry]
; Offers the program in "Open with" and in Settings > Default apps; Windows lets only the user choose the default.
Root: HKA; Subkey: "Software\Classes\PDFMasterStudio.pdf"; ValueType: string; ValueData: "PDF"; Flags: uninsdeletekey; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\PDFMasterStudio.pdf\shell\open\command"; ValueType: string; ValueData: """{app}\{#App}.exe"" ""%1"""; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\PDFMasterStudio.pdf\DefaultIcon"; ValueType: string; ValueData: "{app}\{#App}.exe,0"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "PDFMasterStudio.pdf"; ValueData: ""; Flags: uninsdeletevalue; Tasks: openwith

Root: HKA; Subkey: "Software\PDF Master Studio"; Flags: uninsdeletekey; Tasks: openwith
Root: HKA; Subkey: "Software\PDF Master Studio\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#App}"; Tasks: openwith
Root: HKA; Subkey: "Software\PDF Master Studio\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "{cm:AppInfo}"; Tasks: openwith
Root: HKA; Subkey: "Software\PDF Master Studio\Capabilities\FileAssociations"; ValueType: string; ValueName: ".pdf"; ValueData: "PDFMasterStudio.pdf"; Tasks: openwith
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "{#App}"; ValueData: "Software\PDF Master Studio\Capabilities"; Flags: uninsdeletevalue; Tasks: openwith

[Run]
Filename: "{app}\{#App}.exe"; Description: "{cm:LaunchProgram,{#App}}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(Step: TUninstallStep);
var D: String;
begin
  D := ExpandConstant('{localappdata}\PDF Master Studio');
  if (Step = usPostUninstall) and DirExists(D) and not UninstallSilent then
    if MsgBox(CustomMessage('KeepData'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(D, True, True, True);
end;
