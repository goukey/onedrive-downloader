import json
import logging
import sys
import io
import urllib.parse
from pprint import pformat

import requests
from requests.adapters import HTTPAdapter, Retry

from paths import CACHE_DIR, TEMP_JSON_PATH

logger = logging.getLogger(__name__)

# 仅在作为脚本直接运行时包装 stdout，避免 import 时影响 GUI
if __name__ == "__main__" and hasattr(sys.stdout, "buffer"):
    try:
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    except Exception:
        pass

# 只读请求头模板，禁止原地修改（修复二次解析需重启的问题）
BASE_HEADERS = {
    "sec-ch-ua-mobile": "?0",
    "upgrade-insecure-requests": "1",
    "dnt": "1",
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/90.0.4430.93 Safari/537.36 Edg/90.0.818.51"
    ),
    "accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.9"
    ),
    "service-worker-navigation-preload": "true",
    "sec-fetch-site": "same-origin",
    "sec-fetch-mode": "navigate",
    "sec-fetch-dest": "iframe",
    "accept-language": "zh-CN,zh;q=0.9,en;q=0.8,en-GB;q=0.7,en-US;q=0.6",
}

# 兼容旧代码中的 header 名称（只读别名，请勿对其赋值修改内容）
header = BASE_HEADERS

APP_UUID = "5cbed6ac-a083-4e14-b191-b4ba07653de2"
DEVICE_CODE = "5c872a7a-0906-4ccc-a157-2b003598569f"
REQUEST_TIMEOUT = (10, 30)


def capitalize(s):
    if not s:
        return ""
    return s[0].upper() + s[1:]


def newSession():
    s = requests.session()
    retries = Retry(
        total=5,
        backoff_factor=0.3,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET", "POST"]),
    )
    s.mount("http://", HTTPAdapter(max_retries=retries))
    s.mount("https://", HTTPAdapter(max_retries=retries))
    return s


def _extract_redeem(redirect_url):
    """从跳转 URL 中解析 redeem 参数。"""
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(redirect_url).query)
    redeem_list = query.get("redeem")
    if not redeem_list or not redeem_list[0]:
        raise ValueError(
            "无法从跳转链接中解析 redeem 参数，请确认分享链接有效且为个人版 1drv.ms 链接"
        )
    return redeem_list[0]


def _build_auth_headers(auth_data, prefer=None):
    """每次请求独立构建 auth 头，绝不污染 BASE_HEADERS。"""
    headers = {
        "Accept": "*/*",
        "Accept-Language": "zh-HK,zh-TW;q=0.5",
        "Connection": "keep-alive",
        "Content-Type": f"multipart/form-data;boundary={DEVICE_CODE}",
        "Origin": "https://onedrive.live.com",
        "Referer": "https://onedrive.live.com/",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "cross-site",
        "TE": "trailers",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:135.0) "
            "Gecko/20100101 Firefox/135.0"
        ),
        "Authorization": f"{capitalize(auth_data['authScheme'])} {auth_data['token']}",
    }
    if prefer:
        headers["Prefer"] = prefer
    return headers


def _download_url(item):
    """优先取 Graph 下载字段，回退旧字段名。"""
    return (
        item.get("@microsoft.graph.downloadUrl")
        or item.get("@content.downloadUrl")
        or ""
    )


def _extract_relative_folder(root_folder, is_sharepoint):
    """从 id 参数中提取目录路径，保证末尾带 '/'。"""
    target = "Shared Documents" if is_sharepoint else "Documents"
    parts = root_folder.split("/")
    selected = []
    for part in parts:
        selected.append(part)
        if part == target:
            break
    relative = "/".join(selected)
    if relative and not relative.endswith("/"):
        relative += "/"
    return relative


def _write_cache(files):
    """统一写入缓存文件，空列表也会覆盖旧缓存避免残留。"""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with TEMP_JSON_PATH.open("w", encoding="utf-8") as f:
        json.dump(files, f, indent=4, ensure_ascii=False)


def _list_folder_children(req, auth_data, drives, item_path, post_data, layers=0, rel_dir=""):
    """使用同一份 authData/drives 递归列出目录（含 @odata.nextLink 分页与相对路径）。"""
    encoded_folder = urllib.parse.quote(item_path, safe="/!:")
    next_url = (
        "https://my.microsoftpersonalcontent.com/_api/v2.0/drives/{}/items/{}children"
        "?%24top=100&orderby=folder%2Cname&%24expand=thumbnails%2Ctags"
        "&select=*%2Cocr%2CwebDavUrl%2CsharepointIds%2CisRestricted%2CcommentSettings"
        "%2CspecialFolder%2CcontainingDrivePolicyScenarioViewpoint&ump=1"
    ).format(drives.lower(), encoded_folder)

    collected_files = []
    file_count = 0
    list_headers = _build_auth_headers(auth_data)

    while next_url:
        reqf = req.post(
            next_url,
            data=post_data.encode("utf-8"),
            headers=list_headers,
            timeout=REQUEST_TIMEOUT,
        )
        reqf.raise_for_status()

        try:
            response_data = reqf.json()
        except ValueError as e:
            print(f"解析API响应失败: {str(e)}")
            return collected_files

        if "value" not in response_data:
            logger.warning("无法解析文件列表，响应结构异常: %s", pformat(response_data))
            return collected_files

        files_data = response_data["value"]
        logger.debug("当前层级 %d 获取到 %d 个项目", layers, len(files_data))

        for item in files_data:
            name = item.get("name")
            if "folder" in item:
                logger.debug("%s文件夹: %s", "\t" * layers, name)
                item_id = item.get("id")
                if item_id:
                    child_path = f"{item_id}/"
                elif name:
                    child_path = f"{item_path}{name}/"
                else:
                    logger.debug("%s跳过无名称且无 ID 的子文件夹", "\t" * layers)
                    continue
                child_rel_dir = f"{rel_dir}{name}/" if name else rel_dir
                sub_files = _list_folder_children(
                    req, auth_data, drives, child_path, post_data, layers + 1, child_rel_dir
                )
                collected_files.extend(sub_files)
            else:
                raw_url = _download_url(item)
                if not raw_url:
                    logger.debug("%s跳过无直链文件: %s", "\t" * layers, name)
                    continue
                file_name = name or "unnamed"
                collected_files.append(
                    {
                        "name": file_name,
                        "rel_path": f"{rel_dir}{file_name}",
                        "size": item.get("size", 0),
                        "raw_url": raw_url,
                    }
                )
                logger.debug("%s文件[%d]: %s", "\t" * layers, file_count + 1, file_name)
                file_count += 1

        next_url = response_data.get("@odata.nextLink")

    return collected_files


def getFiles(originalPath, req=None, layers=0, _id=0):
    """解析分享链接并递归获取所有文件（单次获取 Token 和 share driveitem）。"""
    isSharepoint = "-my" not in originalPath
    if req is None:
        req = newSession()

    # 使用模板副本，避免污染全局头
    reqf = req.get(originalPath, headers=dict(BASE_HEADERS), timeout=REQUEST_TIMEOUT)
    reqf.raise_for_status()
    redirectURL = reqf.url
    logger.debug("跳转地址: %s", redirectURL)

    redeem = _extract_redeem(redirectURL)

    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(redirectURL).query))
    if "id" not in query:
        raise ValueError("跳转链接中缺少 id 参数，无法定位文件夹")

    rootFolder = query["id"]
    relativeFolder = _extract_relative_folder(rootFolder, isSharepoint)
    if "!" not in relativeFolder:
        raise ValueError(f"无法从路径中解析 drive ID: {relativeFolder}")

    reqf = req.post(
        "https://api-badgerp.svc.ms/v1.0/token",
        data={"appId": APP_UUID},
        headers=dict(BASE_HEADERS),
        timeout=REQUEST_TIMEOUT,
    )
    reqf.raise_for_status()
    authData = reqf.json()
    if "token" not in authData or "authScheme" not in authData:
        raise ValueError(f"获取 Badger Token 失败: {reqf.text[:200]}")

    drives = relativeFolder.split("!")[0]
    postData = """--{}
Content-Disposition: form-data;name=data
Prefer: HonorNonIndexedQueriesWarningMayFailRandomly, allowthrottleablequeries, Include-Feature=AddToOneDrive;Vault
X-ClientService-ClientTag: ODC Web
Application: ODC Web
Scenario: BrowseFiles
ScenarioType: AUO
X-HTTP-Method-Override: GET
Content-Type: application/json
Authorization: {} {}


--{}--""".format(
        DEVICE_CODE, authData["authScheme"], authData["token"], DEVICE_CODE
    ).replace("\n", "\r\n")

    # share → driveitem（独立 headers；若是单文件分享则直接返回）
    reqUrl = "https://my.microsoftpersonalcontent.com/_api/v2.0/shares/u!{}/driveitem".format(
        redeem
    )
    share_headers = _build_auth_headers(authData, prefer="autoredeem")
    reqf = req.post(
        reqUrl,
        data=postData.encode("utf-8"),
        headers=share_headers,
        timeout=REQUEST_TIMEOUT,
    )
    reqf.raise_for_status()
    try:
        share_item = reqf.json()
    except ValueError:
        share_item = {}

    if isinstance(share_item, dict) and "folder" not in share_item:
        single_url = _download_url(share_item)
        if single_url:
            file_name = share_item.get("name") or "unnamed"
            return [
                {
                    "name": file_name,
                    "rel_path": file_name,
                    "size": share_item.get("size", 0),
                    "raw_url": single_url,
                }
            ]

    return _list_folder_children(req, authData, drives, relativeFolder, postData, layers)


def get_onedrive_files_list(share_url):
    """获取 OneDrive 文件列表并写入缓存；失败或为空时返回 [] 并清空旧缓存。"""
    if not share_url:
        raise ValueError("链接不能为空")
    try:
        files = getFiles(share_url, newSession())
        _write_cache(files)
        return files
    except Exception:
        _write_cache([])
        raise


def get_onedrive_files(share_url=None):
    """获取OneDrive文件列表。每次调用使用全新 Session。"""
    if not share_url:
        share_url = input("请输入OneDrive分享链接：").strip()
    if not share_url:
        print("链接不能为空")
        return False

    try:
        files = get_onedrive_files_list(share_url)
        if files:
            print(f"成功获取 {len(files)} 个文件")
            return True
        print("未获取到任何文件")
        return False
    except Exception as e:
        print(f"获取文件列表失败: {str(e)}")
        return False


def main(share_url=None):
    return get_onedrive_files(share_url)


if __name__ == "__main__":
    main()
