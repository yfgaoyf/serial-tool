# 代码签名 & Inno Setup 安装包构建指南

> 版本：v1.3.0 · 配合 `sign.ps1` 与 `installer.iss` 使用

---

## 一、总体流程

```
┌─────────────────────────┐
│ 1. PyInstaller 打包     │  →  dist/SerialTool.exe
│    pyinstaller ...spec  │
└───────────┬─────────────┘
            │
┌───────────▼─────────────┐
│ 2. 自签名证书签名 EXE   │  →  签名后的 SerialTool.exe
│    .\sign.ps1           │
└───────────┬─────────────┘
            │
┌───────────▼─────────────┐
│ 3. Inno Setup 编译安装包│  →  Output/SerialTool_Setup_v1.3.0.exe
│    iscc installer.iss   │
└───────────┬─────────────┘
            │
┌───────────▼─────────────┐
│ 4. 再次签名安装包       │  →  有签名的 Setup.exe
│    .\sign.ps1 -SignInstaller
└─────────────────────────┘
```

---

## 二、代码签名（自签名测试）

### 2.1 前置条件

- **Windows 10 / 11** 系统（本机 PowerShell 5.1+ 即可）
- **Windows 10/11 SDK**（提供 `signtool.exe`）
  下载：<https://developer.microsoft.com/windows/downloads/windows-sdk/>
  安装时至少勾选 "Windows SDK Signing Tools for Desktop Apps"

### 2.2 首次生成自签证书

```powershell
# 在项目根目录执行
.\sign.ps1 -CreateCert
```

脚本会：
1. 用 `New-SelfSignedCertificate` 生成 RSA-2048 / SHA256 代码签名证书
2. 导出为 `SerialTool_dev.pfx`（密码默认 `123456`）
3. 自动导入当前用户的"受信任的根证书颁发机构"——**本机**打开签名后的 EXE 不再有警告
4. 同时导出 `.cer` 公钥文件（可复制到其他测试机导入，让测试机也信任）

> ⚠️ **重要**：自签名证书**只在导入了该证书的机器上**有效。最终用户的电脑仍会看到 SmartScreen 警告。
> 若要面向公众发布，必须购买 CA 颁发的代码签名证书（推荐 **EV Code Signing Certificate**，可立即获得 SmartScreen 信任）。

### 2.3 日常签名

每次重新打包 `dist/SerialTool.exe` 后：

```powershell
.\sign.ps1
```

脚本会：
- 自动定位 `signtool.exe`
- 用 PFX 签名 `dist\SerialTool.exe`
- 嵌入 RFC 3161 时间戳（防止证书过期后旧签名失效）
- 运行 `signtool verify /pa /v` 校验签名

### 2.4 同时签安装包

Inno Setup 编译后再执行：

```powershell
.\sign.ps1 -SignInstaller
```

会额外签名 `Output\*.exe`。

### 2.5 常用参数

| 参数 | 说明 | 默认 |
|---|---|---|
| `-CreateCert` | 生成自签证书（一次性） | — |
| `-SignInstaller` | 同时签名 Output 下的安装包 | off |
| `-PfxPath` | PFX 文件路径 | `.\SerialTool_dev.pfx` |
| `-PfxPassword` | PFX 密码 | `123456` |
| `-TimestampUrl` | RFC 3161 时间戳服务器 | DigiCert |

---

## 三、Inno Setup 安装包

### 3.1 安装 Inno Setup

下载并安装 **Inno Setup 6.x**：<https://jrsoftware.org/isdl.php>
安装时请勾选"Inno Setup Preprocessor (ISPP)"（本脚本使用了 `#define`）。

### 3.2 编译方式

**方式 A：图形界面**
1. 双击 `installer.iss` → 用 Inno Setup Compiler 打开
2. 菜单 **Build → Compile** (或按 F9)
3. 可选：**Run** 试运行安装流程

**方式 B：命令行**
```powershell
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" installer.iss
```

### 3.3 产物

输出到 `Output\SerialTool_Setup_v1.3.0.exe`（约 35–40 MB）。

### 3.4 安装包特性

| 功能 | 实现 |
|---|---|
| **安装模式选择** | `PrivilegesRequired=lowest` + `PrivilegesRequiredOverridesAllowed=dialog`，启动时弹窗让用户选"当前用户 / 所有用户" |
| **桌面快捷方式** | `[Tasks]` + `[Icons]{autodesktop}`，勾选即可创建 |
| **开始菜单快捷方式** | 自动创建于 `{group}`（程序组） |
| **中英双语** | `[Languages]` 同时加载 ChineseSimplified.isl 与 Default.isl，安装时选语言 |
| **驱动说明页** | Pascal 脚本 `CreateCustomPage` 在"任务选择"之后插入，内含 CH340 / CP210x / FTDI / PL2303 下载链接 |
| **卸载清理** | `[UninstallDelete]` 清理遗留日志 |
| **最低系统** | `MinVersion=10.0.17763`（Win10 1809+） |

### 3.5 安装向导流程

```
欢迎页 → 语言选择 → 许可证（如有）
       → 选择安装位置（根据用户权限自动 per-user / per-machine）
       → 选择附加任务（桌面快捷方式）
       → ▶ USB 转串口驱动说明（自定义页）
       → 准备安装 → 安装 → 完成（可勾选立即运行）
```

---

## 四、端到端发布脚本（一键流水线）

如果希望一条命令完成"打包 → 签名 → 安装包 → 签名"，创建 `release.ps1`：

```powershell
# release.ps1
$ErrorActionPreference = "Stop"

# 1. 确保没有进程占用
Stop-Process -Name SerialTool -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2

# 2. PyInstaller 打包
pyinstaller SerialTool.spec --clean --noconfirm

# 3. 签名主程序
.\sign.ps1

# 4. Inno Setup 编译安装包
$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
& $iscc installer.iss

# 5. 签名安装包
.\sign.ps1 -SignInstaller

Write-Host "🎉 发布完成：Output\SerialTool_Setup_v1.3.0.exe" -ForegroundColor Green
```

用法：
```powershell
.\release.ps1
```

---

## 五、常见问题

### Q1：签完名双击 EXE 仍然弹 SmartScreen 警告？
**答**：自签名证书的正常表现。SmartScreen 只信任 CA 颁发的证书。
开发/内部分发场景可忽略；公开发布请购买商业代码签名证书。

### Q2：`signtool sign` 报错 "No certificates were found"？
**答**：
- 检查 PFX 路径：`Test-Path .\SerialTool_dev.pfx`
- 检查 PFX 密码是否正确
- 首次使用请先 `.\sign.ps1 -CreateCert`

### Q3：Inno Setup 编译报 "Unknown identifier CustomMessages"？
**答**：Inno Setup 版本过低。请升级到 **Inno Setup 6.2+**。

### Q4：安装包太大（> 60 MB）？
**答**：
- 确认 `Compression=lzma2/ultra` + `SolidCompression=yes` 已启用
- 确认 PyInstaller 打包时 `upx=True`
- 只有 `SerialTool.exe`（~35 MB）+ 文档，压缩后通常在 25–35 MB 之间

### Q5：时间戳服务器连接失败？
**答**：换一个：
```
http://timestamp.sectigo.com
http://timestamp.globalsign.com/tsa/r6advanced1
http://timestamp.apple.com/ts01
```
修改 `sign.ps1` 中的 `-TimestampUrl` 参数即可。

### Q6：要签名给所有用户装的软件，自签名证书够用吗？
**答**：**不够**。
- 仅导入到 `CurrentUser\Root` 只影响当前用户
- 想让所有用户都信任，需管理员权限把证书导入 `LocalMachine\Root`
- 但这仍然是"本机信任"，**其他电脑**仍不信任
- 真正商用请买 **EV Code Signing**（立即信任）或 **OV Code Signing**（需积累信誉）

---

## 六、从自签证书升级到商用证书

获得商用 PFX 后，只需替换 `sign.ps1` 参数：

```powershell
.\sign.ps1 -PfxPath "C:\certs\MyCompany_EV.pfx" -PfxPassword "真实密码"
```

或直接编辑 `sign.ps1` 默认值。其余脚本与 `installer.iss` 无需改动。

---

## 七、发布检查清单

发布前逐项确认：

- [ ] `app/constants.py` 中 `APP_VERSION` 已更新
- [ ] `RELEASE_NOTES.md` 的 v1.x.x 变更记录已补充
- [ ] `installer.iss` 中 `MyAppVersion` 与 APP_VERSION 一致
- [ ] `release.ps1` 端到端执行成功
- [ ] 安装到干净 Win10/Win11 虚拟机验证：
  - [ ] 安装向导中英文切换正常
  - [ ] per-user / per-machine 两种模式都能安装
  - [ ] 驱动说明页文字显示完整
  - [ ] 桌面 / 开始菜单快捷方式生成
  - [ ] 启动后 About 显示正确版本号
  - [ ] 卸载后安装目录清理干净
- [ ] 计算 SHA256 并在发布页公布
- [ ] 存档 PDB / 源码 Tag（方便后续问题定位）
