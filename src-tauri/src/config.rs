use serde::{Deserialize, Serialize};
use std::fs;
use std::path::{Path, PathBuf};

pub const LEGACY_CACHE_DIR: &str = ".onedrive_downloader";
pub const ARIA2_CONFIG_FILE: &str = "aria2_config.json";
pub const UI_CONFIG_FILE: &str = "ui_config.json";
pub const HISTORY_FILE: &str = "history.json";
const MAX_HISTORY: usize = 10;

#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq, Eq)]
pub struct Aria2Config {
    #[serde(default)]
    pub rpc: String,
    #[serde(default)]
    pub secret: String,
    #[serde(default)]
    pub dir: String,
    #[serde(default)]
    pub split: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct UiConfig {
    #[serde(default = "default_icon_theme")]
    pub icon_theme: String,
    #[serde(default)]
    pub download_dir: String,
}

fn default_icon_theme() -> String {
    "auto".to_string()
}

impl Default for UiConfig {
    fn default() -> Self {
        Self {
            icon_theme: default_icon_theme(),
            download_dir: String::new(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct HistoryEntry {
    pub url: String,
    pub count: usize,
    pub total_size: u64,
    pub timestamp: u64,
}

pub fn app_config_dir() -> PathBuf {
    #[cfg(target_os = "windows")]
    {
        if let Ok(appdata) = std::env::var("APPDATA") {
            return PathBuf::from(appdata).join("onedrive-downloader");
        }
    }
    #[cfg(target_os = "macos")]
    {
        if let Ok(home) = std::env::var("HOME") {
            return PathBuf::from(home)
                .join("Library")
                .join("Application Support")
                .join("onedrive-downloader");
        }
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        if let Ok(xdg) = std::env::var("XDG_CONFIG_HOME") {
            if !xdg.trim().is_empty() {
                return PathBuf::from(xdg).join("onedrive-downloader");
            }
        }
        if let Ok(home) = std::env::var("HOME") {
            return PathBuf::from(home).join(".config").join("onedrive-downloader");
        }
    }
    PathBuf::from(LEGACY_CACHE_DIR)
}

fn config_path(filename: &str) -> PathBuf {
    app_config_dir().join(filename)
}

fn legacy_path(filename: &str) -> PathBuf {
    Path::new(LEGACY_CACHE_DIR).join(filename)
}

fn ensure_cache_dir(dir: &Path) -> Result<(), String> {
    fs::create_dir_all(dir).map_err(|e| format!("创建配置目录失败: {e}"))
}

#[cfg(unix)]
fn tighten_permissions(path: &Path) {
    use std::os::unix::fs::PermissionsExt;
    if let Ok(meta) = fs::metadata(path) {
        let mut perms = meta.permissions();
        perms.set_mode(0o600);
        let _ = fs::set_permissions(path, perms);
    }
}

#[cfg(not(unix))]
fn tighten_permissions(_path: &Path) {}

pub fn load_aria2_config_from(path: &Path) -> Option<Aria2Config> {
    let text = fs::read_to_string(path).ok()?;
    let trimmed = text.trim_start_matches('\u{feff}');
    serde_json::from_str::<Aria2Config>(trimmed).ok()
}

pub fn save_aria2_config_to(path: &Path, config: &Aria2Config) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        ensure_cache_dir(parent)?;
    }
    if path.exists() {
        let backup = path.with_extension("json.bak");
        let _ = fs::copy(path, backup);
    }
    let json = serde_json::to_string_pretty(config)
        .map_err(|e| format!("序列化 Aria2 配置失败: {e}"))?;
    fs::write(path, json).map_err(|e| format!("写入 Aria2 配置失败: {e}"))?;
    tighten_permissions(path);
    Ok(())
}

pub fn load_aria2_config() -> Option<Aria2Config> {
    let primary = config_path(ARIA2_CONFIG_FILE);
    if let Some(cfg) = load_aria2_config_from(&primary) {
        return Some(cfg);
    }
    let legacy = legacy_path(ARIA2_CONFIG_FILE);
    if let Some(cfg) = load_aria2_config_from(&legacy) {
        let _ = save_aria2_config_to(&primary, &cfg);
        return Some(cfg);
    }
    None
}

pub fn save_aria2_config(config: &Aria2Config) -> Result<(), String> {
    save_aria2_config_to(&config_path(ARIA2_CONFIG_FILE), config)
}

pub fn load_ui_config() -> UiConfig {
    let primary = config_path(UI_CONFIG_FILE);
    if let Ok(text) = fs::read_to_string(&primary) {
        if let Ok(cfg) = serde_json::from_str::<UiConfig>(text.trim_start_matches('\u{feff}')) {
            return cfg;
        }
    }
    let legacy = legacy_path(UI_CONFIG_FILE);
    if let Ok(text) = fs::read_to_string(&legacy) {
        if let Ok(cfg) = serde_json::from_str::<UiConfig>(text.trim_start_matches('\u{feff}')) {
            let _ = save_ui_config(&cfg);
            return cfg;
        }
    }
    UiConfig::default()
}

pub fn save_ui_config(config: &UiConfig) -> Result<(), String> {
    let path = config_path(UI_CONFIG_FILE);
    if let Some(parent) = path.parent() {
        ensure_cache_dir(parent)?;
    }
    let json = serde_json::to_string_pretty(config)
        .map_err(|e| format!("序列化界面配置失败: {e}"))?;
    fs::write(&path, json).map_err(|e| format!("写入界面配置失败: {e}"))
}

pub fn load_history() -> Vec<HistoryEntry> {
    let path = config_path(HISTORY_FILE);
    let Ok(text) = fs::read_to_string(path) else {
        return Vec::new();
    };
    serde_json::from_str::<Vec<HistoryEntry>>(text.trim_start_matches('\u{feff}'))
        .unwrap_or_default()
}

pub fn save_history(entries: &[HistoryEntry]) -> Result<(), String> {
    let path = config_path(HISTORY_FILE);
    if let Some(parent) = path.parent() {
        ensure_cache_dir(parent)?;
    }
    let json = serde_json::to_string_pretty(entries)
        .map_err(|e| format!("序列化历史记录失败: {e}"))?;
    fs::write(&path, json).map_err(|e| format!("写入历史记录失败: {e}"))
}

pub fn push_history(entry: HistoryEntry) -> Vec<HistoryEntry> {
    let mut entries = load_history();
    entries.retain(|e| e.url != entry.url);
    entries.insert(0, entry);
    entries.truncate(MAX_HISTORY);
    let _ = save_history(&entries);
    entries
}

pub fn clear_history() -> Result<(), String> {
    save_history(&[])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roundtrip_aria2_config() {
        let tmp = std::env::temp_dir().join("onedrive_dl_rust_cfg_test");
        let _ = fs::remove_dir_all(&tmp);
        let path = tmp.join("aria2_config.json");
        let cfg = Aria2Config {
            rpc: "http://127.0.0.1:6800/jsonrpc".into(),
            secret: "abc".into(),
            dir: "/downloads".into(),
            split: "16".into(),
        };
        save_aria2_config_to(&path, &cfg).unwrap();
        assert_eq!(load_aria2_config_from(&path), Some(cfg.clone()));

        save_aria2_config_to(&path, &cfg).unwrap();
        assert!(tmp.join("aria2_config.json.bak").exists());

        fs::write(&path, "{bad").unwrap();
        assert_eq!(load_aria2_config_from(&path), None);
        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn legacy_aria2_config_defaults_new_fields() {
        let raw = r#"{"rpc":"http://127.0.0.1:6800/jsonrpc","secret":"pw"}"#;
        let cfg: Aria2Config = serde_json::from_str(raw).unwrap();
        assert_eq!(cfg.dir, "");
        assert_eq!(cfg.split, "");
    }
}
