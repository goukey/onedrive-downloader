const { core, event, dialog } = window.__TAURI__;
const { invoke } = core;

const toastStack = document.getElementById("toastStack");
const linkInput = document.getElementById("linkInput");
const linkHint = document.getElementById("linkHint");
const pasteBtn = document.getElementById("pasteBtn");
const historyBtn = document.getElementById("historyBtn");
const historyPopover = document.getElementById("historyPopover");
const historyList = document.getElementById("historyList");
const clearHistoryBtn = document.getElementById("clearHistoryBtn");
const fetchBtn = document.getElementById("fetchBtn");

const clipboardBanner = document.getElementById("clipboardBanner");
const clipboardUseBtn = document.getElementById("clipboardUseBtn");
const clipboardCloseBtn = document.getElementById("clipboardCloseBtn");

const rpcDot = document.getElementById("rpcDot");
const rpcInput = document.getElementById("rpcInput");
const secretInput = document.getElementById("secretInput");
const advToggleBtn = document.getElementById("advToggleBtn");
const advPanel = document.getElementById("advPanel");
const dirInput = document.getElementById("dirInput");
const splitInput = document.getElementById("splitInput");
const testRpcBtn = document.getElementById("testRpcBtn");

const expirePill = document.getElementById("expirePill");
const refreshBtn = document.getElementById("refreshBtn");
const groupToggleBtn = document.getElementById("groupToggleBtn");
const searchInput = document.getElementById("searchInput");
const searchClearBtn = document.getElementById("searchClearBtn");
const fileTbody = document.getElementById("fileTbody");
const skeletonWrap = document.getElementById("skeletonWrap");
const emptyState = document.getElementById("emptyState");
const selectAllBtn = document.getElementById("selectAllBtn");
const selectionSummary = document.getElementById("selectionSummary");
const openDirBtn = document.getElementById("openDirBtn");
const cancelDlBtn = document.getElementById("cancelDlBtn");
const exportBtn = document.getElementById("exportBtn");
const exportMenu = document.getElementById("exportMenu");
const pushBtn = document.getElementById("pushBtn");
const directDlBtn = document.getElementById("directDlBtn");

const themeSelect = document.getElementById("themeSelect");
const brandIcon = document.getElementById("brandIcon");
const updateBadge = document.getElementById("updateBadge");
const progressTrack = document.getElementById("progressTrack");
const progressBar = document.getElementById("progressBar");
const latestLog = document.getElementById("latestLog");
const logToggleBtn = document.getElementById("logToggleBtn");
const logToggleText = document.getElementById("logToggleText");
const logView = document.getElementById("logView");

let filesData = [];
let checkedRows = new Set();
let rowStatuses = [];
let sortKey = null; // "name" | "size" | "status" | null
let sortDir = 1; // 1 asc, -1 desc
let isBusy = false;
let pushTotal = 0;
let pushDone = 0;
let succeededRows = new Set();
let lastClipboardUrl = "";
let ignoredClipboardUrl = "";
let expireAtMs = 0;
let expireTimer = null;
let lastFetchedUrl = "";
let uiDownloadDir = "";
let isGrouped = false;
let collapsedDirs = new Set();
let dlTotalBytes = 0;
let dlBytesByRow = new Map();
let currentIconTheme = "auto";

const LINK_PREFIX = "https://1drv.ms/";
const LINK_TTL_MS = 60 * 60 * 1000;

function showToast(msg, kind = "info") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = msg;
  toastStack.appendChild(el);
  requestAnimationFrame(() => el.classList.add("show"));
  setTimeout(() => {
    el.classList.remove("show");
    setTimeout(() => el.remove(), 220);
  }, 1900);
}

function nowTime() {
  return new Date().toTimeString().slice(0, 8);
}

function appendLog(msg) {
  const line = document.createElement("div");
  line.className = "log-line";
  const text = `[${nowTime()}] ${msg}`;
  line.textContent = text;
  logView.appendChild(line);
  logView.scrollTop = logView.scrollHeight;
  latestLog.textContent = text;
}

function setRpcDot(state, title = "") {
  rpcDot.className = "status-dot" + (state ? ` ${state}` : "");
  rpcDot.title = title;
}

function formatSize(bytes) {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(2)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${bytes} B`;
}

function fileCategory(name) {
  const ext = (name.split(".").pop() || "").toLowerCase();
  if (["zip", "rar", "7z", "tar", "gz", "xz", "bz2", "iso"].includes(ext)) return "archive";
  if (["mp4", "mkv", "avi", "mov", "wmv", "flv", "webm", "m4v"].includes(ext)) return "video";
  if (["png", "jpg", "jpeg", "gif", "webp", "bmp", "svg", "heic"].includes(ext)) return "image";
  if (["mp3", "flac", "wav", "aac", "ogg", "m4a", "opus"].includes(ext)) return "audio";
  if (["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "md", "csv", "epub"].includes(ext)) return "doc";
  return "other";
}

function fileIconSvg(category) {
  const paths = {
    archive: `<path d="M21 8v13H3V8"/><path d="M1 3h22v5H1z"/><path d="M10 12h4"/>`,
    video: `<rect x="2" y="4" width="20" height="16" rx="2"/><path d="m10 9 5 3-5 3z"/>`,
    image: `<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/>`,
    audio: `<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>`,
    doc: `<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>`,
    other: `<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>`,
  };
  return `<svg class="file-ic ${category}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${paths[category] || paths.other}</svg>`;
}

function splitPath(relPath) {
  const idx = relPath.lastIndexOf("/");
  if (idx === -1) return { dir: "", name: relPath };
  return { dir: relPath.slice(0, idx + 1), name: relPath.slice(idx + 1) };
}

function isValidLink(text) {
  const t = text.trim();
  return t.startsWith(LINK_PREFIX) && t.length > LINK_PREFIX.length;
}

function resolveTheme(theme) {
  if (theme === "dark" || theme === "light") return theme;
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

function applyTheme(theme, save = false) {
  currentIconTheme = theme;
  const resolved = resolveTheme(theme);
  document.documentElement.setAttribute("data-theme", resolved);
  brandIcon.src = resolved === "dark" ? "icons/dark.png" : "icons/light.png";
  invoke("set_app_icon", { theme: resolved }).catch((err) => {
    appendLog(`切换任务栏图标失败: ${err}`);
  });
  if (save) {
    invoke("save_ui_config", {
      cfg: { icon_theme: theme, download_dir: uiDownloadDir },
    }).catch((err) => {
      appendLog(`保存界面设置失败: ${err}`);
    });
  }
}

function getAria2ConfigFromInputs() {
  return {
    rpc: rpcInput.value.trim(),
    secret: secretInput.value.trim(),
    dir: dirInput.value.trim(),
    split: splitInput.value.trim(),
  };
}

function updateLinkValidation() {
  const text = linkInput.value.trim();
  const valid = isValidLink(text);
  fetchBtn.disabled = isBusy || !valid;
  if (!text) {
    linkHint.textContent = "支持的链接格式：https://1drv.ms/*";
    linkHint.className = "hint";
  } else if (!valid) {
    linkHint.textContent = "请输入有效的 OneDrive 个人版短链接（以 https://1drv.ms/ 开头）";
    linkHint.className = "hint err";
  } else {
    linkHint.textContent = "链接格式正确，点击“获取文件列表”开始解析";
    linkHint.className = "hint ok";
  }
}

function startExpireCountdown() {
  if (expireTimer) clearInterval(expireTimer);
  expireAtMs = Date.now() + LINK_TTL_MS;
  expirePill.classList.remove("hidden", "warn", "expired");
  refreshBtn.classList.remove("hidden");

  const tick = () => {
    const remain = Math.max(0, expireAtMs - Date.now());
    const mins = Math.floor(remain / 60000);
    const secs = Math.floor((remain % 60000) / 1000);
    if (remain === 0) {
      expirePill.textContent = "直链已过期";
      expirePill.className = "expire-pill expired";
      clearInterval(expireTimer);
      expireTimer = null;
    } else {
      expirePill.textContent = `约剩 ${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
      expirePill.className = remain < 10 * 60 * 1000 ? "expire-pill warn" : "expire-pill";
    }
  };
  tick();
  expireTimer = setInterval(tick, 1000);
}

function setBusy(busy) {
  isBusy = busy;
  linkInput.disabled = busy;
  pasteBtn.disabled = busy;
  historyBtn.disabled = busy;
  refreshBtn.disabled = busy;
  testRpcBtn.disabled = busy;
  fetchBtn.disabled = busy || !isValidLink(linkInput.value);
  if (busy) {
    selectAllBtn.disabled = true;
    exportBtn.disabled = true;
    pushBtn.disabled = true;
    directDlBtn.disabled = true;
    exportMenu.classList.add("hidden");
  } else {
    skeletonWrap.classList.add("hidden");
    cancelDlBtn.classList.add("hidden");
    progressTrack.classList.add("hidden");
    progressBar.classList.remove("indeterminate");
    progressBar.style.width = "0%";
    updateSelectionSummary();
  }
}

function getOrderedVisibleIndices() {
  const keyword = searchInput.value.trim().toLowerCase();
  const indices = [];
  filesData.forEach((item, idx) => {
    const displayName = (item.rel_path || item.name || "").toLowerCase();
    if (!keyword || displayName.includes(keyword)) {
      indices.push(idx);
    }
  });
  if (sortKey) {
    indices.sort((a, b) => {
      if (sortKey === "size") {
        return ((filesData[a].size || 0) - (filesData[b].size || 0)) * sortDir;
      }
      if (sortKey === "status") {
        const sa = rowStatuses[a]?.text || "";
        const sb = rowStatuses[b]?.text || "";
        return sa.localeCompare(sb, "zh-CN") * sortDir;
      }
      const na = filesData[a].rel_path || filesData[a].name || "";
      const nb = filesData[b].rel_path || filesData[b].name || "";
      return na.localeCompare(nb, "zh-CN") * sortDir;
    });
  }
  return indices;
}

function updateSortIndicators() {
  ["name", "size", "status"].forEach((k) => {
    const el = document.getElementById(`sort-${k}`);
    if (el) el.textContent = sortKey === k ? (sortDir === 1 ? "▲" : "▼") : "";
  });
}

function updateSelectionSummary() {
  const total = filesData.length;
  const visible = getOrderedVisibleIndices();
  const keyword = searchInput.value.trim();
  const count = checkedRows.size;
  let totalBytes = 0;
  for (const idx of checkedRows) {
    totalBytes += filesData[idx]?.size || 0;
  }
  const hasChecked = count > 0;
  const visibleAllChecked = visible.length > 0 && visible.every((i) => checkedRows.has(i));
  selectAllBtn.disabled = isBusy || visible.length === 0;
  selectAllBtn.textContent = keyword
    ? visibleAllChecked
      ? "取消筛选全选"
      : "全选筛选结果"
    : visibleAllChecked
      ? "取消全选"
      : "全选";
  exportBtn.disabled = isBusy || !hasChecked;
  pushBtn.disabled = isBusy || !hasChecked;
  directDlBtn.disabled = isBusy || !hasChecked;

  if (total === 0) {
    selectionSummary.textContent = "未选择文件";
  } else if (count === 0) {
    selectionSummary.textContent = keyword
      ? `筛选出 ${visible.length} / ${total} 个文件`
      : `共 ${total} 个文件，未选择`;
  } else {
    selectionSummary.textContent = `已选 ${count} / ${total} · ${formatSize(totalBytes)}`;
  }
}

function setStatusCell(row, text, kind = "muted") {
  rowStatuses[row] = { text, kind };
  const pill = document.getElementById(`status-pill-${row}`);
  if (pill) {
    pill.textContent = text;
    pill.title = text;
    pill.className = `status-pill ${kind}`;
  }
}

function createFileRow(idx) {
  const item = filesData[idx];
  const tr = document.createElement("tr");
  const fullPath = item.rel_path || item.name || "unnamed";
  const { dir, name } = splitPath(fullPath);

  const tdCheck = document.createElement("td");
  tdCheck.className = "col-check";
  const cb = document.createElement("input");
  cb.type = "checkbox";
  cb.checked = checkedRows.has(idx);
  cb.addEventListener("change", () => {
    if (cb.checked) checkedRows.add(idx);
    else checkedRows.delete(idx);
    updateSelectionSummary();
  });
  tdCheck.appendChild(cb);

  const tdName = document.createElement("td");
  const fileCell = document.createElement("div");
  fileCell.className = "file-cell";
  fileCell.innerHTML = fileIconSvg(fileCategory(name));
  if (dir && !isGrouped) {
    const dirBadge = document.createElement("span");
    dirBadge.className = "dir-badge";
    dirBadge.textContent = dir;
    fileCell.appendChild(dirBadge);
  }
  const nameSpan = document.createElement("span");
  nameSpan.className = "file-name";
  nameSpan.textContent = name;
  nameSpan.title = fullPath;
  fileCell.appendChild(nameSpan);
  tdName.appendChild(fileCell);

  const tdSize = document.createElement("td");
  tdSize.className = "col-size";
  tdSize.textContent = formatSize(item.size || 0);

  const st = rowStatuses[idx] || { text: "待处理", kind: "muted" };
  const tdStatus = document.createElement("td");
  tdStatus.className = "col-status";
  const pill = document.createElement("span");
  pill.id = `status-pill-${idx}`;
  pill.className = `status-pill ${st.kind}`;
  pill.textContent = st.text;
  pill.title = st.text;
  tdStatus.appendChild(pill);

  const tdOp = document.createElement("td");
  tdOp.className = "col-op";
  const copyBtn = document.createElement("button");
  copyBtn.className = "copy-link-btn";
  copyBtn.textContent = "复制";
  copyBtn.title = "复制直链";
  copyBtn.addEventListener("click", async (e) => {
    e.stopPropagation();
    try {
      await navigator.clipboard.writeText(item.raw_url);
      copyBtn.textContent = "已复制";
      copyBtn.classList.add("copied");
      showToast("已复制直链", "ok");
      setTimeout(() => {
        copyBtn.textContent = "复制";
        copyBtn.classList.remove("copied");
      }, 1200);
    } catch (err) {
      showToast(`复制失败: ${err}`, "err");
    }
  });
  tdOp.appendChild(copyBtn);

  tr.addEventListener("click", (e) => {
    if (e.target === cb || e.target === copyBtn) return;
    cb.checked = !cb.checked;
    if (cb.checked) checkedRows.add(idx);
    else checkedRows.delete(idx);
    updateSelectionSummary();
  });

  tr.append(tdCheck, tdName, tdSize, tdStatus, tdOp);
  return tr;
}

function renderTable() {
  fileTbody.innerHTML = "";
  const keyword = searchInput.value.trim();
  searchClearBtn.classList.toggle("hidden", !keyword);
  const visible = getOrderedVisibleIndices();
  emptyState.classList.toggle("hidden", filesData.length > 0 || !skeletonWrap.classList.contains("hidden"));
  updateSortIndicators();

  if (!isGrouped) {
    visible.forEach((idx) => fileTbody.appendChild(createFileRow(idx)));
    return;
  }

  const groups = new Map();
  visible.forEach((idx) => {
    const { dir } = splitPath(filesData[idx].rel_path || filesData[idx].name || "");
    const key = dir || "根目录";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(idx);
  });

  for (const [dirKey, rows] of groups.entries()) {
    const gtr = document.createElement("tr");
    gtr.className = "group-row";
    const gcbTd = document.createElement("td");
    gcbTd.className = "col-check";
    const gcb = document.createElement("input");
    gcb.type = "checkbox";
    gcb.checked = rows.every((r) => checkedRows.has(r));
    gcb.addEventListener("change", () => {
      rows.forEach((r) => (gcb.checked ? checkedRows.add(r) : checkedRows.delete(r)));
      renderTable();
      updateSelectionSummary();
    });
    gcbTd.appendChild(gcb);

    const gtd = document.createElement("td");
    gtd.colSpan = 4;
    const isCollapsed = collapsedDirs.has(dirKey);
    const groupSize = rows.reduce((s, r) => s + (filesData[r].size || 0), 0);
    gtd.innerHTML = `<span class="group-title">${isCollapsed ? "▸" : "▾"} ${dirKey} (${rows.length} · ${formatSize(groupSize)})</span>`;
    gtd.addEventListener("click", () => {
      if (collapsedDirs.has(dirKey)) collapsedDirs.delete(dirKey);
      else collapsedDirs.add(dirKey);
      renderTable();
    });

    gtr.append(gcbTd, gtd);
    fileTbody.appendChild(gtr);

    if (!isCollapsed) {
      rows.forEach((idx) => fileTbody.appendChild(createFileRow(idx)));
    }
  }
}

async function handleFetch(overrideUrl = null) {
  const url = (overrideUrl ?? linkInput.value).trim();
  if (!isValidLink(url)) return;
  if (overrideUrl) {
    linkInput.value = url;
    updateLinkValidation();
  }
  historyPopover.classList.add("hidden");
  clipboardBanner.classList.add("hidden");

  filesData = [];
  checkedRows.clear();
  rowStatuses = [];
  fileTbody.innerHTML = "";
  emptyState.classList.add("hidden");
  skeletonWrap.classList.remove("hidden");
  setBusy(true);
  progressTrack.classList.remove("hidden");
  progressBar.classList.add("indeterminate");
  appendLog(`正在解析分享链接: ${url}`);

  try {
    const items = await invoke("fetch_files", { shareUrl: url });
    filesData = items;
    lastFetchedUrl = url;
    rowStatuses = items.map(() => ({ text: "待处理", kind: "muted" }));
    skeletonWrap.classList.add("hidden");
    renderTable();
    if (items.length > 0) {
      const totalBytes = items.reduce((acc, f) => acc + (f.size || 0), 0);
      const msg = `已获取 ${items.length} 个文件，总大小 ${formatSize(totalBytes)}`;
      appendLog(msg);
      showToast(msg, "ok");
      startExpireCountdown();
    } else {
      appendLog("未获取到任何文件。");
      showToast("未获取到任何文件", "info");
    }
  } catch (err) {
    appendLog(`获取文件列表失败: ${err}`);
    showToast(`解析失败: ${err}`, "err");
  } finally {
    setBusy(false);
    emptyState.classList.toggle("hidden", filesData.length > 0);
  }
}

async function handleTestRpc() {
  const cfg = getAria2ConfigFromInputs();
  if (!cfg.rpc) {
    showToast("请输入 Aria2 RPC 地址", "err");
    return;
  }
  testRpcBtn.disabled = true;
  appendLog("正在测试 Aria2 RPC 连接...");
  try {
    const ver = await invoke("test_aria2", { config: cfg });
    setRpcDot("ok", `已连接 (v${ver})`);
    appendLog(`Aria2 连接成功 (v${ver})`);
    showToast(`Aria2 连接成功 (v${ver})`, "ok");
  } catch (err) {
    setRpcDot("err", `连接失败: ${err}`);
    appendLog(`Aria2 连接失败: ${err}`);
    showToast(`Aria2 连接失败: ${err}`, "err");
  } finally {
    testRpcBtn.disabled = false;
  }
}

async function handlePush() {
  if (checkedRows.size === 0) return;
  const cfg = getAria2ConfigFromInputs();
  if (!cfg.rpc) {
    showToast("请输入 Aria2 RPC 地址", "err");
    return;
  }

  const tasks = Array.from(checkedRows)
    .sort((a, b) => a - b)
    .map((row) => ({ row, item: filesData[row] }));

  succeededRows = new Set();
  pushTotal = tasks.length;
  pushDone = 0;
  setBusy(true);
  progressTrack.classList.remove("hidden");
  progressBar.classList.remove("indeterminate");
  progressBar.style.width = "0%";
  appendLog(`开始推送 ${tasks.length} 个文件到 Aria2...`);

  try {
    const summary = await invoke("push_to_aria2", { tasks, config: cfg });
    if (summary.abort_reason) {
      setRpcDot("err", summary.abort_reason);
      appendLog(`推送中止: ${summary.abort_reason}（成功 ${summary.success}，失败 ${summary.fail}）`);
      showToast(`推送中止: ${summary.abort_reason}`, "err");
    } else {
      setRpcDot("ok", "Aria2 连接正常");
      const msg = `推送完成：成功 ${summary.success}，失败 ${summary.fail}`;
      appendLog(msg);
      showToast(msg, summary.fail > 0 ? "info" : "ok");
    }

    if (summary.success > 0) {
      const saved = await invoke("load_aria2_config");
      const changed =
        !saved ||
        saved.rpc !== cfg.rpc ||
        saved.secret !== cfg.secret ||
        (saved.dir || "") !== cfg.dir ||
        (saved.split || "") !== cfg.split;
      if (changed) {
        const shouldSave = await dialog.confirm(
          `是否保存当前的 Aria2 配置？\nRPC地址: ${cfg.rpc}`,
          { title: "保存配置", kind: "info" }
        );
        if (shouldSave) {
          await invoke("save_aria2_config", { cfg });
          appendLog("Aria2 配置已保存。");
          showToast("Aria2 配置已保存", "ok");
        }
      }
      for (const row of succeededRows) {
        checkedRows.delete(row);
      }
      renderTable();
    }
  } catch (err) {
    appendLog(`推送失败: ${err}`);
    showToast(`推送失败: ${err}`, "err");
  } finally {
    setBusy(false);
  }
}

async function handleExport(format) {
  exportMenu.classList.add("hidden");
  if (checkedRows.size === 0) return;
  const rows = Array.from(checkedRows).sort((a, b) => a - b);

  let content = "";
  let defaultPath = "直链.txt";
  if (format === "aria2") {
    defaultPath = "aria2_downloads.txt";
    content = rows
      .map((row) => {
        const item = filesData[row];
        const name = (item.rel_path || item.name || "unnamed").trim();
        return `${item.raw_url}\n  out=${name}\n`;
      })
      .join("\n");
  } else {
    content = rows
      .map((row) => {
        const item = filesData[row];
        const name = (item.rel_path || item.name || "unnamed").trim();
        const sizeMb = ((item.size || 0) / 1024 / 1024).toFixed(2);
        return `文件名：${name}\n大小：${sizeMb}MB\n直链：${item.raw_url}\n`;
      })
      .join("\n");
  }

  try {
    const savePath = await dialog.save({
      defaultPath,
      filters: [{ name: "文本文件", extensions: ["txt"] }],
    });
    if (!savePath) return;
    await invoke("write_export_file", { path: savePath, content });
    appendLog(
      format === "aria2"
        ? `已导出 Aria2 输入文件：${savePath}`
        : `已导出 ${rows.length} 条直链到 ${savePath}`
    );
    showToast(`已导出 ${rows.length} 个文件（直链约 1 小时有效）`, "ok");
    checkedRows.clear();
    renderTable();
    updateSelectionSummary();
  } catch (err) {
    appendLog(`导出失败: ${err}`);
    showToast(`导出失败: ${err}`, "err");
  }
}

async function handleDirectDownload() {
  if (checkedRows.size === 0) return;
  try {
    const selectedDir = await dialog.open({
      directory: true,
      multiple: false,
      defaultPath: uiDownloadDir || undefined,
      title: "选择下载保存目录",
    });
    if (!selectedDir || typeof selectedDir !== "string") return;
    uiDownloadDir = selectedDir;
    openDirBtn.classList.remove("hidden");
    invoke("save_ui_config", {
      cfg: { icon_theme: currentIconTheme, download_dir: uiDownloadDir },
    }).catch(() => {});

    const tasks = Array.from(checkedRows)
      .sort((a, b) => a - b)
      .map((row) => ({ row, item: filesData[row] }));

    dlTotalBytes = tasks.reduce((s, t) => s + (t.item.size || 0), 0);
    dlBytesByRow = new Map();
    succeededRows = new Set();

    setBusy(true);
    cancelDlBtn.classList.remove("hidden");
    progressTrack.classList.remove("hidden");
    progressBar.classList.remove("indeterminate");
    progressBar.style.width = "0%";
    appendLog(`开始内置下载 ${tasks.length} 个文件到: ${selectedDir}`);

    const summary = await invoke("start_builtin_download", {
      tasks,
      dir: selectedDir,
    });
    if (summary.cancelled) {
      appendLog(`已取消下载（完成 ${summary.success}，失败 ${summary.fail}）`);
      showToast("下载已取消（下次可断点续传）", "info");
    } else {
      const msg = `下载完成：成功 ${summary.success}，失败 ${summary.fail}`;
      appendLog(msg);
      showToast(msg, summary.fail > 0 ? "info" : "ok");
    }
    for (const row of succeededRows) {
      checkedRows.delete(row);
    }
    renderTable();
  } catch (err) {
    appendLog(`内置下载失败: ${err}`);
    showToast(`下载失败: ${err}`, "err");
  } finally {
    setBusy(false);
  }
}

function handleSelectAll() {
  const visible = getOrderedVisibleIndices();
  if (visible.length === 0) return;
  const allChecked = visible.every((i) => checkedRows.has(i));
  visible.forEach((i) => {
    if (allChecked) checkedRows.delete(i);
    else checkedRows.add(i);
  });
  renderTable();
  updateSelectionSummary();
}

async function renderHistory() {
  historyList.innerHTML = "";
  const entries = await invoke("load_history");
  if (!entries.length) {
    historyList.innerHTML = `<div class="history-empty">暂无解析记录</div>`;
    return;
  }
  entries.forEach((entry) => {
    const el = document.createElement("div");
    el.className = "history-item";
    const dt = entry.timestamp ? new Date(entry.timestamp * 1000).toLocaleString() : "";
    const urlDiv = document.createElement("div");
    urlDiv.className = "history-url";
    urlDiv.textContent = entry.url;
    const metaDiv = document.createElement("div");
    metaDiv.className = "history-meta";
    metaDiv.textContent = `${entry.count} 个文件 · ${formatSize(entry.total_size || 0)} · ${dt}`;
    el.append(urlDiv, metaDiv);
    el.addEventListener("click", () => handleFetch(entry.url));
    historyList.appendChild(el);
  });
}

async function checkClipboard() {
  try {
    if (!navigator.clipboard?.readText) return;
    const text = (await navigator.clipboard.readText()).trim();
    if (
      isValidLink(text) &&
      text !== linkInput.value.trim() &&
      text !== ignoredClipboardUrl &&
      !isBusy
    ) {
      lastClipboardUrl = text;
      clipboardBanner.classList.remove("hidden");
    }
  } catch {
    // 忽略无剪贴板权限的情况
  }
}

async function init() {
  await event.listen("push-progress", (e) => {
    const { row, success, message } = e.payload;
    pushDone += 1;
    if (pushTotal > 0) {
      progressBar.style.width = `${Math.min(100, Math.round((pushDone / pushTotal) * 100))}%`;
    }
    if (success) {
      succeededRows.add(row);
      setStatusCell(row, `已推送 (${message})`, "success");
    } else {
      setStatusCell(row, `失败: ${message}`, "error");
      appendLog(`推送失败 [${row + 1}]: ${message}`);
    }
  });

  await event.listen("download-progress", (e) => {
    const { row, downloaded, total, speed_bps, done, cancelled, error } = e.payload;
    if (cancelled) {
      setStatusCell(row, "已取消 (可续传)", "muted");
      return;
    }
    if (error) {
      setStatusCell(row, `失败: ${error}`, "error");
      appendLog(`下载失败 [${row + 1}]: ${error}`);
      return;
    }
    dlBytesByRow.set(row, downloaded || 0);
    if (dlTotalBytes > 0) {
      let sum = 0;
      for (const v of dlBytesByRow.values()) sum += v;
      progressBar.style.width = `${Math.min(100, Math.round((sum / dlTotalBytes) * 100))}%`;
    }
    if (done) {
      succeededRows.add(row);
      setStatusCell(row, "已下载", "success");
    } else {
      const pct = total > 0 ? Math.min(99, Math.round((downloaded / total) * 100)) : 0;
      const spd = speed_bps > 0 ? `${formatSize(speed_bps)}/s` : "...";
      setStatusCell(row, `${pct}% · ${spd}`, "muted");
    }
  });

  try {
    const uiCfg = await invoke("load_ui_config");
    const theme = uiCfg?.icon_theme || "auto";
    uiDownloadDir = uiCfg?.download_dir || "";
    if (uiDownloadDir) openDirBtn.classList.remove("hidden");
    themeSelect.value = theme;
    applyTheme(theme, false);
  } catch {
    applyTheme("auto", false);
  }

  try {
    const ariaCfg = await invoke("load_aria2_config");
    if (ariaCfg) {
      rpcInput.value = ariaCfg.rpc || "";
      secretInput.value = ariaCfg.secret || "";
      dirInput.value = ariaCfg.dir || "";
      splitInput.value = ariaCfg.split || "";
      appendLog("已自动加载已保存的 Aria2 配置。");
    }
  } catch (err) {
    appendLog(`加载配置失败: ${err}`);
  }

  if (window.matchMedia) {
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
      if (themeSelect.value === "auto") applyTheme("auto", false);
    });
  }

  document.querySelectorAll("thead th.sortable").forEach((th) => {
    th.addEventListener("click", () => {
      const key = th.dataset.sort;
      if (sortKey === key) sortDir = -sortDir;
      else {
        sortKey = key;
        sortDir = 1;
      }
      renderTable();
    });
  });

  linkInput.addEventListener("input", updateLinkValidation);
  linkInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !fetchBtn.disabled) {
      handleFetch();
    }
  });
  groupToggleBtn.addEventListener("click", () => {
    isGrouped = !isGrouped;
    groupToggleBtn.classList.toggle("active", isGrouped);
    renderTable();
  });
  openDirBtn.addEventListener("click", () => {
    if (uiDownloadDir) {
      invoke("open_folder", { path: uiDownloadDir }).catch((err) => {
        showToast(`打开目录失败: ${err}`, "err");
      });
    }
  });
  cancelDlBtn.addEventListener("click", () => {
    cancelDlBtn.disabled = true;
    invoke("cancel_builtin_download").finally(() => {
      cancelDlBtn.disabled = false;
    });
  });
  directDlBtn.addEventListener("click", handleDirectDownload);

  document.addEventListener("keydown", (e) => {
    const tag = document.activeElement?.tagName;
    const isInput = tag === "INPUT" || tag === "TEXTAREA";
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
      e.preventDefault();
      searchInput.focus();
      searchInput.select();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a" && !isInput) {
      if (filesData.length > 0 && !isBusy) {
        e.preventDefault();
        handleSelectAll();
      }
    }
  });
  pasteBtn.addEventListener("click", async () => {
    try {
      const text = (await navigator.clipboard.readText()).trim();
      if (text) {
        linkInput.value = text;
        updateLinkValidation();
      }
    } catch (err) {
      showToast(`读取剪贴板失败: ${err}`, "err");
    }
  });
  clipboardUseBtn.addEventListener("click", () => {
    if (lastClipboardUrl) handleFetch(lastClipboardUrl);
  });
  clipboardCloseBtn.addEventListener("click", () => {
    ignoredClipboardUrl = lastClipboardUrl;
    clipboardBanner.classList.add("hidden");
  });
  window.addEventListener("focus", checkClipboard);

  historyBtn.addEventListener("click", async (e) => {
    e.stopPropagation();
    const willOpen = historyPopover.classList.contains("hidden");
    if (willOpen) await renderHistory();
    historyPopover.classList.toggle("hidden");
  });
  clearHistoryBtn.addEventListener("click", async () => {
    await invoke("clear_history");
    await renderHistory();
    showToast("已清空解析历史");
  });

  advToggleBtn.addEventListener("click", () => advPanel.classList.toggle("hidden"));
  refreshBtn.addEventListener("click", () => {
    if (lastFetchedUrl) handleFetch(lastFetchedUrl);
  });

  fetchBtn.addEventListener("click", () => handleFetch());
  testRpcBtn.addEventListener("click", handleTestRpc);
  searchInput.addEventListener("input", () => {
    renderTable();
    updateSelectionSummary();
  });
  searchClearBtn.addEventListener("click", () => {
    searchInput.value = "";
    renderTable();
    updateSelectionSummary();
  });
  selectAllBtn.addEventListener("click", handleSelectAll);
  exportBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    exportMenu.classList.toggle("hidden");
  });
  exportMenu.querySelectorAll("button").forEach((btn) => {
    btn.addEventListener("click", () => handleExport(btn.dataset.format));
  });
  pushBtn.addEventListener("click", handlePush);
  themeSelect.addEventListener("change", () => {
    const t = themeSelect.value;
    applyTheme(t, true);
    const label = resolveTheme(t) === "dark" ? "深色" : "浅色";
    showToast(`已切换为${label}主题与图标`);
  });

  logToggleBtn.addEventListener("click", () => {
    const willShow = logView.classList.contains("hidden");
    logView.classList.toggle("hidden");
    logToggleText.textContent = willShow ? "收起日志" : "展开日志";
  });

  document.addEventListener("click", (e) => {
    if (!historyPopover.contains(e.target) && e.target !== historyBtn) {
      historyPopover.classList.add("hidden");
    }
    if (!exportMenu.contains(e.target) && e.target !== exportBtn) {
      exportMenu.classList.add("hidden");
    }
  });

  invoke("check_update")
    .then((info) => {
      if (info && info.latest && info.url) {
        updateBadge.textContent = `新版 ${info.latest}`;
        updateBadge.href = info.url;
        updateBadge.classList.remove("hidden");
      }
    })
    .catch(() => {});

  appendLog("就绪：请输入 OneDrive 个人版分享链接（https://1drv.ms/...）并点击获取。");
  checkClipboard();
}

init();
