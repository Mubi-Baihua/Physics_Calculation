; ============================================================================
;  Physics Calculation —— 安装包脚本（Inno Setup 6）
;
;  由 .github/workflows/build.yml 调用，版本号与输出文件名全部通过 /D 注入：
;    ISCC.exe /DMyAppVersion=1.0.0 ^
;             /DOutputBaseFilename="Physics Calculation 1.0.0 setup" ^
;             /DMyAppExeName="Physics Calculation.exe" ^
;             /DRepoRoot="D:\F-Dev\BIG\Physics_Calculation" ^
;             ".github\inno\PhysicsCalculation.iss"
;
;  本地手工编译（需先跑 Nuitka 得到 main.dist）时可以不传 /D，
;  下面的默认值会按仓库布局去找 main.dist 并输出到 release\。
; ============================================================================

; ---- 仓库根目录（本脚本位于 <RepoRoot>\.github\inno\）----------------------
#ifndef RepoRoot
  #define RepoRoot AddBackslash(SourcePath) + "..\.."
#endif

; ---- 可被 /D 覆盖的变量 ----------------------------------------------------
#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#ifndef MyAppExeName
  #define MyAppExeName "Physics Calculation.exe"
#endif
#ifndef OutputBaseFilename
  #define OutputBaseFilename "Physics Calculation " + MyAppVersion + " setup"
#endif
#ifndef SourceDistDir
  #define SourceDistDir RepoRoot + "\main.dist"
#endif
#ifndef OutputDirPath
  #define OutputDirPath RepoRoot + "\release"
#endif
#ifndef ChineseMessagesFile
  #define ChineseMessagesFile AddBackslash(SourcePath) + "ChineseSimplified.isl"
#endif

; ---- 固定信息 --------------------------------------------------------------
#define MyAppName "Physics Calculation"
#define MyAppPublisher "Physics Calculation"
#define MyAppId "{{4C1B7F62-9D3E-4A55-9F2C-1E8B6A0D7C31}"

[Setup]
; AppId 决定升级关系：同一个值的新包会覆盖安装旧包，切勿随意修改
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
; 安装程序自身的文件图标（7 档尺寸，由 tools/make_icon.py 从 LOGO 生成）
SetupIconFile={#RepoRoot}\packaging\app.ico
VersionInfoVersion={#MyAppVersion}
VersionInfoDescription={#MyAppName} 安装程序
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}

DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
AllowNoIcons=yes

OutputDir={#OutputDirPath}
OutputBaseFilename={#OutputBaseFilename}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes

ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
; 默认按当前用户安装，不需要管理员权限；用户仍可在向导里切换为全机安装
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
UninstallDisplayIcon={app}\{#MyAppExeName}
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "chinesesimp"; MessagesFile: "{#ChineseMessagesFile}"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Nuitka 独立目录整体拷入；physics_calc\data 下的 JSON 必须跟着走
Source: "{#SourceDistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
