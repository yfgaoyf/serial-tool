; =============================================================================
;  SerialTool Inno Setup 安装脚本 (v1.3.1)
; =============================================================================
;  编译方式：
;      1. 安装 Inno Setup 6+ : https://jrsoftware.org/isdl.php
;      2. 双击本文件 installer.iss 用 Inno Setup Compiler 打开
;      3. 菜单 Build → Compile  →  输出到 .\Output\SerialTool_Setup_v1.3.1.exe
;
;  命令行编译：
;      & "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" installer.iss
;
;  特性：
;      ─ per-user / per-machine 安装模式由用户选择
;      ─ 桌面快捷方式 + 开始菜单快捷方式
;      ─ 中英双语安装界面
;      ─ 独立页面显示 CH340 / CP210x USB 转串口驱动下载指南
; =============================================================================

#define MyAppName        "Serial Tool"
#define MyAppVersion     "1.3.1"
#define MyAppPublisher   "Gao Yanfeng"
#define MyAppURL         "https://github.com/yourname/serial-tool"
#define MyAppExeName     "SerialTool.exe"
#define MyOutputBaseName "SerialTool_Setup_v" + MyAppVersion

[Setup]
; AppId 全局唯一，后续升级请勿修改
AppId={{8D4B6A2E-5F3D-4A7B-91C0-1A2B3C4D5E6F}}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
VersionInfoVersion={#MyAppVersion}.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} Installer

; 关键：per-user / per-machine 双模式
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
AllowNoIcons=yes

; 输出
OutputDir=Output
OutputBaseFilename={#MyOutputBaseName}
SetupIconFile=assets\serial.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/ultra
SolidCompression=yes
WizardStyle=modern
WizardSizePercent=110

; 兼容：Windows 10 1809+ / Windows 11
MinVersion=10.0.17763

; 许可证页（可选，若无 LICENSE.txt 可注释掉）
; LicenseFile=LICENSE.txt

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "english";          MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "RELEASE_NOTES.md";     DestDir: "{app}"; Flags: ignoreversion isreadme
Source: "DESIGN.md";            DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
Name: "{group}\{#MyAppName}";                    Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}";              Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 卸载时清理可能遗留的日志文件（只清理安装目录下的）
Type: files;        Name: "{app}\serial_log_*.txt"
Type: files;        Name: "{app}\serial_filter_*.log"

; =============================================================================
;  多语言自定义消息（任务 / 驱动页）
; =============================================================================
[CustomMessages]
; ---- 简体中文 ----
chinesesimplified.AdditionalIcons=附加快捷方式：
chinesesimplified.CreateDesktopIcon=创建桌面快捷方式(&D)
chinesesimplified.LaunchProgram=运行 %1
chinesesimplified.UninstallProgram=卸载 %1

chinesesimplified.DriverPageCaption=USB 转串口驱动
chinesesimplified.DriverPageDescription=请确认您的设备驱动已安装
chinesesimplified.DriverPageTitle=USB 转串口驱动说明
chinesesimplified.DriverPageBody=Serial Tool 本身不包含任何 USB 转串口驱动。%n%n如果您使用 USB 转串口线或开发板，需要先安装对应芯片的驱动：%n%n  • CH340 / CH341（WCH 沁恒）：%n      https://www.wch.cn/downloads/CH341SER_EXE.html%n%n  • CP210x（Silicon Labs）：%n      https://www.silabs.com/developers/usb-to-uart-bridge-vcp-drivers%n%n  • FTDI（FT232 等）：%n      https://ftdichip.com/drivers/vcp-drivers/%n%n  • PL2303（Prolific）：%n      http://www.prolific.com.tw/UserFiles/files/PL2303_Prolific_DriverInstaller_v1200.zip%n%n安装驱动后，请重新插拔 USB 设备并在『设备管理器 → 端口 (COM 和 LPT)』中确认端口号可见。

; ---- English ----
english.AdditionalIcons=Additional shortcuts:
english.CreateDesktopIcon=Create a &desktop shortcut
english.LaunchProgram=Launch %1
english.UninstallProgram=Uninstall %1

english.DriverPageCaption=USB-to-Serial Drivers
english.DriverPageDescription=Please ensure the correct driver is installed
english.DriverPageTitle=USB-to-Serial Driver Notes
english.DriverPageBody=Serial Tool does NOT bundle any USB-to-Serial drivers.%n%nIf you use a USB-to-Serial cable or dev board, install the matching chip driver first:%n%n  - CH340 / CH341 (WCH):%n      https://www.wch-ic.com/downloads/CH341SER_EXE.html%n%n  - CP210x (Silicon Labs):%n      https://www.silabs.com/developers/usb-to-uart-bridge-vcp-drivers%n%n  - FTDI (FT232 etc.):%n      https://ftdichip.com/drivers/vcp-drivers/%n%n  - PL2303 (Prolific):%n      http://www.prolific.com.tw/UserFiles/files/PL2303_Prolific_DriverInstaller_v1200.zip%n%nAfter installation, replug the USB device and verify the COM port appears in Device Manager.

; =============================================================================
;  Pascal Script：插入一个自定义"驱动说明"页
; =============================================================================
[Code]
var
  DriverPage: TWizardPage;
  DriverMemo: TNewMemo;

procedure InitializeWizard;
begin
  DriverPage := CreateCustomPage(
    wpSelectTasks,
    ExpandConstant('{cm:DriverPageCaption}'),
    ExpandConstant('{cm:DriverPageDescription}')
  );

  DriverMemo := TNewMemo.Create(DriverPage);
  DriverMemo.Parent := DriverPage.Surface;
  DriverMemo.Left := 0;
  DriverMemo.Top := 0;
  DriverMemo.Width := DriverPage.SurfaceWidth;
  DriverMemo.Height := DriverPage.SurfaceHeight;
  DriverMemo.ScrollBars := ssVertical;
  DriverMemo.ReadOnly := True;
  DriverMemo.WordWrap := True;
  DriverMemo.Text := ExpandConstant('{cm:DriverPageBody}');
end;

{ 根据用户是否选择"全机器安装"来决定 AutoPF 指向哪里 }
function InitializeSetup(): Boolean;
begin
  Result := True;
end;
