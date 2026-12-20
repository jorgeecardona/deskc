// The ```chart block: draws each .deskc-chart with React and visx from the bundle that a react
// block loads too. The server has checked the settings and put the rows in data-chart.
(() => {
const LIGHT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
const DARK = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"];
const MARGIN = { top: 8, right: 16, bottom: 34, left: 46 };

const dark = () => {
  for (const el of [document.body, document.documentElement]) {
    const m = /rgba?\((\d+)[, ]+(\d+)[, ]+(\d+)(?:[, /]+([\d.]+))?/.exec(getComputedStyle(el).backgroundColor);
    if (m && (m[4] === undefined || Number(m[4]) > 0.5)) {
      return (0.2126 * m[1] + 0.7152 * m[2] + 0.0722 * m[3]) / 255 < 0.5;
    }
  }
  return false;
};

window.deskcDrawCharts = () => {
  const kit = window.deskcReact;
  if (!kit) return;
  const React = kit.modules.react;
  const { createElement: h, useState, useRef } = React;
  const { scaleLinear, scaleBand, scalePoint } = kit.modules["@visx/scale"];
  const { LinePath, AreaClosed } = kit.modules["@visx/shape"];
  const { AxisBottom, AxisLeft } = kit.modules["@visx/axis"];
  const { GridRows } = kit.modules["@visx/grid"];
  const { format } = kit.modules["d3-format"];
  const printing = new URLSearchParams(location.search).has("print");

  const number = (v) => typeof v === "number" && Number.isFinite(v);
  const plain = (v) =>
    v === null || v === undefined ? "" : number(v)
      ? (Number.isInteger(v) || Math.abs(v) >= 1e6 ? format(",.2~f")(v) : format(",.4~g")(v)) : String(v);

  function Chart({ spec, width, colours }) {
    const [hidden, setHidden] = useState([]);
    const [at, setAt] = useState(null);  // the index of the x position (or scatter point) shown
    const [cursor, setCursor] = useState(null);
    const box = useRef(null);
    const fmt = (() => { try { return spec.format ? format(spec.format) : null; } catch { return null; } })();
    const show = (v) => (number(v) && fmt ? fmt(v) : plain(v));
    const scatter = spec.type === "scatter";
    const bar = spec.type === "bar";
    const height = spec.height || 320;
    const w = Math.max(width, 200);

    const rows = spec.rows;
    const names = spec.color
      ? [...new Set(rows.map((r) => String(r[spec.color])))]
      : spec.y;
    const series = names.map((name, i) => ({
      name, colour: colours[i % colours.length], index: i,
      rows: spec.color ? rows.filter((r) => String(r[spec.color]) === name) : rows,
      key: spec.color ? spec.y[0] : name,
    }));
    const shown = series.filter((s) => !hidden.includes(s.index));
    const numericX = !bar && rows.every((r) => number(r[spec.x]));
    const cats = [...new Set(rows.map((r) => r[spec.x]))];

    const values = shown.flatMap((s) => s.rows.map((r) => r[s.key])).filter(number);
    let lo = values.length ? Math.min(...values) : 0;
    let hi = values.length ? Math.max(...values) : 1;
    if (!scatter && (bar || spec.type === "area" || lo > 0)) lo = Math.min(0, lo);
    if (lo === hi) hi = lo + 1;
    const labelChars = Math.max(...[lo, hi].map((v) => String(fmt ? fmt(v) : plain(v)).length), 3);
    const left = Math.max(MARGIN.left, labelChars * 7 + (spec.y_label ? 34 : 18));
    const bottom = MARGIN.bottom + (spec.x_label ? 18 : 0);
    const iw = w - left - MARGIN.right;
    const ih = height - MARGIN.top - bottom;
    const yScale = scaleLinear({ domain: [lo, hi], range: [ih, 0], nice: true });
    let xScale;
    if (bar) xScale = scaleBand({ domain: cats, range: [0, iw], padding: 0.25 });
    else if (numericX) {
      const xs = rows.map((r) => r[spec.x]);
      let a = Math.min(...xs), b = Math.max(...xs);
      if (a === b) { a -= 1; b += 1; }
      xScale = scaleLinear({ domain: [a, b], range: [0, iw], nice: scatter });
    } else xScale = scalePoint({ domain: cats, range: [0, iw], padding: 0.3 });
    const xOf = (v) => (bar ? xScale(v) + xScale.bandwidth() / 2 : xScale(v));

    // The places the pointer can be: one per x value, or one per scatter point.
    const stops = scatter
      ? shown.flatMap((s) => s.rows.map((r) => ({ s, r }))).filter(({ s, r }) => number(r[spec.x]) && number(r[s.key]))
      : (numericX ? [...new Set(rows.map((r) => r[spec.x]))].sort((a, b) => a - b) : cats);
    const stopX = (st) => xOf(scatter ? st.r[spec.x] : st);
    const nearest = (px, py) => {
      let best = -1, dist = Infinity;
      stops.forEach((st, i) => {
        const d = scatter ? Math.hypot(stopX(st) - px, yScale(st.r[st.s.key]) - py) : Math.abs(stopX(st) - px);
        if (d < dist) { dist = d; best = i; }
      });
      return scatter && dist > 28 ? -1 : best;
    };
    const move = (e) => {
      if (printing) return;
      const b = box.current.getBoundingClientRect();
      const px = e.clientX - b.left - left, py = e.clientY - b.top - MARGIN.top;
      const i = px < 0 || px > iw ? -1 : nearest(px, py);
      setAt(i < 0 ? null : i);
      setCursor(i < 0 ? null : { x: e.clientX - b.left, y: e.clientY - b.top });
    };
    const key = (e) => {
      if (!stops.length) return;
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
      if (e.key === "Escape") { setAt(null); return; }
      if (e.key === "Home" || e.key === "End") step === undefined && setAt(e.key === "Home" ? 0 : stops.length - 1);
      else if (step) setAt(at === null ? (step > 0 ? 0 : stops.length - 1) : Math.min(stops.length - 1, Math.max(0, at + step)));
      else return;
      setCursor(null);
      e.preventDefault();
    };

    // What the tooltip says for the stop that is shown.
    let tip = null, guideX = null, dots = [];
    const st = at === null ? null : stops[at];
    if (st !== null && st !== undefined) {
      if (scatter) {
        const y = st.r[st.s.key];
        tip = { head: st.s.name === st.s.key ? "" : st.s.name, lines: [[spec.x_label || spec.x, show(st.r[spec.x]), null], [spec.y_label || st.s.key, show(y), st.s.colour]] };
        dots = [{ x: stopX(st), y: yScale(y), colour: st.s.colour }];
      } else {
        guideX = xOf(st);
        const lines = shown.map((s) => {
          const r = s.rows.find((row) => row[spec.x] === st);
          const y = r ? r[s.key] : null;
          if (number(y)) dots.push({ x: guideX, y: yScale(y), colour: s.colour });
          return [s.name, number(y) ? show(y) : "no value", s.colour];
        });
        tip = { head: plain(st), lines };
      }
    }
    const focusRing = at !== null && cursor === null;
    const tipX = guideX !== null || dots[0] ? left + (dots[0] ? dots[0].x : guideX) : 0;
    const tipY = cursor ? cursor.y : MARGIN.top + (dots[0] ? dots[0].y : 20);
    const flip = tipX > w * 0.62;

    const ink = { fill: "var(--mute,#575c5a)", fontSize: 12, fontFamily: "var(--sans,system-ui)" };
    const tickEvery = (() => {
      if (numericX || scatter) return 1;
      const widest = Math.max(...cats.map((c) => String(c).length), 1) * 7 + 12;
      return Math.max(1, Math.ceil(widest / (iw / cats.length)));
    })();
    const marks = shown.map((s) => {
      const pts = s.rows.filter((r) => number(r[s.key]) && r[spec.x] !== null && (scatter ? number(r[spec.x]) : true));
      if (scatter) {
        return h("g", { key: s.index }, pts.map((r, i) => h("circle", {
          key: i, cx: xOf(r[spec.x]), cy: yScale(r[s.key]), r: 4.5, fill: s.colour, fillOpacity: 0.8,
          stroke: "var(--paper,#fff)", strokeWidth: 1.5,
        })));
      }
      if (bar) {
        const gap = 2, bw = xScale.bandwidth() / shown.length;
        const slot = shown.indexOf(s);
        return h("g", { key: s.index }, pts.map((r, i) => {
          const y0 = yScale(Math.max(0, lo)), y1 = yScale(r[s.key]);
          return h("rect", {
            key: i, x: xScale(r[spec.x]) + slot * bw + gap / 2, width: Math.max(1, bw - gap),
            y: Math.min(y0, y1), height: Math.abs(y0 - y1), rx: Math.min(3, bw / 3), fill: s.colour,
          });
        }));
      }
      const common = { data: pts, x: (r) => xOf(r[spec.x]), y: (r) => yScale(r[s.key]) };
      return h("g", { key: s.index },
        spec.type === "area" && h(AreaClosed, { ...common, yScale, fill: s.colour, fillOpacity: 0.22, stroke: "none" }),
        h(LinePath, { ...common, stroke: s.colour, strokeWidth: 2, strokeLinejoin: "round", strokeLinecap: "round", fill: "none" }),
        pts.length <= 40 && pts.map((r, i) => h("circle", { key: i, cx: xOf(r[spec.x]), cy: yScale(r[s.key]), r: 2.5, fill: s.colour })),
      );
    });

    const summary = `${spec.title ? spec.title + ". " : ""}${spec.type} chart of ${names.join(", ")} by ${spec.x_label || spec.x}, `
      + `${rows.length} rows, from ${show(lo)} to ${show(hi)}. A table of the data is under the chart.`;
    return h("figure", { className: "deskc-chart-body", style: { margin: 0 } },
      spec.title && h("div", { className: "deskc-chart-title" }, spec.title),
      h("div", { ref: box, style: { position: "relative", width: w } },
        h("svg", {
          width: w, height, role: "img", "aria-label": summary, tabIndex: printing ? undefined : 0,
          onKeyDown: key, onBlur: () => { if (!cursor) setAt(null); },
          style: { display: "block", outline: "none", touchAction: "pan-y", overflow: "visible" },
          className: focusRing ? "deskc-chart-focus" : undefined,
        },
          h("g", { transform: `translate(${left},${MARGIN.top})` },
            h(GridRows, { scale: yScale, width: iw, numTicks: 5, stroke: "var(--faint,#dcded8)" }),
            h(AxisLeft, { scale: yScale, numTicks: 5, hideTicks: true, hideAxisLine: true, tickFormat: (v) => (fmt ? fmt(v) : plain(v)),
              tickLabelProps: () => ({ ...ink, textAnchor: "end", dy: "0.33em", dx: "-4px" }) }),
            h(AxisBottom, { scale: xScale, top: ih, numTicks: scatter || numericX ? Math.max(2, Math.floor(iw / 80)) : undefined,
              tickValues: scatter || numericX ? undefined : cats.filter((_, i) => i % tickEvery === 0),
              stroke: "var(--mute,#575c5a)", tickStroke: "var(--mute,#575c5a)", tickLength: 4, tickFormat: (v) => plain(v),
              tickLabelProps: () => ({ ...ink, textAnchor: "middle", dy: "0.25em" }) }),
            spec.x_label && h("text", { x: iw / 2, y: ih + 32, textAnchor: "middle", style: ink }, spec.x_label),
            spec.y_label && h("text", { transform: `translate(${-left + 12},${ih / 2}) rotate(-90)`, textAnchor: "middle", style: ink }, spec.y_label),
            marks,
            guideX !== null && h("line", { x1: guideX, x2: guideX, y1: 0, y2: ih, stroke: "var(--mute,#575c5a)", strokeDasharray: "3 3" }),
            dots.map((d, i) => h("circle", { key: i, cx: d.x, cy: d.y, r: 5, fill: d.colour, stroke: "var(--paper,#fff)", strokeWidth: 2 })),
            h("rect", { x: 0, y: 0, width: iw, height: ih, fill: "transparent", onPointerMove: move, onPointerDown: move,
              onPointerLeave: () => { setAt(null); setCursor(null); } }),
          ),
        ),
        tip && h("div", {
          className: "deskc-chart-tip", role: "status",
          style: { left: flip ? undefined : tipX + 12, right: flip ? w - tipX + 12 : undefined, top: Math.max(0, tipY - 16) },
        },
          tip.head && h("div", { className: "deskc-chart-tip-head" }, tip.head),
          tip.lines.map(([name, value, colour], i) => h("div", { key: i, className: "deskc-chart-tip-row" },
            colour ? h("span", { className: "deskc-chart-sw", style: { background: colour } }) : null,
            h("span", null, name), h("b", null, value))),
        ),
      ),
      series.length > 1 && h("div", { className: "deskc-chart-legend", role: "group", "aria-label": "Series" },
        series.map((s) => h("button", {
          key: s.index, type: "button", disabled: printing,
          "aria-pressed": !hidden.includes(s.index),
          title: hidden.includes(s.index) ? `Show ${s.name}` : `Hide ${s.name}`,
          onClick: () => { setAt(null); setHidden(hidden.includes(s.index) ? hidden.filter((i) => i !== s.index) : [...hidden, s.index]); },
        }, h("span", { className: "deskc-chart-sw", style: { background: s.colour } }), s.name))),
    );
  }

  for (const mount of document.querySelectorAll(".deskc-chart")) {
    if (mount.hasAttribute("data-deskc-ready")) continue;
    mount.setAttribute("data-deskc-ready", "");
    const spec = JSON.parse(mount.getAttribute("data-chart"));
    const slot = mount.querySelector(".deskc-chart-view");
    const colours = dark() ? DARK : LIGHT;
    if (printing) mount.style.maxWidth = "680px";
    let width = mount.clientWidth || 720;
    const root = kit.modules["react-dom/client"].createRoot(slot, {
      onUncaughtError: (error) => mount.setAttribute("data-deskc-broken", String(error?.message || error).slice(0, 400)),
    });
    const draw = () => kit.modules["react-dom"].flushSync(() => root.render(h(Chart, { spec, width, colours })));
    try { draw(); } catch (error) { mount.setAttribute("data-deskc-broken", String(error?.message || error).slice(0, 400)); continue; }
    let left = 30;
    new ResizeObserver(() => {
      const now = mount.clientWidth;
      if (!now || Math.abs(now - width) < 2 || !left--) return;
      width = now;
      draw();
    }).observe(mount);
  }
};
})();
