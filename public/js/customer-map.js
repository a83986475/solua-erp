"use strict";

const byId = (id) => document.getElementById(id);
const list = byId("list");
const detail = byId("detail");
const chips = byId("chips");
const search = byId("q");
const status = byId("no-match");
const all = byId("view-all");
const maputo = byId("view-maputo");
const csvButton = byId("export-csv");
const kmlButton = byId("export-kml");
const map = window.L ? L.map("map").setView([-18.7, 35.4], 5) : null;
const markers = map && L.layerGroup().addTo(map);
if (map) {
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
        maxZoom: 19,
    }).addTo(map);
}

let locations = [];
let visible = [];
let region = "";
let nearMaputo = false;

function element(tag, text, className) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
}

function showStatus(text) {
    status.textContent = text;
    status.classList.toggle("show", Boolean(text));
}

function addressText(p) {
    return [p.address, p.city].filter(Boolean).join(", ");
}

function showLocation(p, button) {
    const areaBranch = button.closest("details");
    if (areaBranch) {
        areaBranch.open = true;
        const cityBranch = areaBranch.parentElement.closest("details");
        if (cityBranch) cityBranch.open = true;
    }
    list.querySelector(".map-selected")?.classList.remove("map-selected");
    button.classList.add("map-selected");
    detail.hidden = false;
    detail.replaceChildren(element("h2", p.name), element("p", addressText(p), "legal"));
    const url = p.point
        ? "https://www.google.com/maps/dir/?api=1&travelmode=driving&destination=" + encodeURIComponent(p.point.join(","))
        : p.map_url;
    if (url && url.startsWith("https://")) {
        const link = element("a", "导航过去", "btn primary");
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        detail.append(link);
    }
}

function groupBranch(label, count, className, expanded) {
    const branch = element("details", "", className);
    branch.open = expanded;
    const title = element("summary", label);
    title.append(element("span", String(count), "cnt"));
    branch.append(title);
    return branch;
}

function render() {
    const q = search.value.trim().toLowerCase();
    visible = locations.filter((p) => {
        const nearby = /maputo|matola|marracuene|马普托|马托拉/i.test(p.city + " " + p.region);
        return (!nearMaputo || nearby) && (!region || p.region === region)
            && [p.name, p.label, p.address, p.city, p.region, p.area].join(" ").toLowerCase().includes(q);
    });
    detail.hidden = true;
    list.replaceChildren();
    markers?.clearLayers();
    const bounds = [];
    const cities = new Map();
    for (const p of visible) {
        const city = p.region || "未填写城市";
        const area = p.area || "未填写区域";
        if (!cities.has(city)) cities.set(city, new Map());
        const areas = cities.get(city);
        if (!areas.has(area)) areas.set(area, []);
        areas.get(area).push(p);
    }
    let index = 0;
    function addLocation(p, rows) {
        index += 1;
        const row = element("button", "", "row");
        row.type = "button";
        const body = element("span", "", "body");
        body.append(element("span", p.name, "name"), element("span", addressText(p), "meta"));
        row.append(element("span", String(index), "num"), body);
        row.addEventListener("click", () => {
            showLocation(p, row);
            if (map && p.point) map.setView(p.point, Math.max(map.getZoom(), 14));
        });
        rows.append(row);
        if (markers && p.point) {
            const dot = element("div", String(index), "pin");
            const pin = L.marker(p.point, {
                icon: L.divIcon({className: "", html: dot, iconSize: [26, 26]}),
                title: p.name,
                alt: p.name,
            }).addTo(markers);
            pin.on("click", () => showLocation(p, row));
            bounds.push(p.point);
        }
    }
    for (const [city, areas] of cities) {
        const count = [...areas.values()].reduce((n, group) => n + group.length, 0);
        const cityBranch = groupBranch(city, count, "city-branch", Boolean(region || q));
        for (const [area, records] of areas) {
            const areaBranch = groupBranch(area, records.length, "area-branch", Boolean(q));
            const rows = element("div", "", "rows");
            records.forEach((p) => addLocation(p, rows));
            areaBranch.append(rows);
            cityBranch.append(areaBranch);
        }
        list.append(cityBranch);
    }
    if (map && bounds.length) map.fitBounds(bounds, {padding: [26, 26], maxZoom: 15});
    showStatus(visible.length ? "" : "没有匹配的客户");
    csvButton.disabled = !visible.length;
    kmlButton.disabled = !visible.some((p) => p.point);
}

function download(filename, content, type) {
    const url = URL.createObjectURL(new Blob([content], {type}));
    const link = element("a");
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function csvText(text) {
    const safe = /^[\s\uFEFF]*[=+\-@]|^[\t\r\n]/u.test(text) ? "'" + text : text;
    return '"' + safe.replaceAll('"', '""') + '"';
}

const xmlText = (text) => text.replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/gu, "")
    .replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");

csvButton.addEventListener("click", () => {
    const rows = visible.map((p) => [csvText(p.name), csvText(addressText(p)), ...(p.point || ["", ""])].join(","));
    download("客户.csv", "\uFEFF店名,地址,纬度,经度\r\n" + rows.join("\r\n"), "text/csv;charset=utf-8");
});
kmlButton.addEventListener("click", () => {
    const tags = visible.filter((p) => p.point).map((p) =>
        "<Placemark><name>" + xmlText(p.name) + "</name><description>" + xmlText(addressText(p))
        + "</description><Point><coordinates>" + p.point[1] + "," + p.point[0] + ",0</coordinates></Point></Placemark>");
    download("客户.kml", '<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        + tags.join("") + "</Document></kml>", "application/vnd.google-earth.kml+xml");
});

function selectView(near) {
    nearMaputo = near;
    all.setAttribute("aria-pressed", String(!near));
    maputo.setAttribute("aria-pressed", String(near));
    render();
}

search.addEventListener("input", render);
all.addEventListener("click", () => selectView(false));
maputo.addEventListener("click", () => selectView(true));
showStatus("正在加载客户地图…");
fetch("/api/method/solua_home.api.customer_map.locations", {credentials: "same-origin", cache: "no-store"})
    .then(async (response) => {
        if (!response.ok) throw new Error(String(response.status));
        locations = (await response.json()).message;
        locations.sort((a, b) => a.region.localeCompare(b.region) ||
            (a.area || "\uffff").localeCompare(b.area || "\uffff") || a.name.localeCompare(b.name));
        for (const label of ["", ...new Set(locations.map((p) => p.region).filter(Boolean))]) {
            const button = element("button", label || "全部", "chip");
            button.type = "button";
            button.setAttribute("aria-pressed", String(!label));
            button.addEventListener("click", () => {
                region = label;
                for (const chip of chips.children) chip.setAttribute("aria-pressed", String(chip === button));
                render();
            });
            chips.append(button);
        }
        render();
    })
    .catch(() => showStatus("无法加载客户地图，请刷新或重新登录。"));
