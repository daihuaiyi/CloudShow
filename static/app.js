const state = {
  catalog: null,
  config: null,
  module: "",
  scene: "",
  frame: 0,
  points: null,
  bounds: null,
  full: false,
  camera: null,
  evalCamera: null,
  evalPlotReady: false,
  shiftHeld: false,
  plotReady: false,
  roi: { include: [], exclude: [] },
  pickMode: "include",
  kind: "",
  fitRoi: null,
  evalRoi: null,
  regions: [],
  meshes: [],
  lastBody: null,
  loadToken: 0,
};

const $ = (id) => document.getElementById(id);

function setStatus(text) {
  $("side-status").textContent = text || "";
}

async function getJson(url, options) {
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function sceneFrames() {
  return state.catalog?.modules?.[state.module]?.[state.scene] || null;
}

function fillSelect(select, values, current) {
  select.innerHTML = "";
  values.forEach((value) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = value;
    select.appendChild(option);
  });
  if (values.includes(current)) select.value = current;
  else if (values.length) select.value = values[0];
}

function rebuildScenes() {
  const scenes = Object.keys(state.catalog.modules[state.module] || {}).sort();
  fillSelect($("scene"), scenes, state.scene);
  state.scene = $("scene").value;
}

async function onSelectionChange() {
  state.camera = null;
  state.meshes = [];
  state.roi = { include: [], exclude: [] };
  state.fitRoi = null;
  state.evalRoi = null;
  state.regions = [];
  state.lastBody = null;
  const leaf = sceneFrames();
  const slider = $("frame");
  const count = leaf ? leaf.frame_count : 0;
  slider.max = String(Math.max(0, count - 1));
  slider.value = "0";
  state.frame = 0;
  if (!count) {
    setStatus("该场景没有 xyz");
    return;
  }
  setStatus("正在读取点云…");
  await loadBounds();
  await loadFrame();
  refreshRoiLabel();
}

async function loadBounds() {
  const params = new URLSearchParams({
    module: state.module,
    scene: state.scene,
    full: state.full ? "1" : "0",
  });
  state.bounds = await getJson("/api/bounds?" + params.toString());
}

async function loadFrame() {
  const token = ++state.loadToken;
  const params = new URLSearchParams({
    module: state.module,
    scene: state.scene,
    frame: String(state.frame),
  });
  const data = await getJson("/api/frame?" + params.toString());
  if (token !== state.loadToken) return;
  state.points = { x: data.x, y: data.y, z: data.z };
  state.frame = data.frame;
  const leaf = sceneFrames();
  const stamp = leaf?.frames?.[data.frame]?.stamp || data.stamp;
  $("stamp").textContent = stamp ? `时间戳 ${stamp}` : "";
  setStatus(`${state.module} / ${state.scene} · 帧 ${data.frame + 1}/${data.frame_count} · ${data.count} 点`);
  draw();
}

function axisStyle(title, range) {
  const axis = {
    title,
    backgroundcolor: "#0b1220",
    gridcolor: "#1e293b",
    color: "#cbd5e1",
  };
  if (range) axis.range = range;
  return axis;
}

function pointInBoxes(x, y, z, boxes) {
  return boxes.some(
    (box) =>
      x >= box.xmin &&
      x <= box.xmax &&
      y >= box.ymin &&
      y <= box.ymax &&
      z >= box.zmin &&
      z <= box.zmax
  );
}

function pointInRoi(x, y, z, roi) {
  if (!roi.include.length || !pointInBoxes(x, y, z, roi.include)) return false;
  return !pointInBoxes(x, y, z, roi.exclude);
}

function selectedPoints() {
  const pts = state.points;
  if (!pts || !state.roi.include.length) return null;
  const x = [];
  const y = [];
  const z = [];
  for (let i = 0; i < pts.x.length; i++) {
    if (pointInRoi(pts.x[i], pts.y[i], pts.z[i], state.roi)) {
      x.push(pts.x[i]);
      y.push(pts.y[i]);
      z.push(pts.z[i]);
    }
  }
  return x.length ? { x, y, z } : null;
}

function buildTraces() {
  const pts = state.points || { x: [], y: [], z: [] };
  const traces = [
    {
      type: "scatter3d",
      mode: "markers",
      name: "点云",
      x: pts.x,
      y: pts.y,
      z: pts.z,
      marker: {
        size: 1.8,
        color: pts.z,
        colorscale: "Viridis",
        colorbar: { title: "Z (m)", thickness: 12, tickfont: { color: "#cbd5e1" } },
      },
      hovertemplate: "X %{x:.4f} m<br>Y %{y:.4f} m<br>Z %{z:.4f} m<extra></extra>",
    },
  ];
  const picked = selectedPoints();
  if (picked) {
    traces.push({
      type: "scatter3d",
      mode: "markers",
      name: "选区",
      x: picked.x,
      y: picked.y,
      z: picked.z,
      marker: { size: 2.4, color: "#f59e0b" },
      hovertemplate: "X %{x:.4f} m<br>Y %{y:.4f} m<br>Z %{z:.4f} m<extra></extra>",
    });
  }
  (state.meshes || []).forEach((mesh) => {
    if (!mesh || !mesh.x) return;
    traces.push({
      type: "mesh3d",
      name: mesh.name || "平面",
      x: mesh.x,
      y: mesh.y,
      z: mesh.z,
      i: mesh.i,
      j: mesh.j,
      k: mesh.k,
      color: mesh.color || "#38bdf8",
      opacity: 0.35,
      hoverinfo: "skip",
    });
  });
  return traces;
}

function buildLayout() {
  const bounds = state.bounds || {};
  const scene = {
    aspectmode: bounds.aspectratio ? "manual" : "data",
    xaxis: axisStyle("X (m)", bounds.x),
    yaxis: axisStyle("Y (m)", bounds.y),
    zaxis: axisStyle("Z (m)", bounds.z),
    bgcolor: "#0b1220",
  };
  if (bounds.aspectratio) scene.aspectratio = bounds.aspectratio;
  if (state.camera) scene.camera = state.camera;
  return {
    margin: { l: 0, r: 0, t: 0, b: 0 },
    paper_bgcolor: "#0b1220",
    uirevision: `${state.module}/${state.scene}/${state.full ? 1 : 0}`,
    scene,
  };
}

function evalLayout() {
  const layout = buildLayout();
  layout.uirevision = `eval/${state.module}/${state.scene}/${state.full ? 1 : 0}`;
  layout.scene = Object.assign({}, layout.scene);
  if (state.evalCamera) layout.scene.camera = state.evalCamera;
  else delete layout.scene.camera;
  layout.scene.dragmode = state.shiftHeld ? false : "orbit";
  return layout;
}

function drawEval() {
  const plot = $("eval-plot");
  if (!plot || !$("dialog").classList.contains("work")) return;
  const traces = buildTraces();
  const layout = evalLayout();
  const config = { responsive: true, displaylogo: false, scrollZoom: true };
  if (!state.evalPlotReady) {
    Plotly.newPlot(plot, traces, layout, config);
    plot.on("plotly_relayout", (event) => {
      if (event && event["scene.camera"]) state.evalCamera = event["scene.camera"];
    });
    state.evalPlotReady = true;
  } else {
    Plotly.react(plot, traces, layout, config);
  }
}

function releaseEvalPlot() {
  const plot = $("eval-plot");
  if (plot && state.evalPlotReady) Plotly.purge(plot);
  state.evalPlotReady = false;
}

function setEvalDragmode(enabled) {
  const plot = $("eval-plot");
  if (!plot || !state.evalPlotReady) return;
  Plotly.relayout(plot, { "scene.dragmode": enabled ? "orbit" : false });
}

function draw() {
  const plot = $("plot");
  const traces = buildTraces();
  const layout = buildLayout();
  const config = { responsive: true, displaylogo: false, scrollZoom: true };
  if (!state.plotReady) {
    Plotly.newPlot(plot, traces, layout, config);
    plot.on("plotly_relayout", (event) => {
      if (event && event["scene.camera"]) state.camera = event["scene.camera"];
    });
    state.plotReady = true;
  } else {
    Plotly.react(plot, traces, layout, config);
  }
  drawEval();
}

function xform(matrix, vector, out) {
  const dest = out || [0, 0, 0, 0];
  dest[0] = dest[1] = dest[2] = dest[3] = 0;
  for (let i = 0; i < 4; i++) {
    const value = vector[i];
    dest[0] += matrix[4 * i] * value;
    dest[1] += matrix[4 * i + 1] * value;
    dest[2] += matrix[4 * i + 2] * value;
    dest[3] += matrix[4 * i + 3] * value;
  }
  return dest;
}

function sceneRect(plot) {
  const full = plot._fullLayout;
  if (!full || !full.scene || !full._size) {
    const rect = plot.getBoundingClientRect();
    return { left: 0, top: 0, width: rect.width, height: rect.height };
  }
  const size = full._size;
  const domain = full.scene.domain || { x: [0, 1], y: [0, 1] };
  const left = size.l + size.w * domain.x[0];
  const right = size.l + size.w * domain.x[1];
  const top = size.t + size.h * (1 - domain.y[1]);
  const bottom = size.t + size.h * (1 - domain.y[0]);
  return { left, top, width: right - left, height: bottom - top };
}

function makeProjector(plot) {
  const sceneObj = plot._fullLayout?.scene?._scene;
  const fullScene = plot._fullLayout?.scene;
  const rect = sceneRect(plot);
  const tmp0 = [0, 0, 0, 0];
  const tmp1 = [0, 0, 0, 0];
  const tmp2 = [0, 0, 0, 0];
  const camera = sceneObj?.glplot?.cameraParams;
  const scale = sceneObj?.dataScale;
  if (camera?.model && camera?.view && camera?.projection && scale && fullScene) {
    const xa = fullScene.xaxis;
    const ya = fullScene.yaxis;
    const za = fullScene.zaxis;
    return (x, y, z) => {
      tmp0[0] = (typeof xa?.r2l === "function" ? xa.r2l(x) : x) * scale[0];
      tmp0[1] = (typeof ya?.r2l === "function" ? ya.r2l(y) : y) * scale[1];
      tmp0[2] = (typeof za?.r2l === "function" ? za.r2l(z) : z) * scale[2];
      tmp0[3] = 1;
      const projected = xform(camera.projection, xform(camera.view, xform(camera.model, tmp0, tmp1), tmp2), tmp0);
      if (Math.abs(projected[3]) <= 1e-8) return null;
      return {
        x: rect.left + (0.5 + 0.5 * (projected[0] / projected[3])) * rect.width,
        y: rect.top + (0.5 - 0.5 * (projected[1] / projected[3])) * rect.height,
      };
    };
  }
  return null;
}

function showMarquee(box) {
  const overlay = box.mode === "eval" ? $("eval-box") : $("marquee");
  if (!overlay) return;
  const origin = box.mode === "eval" ? $("eval-plot-wrap").getBoundingClientRect() : { left: 0, top: 0 };
  overlay.classList.remove("hidden");
  overlay.style.left = Math.min(box.x0, box.x1) - origin.left + "px";
  overlay.style.top = Math.min(box.y0, box.y1) - origin.top + "px";
  overlay.style.width = Math.abs(box.x1 - box.x0) + "px";
  overlay.style.height = Math.abs(box.y1 - box.y0) + "px";
}

function hideMarquee() {
  $("marquee").classList.add("hidden");
  const overlay = $("eval-box");
  if (overlay) overlay.classList.add("hidden");
}

function boxFromHits(hits) {
  let xmin = Infinity;
  let xmax = -Infinity;
  let ymin = Infinity;
  let ymax = -Infinity;
  let zmin = Infinity;
  let zmax = -Infinity;
  hits.forEach(([x, y, z]) => {
    xmin = Math.min(xmin, x);
    xmax = Math.max(xmax, x);
    ymin = Math.min(ymin, y);
    ymax = Math.max(ymax, y);
    zmin = Math.min(zmin, z);
    zmax = Math.max(zmax, z);
  });
  const pad = 1e-4;
  if (xmax - xmin < pad) {
    xmin -= pad / 2;
    xmax += pad / 2;
  }
  if (ymax - ymin < pad) {
    ymin -= pad / 2;
    ymax += pad / 2;
  }
  if (zmax - zmin < pad) {
    zmin -= pad / 2;
    zmax += pad / 2;
  }
  return { xmin, xmax, ymin, ymax, zmin, zmax };
}

function collectHits(box) {
  const plot = $(box.mode === "eval" ? "eval-plot" : "plot");
  const plotRect = plot.getBoundingClientRect();
  const xMin = Math.min(box.x0, box.x1) - plotRect.left;
  const xMax = Math.max(box.x0, box.x1) - plotRect.left;
  const yMin = Math.min(box.y0, box.y1) - plotRect.top;
  const yMax = Math.max(box.y0, box.y1) - plotRect.top;
  if (xMax - xMin < 3 && yMax - yMin < 3) return null;
  const project = makeProjector(plot);
  if (!project) {
    setEvalMsg("当前无法投影点云，请等画面稳定后再框选");
    return null;
  }
  const pts = state.points;
  const hits = [];
  for (let i = 0; i < pts.x.length; i++) {
    const p = project(pts.x[i], pts.y[i], pts.z[i]);
    if (!p) continue;
    if (p.x >= xMin && p.x <= xMax && p.y >= yMin && p.y <= yMax) {
      hits.push([pts.x[i], pts.y[i], pts.z[i]]);
    }
  }
  return hits;
}

let drag = null;
document.addEventListener(
  "pointerdown",
  (event) => {
    if (!event.shiftKey || event.button !== 0 || !state.points) return;
    const maskOpen = !$("mask").classList.contains("hidden");
    const onEval = event.target.closest && event.target.closest("#eval-plot-wrap");
    const onMain = event.target.closest && event.target.closest("#plot");
    let mode = "";
    if (onEval && maskOpen) mode = "eval";
    else if (onMain && !maskOpen) mode = "main";
    else return;
    event.preventDefault();
    event.stopPropagation();
    drag = { mode, x0: event.clientX, y0: event.clientY, x1: event.clientX, y1: event.clientY };
    showMarquee(drag);
  },
  true
);
window.addEventListener("keydown", (event) => {
  if (event.key !== "Shift" || event.repeat) return;
  state.shiftHeld = true;
  setEvalDragmode(false);
});
window.addEventListener("keyup", (event) => {
  if (event.key !== "Shift") return;
  state.shiftHeld = false;
  setEvalDragmode(true);
});
window.addEventListener("blur", () => {
  if (!state.shiftHeld) return;
  state.shiftHeld = false;
  setEvalDragmode(true);
});
window.addEventListener("pointermove", (event) => {
  if (!drag) return;
  drag.x1 = event.clientX;
  drag.y1 = event.clientY;
  showMarquee(drag);
});
window.addEventListener("pointerup", (event) => {
  if (!drag) return;
  const box = drag;
  drag = null;
  hideMarquee();
  const hits = collectHits(box);
  if (!hits) return;
  if (!hits.length) {
    setEvalMsg("框选范围内没有点");
    return;
  }
  const bucket = state.pickMode === "exclude" ? state.roi.exclude : state.roi.include;
  bucket.push(boxFromHits(hits));
  refreshRoiLabel();
  draw();
  setEvalMsg(`已加入${state.pickMode === "exclude" ? "剔除" : "纳入"}盒，命中 ${hits.length} 点`);
});

function setEvalMsg(text) {
  const el = $("eval-msg");
  if (el) el.textContent = text || "";
}

function refreshRoiLabel() {
  const el = $("roi-label");
  if (!el) return;
  const fit = state.fitRoi ? `${state.fitRoi.include.length} 盒` : "未记录";
  const extra =
    state.kind === "flatness" ? ` · 拟合 ${fit} · 评估 ${state.evalRoi ? state.evalRoi.include.length + " 盒" : "未记录"}` : "";
  el.textContent = `纳入 ${state.roi.include.length} · 剔除 ${state.roi.exclude.length}${extra}`;
  const list = $("region-list");
  if (list) {
    list.innerHTML = "";
    state.regions.forEach((region, index) => {
      const row = document.createElement("div");
      row.className = "region";
      row.textContent = `${region.id} · ${region.roi.include.length} 个纳入盒`;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "ghost";
      button.textContent = "移除";
      button.addEventListener("click", () => {
        state.regions.splice(index, 1);
        refreshRoiLabel();
      });
      row.appendChild(button);
      list.appendChild(row);
    });
  }
}

function openMask(title, html) {
  $("dialog-title").textContent = title;
  $("dialog-body").innerHTML = html;
  $("mask").classList.remove("hidden");
}

function closeMask() {
  releaseEvalPlot();
  $("dialog").classList.remove("work");
  $("mask").classList.add("hidden");
}

function kindButtons() {
  const kinds = state.config?.kinds || [];
  if (!kinds.length) return "<p>没有启用的评估项。</p>";
  return `<div class="kinds">${kinds
    .map((kind) => `<button type="button" data-kind="${kind.id}">${kind.label}</button>`)
    .join("")}</div>`;
}

function openPicker() {
  state.kind = "";
  releaseEvalPlot();
  $("dialog").classList.remove("work");
  openMask("量化评估", `<p class="hint">选择一种场景量化。计算只用点的 XYZ，不使用 SRAM。</p>${kindButtons()}`);
  $("dialog-body").querySelectorAll("[data-kind]").forEach((button) => {
    button.addEventListener("click", () => openWork(button.dataset.kind));
  });
}

function field(id, label, value, step) {
  return `<label class="grow">${label}<input id="${id}" type="number" step="${step}" value="${value}" /></label>`;
}

function workHtml(kind) {
  const label = (state.config.kinds.find((item) => item.id === kind) || {}).label || kind;
  const wave = state.config?.ranging?.wave_x_pct ?? 1;
  const ranging =
    kind === "ranging" || kind === "target"
      ? `<div class="row">
          ${field("d-gt", "实际距离 mm", "", "any")}
          ${field("limit-pct", "准度门限 %（可空）", "", "any")}
        </div>`
      : "";
  const waveField =
    kind === "wave" || kind === "target"
      ? `<div class="row">${field("wave-x", "波动 X %", wave, "any")}</div>`
      : "";
  const angleField =
    kind === "target" ? `<div class="row">${field("angle-limit", "Yaw/Pitch 门限 °（可空）", "", "any")}</div>` : "";
  const bend =
    kind === "bend" || kind === "target"
      ? `<div class="row">${field("bend-limit", "弯曲度门限 °（可空）", "", "any")}</div>`
      : "";
  return `<p class="hint">${label}：在弹窗内的点云上按住 Shift 拖拽左键。命中点变成 XYZ 包围盒，并套到每一帧。</p>
    <div id="eval-plot-wrap">
      <div id="eval-plot"></div>
      <div id="eval-box" class="hidden"></div>
    </div>
    <div class="row">
      <label class="check"><input type="radio" name="pick" value="include" checked /> 纳入</label>
      <label class="check"><input type="radio" name="pick" value="exclude" /> 反选剔除</label>
      <button type="button" id="btn-clear" class="ghost">清除框选</button>
      <span id="roi-label"></span>
    </div>
    ${ranging}${waveField}${angleField}${bend}
    <div class="row">
      <button type="button" id="btn-back" class="ghost">返回</button>
      <button type="button" id="btn-run">计算</button>
      <button type="button" id="btn-save" class="secondary">保存结果</button>
    </div>
    <p id="eval-msg"></p>
    <div id="eval-result"></div>
    <h3>已存结果</h3>
    <div id="eval-files"></div>`;
}

function sceneCheckHtml() {
  const modules = state.catalog.modules;
  const blocks = [];
  Object.keys(modules)
    .sort()
    .forEach((module) => {
      Object.keys(modules[module])
        .sort()
        .forEach((scene) => {
          const id = `sc-${module}-${scene}`;
          blocks.push(
            `<label class="check"><input type="checkbox" class="scene-check" data-module="${module}" data-scene="${scene}" checked /> ${module} / ${scene}</label>`
          );
          void id;
        });
    });
  return blocks.join("");
}

function openWork(kind) {
  state.kind = kind;
  state.pickMode = "include";
  state.regions = [];
  const label = (state.config.kinds.find((item) => item.id === kind) || {}).label || "量化评估";
  releaseEvalPlot();
  $("dialog").classList.add("work");
  $("dialog-title").textContent = label;
  $("dialog-body").innerHTML = workHtml(kind);
  $("mask").classList.remove("hidden");
  $("btn-back").addEventListener("click", openPicker);
  $("btn-clear").addEventListener("click", () => {
    state.roi = { include: [], exclude: [] };
    refreshRoiLabel();
    draw();
  });
  document.querySelectorAll('input[name="pick"]').forEach((input) => {
    input.addEventListener("change", () => {
      if (input.checked) state.pickMode = input.value;
    });
  });
  $("btn-run").addEventListener("click", () => submitEval(false));
  $("btn-save").addEventListener("click", () => submitEval(true));
  const fitRoi = $("btn-fit-roi");
  if (fitRoi) {
    fitRoi.addEventListener("click", () => {
      if (!state.roi.include.length) return setEvalMsg("请先框选拟合选区");
      state.fitRoi = clone(state.roi);
      refreshRoiLabel();
      setEvalMsg("已记录拟合选区");
    });
  }
  const evalRoi = $("btn-eval-roi");
  if (evalRoi) {
    evalRoi.addEventListener("click", () => {
      if (!state.roi.include.length) return setEvalMsg("请先框选评估选区");
      state.evalRoi = clone(state.roi);
      refreshRoiLabel();
      setEvalMsg("已记录评估选区");
    });
  }
  const fit = $("btn-fit");
  if (fit) fit.addEventListener("click", () => submitEval(false, "fit"));
  const addA = $("btn-add-a");
  const addB = $("btn-add-b");
  if (addA) addA.addEventListener("click", () => addRegion("A"));
  if (addB) addB.addEventListener("click", () => addRegion("B"));
  const local = $("opt-local");
  if (local) {
    local.addEventListener("change", () => {
      $("region-tools").classList.toggle("hidden", local.checked);
    });
  }
  document.querySelectorAll('input[name="tn-scope"]').forEach((input) => {
    input.addEventListener("change", () => {
      const multi = document.querySelector('input[name="tn-scope"]:checked')?.value === "multi";
      const box = $("scene-checks");
      box.classList.toggle("hidden", !multi);
      if (multi && !box.dataset.ready) {
        box.innerHTML = sceneCheckHtml();
        box.dataset.ready = "1";
      }
    });
  });
  refreshRoiLabel();
  loadFiles();
  drawEval();
}

function addRegion(side) {
  if (!state.roi.include.length) {
    setEvalMsg("请先框选该区域");
    return;
  }
  const index = state.regions.filter((region) => region.side === side).length + 1;
  state.regions.push({ id: `${side}${index}`, side, roi: clone(state.roi) });
  state.roi = { include: [], exclude: [] };
  refreshRoiLabel();
  draw();
  setEvalMsg(`已添加 ${side}${index}`);
}

function numberOrNull(id) {
  const el = $(id);
  if (!el || !String(el.value).trim()) return null;
  return el.value;
}

function buildBody(save, action) {
  const body = {
    kind: state.kind,
    module: state.module,
    scene: state.scene,
    ref_frame: state.frame,
    save: !!save,
    roi: state.roi,
  };
  if (action) body.action = action;
  if (state.kind === "ranging" || state.kind === "target") {
    body.d_gt_mm = numberOrNull("d-gt");
    body.limit_pct = numberOrNull("limit-pct");
  }
  if (state.kind === "wave" || state.kind === "target") {
    body.wave_x_pct = numberOrNull("wave-x");
  }
  if (state.kind === "target") {
    body.angle_limit_deg = numberOrNull("angle-limit");
  }
  if (state.kind === "bend" || state.kind === "target") {
    body.bend_limit_deg = numberOrNull("bend-limit");
  }
  return body;
}

function renderResult(data) {
  const root = $("eval-result");
  if (!root) return;
  const rows = data.display || [];
  const table = rows.length
    ? `<table><tbody>${rows
        .map((row) => `<tr><th>${row.label}</th><td>${row.value ?? ""}</td></tr>`)
        .join("")}</tbody></table>`
    : "";
  const frames = data.frames || [];
  let frameTable = "";
  if (frames.length && frames[0] && typeof frames[0] === "object") {
    const keys = Object.keys(frames[0]).slice(0, 8);
    frameTable = `<table><thead><tr>${keys.map((key) => `<th>${key}</th>`).join("")}</tr></thead><tbody>${frames
      .slice(0, 30)
      .map((row) => `<tr>${keys.map((key) => `<td>${row[key] ?? ""}</td>`).join("")}</tr>`)
      .join("")}</tbody></table>`;
  }
  const saved = data.xlsx ? `<p>已写入 ${data.xlsx}</p>` : "";
  const multi = (data.xlsx_files || []).map((item) => `<p>已写入 ${item.module}/${item.scene}/${item.name}</p>`).join("");
  root.innerHTML = table + frameTable + saved + multi;
  if (data.meshes) {
    state.meshes = data.meshes;
    draw();
  }
}

async function submitEval(save, action) {
  if (save && action === "fit") return;
  const body = buildBody(save, action);
  if (save && !action) {
    body.save = true;
  }
  setEvalMsg(save ? "正在保存…" : "正在计算…");
  try {
    const data = await getJson("/api/eval", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    state.lastBody = body;
    renderResult(data);
    setEvalMsg(save ? "已保存到场景目录" : "计算完成");
    if (save) loadFiles();
  } catch (error) {
    setEvalMsg(error.message);
  }
}

async function loadFiles() {
  const root = $("eval-files");
  if (!root || !state.module) return;
  const params = new URLSearchParams({ module: state.module, scene: state.scene });
  try {
    const data = await getJson("/api/results?" + params.toString());
    const files = (data.files || []).filter((file) => !state.kind || file.kind === state.kind);
    if (!files.length) {
      root.textContent = "暂无";
      return;
    }
    root.innerHTML = "";
    files.forEach((file) => {
      const row = document.createElement("div");
      row.className = "file-row";
      const open = document.createElement("button");
      open.type = "button";
      open.className = "ghost";
      open.textContent = file.name;
      open.addEventListener("click", () => viewFile(file.name));
      const link = document.createElement("a");
      link.textContent = "下载";
      link.href = `/api/results/file?${params.toString()}&name=${encodeURIComponent(file.name)}&download=1`;
      row.appendChild(open);
      row.appendChild(link);
      root.appendChild(row);
    });
  } catch (error) {
    root.textContent = error.message;
  }
}

async function viewFile(name) {
  const params = new URLSearchParams({ module: state.module, scene: state.scene, name });
  try {
    const data = await getJson("/api/results/file?" + params.toString());
    renderResult(data);
    setEvalMsg(name);
  } catch (error) {
    setEvalMsg(error.message);
  }
}

function bindShell() {
  $("module").addEventListener("change", async () => {
    state.module = $("module").value;
    rebuildScenes();
    try {
      await onSelectionChange();
    } catch (error) {
      setStatus(error.message);
    }
  });
  $("scene").addEventListener("change", async () => {
    state.scene = $("scene").value;
    try {
      await onSelectionChange();
    } catch (error) {
      setStatus(error.message);
    }
  });
  let frameTimer = 0;
  $("frame").addEventListener("input", () => {
    state.frame = Number($("frame").value);
    window.clearTimeout(frameTimer);
    frameTimer = window.setTimeout(() => {
      loadFrame().catch((error) => setStatus(error.message));
    }, 80);
  });
  $("full-bounds").addEventListener("change", async () => {
    state.full = $("full-bounds").checked;
    state.camera = null;
    try {
      await loadBounds();
      draw();
    } catch (error) {
      setStatus(error.message);
    }
  });
  $("open-eval").addEventListener("click", openPicker);
  $("dialog-close").addEventListener("click", closeMask);
  $("mask").addEventListener("click", (event) => {
    if (event.target === $("mask")) closeMask();
  });
}

async function boot() {
  bindShell();
  try {
    const [catalog, config] = await Promise.all([getJson("/api/catalog"), getJson("/api/config")]);
    state.catalog = catalog;
    state.config = config;
    const modules = Object.keys(catalog.modules || {}).sort();
    fillSelect($("module"), modules, "");
    state.module = $("module").value;
    rebuildScenes();
    if (!modules.length) {
      setStatus("Data 下没有模组");
      return;
    }
    await onSelectionChange();
  } catch (error) {
    setStatus(error.message);
  }
}

boot();
