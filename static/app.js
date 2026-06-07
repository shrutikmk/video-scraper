let currentVodUrl = "";
let segmentCount = 0;
let isDownloading = false;

const vodUrlInput = document.getElementById("vod-url");
const searchBtn = document.getElementById("search-btn");
const searchStatus = document.getElementById("search-status");
const previewSection = document.getElementById("preview-section");
const previewThumb = document.getElementById("preview-thumb");
const previewTitle = document.getElementById("preview-title");
const previewDuration = document.getElementById("preview-duration");
const previewEmbed = document.getElementById("preview-embed");
const segmentsSection = document.getElementById("segments-section");
const segmentsList = document.getElementById("segments-list");
const addVideoBtn = document.getElementById("add-video-btn");
const downloadAllBtn = document.getElementById("download-all-btn");
const downloadStatus = document.getElementById("download-status");
const progressList = document.getElementById("progress-list");

function setStatus(el, text, type = "") {
  el.textContent = text;
  el.classList.remove("hidden", "loading", "error");
  if (type) el.classList.add(type);
}

function clearStatus(el) {
  el.textContent = "";
  el.classList.add("hidden");
  el.classList.remove("loading", "error");
}

function createSegmentRow(title = "", start = "", end = "", format = "mp4") {
  segmentCount += 1;
  const defaultTitle = title || `Video ${segmentCount}`;

  const row = document.createElement("div");
  row.className = "segment-row";
  row.innerHTML = `
    <input type="text" class="seg-title" value="${defaultTitle}" placeholder="Title" />
    <input type="text" class="seg-start" value="${start}" placeholder="0:00:00" />
    <input type="text" class="seg-end" value="${end}" placeholder="0:00:30" />
    <select class="seg-format">
      <option value="mp4" ${format === "mp4" ? "selected" : ""}>.mp4</option>
      <option value="mov" ${format === "mov" ? "selected" : ""}>.mov</option>
    </select>
    <button type="button" class="remove-btn">Remove</button>
  `;

  row.querySelector(".remove-btn").addEventListener("click", () => {
    if (segmentsList.children.length > 1) {
      row.remove();
    }
  });

  return row;
}

function collectSegments() {
  return [...segmentsList.querySelectorAll(".segment-row")].map((row) => ({
    title: row.querySelector(".seg-title").value.trim(),
    start: row.querySelector(".seg-start").value.trim(),
    end: row.querySelector(".seg-end").value.trim(),
    format: row.querySelector(".seg-format").value,
  }));
}

function setControlsDisabled(disabled) {
  searchBtn.disabled = disabled;
  addVideoBtn.disabled = disabled;
  downloadAllBtn.disabled = disabled;
  vodUrlInput.disabled = disabled;
  segmentsList.querySelectorAll("input, select, button").forEach((el) => {
    el.disabled = disabled;
  });
}

function ensureProgressItems(segments) {
  progressList.innerHTML = "";
  segments.forEach((seg, index) => {
    const item = document.createElement("div");
    item.className = "progress-item";
    item.dataset.index = String(index);
    item.innerHTML = `
      <p class="progress-label">Waiting — ${seg.title}</p>
      <div class="progress-bar-wrap">
        <div class="progress-bar"></div>
      </div>
    `;
    progressList.appendChild(item);
  });
}

function updateProgressItem(index, { percent = 0, statusText = "", done = false, error = false }) {
  const item = progressList.querySelector(`.progress-item[data-index="${index}"]`);
  if (!item) return;

  item.classList.toggle("done", done);
  item.classList.toggle("error", error);
  item.querySelector(".progress-label").textContent = statusText;
  item.querySelector(".progress-bar").style.width = `${Math.min(100, Math.max(0, percent))}%`;
}

async function searchVod() {
  const url = vodUrlInput.value.trim();
  if (!url) {
    setStatus(searchStatus, "Enter a Twitch or YouTube video URL.", "error");
    return;
  }

  searchBtn.disabled = true;
  setStatus(searchStatus, "Loading preview…", "loading");
  previewSection.classList.add("hidden");
  segmentsSection.classList.add("hidden");

  try {
    const res = await fetch("/api/vod/info", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Failed to load video");

    currentVodUrl = data.url;
    previewThumb.src = data.thumbnail || "";
    previewTitle.textContent = data.title;
    previewDuration.textContent = `Duration: ${data.duration_label}`;
    previewEmbed.src = data.embed_url;

    previewSection.classList.remove("hidden");
    segmentsSection.classList.remove("hidden");

    if (segmentsList.children.length === 0) {
      segmentsList.appendChild(createSegmentRow());
    }

    clearStatus(searchStatus);
  } catch (err) {
    setStatus(searchStatus, err.message, "error");
  } finally {
    searchBtn.disabled = isDownloading;
  }
}

async function downloadAll() {
  if (!currentVodUrl) {
    setStatus(downloadStatus, "Search for a video first.", "error");
    return;
  }

  const segments = collectSegments();
  if (segments.some((s) => !s.start || !s.end)) {
    setStatus(downloadStatus, "Fill in start and end times for every segment.", "error");
    return;
  }

  isDownloading = true;
  setControlsDisabled(true);
  ensureProgressItems(segments);
  setStatus(downloadStatus, "Starting downloads…", "loading");

  try {
    const res = await fetch("/api/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: currentVodUrl, segments }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Failed to start download");

    const source = new EventSource(`/api/download/${data.job_id}/events`);

    source.onmessage = (event) => {
      const payload = JSON.parse(event.data);

      switch (payload.type) {
        case "segment_start":
          updateProgressItem(payload.index, {
            percent: 0,
            statusText: `Downloading ${payload.title}…`,
          });
          setStatus(downloadStatus, `Downloading ${payload.title}…`, "loading");
          break;
        case "progress":
          updateProgressItem(payload.index, {
            percent: payload.percent,
            statusText: payload.status_text,
          });
          setStatus(downloadStatus, payload.status_text, "loading");
          break;
        case "segment_done":
          updateProgressItem(payload.index, {
            percent: 100,
            statusText: `Saved to ${payload.file_path}`,
            done: true,
          });
          break;
        case "segment_error":
          updateProgressItem(payload.index, {
            percent: 100,
            statusText: payload.message,
            error: true,
          });
          break;
        case "job_done":
          source.close();
          isDownloading = false;
          setControlsDisabled(false);
          if (payload.error) {
            setStatus(downloadStatus, `Finished with errors: ${payload.error}`, "error");
          } else {
            setStatus(
              downloadStatus,
              `All done — ${payload.completed?.length || 0} file(s) saved to Downloads.`,
              ""
            );
          }
          break;
        default:
          break;
      }
    };

    source.onerror = () => {
      source.close();
      isDownloading = false;
      setControlsDisabled(false);
      setStatus(downloadStatus, "Lost connection to download progress.", "error");
    };
  } catch (err) {
    isDownloading = false;
    setControlsDisabled(false);
    setStatus(downloadStatus, err.message, "error");
  }
}

searchBtn.addEventListener("click", searchVod);
vodUrlInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") searchVod();
});
addVideoBtn.addEventListener("click", () => {
  segmentsList.appendChild(createSegmentRow());
});
downloadAllBtn.addEventListener("click", downloadAll);

segmentsList.appendChild(createSegmentRow());
