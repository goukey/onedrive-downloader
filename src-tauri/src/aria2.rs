use crate::config::Aria2Config;
use reqwest::Client;
use serde_json::{json, Value};
use std::time::Duration;

pub fn validate_rpc_url(server_url: &str) -> Result<(), String> {
    let trimmed = server_url.trim();
    if !(trimmed.starts_with("http://") || trimmed.starts_with("https://")) {
        return Err("RPC 地址格式错误，必须以 http:// 或 https:// 开头，以 /jsonrpc 结尾".into());
    }
    if !trimmed.ends_with("/jsonrpc") {
        return Err("RPC 地址格式错误，必须以 /jsonrpc 结尾".into());
    }
    Ok(())
}

fn build_client() -> Result<Client, String> {
    Client::builder()
        .connect_timeout(Duration::from_secs(5))
        .timeout(Duration::from_secs(10))
        .build()
        .map_err(|e| format!("创建 RPC 客户端失败: {e}"))
}

async fn call_rpc(config: &Aria2Config, payload: &Value) -> Result<Value, String> {
    let server_url = config.rpc.trim();
    validate_rpc_url(server_url)?;
    let client = build_client()?;
    let resp = client
        .post(server_url)
        .json(payload)
        .send()
        .await
        .map_err(|e| {
            if e.is_timeout() {
                "RPC 地址连接超时，请检查地址是否正确".to_string()
            } else if e.is_connect() {
                "RPC 地址错误或 Aria2 未启动，请检查地址与端口".to_string()
            } else {
                format!("RPC 请求失败: {e}")
            }
        })?;
    let status = resp.status();
    let result: Value = resp
        .json()
        .await
        .map_err(|_| format!("RPC 返回非 JSON 响应 (HTTP {status})，请检查 RPC 地址是否正确"))?;

    if let Some(err) = result.get("error") {
        let msg = err
            .get("message")
            .and_then(|m| m.as_str())
            .unwrap_or("未知错误");
        if msg.contains("Unauthorized") {
            return Err("RPC 密码错误".into());
        }
        return Err(msg.to_string());
    }
    Ok(result)
}

pub async fn test_connection(config: &Aria2Config) -> Result<String, String> {
    let secret = config.secret.trim();
    let params = if secret.is_empty() {
        json!([])
    } else {
        json!([format!("token:{secret}")])
    };
    let payload = json!({
        "jsonrpc": "2.0",
        "method": "aria2.getVersion",
        "id": 1,
        "params": params
    });
    let res = call_rpc(config, &payload).await?;
    let ver = res
        .get("result")
        .and_then(|r| r.get("version"))
        .and_then(|v| v.as_str())
        .unwrap_or("unknown");
    Ok(ver.to_string())
}

pub async fn add_uri(config: &Aria2Config, out_name: &str, url: &str) -> Result<String, String> {
    let secret = config.secret.trim();
    let params = if secret.is_empty() {
        json!([[url], { "out": out_name }])
    } else {
        json!([format!("token:{secret}"), [url], { "out": out_name }])
    };
    let payload = json!({
        "jsonrpc": "2.0",
        "method": "aria2.addUri",
        "id": 1,
        "params": params
    });
    let res = call_rpc(config, &payload).await?;
    let gid = res
        .get("result")
        .and_then(|v| v.as_str())
        .unwrap_or("ok");
    Ok(gid.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rpc_url_validation() {
        assert!(validate_rpc_url("http://127.0.0.1:6800/jsonrpc").is_ok());
        assert!(validate_rpc_url("https://example.com/jsonrpc").is_ok());
        assert!(validate_rpc_url("ftp://127.0.0.1:6800/jsonrpc").is_err());
        assert!(validate_rpc_url("http://127.0.0.1:6800/rpc").is_err());
        assert!(validate_rpc_url("").is_err());
    }
}
