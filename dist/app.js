const { core, event, dialog } = window.__TAURI__;
const { invoke } = core;

const linkInput = document.getElementById("linkInput");
const linkHint = document.getElementById("linkHint");
const fetchBtn = document.getElementById("fetchBtn");
const rpcInput = document.getElementById("rpcInput");
const secretInput = document.getElementById("secretInput");
const testRpcBtn = document.getElementById("testRpcBtn");
const searchInput = document.getElementById("searchInput");
const fileTbody = document.getElementById("fileTbody");
const emptyState = document.getElementById("emptyState");
const selectAllBtn = document.getElementById("selectAllBtn");
const selectionSummary = document.getElementById("selectionSummary");
const exportBtn = document.getElementById("exportBtn");
const pushBtn = document.getElementById("pushBtn");
const themeSelect = document.getElementById("themeSelect");
const brandIcon = document.getElementById("brandIcon");
const progressTrack = document.getElementById("progressTrack");
const progressBar = document.getElementById("progressBar");
const logView = document.getElementById("logView");

let filesData = [];
let checkedRows = new Set();
let rowStatuses = [];
let isBusy = false;
let pushTotal = 0;
let pushDone = 0;
let succeededRows = new Set();

const LINK_PREFIX = "https://1drv.ms/";

function nowTime() {
  const d = new Date();
  return d.toTimeString().slice(0, 8);
}

function appendLog(msg) {
  const line = document.createElement("div");
  line.className = "log-line";
  line.textContent = `[${nowTime()}] ${msg}`;
  logView.appendChild(line);
  logView.scrollTop = logView.scrollHeight;
}

function formatSize(bytes) {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(2)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${bytes} B`;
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
  const resolved = resolveTheme(theme);
  document.documentElement.setAttribute("data-theme", resolved);
  brandIcon.src = resolved === "dark" ? "icons/dark.png" : "icons/light.png";
  invoke("set_app_icon", { theme: resolved }).catch((err) => {
    appendLog(`切换任务栏图标失败: ${err}`);
  });
  if (save) {
    invoke("save_ui_config", { cfg: { icon_theme: theme } }).catch((err) => {
      appendLog(`保存界面设置失败: ${err}`);
    });
  }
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

function setBusy(busy) {
  isBusy = busy;
  linkInput.disabled = busy;
  testRpcBtn.disabled = busy;
  fetchBtn.disabled = busy || !isValidLink(linkInput.value);
  if (busy) {
    selectAllBtn.disabled = true;
    exportBtn.disabled = true;
    pushBtn.disabled = true;
  } else {
    progressTrack.classList.add("hidden");
    progressBar.classList.remove("indeterminate");
    progressBar.style.width = "0%";
    selectAllBtn.disabled = filesData.length === 0;
    updateSelectionSummary();
  }
}

function updateSelectionSummary() {
  const total = filesData.length;
  const count = checkedRows.size;
  let totalBytes = 0;
  for (const idx of checkedRows) {
    totalBytes += filesData[idx]?.size || 0;
  }
  const hasChecked = count > 0;
  const allChecked = total > 0 && count === total;
  exportBtn.disabled = isBusy || !hasChecked;
  pushBtn.disabled = isBusy || !hasChecked;
  selectAllBtn.textContent = allChecked ? "取消全选" : "全选";
  if (total === 0) {
    selectionSummary.textContent = "未选择文件";
  } else if (count === 0) {
    selectionSummary.textContent = `共 ${total} 个文件，未选择`;
  } else {
    selectionSummary.textContent = `已选 ${count} / ${total} · ${formatSize(totalBytes)}`;
  }
}

function setStatusCell(row, text, kind = "muted") {
  rowStatuses[row] = { text, kind };
  const cell = document.getElementById(`status-${row}`);
  if (cell) {
    cell.textContent = text;
    cell.className = `col-status status-${kind}`;
  }
}

function renderTable() {
  fileTbody.innerHTML = "";
  const keyword = searchInput.value.trim().toLowerCase();
  emptyState.classList.toggle("hidden", filesData.length > 0);

  filesData.forEach((item, idx) => {
    const tr = document.createElement("tr");
    const displayName = item.rel_path || item.name || "unnamed";
    if (keyword && !displayName.toLowerCase().includes(keyword)) {
      tr.classList.add("hidden");
    }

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
    tdName.textContent = displayName;

    const tdSize = document.createElement("td");
    tdSize.className = "col-size";
    tdSize.textContent = formatSize(item.size || 0);

    const st = rowStatuses[idx] || { text: "待处理", kind: "muted" };
    const tdStatus = document.createElement("td");
    tdStatus.id = `status-${idx}`;
    tdStatus.className = `col-status status-${st.kind}`;
    tdStatus.textContent = st.text;

    tr.append(tdCheck, tdName, tdSize, tdStatus);
    fileTbody.appendChild(tr);
  });
}

function filterTable() {
  const keyword = searchInput.value.trim().toLowerCase();
  const rows = fileTbody.querySelectorAll("tr");
  rows.forEach((tr, idx) => {
    const item = filesData[idx];
    const displayName = (item?.rel_path || item?.name || "").toLowerCase();
    tr.classList.toggle("hidden", Boolean(keyword) && !displayName.includes(keyword));
  });
}

async function handleFetch() {
  const url = linkInput.value.trim();
  if (!isValidLink(url)) return;

  filesData = [];
  checkedRows.clear();
  rowStatuses = [];
  renderTable();
  setBusy(true);
  progressTrack.classList.remove("hidden");
  progressBar.classList.add("indeterminate");
  appendLog(`正在解析分享链接: ${url}`);

  try {
    const items = await invoke("fetch_files", { shareUrl: url });
    filesData = items;
    rowStatuses = items.map(() => ({ text: "待处理", kind: "muted" }));
    renderTable();
    if (items.length > 0) {
      const totalBytes = items.reduce((acc, f) => acc + (f.size || 0), 0);
      appendLog(`已获取 ${items.length} 个文件，总大小 ${formatSize(totalBytes)}。`);
    } else {
      appendLog("未获取到任何文件。");
    }
  } catch (err) {
    appendLog(`获取文件列表失败: ${err}`);
  } finally {
    setBusy(false);
  }
}

async function handleTestRpc() {
  const rpc = rpcInput.value.trim();
  const secret = secretInput.value.trim();
  if (!rpc) {
    appendLog("请输入 Aria2 RPC 地址。");
    return;
  }
  testRpcBtn.disabled = true;
  appendLog("正在测试 Aria2 RPC 连接...");
  try {
    const ver = await invoke("test_aria2", { config: { rpc, secret } });
    appendLog(`✅ Aria2 连接成功 (v${ver})`);
  } catch (err) {
    appendLog(`❌ Aria2 连接失败: ${err}`);
  } finally {
    testRpcBtn.disabled = false;
  }
}

async function handlePush() {
  if (checkedRows.size === 0) return;
  const rpc = rpcInput.value.trim();
  const secret = secretInput.value.trim();
  if (!rpc) {
    appendLog("请输入 Aria2 RPC 地址。");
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
    const summary = await invoke("push_to_aria2", {
      tasks,
      config: { rpc, secret },
    });
    if (summary.abort_reason) {
      appendLog(`推送中止: ${summary.abort_reason}（成功 ${summary.success}，失败 ${summary.fail}）`);
    } else {
      appendLog(`推送完成：成功 ${summary.success} 个，失败 ${summary.fail} 个。`);
    }

    if (summary.success > 0) {
      const saved = await invoke("load_aria2_config");
      if (!saved || saved.rpc !== rpc || saved.secret !== secret) {
        const shouldSave = await dialog.confirm(
          `是否保存当前的 Aria2 配置？\nRPC地址: ${rpc}`,
          { title: "保存配置", kind: "info" }
        );
        if (shouldSave) {
          await invoke("save_aria2_config", { cfg: { rpc, secret } });
          appendLog("Aria2 配置已保存。");
        }
      }
      for (const row of succeededRows) {
        checkedRows.delete(row);
      }
      renderTable();
    }
  } catch (err) {
    appendLog(`推送失败: ${err}`);
  } finally {
    setBusy(false);
  }
}

async function handleExport() {
  if (checkedRows.size === 0) return;
  const rows = Array.from(checkedRows).sort((a, b) => a - b);
  const lines = rows.map((row) => {
    const item = filesData[row];
    const name = (item.rel_path || item.name || "unnamed").trim();
    const sizeMb = ((item.size || 0) / 1024 / 1024).toFixed(2);
    return `文件名：${name}\n大小：${sizeMb}MB\n直链：${item.raw_url}\n`;
  });
  const content = lines.join("\n");

  try {
    const savePath = await dialog.save({
      defaultPath: "直链.txt",
      filters: [{ name: "文本文件", extensions: ["txt"] }],
    });
    if (!savePath) return;
    await invoke("write_export_file", { path: savePath, content });
    appendLog(`已导出 ${rows.length} 个文件的直链到 ${savePath}`);
    await dialog.message("请注意：直链有效期为 1 小时，超时后需要重新获取！", {
      title: "导出成功",
      kind: "info",
    });
    checkedRows.clear();
    renderTable();
    updateSelectionSummary();
  } catch (err) {
    appendLog(`导出失败: ${err}`);
  }
}

function handleSelectAll() {
  const allChecked = filesData.length > 0 && checkedRows.size === filesData.length;
  checkedRows.clear();
  if (!allChecked) {
    filesData.forEach((_, idx) => checkedRows.add(idx));
  }
  renderTable();
  updateSelectionSummary();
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

  try {
    const uiCfg = await invoke("load_ui_config");
    const theme = uiCfg?.icon_theme || "auto";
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
      appendLog("已自动加载已保存的 Aria2 配置。");
    }
  } catch (err) {
    appendLog(`加载配置失败: ${err}`);
  }

  if (window.matchMedia) {
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
      if (themeSelect.value === "auto") {
        applyTheme("auto", false);
      }
    });
  }

  linkInput.addEventListener("input", updateLinkValidation);
  fetchBtn.addEventListener("click", handleFetch);
  testRpcBtn.addEventListener("click", handleTestRpc);
  searchInput.addEventListener("input", filterTable);
  selectAllBtn.addEventListener("click", handleSelectAll);
  exportBtn.addEventListener("click", handleExport);
  pushBtn.addEventListener("click", handlePush);
  themeSelect.addEventListener("change", () => {
    const t = themeSelect.value;
    applyTheme(t, true);
    const label = resolveTheme(t) === "dark" ? "深色" : "浅色";
    appendLog(`已切换为${label}主题与图标`);
  });

  appendLog("就绪：请输入 OneDrive 个人版分享链接（https://1drv.ms/...）并点击获取。");
}

init();
