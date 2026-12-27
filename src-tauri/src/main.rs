#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod aria2;
mod config;
mod onedrive;

use config::{Aria2Config, UiConfig};
use onedrive::FileItem;
use serde::{Deserialize, Serialize};
use std::fs;
use tauri::{image::Image, AppHandle, Emitter, Window};

const LIGHT_ICON_PNG: &[u8] = include_bytes!("../../assets/light/icon-256.png");
const DARK_ICON_PNG: &[u8] = include_bytes!("../../assets/dark/icon-256.png");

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
    onedrive::fetch_onedrive_files(&share_url).await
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
fn write_export_file(path: String, content: String) -> Result<(), String> {
    fs::write(&path, content).map_err(|e| format!("写入导出文件失败: {e}"))
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![
            fetch_files,
            test_aria2,
            push_to_aria2,
            load_aria2_config,
            save_aria2_config,
            load_ui_config,
            save_ui_config,
            set_app_icon,
            write_export_file,
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
