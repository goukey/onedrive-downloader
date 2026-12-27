# OneDrive个人版下载器（Rust + Tauri v2 实验分支）

> 本分支 (`rust`) 是基于 **Rust + Tauri v2** 完整重写的 v3.0.0 实验版本。原 Python + PyQt6 版本请切换至 `main` 或 `dev` 分支。

## 功能特性（1:1 对齐 v3.0.0）
- ✅ 适配新版 `1drv.ms` 分享链接（`migratedtospo=true`），逐跳获取 `redeem` 避免访问受限域名
- ✅ 直接 `GET` Graph v2.0 接口，支持单文件与文件夹分享、`@odata.nextLink` 自动分页与子目录相对路径保留
- ✅ 原生 Rust 异步（`reqwest` + `rustls-tls` + `tokio`），429/5xx 自动指数退避重试
- ✅ 现代卡片式 HTML/CSS 界面，支持浅色 / 深色 / 跟随系统主题与双套高清图标联动
- ✅ Aria2 RPC 连接测试、实时文件名筛选、已选数量与总大小统计、进度条与时间戳日志
- ✅ 批量推送部分失败时保留失败项勾选便于重试；支持原生保存对话框导出直链
- ✅ 配置兼容 Python 版 `.onedrive_downloader/` 目录（Linux 下 `0600` 权限，备份覆盖）

## 目录结构
```text
├── src-tauri/
│   ├── Cargo.toml
│   ├── tauri.conf.json
│   ├── capabilities/default.json
│   └── src/
│       ├── main.rs       # Tauri 命令与进度事件
│       ├── onedrive.rs   # 分享链接解析、分页与递归
│       ├── aria2.rs      # Aria2 JSON-RPC 客户端
│       └── config.rs     # 配置读写与权限收紧
└── dist/
    ├── index.html
    ├── styles.css
    ├── app.js
    └── icons/
```

## 构建说明
推送至 `rust` 分支会自动触发 GitHub Actions 编译：
- `test`：运行 `cargo test`
- `build-windows`：产出 `onedrive-downloader.exe` 与 NSIS 安装包
- `build-linux`：产出裸二进制、`.deb` 与 `.AppImage`

## 开源协议
MIT License
