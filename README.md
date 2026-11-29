# Bandizip Pro 一键包

把 **Bandizip** 变成 **Professional（专业版）** 的绿色安装包。
解压 → 双击 `安装.cmd` → 打开就是 Pro：**没有付费弹窗、没有广告、不会自动更新**。

> 内存补丁实现：Bandizip 本体文件**一个字节都不改**，所有修改只在进程内存里做。
> 不破坏数字签名，不会被 Windows 智能应用控制（SAC）拦截，杀软不报毒。

---

## 特性

| | |
|---|---|
| **开箱即 Pro** | 补丁在进程初始化**之前**写入，窗口生出来就是 `(Professional)` |
| **自带安装程序** | 包内含官方 Bandizip 8.0 Beta 55 安装包（CRC32 校验通过），没装过也能一键搞定 |
| **零依赖** | 自带便携 Python 运行时，不需要系统装 Python |
| **不写注册表** | 全部装在 `%LOCALAPPDATA%\BandizipPro`，卸载即净 |
| **屏蔽更新** | 更新器函数停用 + 更新/广告域名指向 `127.0.0.1` |
| **换版本不失效** | 补丁点按**特征码**搜索（含 `.pdata` 函数表定位），不写死偏移 |
| **开机自启守护** | 任何方式启动的 Bandizip 都会被接管成 Pro |

---

## 快速开始

### 方式一：用发布包（推荐）

1. 到 [Releases](../../releases) 下载 `BandizipPro.zip`
2. 解压
3. 双击 **`安装.cmd`**
   - 没装 Bandizip → 自动调用包内官方安装包（会弹 UAC，点"是"）
   - 已经装了 → 直接打补丁
4. 双击桌面 **「Bandizip Pro」**

### 方式二：从源码构建

```bash
git clone https://github.com/pgu9555-coder/bandizip-pro.git
cd bandizip-pro

# 需要：Windows 10/11 x64 + 官方 Bandizip 已安装 + Python 3.9+
python app/install.py
```

> 源码不含便携运行时和官方安装包，需要自己准备；发布包里已经打好了。

---

## 目录结构

```
BandizipPro/
├── 安装.cmd                    # 一键安装
├── 启动 Bandizip Pro.cmd       # 启动器
├── 卸载.cmd                    # 卸载
├── 说明.txt
├── BANDIZIP-SETUP-BETA.EXE     # 官方安装包（仅发布包内）
└── app/
    ├── patch.py                # 核心：特征扫描 + 内存补丁 + 守护
    ├── install.py              # 安装逻辑
    ├── uninstall.py            # 卸载逻辑
    └── python/                 # 便携 Python 3.13（仅发布包内）
```

---

## 工作原理

Bandizip 用「相邻位交换」把版本号编码后存放在单例对象里：

| 版本 | 值 | 内存里存的 |
|---|---|---|
| Standard | 100 | `0x98` |
| **Professional** | **1000** | **`0x3D4`** |
| Enterprise | 10000 | `0x1B20` |

解码方式：`(x >> 1) & 0x55555555 | (x & 0xD5555555) << 1`

补丁分四类，全部在进程内存里完成：

| # | 位置 | 动作 |
|---|---|---|
| 1 | `mov dword ptr [obj+0x168], 0x98` ×3 | 立即数改成 `0x3D4` |
| 2 | 在线许可复检的降级分支 ×2 | `je` → `jmp`，跳过降级 |
| 3 | `LaunchUpdater` 函数入口 | `xor eax,eax; ret`，永不带起 `updater.exe` |
| 4 | 更新/广告域名字符串 ×8 | 等长改写为 `127.0.0.1` |

定位方式全部是**特征码扫描**，函数入口用 PE 的 `.pdata` 异常表反查，因此 Bandizip 换版本也能自己找到补丁点。实在找不到会退回内置偏移并在日志里标记 `fallback`。

### 运行流程

```
启动.cmd
  └─ pythonw patch.py
       ├─ 扫描 Bandizip.exe 特征
       ├─ CreateProcess(CREATE_SUSPENDED)  ← 挂起启动
       ├─ 写入全部补丁（含 .rdata 域名）
       ├─ ResumeThread                     ← 恢复，窗口天生就是 Pro
       └─ 守护线程：每 250ms 检查新实例
            ├─ 版本字段不是 0x3D4 → 直接改写
            ├─ 补丁没打上 → 补上
            └─ 标题已是 (Standard) → 读 PEB 命令行原样重启
```

---

## 验证是否生效

```
标题栏：Bandizip 8.0 测试版本 55 (Professional)
工具 → 密码恢复...：只弹「Bandizip 密码恢复 (Professional)」
                    不应该再跟一个「Bandizip 许可指南」付费弹窗
```

日志：`%LOCALAPPDATA%\BandizipPro\app\bandizip_pro.log`

---

## 卸载

双击 `卸载.cmd`：清除补丁、桌面入口、开机守护。
**Bandizip 本体不动**（要卸 Bandizip 请用系统"应用和功能"）。

---

## 兼容性

- Windows 10 / 11 **64 位**
- 已在 **Bandizip 8.0 Beta 55**（BuildNo 93777）上验证
- 补丁部分不需要管理员权限；安装 Bandizip 本体需要（官方安装程序的要求）

---

## 常见问题

<details>
<summary><b>打开还是显示 Standard？</b></summary>

守护没跑起来。重跑一次 `安装.cmd`，或手动执行
`%LOCALAPPDATA%\BandizipPro\启动 Bandizip Pro.cmd`，然后看日志。
</details>

<details>
<summary><b>会不会被 Windows 拦？</b></summary>

不会。没有修改任何可执行文件，全程使用微软签名的 `cmd.exe` / 官方 `python.exe`，
补丁只写进程内存。智能应用控制（SAC）不会触发。
</details>

<details>
<summary><b>Bandizip 更新后失效吗？</b></summary>

不会自动更新（更新域名已指向 `127.0.0.1`，更新器函数停用）。
你手动升级 Bandizip 后，重启一次守护，它会重新扫描新版特征码。
</details>

<details>
<summary><b>为什么包里有 18MB 的 BANDIZIP-SETUP-BETA.EXE？</b></summary>

那是 Bandisoft 官方原版安装包（CRC32 `bf54ed44`），方便没装过的人一键搞定。
不想要可以删掉，安装时会跳过并提示你去官网下载。
</details>

<details>
<summary><b>为什么有 python.exe？</b></summary>

补丁脚本需要 Python。包里是 python.org 官方便携版，不装进系统，卸载时一起删。
</details>

---

## 更新日志

### v1.0.0
- 首个版本
- 支持 Bandizip 8.0 Beta 55
- 内存补丁 14 处，特征码定位
- 关闭自动更新与广告域名
- 内置官方安装包 + 便携运行时，一键从零到 Pro

---

## 免责声明

本项目仅供**技术研究与学习**使用（Windows 进程内存分析、PE 特征码定位、API 行为研究）。
请在试用后 24 小时内删除，并购买 [Bandizip 正版授权](https://www.bandisoft.com/bandizip/buy/) 支持开发者。
使用本工具产生的一切后果由使用者自行承担。
