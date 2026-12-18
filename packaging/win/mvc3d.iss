; 3D MKV Converter - Inno Setup script
; Build the exe (python build.py) and the decoder (build/decoder) first, then:
;   ISCC /DMyAppVersion=<version> packaging\win\mvc3d.iss        (run from the project folder)
; Requires Inno Setup 6+

#define MyAppName "3D MKV Converter"
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"      ; normally passed in: ISCC /DMyAppVersion=<__version__>
#endif
#define MyAppPublisher "mythicalkingdom"
#define MyAppURL "https://github.com/mythicalkingdom/mvc3d"
#define MyAppExeName "3DMKVConverter.exe"

[Setup]
AppId={{6B0F2C1E-8D3A-4F57-9A4B-3D1C7E2A5F90}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
SourceDir=..\..
OutputDir=dist\installer
OutputBaseFilename=mvc3d_setup
SetupIconFile=icons\mvc3d.ico
UninstallDisplayIcon={app}\mvc3d.ico
LicenseFile=LICENSE
InfoAfterFile=packaging\win\install-note.txt
Compression=lzma
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64os
ArchitecturesAllowed=x64os
PrivilegesRequired=admin
UsePreviousAppDir=no
DisableDirPage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "icons\mvc3d.ico"; DestDir: "{app}"; Flags: ignoreversion
; the decoder: mvc3d looks for tools\edge264-mvc\edge264mvc_test.exe next to the program
Source: "build\decoder\edge264mvc_test.exe"; DestDir: "{app}\tools\edge264-mvc"; Flags: ignoreversion
Source: "build\decoder\edge264mvc.2.dll"; DestDir: "{app}\tools\edge264-mvc"; Flags: ignoreversion
Source: "LICENSE"; DestDir: "{app}\licenses"; DestName: "LICENSE-GPL-3.0.txt"; Flags: ignoreversion
Source: "tools\edge264-mvc\LICENSE_BSD.txt"; DestDir: "{app}\licenses"; DestName: "LICENSE-edge264-mvc-BSD-3-Clause.txt"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\mvc3d.ico"
Name: "{commondesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\mvc3d.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
