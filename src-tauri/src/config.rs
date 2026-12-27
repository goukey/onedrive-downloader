use serde::{Deserialize, Serialize};
use std::fs;
use std::path::{Path, PathBuf};

pub const CACHE_DIR: &str = ".onedrive_downloader";
pub const ARIA2_CONFIG_FILE: &str = "aria2_config.json";
pub const UI_CONFIG_FILE: &str = "ui_config.json";

#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq, Eq)]
pub struct Aria2Config {
    #[serde(default)]
    pub rpc: String,
    #[serde(default)]
    pub secret: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct UiConfig {
    #[serde(default = "default_icon_theme")]
    pub icon_theme: String,
}

fn default_icon_theme() -> String {
    "auto".to_string()
}

impl Default for UiConfig {
    fn default() -> Self {
        Self {
            icon_theme: default_icon_theme(),
        }
    }
}

fn config_path(filename: &str) -> PathBuf {
    Path::new(CACHE_DIR).join(filename)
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
    load_aria2_config_from(&config_path(ARIA2_CONFIG_FILE))
}

pub fn save_aria2_config(config: &Aria2Config) -> Result<(), String> {
    save_aria2_config_to(&config_path(ARIA2_CONFIG_FILE), config)
}

pub fn load_ui_config() -> UiConfig {
    let path = config_path(UI_CONFIG_FILE);
    let Ok(text) = fs::read_to_string(path) else {
        return UiConfig::default();
    };
    serde_json::from_str::<UiConfig>(text.trim_start_matches('\u{feff}')).unwrap_or_default()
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
        };
        save_aria2_config_to(&path, &cfg).unwrap();
        assert_eq!(load_aria2_config_from(&path), Some(cfg.clone()));

        // Overwrite backup works
        save_aria2_config_to(&path, &cfg).unwrap();
        assert!(tmp.join("aria2_config.json.bak").exists());

        // Corrupt JSON returns None
        fs::write(&path, "{bad").unwrap();
        assert_eq!(load_aria2_config_from(&path), None);
        let _ = fs::remove_dir_all(&tmp);
    }
}
