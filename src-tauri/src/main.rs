#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod aria2;
mod config;
mod downloader;
mod onedrive;

use config::{Aria2Config, HistoryEntry, UiConfig};
use downloader::DownloadSummary;
use onedrive::FileItem;
use serde::{Deserialize, Serialize};
use std::fs;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use tauri::{image::Image, AppHandle, Emitter, State, Window};

struct DownloadState {
    cancel: Mutex<Option<Arc<AtomicBool>>>,
}

const LIGHT_ICON_PNG: &[u8] = include_bytes!("../../assets/light/icon-256.png");
const DARK_ICON_PNG: &[u8] = include_bytes!("../../assets/dark/icon-256.png");
const CURRENT_VERSION: &str = env!("CARGO_PKG_VERSION");

#[derive(Debug, Clone, Serialize)]
struct UpdateInfo {
    latest: String,
    url: String,
}

#[derive(Debug, Deserialize)]
struct PushTask {
    row: usize,
    item: FileItem,
}

#[derive(Debug, Clone, Serialize)]
struct PushItemEvent {
    row: usize,
    success: bool,
    message: String,
}

#[derive(Debug, Clone, Serialize)]
struct PushSummary {
    success: usize,
    fail: usize,
    abort_reason: String,
}

#[tauri::command]
async fn fetch_files(share_url: String) -> Result<Vec<FileItem>, String> {
    let files = onedrive::fetch_onedrive_files(&share_url).await?;
    let total_size: u64 = files.iter().map(|f| f.size).sum();
    let timestamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    config::push_history(HistoryEntry {
        url: share_url.trim().to_string(),
        count: files.len(),
        total_size,
        timestamp,
    });
    Ok(files)
}

#[tauri::command]
fn load_history() -> Vec<HistoryEntry> {
    config::load_history()
}

#[tauri::command]
fn clear_history() -> Result<(), String> {
    config::clear_history()
}

fn is_newer_version(latest: &str, current: &str) -> bool {
    let parse = |s: &str| -> Vec<u64> {
        s.trim_start_matches('v')
            .split('.')
            .filter_map(|p| p.parse::<u64>().ok())
            .collect()
    };
    let l = parse(latest);
    let c = parse(current);
    l > c
}

#[tauri::command]
async fn check_update() -> Option<UpdateInfo> {
    let client = reqwest::Client::builder()
        .timeout(Duration::from_secs(5))
        .build()
        .ok()?;
    let resp = client
        .get("https://api.github.com/repos/goukey/onedrive-downloader/releases/latest")
        .header("User-Agent", "onedrive-downloader")
        .send()
        .await
        .ok()?;
    if !resp.status().is_success() {
        return None;
    }
    let data: serde_json::Value = resp.json().await.ok()?;
    let tag = data.get("tag_name").and_then(|v| v.as_str())?;
    let url = data.get("html_url").and_then(|v| v.as_str())?;
    if is_newer_version(tag, CURRENT_VERSION) {
        Some(UpdateInfo {
            latest: tag.to_string(),
            url: url.to_string(),
        })
    } else {
        None
    }
}

#[tauri::command]
async fn test_aria2(config: Aria2Config) -> Result<String, String> {
    aria2::test_connection(&config).await
}

#[tauri::command]
async fn push_to_aria2(
    app: AppHandle,
    tasks: Vec<PushTask>,
    config: Aria2Config,
) -> Result<PushSummary, String> {
    if let Err(msg) = aria2::test_connection(&config).await {
        return Ok(PushSummary {
            success: 0,
            fail: tasks.len(),
            abort_reason: msg,
        });
    }

    let mut success = 0usize;
    let mut fail = 0usize;
    let mut abort_reason = String::new();

    for task in tasks {
        let out_name = if task.item.rel_path.is_empty() {
            task.item.name.as_str()
        } else {
            task.item.rel_path.as_str()
        };
        match aria2::add_uri(&config, out_name, &task.item.raw_url).await {
            Ok(gid) => {
                success += 1;
                let _ = app.emit(
                    "push-progress",
                    PushItemEvent {
                        row: task.row,
                        success: true,
                        message: gid,
                    },
                );
            }
            Err(err) => {
                fail += 1;
                let _ = app.emit(
                    "push-progress",
                    PushItemEvent {
                        row: task.row,
                        success: false,
                        message: err.clone(),
                    },
                );
                if err.contains("密码错误") || err.contains("Aria2 未启动") || err.contains("RPC 地址错误") {
                    abort_reason = err;
                    break;
                }
            }
        }
    }

    Ok(PushSummary {
        success,
        fail,
        abort_reason,
    })
}

#[tauri::command]
fn load_aria2_config() -> Option<Aria2Config> {
    config::load_aria2_config()
}

#[tauri::command]
fn save_aria2_config(cfg: Aria2Config) -> Result<(), String> {
    config::save_aria2_config(&cfg)
}

#[tauri::command]
fn load_ui_config() -> UiConfig {
    config::load_ui_config()
}

#[tauri::command]
fn save_ui_config(cfg: UiConfig) -> Result<(), String> {
    config::save_ui_config(&cfg)
}

#[tauri::command]
fn set_app_icon(window: Window, theme: String) -> Result<(), String> {
    let bytes = if theme == "dark" {
        DARK_ICON_PNG
    } else {
        LIGHT_ICON_PNG
    };
    let icon = Image::from_bytes(bytes).map_err(|e| format!("解码图标失败: {e}"))?;
    window
        .set_icon(icon)
        .map_err(|e| format!("切换窗口图标失败: {e}"))
}

#[tauri::command]
async fn start_builtin_download(
    app: AppHandle,
    state: State<'_, DownloadState>,
    tasks: Vec<PushTask>,
    dir: String,
) -> Result<DownloadSummary, String> {
    let cancel = Arc::new(AtomicBool::new(false));
    {
        let mut guard = state.cancel.lock().map_err(|_| "锁状态异常".to_string())?;
        *guard = Some(cancel.clone());
    }
    let pairs = tasks.into_iter().map(|t| (t.row, t.item)).collect();
    let res = downloader::download_batch(app, pairs, PathBuf::from(dir), cancel).await;
    if let Ok(mut guard) = state.cancel.lock() {
        *guard = None;
    }
    res
}

#[tauri::command]
fn cancel_builtin_download(state: State<'_, DownloadState>) -> Result<(), String> {
    if let Ok(guard) = state.cancel.lock() {
        if let Some(flag) = guard.as_ref() {
            flag.store(true, Ordering::Relaxed);
        }
    }
    Ok(())
}

#[tauri::command]
fn open_folder(path: String) -> Result<(), String> {
    downloader::open_folder(&path)
}

#[tauri::command]
fn write_export_file(path: String, content: String) -> Result<(), String> {
    fs::write(&path, content).map_err(|e| format!("写入导出文件失败: {e}"))
}

fn main() {
    tauri::Builder::default()
        .manage(DownloadState {
            cancel: Mutex::new(None),
        })
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![
            fetch_files,
            test_aria2,
            push_to_aria2,
            start_builtin_download,
            cancel_builtin_download,
            open_folder,
            load_aria2_config,
            save_aria2_config,
            load_ui_config,
            save_ui_config,
            load_history,
            clear_history,
            check_update,
            set_app_icon,
            write_export_file,
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
