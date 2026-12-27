use reqwest::header::{HeaderMap, HeaderValue, ACCEPT, ACCEPT_LANGUAGE, AUTHORIZATION, ORIGIN, REFERER, USER_AGENT};
use reqwest::{redirect::Policy, Client, StatusCode};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::time::Duration;
use url::Url;

const APP_UUID: &str = "5cbed6ac-a083-4e14-b191-b4ba07653de2";
const BADGER_TOKEN_URL: &str = "https://api-badgerp.svc.ms/v1.0/token";
const API_BASE: &str = "https://my.microsoftpersonalcontent.com/_api/v2.0";
const BROWSER_UA: &str =
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:135.0) Gecko/20100101 Firefox/135.0";

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct FileItem {
    pub name: String,
    pub rel_path: String,
    pub size: u64,
    pub raw_url: String,
}

#[derive(Debug, Deserialize)]
struct BadgerAuth {
    #[serde(rename = "authScheme")]
    auth_scheme: String,
    token: String,
}

fn capitalize(s: &str) -> String {
    let mut chars = s.chars();
    match chars.next() {
        None => String::new(),
        Some(first) => first.to_uppercase().collect::<String>() + chars.as_str(),
    }
}

pub fn extract_redeem(raw_url: &str) -> Result<String, String> {
    let parsed = Url::parse(raw_url)
        .map_err(|e| format!("无法解析跳转链接: {e}"))?;
    for (k, v) in parsed.query_pairs() {
        if k == "redeem" && !v.is_empty() {
            return Ok(v.into_owned());
        }
    }
    Err("无法从跳转链接中解析 redeem 参数，请确认分享链接有效且为个人版 1drv.ms 链接".into())
}

fn download_url(item: &Value) -> String {
    item.get("@microsoft.graph.downloadUrl")
        .or_else(|| item.get("@content.downloadUrl"))
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string()
}

fn encode_item_id(item_id: &str) -> String {
    let mut out = String::with_capacity(item_id.len());
    for byte in item_id.bytes() {
        let is_safe = byte.is_ascii_alphanumeric()
            || matches!(byte, b'-' | b'_' | b'.' | b'~' | b'!' | b':');
        if is_safe {
            out.push(byte as char);
        } else {
            out.push_str(&format!("%{byte:02X}"));
        }
    }
    out
}

fn auth_headers(auth: &BadgerAuth) -> Result<HeaderMap, String> {
    let mut headers = HeaderMap::new();
    headers.insert(ACCEPT, HeaderValue::from_static("*/*"));
    headers.insert(ACCEPT_LANGUAGE, HeaderValue::from_static("zh-CN,zh;q=0.9,en;q=0.8"));
    headers.insert(ORIGIN, HeaderValue::from_static("https://onedrive.live.com"));
    headers.insert(REFERER, HeaderValue::from_static("https://onedrive.live.com/"));
    headers.insert(USER_AGENT, HeaderValue::from_static(BROWSER_UA));
    headers.insert("Prefer", HeaderValue::from_static("autoredeem"));
    let auth_value = format!("{} {}", capitalize(&auth.auth_scheme), auth.token);
    headers.insert(
        AUTHORIZATION,
        HeaderValue::from_str(&auth_value).map_err(|e| format!("构造 Authorization 头失败: {e}"))?,
    );
    Ok(headers)
}

fn should_retry_status(status: StatusCode) -> bool {
    matches!(status.as_u16(), 429 | 500 | 502 | 503 | 504)
}

async fn get_json_with_retry(
    client: &Client,
    url: &str,
    headers: &HeaderMap,
) -> Result<Value, String> {
    let mut last_err = String::new();
    for attempt in 0..5u32 {
        match client.get(url).headers(headers.clone()).send().await {
            Ok(resp) => {
                let status = resp.status();
                if should_retry_status(status) && attempt < 4 {
                    last_err = format!("HTTP {status}");
                } else if !status.is_success() {
                    let body = resp.text().await.unwrap_or_default();
                    let snippet: String = body.chars().take(200).collect();
                    return Err(format!("请求失败 (HTTP {status}): {snippet}"));
                } else {
                    return resp
                        .json::<Value>()
                        .await
                        .map_err(|e| format!("解析 API JSON 失败: {e}"));
                }
            }
            Err(e) => {
                last_err = e.to_string();
                if attempt == 4 {
                    return Err(format!("网络请求失败: {last_err}"));
                }
            }
        }
        tokio::time::sleep(Duration::from_millis(300 * (1u64 << attempt.min(3)))).await;
    }
    Err(format!("请求重试耗尽: {last_err}"))
}

async fn resolve_redeem(client: &Client, share_url: &str) -> Result<String, String> {
    let mut current = Url::parse(share_url)
        .map_err(|e| format!("分享链接格式无效: {e}"))?;
    for _ in 0..5 {
        if let Ok(r) = extract_redeem(current.as_str()) {
            return Ok(r);
        }
        let resp = client
            .get(current.clone())
            .header(USER_AGENT, BROWSER_UA)
            .send()
            .await
            .map_err(|e| format!("请求分享链接失败: {e}"))?;
        if let Some(loc) = resp.headers().get(reqwest::header::LOCATION) {
            let loc_str = loc.to_str().map_err(|_| "重定向 Location 含非法字符".to_string())?;
            current = current
                .join(loc_str)
                .map_err(|e| format!("拼接重定向地址失败: {e}"))?;
            continue;
        }
        if !resp.status().is_success() {
            return Err(format!("访问分享链接失败 (HTTP {})", resp.status()));
        }
        return extract_redeem(resp.url().as_str());
    }
    extract_redeem(current.as_str())
}

async fn list_folder_children(
    client: &Client,
    headers: &HeaderMap,
    drive_id: &str,
    item_id: &str,
    rel_dir: &str,
    out: &mut Vec<FileItem>,
) -> Result<(), String> {
    let mut next_url = Some(format!(
        "{API_BASE}/drives/{}/items/{}/children?%24top=100",
        drive_id.to_lowercase(),
        encode_item_id(item_id)
    ));

    while let Some(url) = next_url {
        let data = get_json_with_retry(client, &url, headers).await?;
        let Some(items) = data.get("value").and_then(|v| v.as_array()) else {
            return Err("无法解析文件列表，响应中缺少 value 字段".into());
        };

        for item in items {
            let name = item.get("name").and_then(|v| v.as_str()).unwrap_or("unnamed");
            if item.get("folder").is_some() {
                if let Some(child_id) = item.get("id").and_then(|v| v.as_str()) {
                    let child_rel_dir = format!("{rel_dir}{name}/");
                    Box::pin(list_folder_children(
                        client,
                        headers,
                        drive_id,
                        child_id,
                        &child_rel_dir,
                        out,
                    ))
                    .await?;
                }
            } else {
                let raw_url = download_url(item);
                if raw_url.is_empty() {
                    continue;
                }
                out.push(FileItem {
                    name: name.to_string(),
                    rel_path: format!("{rel_dir}{name}"),
                    size: item.get("size").and_then(|v| v.as_u64()).unwrap_or(0),
                    raw_url,
                });
            }
        }

        next_url = data
            .get("@odata.nextLink")
            .and_then(|v| v.as_str())
            .map(|s| s.to_string());
    }
    Ok(())
}

pub async fn fetch_onedrive_files(share_url: &str) -> Result<Vec<FileItem>, String> {
    let trimmed = share_url.trim();
    if trimmed.is_empty() {
        return Err("分享链接不能为空".into());
    }

    let no_redirect_client = Client::builder()
        .redirect(Policy::none())
        .connect_timeout(Duration::from_secs(10))
        .timeout(Duration::from_secs(30))
        .build()
        .map_err(|e| format!("创建 HTTP 客户端失败: {e}"))?;

    let api_client = Client::builder()
        .connect_timeout(Duration::from_secs(10))
        .timeout(Duration::from_secs(30))
        .build()
        .map_err(|e| format!("创建 HTTP 客户端失败: {e}"))?;

    let redeem = resolve_redeem(&no_redirect_client, trimmed).await?;

    let token_resp = api_client
        .post(BADGER_TOKEN_URL)
        .header(USER_AGENT, BROWSER_UA)
        .form(&[("appId", APP_UUID)])
        .send()
        .await
        .map_err(|e| format!("获取 Badger Token 失败: {e}"))?;
    if !token_resp.status().is_success() {
        return Err(format!("获取 Badger Token 失败 (HTTP {})", token_resp.status()));
    }
    let auth: BadgerAuth = token_resp
        .json()
        .await
        .map_err(|e| format!("解析 Badger Token 失败: {e}"))?;

    let headers = auth_headers(&auth)?;
    let share_api = format!("{API_BASE}/shares/u!{redeem}/driveitem");
    let share_item = get_json_with_retry(&api_client, &share_api, &headers).await?;

    if share_item.get("folder").is_none() {
        let single_url = download_url(&share_item);
        if !single_url.is_empty() {
            let file_name = share_item
                .get("name")
                .and_then(|v| v.as_str())
                .unwrap_or("unnamed")
                .to_string();
            return Ok(vec![FileItem {
                name: file_name.clone(),
                rel_path: file_name,
                size: share_item.get("size").and_then(|v| v.as_u64()).unwrap_or(0),
                raw_url: single_url,
            }]);
        }
    }

    let item_id = share_item
        .get("id")
        .and_then(|v| v.as_str())
        .ok_or_else(|| "无法从 shares/driveitem 响应中解析 itemId".to_string())?;
    let drive_id = share_item
        .get("parentReference")
        .and_then(|p| p.get("driveId"))
        .and_then(|v| v.as_str())
        .map(|s| s.to_string())
        .or_else(|| item_id.split('!').next().map(|s| s.to_string()))
        .ok_or_else(|| "无法从 shares/driveitem 响应中解析 driveId".to_string())?;

    let mut files = Vec::new();
    list_folder_children(&api_client, &headers, &drive_id, item_id, "", &mut files).await?;
    Ok(files)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn extract_redeem_works() {
        let url = "https://onedrive.live.com/:f:/g/personal/ABC/xyz?migratedtospo=true&redeem=R123";
        assert_eq!(extract_redeem(url).unwrap(), "R123");
        assert!(extract_redeem("https://onedrive.live.com/no-redeem").is_err());
    }

    #[test]
    fn capitalize_safe() {
        assert_eq!(capitalize("badger"), "Badger");
        assert_eq!(capitalize(""), "");
    }

    #[test]
    fn encode_preserves_id_punctuation() {
        assert_eq!(encode_item_id("ABC!123"), "ABC!123");
        assert_eq!(encode_item_id("a b#c"), "a%20b%23c");
    }
}
