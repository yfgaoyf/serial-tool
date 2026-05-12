# OfficeScan 白名单申请 / AV 例外工单

## 一、问题现象

双击本机自研工具 `SerialTool.exe` 启动时，Windows 弹出如下错误：

> Windows 无法访问指定设备、路径或文件。你可能没有适当的权限访问该项目。

截图文件弹窗标题为：
`C:\Users\Administrator\Documents\trae_projects\serial-tool\dist\SerialTool.exe`

## 二、根因判断（开发者自查结论）

已排除以下可能：
- ❌ 文件权限：当前账户 `HX-202505061616\Administrator`，文件完全可读可执行
- ❌ Windows Defender：事件日志无告警
- ❌ MotW (网络下载标记)：文件无 Zone.Identifier ADS
- ❌ PyInstaller onefile 启动时解压到 %TEMP%：**单目录 (onedir) 版同样无法启动**，说明不是 onefile 特征触发
- ❌ UPX 压缩壳：onedir 版已关闭 UPX，仍被拦截
- ❌ 程序自身 bug：`Process.Start()` 层面即被静默杀掉，尚未进入 Python 运行时

**唯一仍在运行的企业安全软件**：

| 属性 | 值 |
|---|---|
| 产品名称 | 亚信安全防毒墙网络版防病毒 (Asiainfo OfficeScan Client) |
| 客户端版本 | 16.0.0.6195 |
| productState | 266240 (0x41000) = 实时保护开启 + 病毒库最新 |
| 守护进程 | `C:\Program Files (x86)\Asiainfo Security\OfficeScan Client\TmListen.exe` |

现象完全符合 OfficeScan **行为监控 (Behavior Monitoring) 对"未知/新生成签名的 PE 文件静默阻断"策略**的典型表现：
无事件提示、无查杀弹窗、exe 在 `CreateProcess` 阶段即被内核驱动拦下。

## 三、申请内容

请为以下项目目录添加 **OfficeScan 实时扫描 + 行为监控** 双向白名单例外：

```
C:\Users\Administrator\Documents\trae_projects\serial-tool\
```

或分项加白（若不允许加白整个目录）：

```
C:\Users\Administrator\Documents\trae_projects\serial-tool\dist\SerialTool.exe
C:\Users\Administrator\Documents\trae_projects\serial-tool\dist\SerialTool\SerialTool.exe
C:\Users\Administrator\Documents\trae_projects\serial-tool\Output\SerialTool_Setup_v1.3.0.exe
C:\Users\Administrator\Documents\trae_projects\serial-tool\Output\SerialTool_Portable_v1.3.0.exe
```

## 四、待加白文件清单（含 SHA-256 便于校验）

| 产物 | 大小 | SHA-256 |
|---|---|---|
| `dist\SerialTool.exe` (单文件版) | 35.08 MB | `584B0249CE7B3ADDE3D8C890DA5C04D30B103F65A0F449CF9A0F6D4D9838E76B` |
| `Output\SerialTool_Setup_v1.3.0.exe` (Inno Setup 安装包) | 36.69 MB | `45DD837D7DEA42BE3B0871DDEC3301F7237F69FFCBA5999B85A291A7BE234CE9` |
| `Output\SerialTool_Portable_v1.3.0.exe` (单文件便携版) | 35.08 MB | `E290A77F04FA56E1BAC82EE9AEDB97CBD4A3A457E91734761EF143D4EC1B86A5` |
| `dist\SerialTool\SerialTool.exe` (单目录版主程序) | 2.14 MB | `7E6C28D3CFD175BB3CD5998E04D78BC7BBEE5CA35176722B9CCB687C5D10ABA0` |

## 五、代码签名证书信息

| 属性 | 值 |
|---|---|
| Signer | `CN=SerialTool Dev (Self-Signed), O=GaoYanfeng, C=CN` |
| Issuer | `CN=SerialTool Dev (Self-Signed), O=GaoYanfeng, C=CN` |
| Thumbprint | `0E80FA6A6695CE1504EE1AEA43EB0124D57B6897` |
| 有效期 | 2026-05-11 ~ 2031-05-11 |
| 时间戳 | DigiCert SHA256 RSA4096 Timestamp Responder 2025 |
| 验证状态 | `Valid` (使用 `Get-AuthenticodeSignature` 验证) |

**说明**：证书为开发者自签证书，非 CA 颁发。若贵司安全策略仅信任公认 CA 签发的
代码签名证书，可将上述 Thumbprint 加入 OfficeScan "允许的代码签名者" 列表，
或为该发布主题单独开例外。

## 六、工具说明 (正当性材料)

- **工具名称**：Serial Tool (串口调试助手)
- **版本**：v1.3.0
- **用途**：串口通信调试、日志标记、协议抓包，用于 R&D 环境下与硬件联调
- **技术栈**：Python 3.x + PyQt6，使用 PyInstaller 打包成 Windows 可执行文件
- **代码位置**：`C:\Users\Administrator\Documents\trae_projects\serial-tool\`
- **入口源码**：`main.py`
- **依赖**：pyserial (开源)，PyQt6 (开源)
- **开源/内部**：内部自研 (GaoYanfeng)
- **是否联网**：**否**。纯本地串口 I/O 工具，不访问互联网，无上报、无遥测

## 七、请求机器信息

| 项 | 值 |
|---|---|
| 主机名 | `HX-202505061616` |
| 当前用户 | `HX-202505061616\Administrator` |
| 操作系统 | Microsoft Windows 10 专业版 (10.0.19045) |
| OfficeScan 客户端版本 | 16.0.0.6195 |

## 八、临时规避手段（不推荐长期使用）

在 IT 配置例外前，若急需运行，可尝试：
1. 在 OfficeScan 客户端托盘图标右键 → "解除"/"暂停"实时扫描 (如有权限)
2. 将 exe 复制到 OfficeScan 默认排除的系统路径 (如 `C:\Windows\Temp\` 下某些子目录)，效果因配置而异

---

> **联系人**：Administrator / GaoYanfeng
> **填写日期**：2026-05-12
> **生成工具**：Trae IDE + PyInstaller 6.x
