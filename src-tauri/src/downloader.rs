use crate::onedrive::FileItem;
use reqwest::{header::RANGE, Client, StatusCode};
use serde::Serialize;
use std::path::{Component, Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};
use tauri::{AppHandle, Emitter};
use tokio::fs::{self, OpenOptions};
use tokio::io::AsyncWriteExt;
use tokio::sync::Semaphore;

const DEFAULT_CONCURRENCY: usize = 3;

#[derive(Debug, Clone, Serialize)]
pub struct DownloadProgressEvent {
    pub row: usize,
    pub downloaded: u64,
    pub total: u64,
    pub speed_bps: f64,
    pub done: bool,
    pub cancelled: bool,
    pub error: String,
    pub path: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct DownloadSummary {
    pub success: usize,
    pub fail: usize,
    pub cancelled: bool,
}

/// 防止 rel_path 中的 `..` 或绝对路径越界写入目标目录之外。
pub fn safe_join_path(base_dir: &Path, rel_path: &str) -> PathBuf {
    let mut clean = PathBuf::new();
    for comp in Path::new(&rel_path.replace('\\', "/")).components() {
        if let Component::Normal(seg) = comp {
            clean.push(seg);
        }
    }
    if clean.as_os_str().is_empty() {
        clean.push("unnamed");
    }
    base_dir.join(clean)
}

async fn download_one(
    client: Client,
    app: AppHandle,
    row: usize,
    item: FileItem,
    base_dir: PathBuf,
    cancel: Arc<AtomicBool>,
) -> Result<(), String> {
    if cancel.load(Ordering::Relaxed) {
        let _ = app.emit(
            "download-progress",
            DownloadProgressEvent {
                row,
                downloaded: 0,
                total: item.size,
                speed_bps: 0.0,
                done: true,
                cancelled: true,
                error: String::new(),
                path: String::new(),
            },
        );
        return Err("已取消".into());
    }

    let rel = if item.rel_path.trim().is_empty() {
        item.name.as_str()
    } else {
        item.rel_path.as_str()
    };
    let target_path = safe_join_path(&base_dir, rel);
    if let Some(parent) = target_path.parent() {
        fs::create_dir_all(parent)
            .await
            .map_err(|e| format!("创建目录失败: {e}"))?;
    }

    let part_path = PathBuf::from(format!("{}.part", target_path.to_string_lossy()));
    let mut existing = fs::metadata(&part_path).await.map(|m| m.len()).unwrap_or(0);

    let mut req = client.get(&item.raw_url);
    if existing > 0 {
        req = req.header(RANGE, format!("bytes={existing}-"));
    }

    let mut resp = req
        .send()
        .await
        .map_err(|e| format!("连接下载服务器失败: {e}"))?;
    let status = resp.status();

    let (mut file, total, mut downloaded) = if status == StatusCode::PARTIAL_CONTENT && existing > 0 {
        let content_len = resp.content_length().unwrap_or(0);
        let total = if item.size > 0 {
            item.size
        } else {
            existing + content_len
        };
        let f = OpenOptions::new()
            .append(true)
            .open(&part_path)
            .await
            .map_err(|e| format!("打开续传文件失败: {e}"))?;
        (f, total, existing)
    } else if status.is_success() || status == StatusCode::RANGE_NOT_SATISFIABLE {
        if status == StatusCode::RANGE_NOT_SATISFIABLE && existing > 0 && existing == item.size {
            let _ = fs::rename(&part_path, &target_path).await;
            let _ = app.emit(
                "download-progress",
                DownloadProgressEvent {
                    row,
                    downloaded: existing,
                    total: existing,
                    speed_bps: 0.0,
                    done: true,
                    cancelled: false,
                    error: String::new(),
                    path: target_path.to_string_lossy().to_string(),
                },
            );
            return Ok(());
        }
        existing = 0;
        let total = resp.content_length().unwrap_or(item.size);
        let f = OpenOptions::new()
            .create(true)
            .write(true)
            .truncate(true)
            .open(&part_path)
            .await
            .map_err(|e| format!("创建临时文件失败: {e}"))?;
        (f, total, existing)
    } else {
        return Err(format!("HTTP {status}"));
    };

    let started = Instant::now();
    let start_bytes = downloaded;
    let mut last_emit = Instant::now() - Duration::from_millis(200);

    loop {
        if cancel.load(Ordering::Relaxed) {
            let _ = file.flush().await;
            let _ = app.emit(
                "download-progress",
                DownloadProgressEvent {
                    row,
                    downloaded,
                    total,
                    speed_bps: 0.0,
                    done: true,
                    cancelled: true,
                    error: String::new(),
                    path: String::new(),
                },
            );
            return Err("已取消".into());
        }

        let chunk = match resp.chunk().await {
            Ok(Some(c)) => c,
            Ok(None) => break,
            Err(e) => {
                let _ = file.flush().await;
                return Err(format!("读取数据失败: {e}"));
            }
        };

        file.write_all(&chunk)
            .await
            .map_err(|e| format!("写入文件失败: {e}"))?;
        downloaded += chunk.len() as u64;

        if last_emit.elapsed() >= Duration::from_millis(150) {
            let elapsed = started.elapsed().as_secs_f64().max(0.05);
            let speed_bps = (downloaded.saturating_sub(start_bytes)) as f64 / elapsed;
            let _ = app.emit(
                "download-progress",
                DownloadProgressEvent {
                    row,
                    downloaded,
                    total,
                    speed_bps,
                    done: false,
                    cancelled: false,
                    error: String::new(),
                    path: String::new(),
                },
            );
            last_emit = Instant::now();
        }
    }

    file.flush()
        .await
        .map_err(|e| format!("刷新文件缓冲失败: {e}"))?;
    drop(file);

    if target_path.exists() {
        let _ = fs::remove_file(&target_path).await;
    }
    fs::rename(&part_path, &target_path)
        .await
        .map_err(|e| format!("重命名完成文件失败: {e}"))?;

    let elapsed = started.elapsed().as_secs_f64().max(0.05);
    let speed_bps = (downloaded.saturating_sub(start_bytes)) as f64 / elapsed;
    let _ = app.emit(
        "download-progress",
        DownloadProgressEvent {
            row,
            downloaded,
            total: total.max(downloaded),
            speed_bps,
            done: true,
            cancelled: false,
            error: String::new(),
            path: target_path.to_string_lossy().to_string(),
        },
    );
    Ok(())
}

pub async fn download_batch(
    app: AppHandle,
    tasks: Vec<(usize, FileItem)>,
    base_dir: PathBuf,
    cancel: Arc<AtomicBool>,
) -> Result<DownloadSummary, String> {
    fs::create_dir_all(&base_dir)
        .await
        .map_err(|e| format!("创建保存目录失败: {e}"))?;

    let client = Client::builder()
        .connect_timeout(Duration::from_secs(15))
        .build()
        .map_err(|e| format!("创建下载客户端失败: {e}"))?;

    let sem = Arc::new(Semaphore::new(DEFAULT_CONCURRENCY));
    let mut handles = Vec::with_capacity(tasks.len());

    for (row, item) in tasks {
        let permit = sem
            .clone()
            .acquire_owned()
            .await
            .map_err(|e| format!("获取并发许可失败: {e}"))?;
        let client_c = client.clone();
        let app_c = app.clone();
        let base_c = base_dir.clone();
        let cancel_c = cancel.clone();

        handles.push(tokio::spawn(async move {
            let _permit = permit;
            let res = download_one(client_c, app_c.clone(), row, item, base_c, cancel_c.clone()).await;
            if let Err(ref err) = res {
                if err != "已取消" {
                    let _ = app_c.emit(
                        "download-progress",
                        DownloadProgressEvent {
                            row,
                            downloaded: 0,
                            total: 0,
                            speed_bps: 0.0,
                            done: true,
                            cancelled: false,
                            error: err.clone(),
                            path: String::new(),
                        },
                    );
                }
            }
            res
        }));
    }

    let mut success = 0usize;
    let mut fail = 0usize;
    for h in handles {
        match h.await {
            Ok(Ok(())) => success += 1,
            Ok(Err(e)) if e == "已取消" => {}
            _ => fail += 1,
        }
    }

    Ok(DownloadSummary {
        success,
        fail,
        cancelled: cancel.load(Ordering::Relaxed),
    })
}

pub fn open_folder(path: &str) -> Result<(), String> {
    #[cfg(target_os = "windows")]
    let status = std::process::Command::new("explorer").arg(path).spawn();
    #[cfg(target_os = "macos")]
    let status = std::process::Command::new("open").arg(path).spawn();
    #[cfg(all(unix, not(target_os = "macos")))]
    let status = std::process::Command::new("xdg-open").arg(path).spawn();

    status.map(|_| ()).map_err(|e| format!("打开目录失败: {e}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn safe_join_blocks_traversal() {
        let base = Path::new("/downloads");
        assert_eq!(
            safe_join_path(base, "../evil/file.txt"),
            PathBuf::from("/downloads/evil/file.txt")
        );
        assert_eq!(
            safe_join_path(base, "docs/sub/a.pdf"),
            PathBuf::from("/downloads/docs/sub/a.pdf")
        );
        assert_eq!(
            safe_join_path(base, ""),
            PathBuf::from("/downloads/unnamed")
        );
    }
}
