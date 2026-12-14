/* SPRINT showcase — interactive widgets. Plain JS, no framework, no network. */
(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };

  /* ---------------------------------------------------------------- theme */
  try {
    var saved = localStorage.getItem("sprint-theme");
    if (saved === "dark" || saved === "light") document.documentElement.setAttribute("data-theme", saved);
  } catch (e) { /* storage may be unavailable */ }
  var tbtn = $("#themeBtn");
  if (tbtn) tbtn.addEventListener("click", function () {
    var cur = document.documentElement.getAttribute("data-theme");
    var dark = cur ? cur === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    var next = dark ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("sprint-theme", next); } catch (e) { /* ignore */ }
  });

  /* ---------------------------------------------------------------- nav highlight */
  var links = $$(".nav .links a");
  var secs = links.map(function (a) { return $(a.getAttribute("href")); });
  function onScroll() {
    var y = window.scrollY + 90, idx = 0;
    for (var i = 0; i < secs.length; i++) if (secs[i] && secs[i].offsetTop <= y) idx = i;
    links.forEach(function (a, i) { a.classList.toggle("on", i === idx); });
  }
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  /* ---------------------------------------------------------------- K calculator */
  var K_MIN = 2, K_MAX = 12, RATE_TARGET = 1e-4, BURST_TARGET = 1e-2;
  function chooseK(p, meanRun, longestRun) {
    var kBurst = longestRun ? longestRun + 1 : 0;
    if (meanRun > 1.05) {
      var q = (meanRun - 1) / meanRun;
      kBurst = Math.max(kBurst, Math.ceil(Math.log(BURST_TARGET) / Math.log(q)));
    }
    kBurst = Math.min(K_MAX, kBurst);
    p = Math.max(p, 1e-3);
    var kRate = p >= 1 ? K_MAX : Math.ceil(Math.log(RATE_TARGET) / Math.log(p));
    return { k: Math.max(K_MIN, Math.min(K_MAX, Math.max(kRate, kBurst))), kRate: kRate, kBurst: kBurst };
  }
  function fmtP(x) {
    if (x === 0) return "0";
    if (x < 1e-6) return x.toExponential(1);
    if (x < 1e-3) return (x * 100).toFixed(4) + " %";
    return (x * 100).toFixed(2) + " %";
  }
  function updateK() {
    var loss = parseFloat($("#kLoss").value), burst = parseFloat($("#kBurst").value), longest = parseInt($("#kLongest").value, 10);
    $("#kLossV").textContent = loss.toFixed(0) + " %";
    $("#kBurstV").textContent = burst.toFixed(2) + (burst <= 1.05 ? " (isolated losses)" : " packets");
    $("#kLongestV").textContent = longest + " packets";
    var r = chooseK(loss / 100, burst, longest);
    $("#kOut").textContent = r.k;
    $("#kRateOut").textContent = r.kRate;
    $("#kBurstOut").textContent = r.kBurst;
    $("#kResid").textContent = fmtP(Math.pow(Math.max(loss / 100, 1e-3), r.k));
    var q = burst > 1.05 ? (burst - 1) / burst : 0;
    $("#kBurstResid").textContent = burst > 1.05 ? fmtP(Math.pow(q, r.k)) : "n/a (no bursts)";
    var payload = 12 + 3 + r.k;
    $("#kBytes").textContent = payload + " B";
    $("#kKbps").textContent = ((28 + payload) * 8 * 60 / 1000).toFixed(1) + " kbit/s";
    $("#kNoRed").textContent = fmtP(loss / 100);
  }
  ["#kLoss", "#kBurst", "#kLongest"].forEach(function (s) { var el = $(s); if (el) el.addEventListener("input", updateK); });
  if ($("#kLoss")) updateK();

  /* ---------------------------------------------------------------- packet decoder */
  var TYPES = ["CONNECT", "ACCEPT", "INPUT", "SNAPSHOT", "PING", "DISCONNECT", "EVENT"];
  var EVENTS = { 1: "PLAYER_JOINED", 2: "PLAYER_LEFT", 3: "ORB_COLLECTED", 4: "CHAT" };
  function hex(bytes, a, b) { var s = []; for (var i = a; i < b; i++) s.push(("0" + bytes[i].toString(16)).slice(-2)); return s.join(" "); }
  function u16(b, o) { return (b[o] << 8) | b[o + 1]; }
  function u32(b, o) { return ((b[o] * 16777216) + (b[o + 1] << 16) + (b[o + 2] << 8) + b[o + 3]) >>> 0; }
  function buttons(v) {
    var n = []; if (v & 1) n.push("UP"); if (v & 2) n.push("DOWN"); if (v & 4) n.push("LEFT"); if (v & 8) n.push("RIGHT"); if (v & 16) n.push("DASH");
    return "buttons " + ("00000" + v.toString(2)).slice(-5) + (n.length ? " = " + n.join("+") : " = (none)");
  }
  function decode(hexStr) {
    var clean = hexStr.replace(/[^0-9a-fA-F]/g, "");
    if (clean.length % 2) throw new Error("odd number of hex digits");
    var b = []; for (var i = 0; i < clean.length; i += 2) b.push(parseInt(clean.substr(i, 2), 16));
    if (b.length < 12) throw new Error("a SPRINT packet is at least 12 bytes (got " + b.length + ")");
    if (b[0] !== 0x53) throw new Error("magic byte is 0x" + b[0].toString(16) + ", not 0x53 ('S'): not a SPRINT packet");
    var rows = [], t = b[1] & 15, ver = b[1] >> 4;
    var row = function (o, n, f, m) { rows.push([("000" + o.toString(16)).slice(-4), hex(b, o, o + n), f, m]); };
    row(0, 1, "magic", "'S' = this is a SPRINT packet");
    row(1, 1, "version | type", "version " + ver + ", type " + t + " = " + (TYPES[t] || "?"));
    row(2, 2, "sequence", u16(b, 2) + " (sender's packet counter)");
    row(4, 2, "ack", u16(b, 4) + " (newest packet received from peer)");
    var bits = u32(b, 6), lost = [];
    for (var k = 0; k < 32; k++) if (!(bits & (1 << k))) lost.push(((u16(b, 4) - 1 - k) + 65536) % 65536);
    row(6, 4, "ack bitfield", ("00000000000000000000000000000000" + bits.toString(2)).slice(-32) + (lost.length ? "  (missing: " + lost.slice(0, 6).join(", ") + (lost.length > 6 ? ", …" : "") + ")" : "  (all 32 earlier packets received)"));
    row(10, 2, "tick", u16(b, 10) + " (sender's game tick)");
    var o = 12;
    function reliable() {
      if (o >= b.length) return;
      var n = b[o]; row(o, 1, "reliable events", String(n)); o += 1;
      for (var i = 0; i < n && o + 3 <= b.length; i++) {
        var mid = u16(b, o), len = b[o + 2], ev = b[o + 3];
        row(o, 3 + len, "  msg #" + mid, (EVENTS[ev] || "event " + ev) + " " + hex(b, o + 4, o + 3 + len));
        o += 3 + len;
      }
    }
    if (t === 0 && b.length > 12) { var nl = b[12]; row(12, 1, "name length", String(nl)); row(13, nl, "name", String.fromCharCode.apply(null, b.slice(13, 13 + nl))); }
    else if (t === 1 && b.length >= 19) { row(12, 1, "player id", String(b[12])); row(13, 1, "tick rate", b[13] + " Hz"); row(14, 1, "snapshot every", b[14] + " ticks"); row(15, 2, "arena width", String(u16(b, 15))); row(17, 2, "arena height", String(u16(b, 17))); }
    else if (t === 2) {
      var K = b[12]; row(12, 1, "K (redundancy)", K + " inputs repeated in this packet"); row(13, 2, "first input seq", String(u16(b, 13)));
      for (var j = 0; j < K; j++) row(15 + j, 1, "input #" + ((u16(b, 13) + j) % 65536), buttons(b[15 + j]));
      o = 15 + K; reliable();
    } else if (t === 3) {
      row(12, 2, "last processed input", String(u16(b, 12)));
      var base = u16(b, 14); row(14, 2, "baseline tick", base === 0xFFFF ? "FULL snapshot" : "delta vs tick " + base);
      var np = b[16]; row(16, 1, "changed players", String(np)); o = 17;
      for (var p = 0; p < np; p++) {
        var pid = b[o], mask = b[o + 1], parts = [], oo = o + 2;
        if (mask & 1) { parts.push("x = " + u16(b, oo)); oo += 2; }
        if (mask & 2) { parts.push("y = " + u16(b, oo)); oo += 2; }
        if (mask & 4) { parts.push("score = " + u16(b, oo)); oo += 2; }
        if (mask & 8) { parts.push("flags = " + b[oo] + (b[oo] & 1 ? " (dashing)" : "")); oo += 1; }
        row(o, oo - o, "  player " + pid + ", mask " + ("000" + mask.toString(2)).slice(-4), parts.join(", ") || "(no fields)");
        o = oo;
      }
      var nr = b[o]; row(o, 1, "removed players", String(nr)); o += 1 + nr;
      var no = b[o]; row(o, 1, "changed orbs", String(no)); o += 1;
      for (var q = 0; q < no; q++) { row(o, 5, "  orb " + b[o], "at (" + u16(b, o + 1) + ", " + u16(b, o + 3) + ")"); o += 5; }
      reliable();
    } else if (t === 4 || t === 6) { reliable(); }
    return { bytes: b.length, type: TYPES[t] || "?", rows: rows };
  }
  var SAMPLES = {
    input: "53 12 00 2a 00 15 ff ff ff fb 00 2a 04 00 26 08 08 18 18 00",
    delta: "53 13 00 22 00 45 ff ff ff ff 00 48 00 42 00 46 02 01 01 01 1e 02 01 01 1d 00 00 00",
    connect: "53 10 00 00 00 00 00 00 00 00 00 00 05 48 61 72 76 69",
    accept: "53 11 00 00 00 00 ff ff ff ff 00 00 01 3c 02 03 e8 02 58 00"
  };
  function runDecode() {
    var outEl = $("#decOut");
    try {
      var d = decode($("#decHex").value);
      var h = "<p class='small'><b>" + d.type + "</b> packet, " + d.bytes + " bytes</p><div class='tablewrap'><table><thead><tr><th>offset</th><th>bytes</th><th>field</th><th>meaning</th></tr></thead><tbody>";
      d.rows.forEach(function (r) { h += "<tr><td>" + r[0] + "</td><td class='mono'>" + r[1] + "</td><td>" + r[2] + "</td><td>" + r[3].replace(/</g, "&lt;") + "</td></tr>"; });
      outEl.innerHTML = h + "</tbody></table></div>";
    } catch (e) { outEl.innerHTML = "<p class='small' style='color:var(--red)'>Cannot decode: " + String(e.message).replace(/</g, "&lt;") + "</p>"; }
  }
  if ($("#decHex")) {
    $("#decBtn").addEventListener("click", runDecode);
    $$("[data-sample]").forEach(function (btn) { btn.addEventListener("click", function () { $("#decHex").value = SAMPLES[btn.getAttribute("data-sample")]; runDecode(); }); });
    runDecode();
  }

  /* ---------------------------------------------------------------- latency animation */
  var cv = $("#anim");
  if (cv) {
    var ctx = cv.getContext("2d"), W = cv.width, H = cv.height;
    var TICK = 16.7, SNAP = 33.3, STALL_EXTRA = 3 * TICK;   // same model as the benchmark's TCP emulation
    var running = false, t0 = 0, speed = 0.08;             // ms of simulated time per real ms (slow motion)
    var css = function (name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888"; };
    function model() {
      var rtt = parseFloat($("#aRtt").value), lose = $("#aLoss").checked, ow = rtt / 2;
      // TCP: input -> (lost? retransmit after RTT + 3 ticks) -> server tick -> full state back -> screen
      var tcpArrive = lose ? ow + rtt + STALL_EXTRA + ow : ow;      // when the input is finally at the server
      var tcpMove = tcpArrive + TICK + ow;                           // next tick then state travels back
      // SPRINT: local move at 0; input -> (lost? carried by next packet 16.7 ms later) -> server -> delta back (confirmation)
      var sprArrive = lose ? TICK + ow : ow;
      var sprConfirm = sprArrive + SNAP + ow;
      return { rtt: rtt, ow: ow, lose: lose, tcpArrive: tcpArrive, tcpMove: tcpMove, sprArrive: sprArrive, sprConfirm: sprConfirm, end: Math.max(tcpMove, sprConfirm) + 60 };
    }
    function draw(t) {
      var m = model(), pad = 90, x0 = pad, x1 = W - pad, laneY = [95, 235];
      ctx.clearRect(0, 0, W, H);
      ctx.fillStyle = css("--bg3"); ctx.fillRect(0, 0, W, H);
      ctx.font = "600 15px Inter, system-ui, sans-serif"; ctx.textBaseline = "middle";
      var names = ["TCP + JSON baseline", "SPRINT"], colors = [css("--red"), css("--teal")];
      for (var l = 0; l < 2; l++) {
        var y = laneY[l];
        ctx.fillStyle = colors[l]; ctx.textAlign = "left"; ctx.fillText(names[l], 16, y - 52);
        ctx.strokeStyle = css("--line"); ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke();
        ctx.fillStyle = css("--fg2"); ctx.font = "12px Inter, system-ui, sans-serif"; ctx.textAlign = "center";
        ctx.fillText("player", x0, y + 26); ctx.fillText("server", x1, y + 26);
        ctx.font = "600 15px Inter, system-ui, sans-serif";
      }
      function pkt(y, from, to, tStart, dur, color, label, lostAt) {
        if (t < tStart) return;
        var f = Math.min(1, (t - tStart) / dur);
        if (lostAt !== undefined && f >= lostAt) {
          var xl = from + (to - from) * lostAt;
          ctx.strokeStyle = css("--red"); ctx.lineWidth = 3; ctx.beginPath(); ctx.moveTo(xl - 7, y - 7); ctx.lineTo(xl + 7, y + 7); ctx.moveTo(xl + 7, y - 7); ctx.lineTo(xl - 7, y + 7); ctx.stroke();
          ctx.fillStyle = css("--red"); ctx.font = "11px Inter, system-ui, sans-serif"; ctx.textAlign = "center"; ctx.fillText("lost", xl, y - 16); return;
        }
        var x = from + (to - from) * f;
        ctx.fillStyle = color; ctx.beginPath(); ctx.arc(x, y, 7, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = css("--fg"); ctx.font = "11px Inter, system-ui, sans-serif"; ctx.textAlign = "center"; ctx.fillText(label, x, y - 16);
      }
      var y0 = laneY[0], y1 = laneY[1];
      // --- TCP lane
      if (m.lose) {
        pkt(y0, x0, x1, 0, m.ow, css("--red"), "input", 0.55);
        pkt(y0, x0, x1, m.ow + m.rtt + STALL_EXTRA, m.ow, css("--red"), "retransmit");
      } else pkt(y0, x0, x1, 0, m.ow, css("--red"), "input");
      pkt(y0, x1, x0, m.tcpArrive + TICK, m.ow, css("--navy"), "full state (JSON)");
      // --- SPRINT lane
      if (m.lose) {
        pkt(y1, x0, x1, 0, m.ow, css("--teal"), "input #n", 0.55);
        pkt(y1, x0, x1, TICK, m.ow, css("--teal"), "input #n+1 (carries #n)");
      } else pkt(y1, x0, x1, 0, m.ow, css("--teal"), "input #n");
      pkt(y1, x1, x0, m.sprArrive + SNAP, m.ow, css("--navy"), "delta snapshot");
      // --- player squares: move when the screen updates
      function player(y, moved, color) {
        var px = moved ? x0 + 60 : x0 - 40;
        ctx.fillStyle = color; ctx.fillRect(px - 10, y - 46, 20, 20);
        ctx.fillStyle = css("--fg2"); ctx.font = "11px Inter, system-ui, sans-serif"; ctx.textAlign = "center";
        ctx.fillText(moved ? "moved" : "waiting", px, y - 58);
      }
      player(y0, t >= m.tcpMove, css("--red"));
      player(y1, true, css("--teal"));
      // --- key press marker and clock
      ctx.fillStyle = css("--fg"); ctx.font = "600 13px Inter, system-ui, sans-serif"; ctx.textAlign = "left";
      ctx.fillText("t = " + Math.min(t, m.end).toFixed(0) + " ms   (slow motion)", 16, H - 18);
      ctx.textAlign = "right"; ctx.fillStyle = css("--fg2"); ctx.font = "12px Inter, system-ui, sans-serif";
      ctx.fillText("key pressed at t = 0   |   RTT " + m.rtt + " ms" + (m.lose ? "   |   first input packet lost" : ""), W - 16, H - 18);
      // --- results
      var el = $("#animOut");
      if (el) el.innerHTML =
        "<div><b>" + m.tcpMove.toFixed(0) + " ms</b><small>TCP: key press → player moves on screen</small></div>" +
        "<div><b>0 ms</b><small>SPRINT: player moves the same frame (prediction)</small></div>" +
        "<div><b>" + m.sprConfirm.toFixed(0) + " ms</b><small>SPRINT: server confirmation arrives (silent)</small></div>" +
        "<div><b>" + (m.lose ? TICK.toFixed(1) : "0") + " ms</b><small>SPRINT: cost of the lost packet (next packet carries it)</small></div>";
    }
    function frame(now) {
      if (!running) return;
      var t = (now - t0) * speed;
      draw(t);
      if (t < model().end) requestAnimationFrame(frame); else running = false;
    }
    function play() { running = true; t0 = performance.now(); requestAnimationFrame(frame); }
    $("#aPlay").addEventListener("click", play);
    $("#aRtt").addEventListener("input", function () { $("#aRttV").textContent = $("#aRtt").value + " ms"; if (!running) draw(0); });
    $("#aLoss").addEventListener("change", function () { if (!running) draw(0); });
    $("#aRttV").textContent = $("#aRtt").value + " ms";
    draw(0);
  }

  /* ---------------------------------------------------------------- code browser */
  var files = $$("#codeFiles button");
  if (files.length) {
    var view = $("#codeView"), head = $("#codeHead");
    function show(btn) {
      files.forEach(function (b) { b.classList.toggle("on", b === btn); });
      var src = $("#src-" + btn.getAttribute("data-id"));
      var lang = btn.getAttribute("data-lang");
      view.className = "language-" + lang;
      view.textContent = src ? src.textContent : "";
      head.innerHTML = "<span class='mono'>" + btn.textContent + "</span><span class='small'>" + (src ? src.textContent.split("\n").length - 1 : 0) + " lines · " + lang + "</span>";
      if (window.hljs) { view.removeAttribute("data-highlighted"); try { window.hljs.highlightElement(view); } catch (e) { /* plain text is fine */ } }
      view.parentNode.scrollTop = 0;
    }
    files.forEach(function (b) { b.addEventListener("click", function () { show(b); }); });
    show(files[0]);
  }
})();

/* ============================ premium layer ============================ */
(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  // reveal on scroll
  if ("IntersectionObserver" in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } });
    }, { threshold: 0.08, rootMargin: "0px 0px -40px 0px" });
    $$(".reveal").forEach(function (el) { io.observe(el); });
  } else $$(".reveal").forEach(function (el) { el.classList.add("in"); });
  // reading progress
  var bar = $("#progress");
  if (bar) window.addEventListener("scroll", function () { var h = document.documentElement; bar.style.width = (h.scrollTop / Math.max(1, h.scrollHeight - h.clientHeight) * 100) + "%"; }, { passive: true });
  // count-up hero stats
  $$("[data-count]").forEach(function (el) {
    var target = parseFloat(el.getAttribute("data-count")), suffix = el.getAttribute("data-suffix") || "", dec = (el.getAttribute("data-count").split(".")[1] || "").length, t0 = null;
    function step(ts) { if (!t0) t0 = ts; var p = Math.min(1, (ts - t0) / 1600), e = 1 - Math.pow(1 - p, 3); el.textContent = (target * e).toFixed(dec).replace(/\B(?=(\d{3})+(?!\d))/g, ",") + suffix; if (p < 1) requestAnimationFrame(step); }
    requestAnimationFrame(step);
  });
  // hero network canvas
  var cv = $("#heroCanvas");
  if (cv) {
    var ctx = cv.getContext("2d"), pts = [], pk = [], w, h, reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    function size() { w = cv.width = cv.offsetWidth; h = cv.height = cv.offsetHeight; }
    size(); window.addEventListener("resize", size);
    for (var i = 0; i < 70; i++) pts.push({ x: Math.random() * w, y: Math.random() * h, vx: (Math.random() - .5) * .25, vy: (Math.random() - .5) * .25 });
    function tick() {
      ctx.clearRect(0, 0, w, h);
      for (var i = 0; i < pts.length; i++) { var p = pts[i]; p.x += p.vx; p.y += p.vy; if (p.x < 0 || p.x > w) p.vx *= -1; if (p.y < 0 || p.y > h) p.vy *= -1; }
      for (var a = 0; a < pts.length; a++) for (var b = a + 1; b < pts.length; b++) {
        var dx = pts[a].x - pts[b].x, dy = pts[a].y - pts[b].y, d = dx * dx + dy * dy;
        if (d < 130 * 130) { ctx.strokeStyle = "rgba(255,255,255," + (0.14 * (1 - d / 16900)) + ")"; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(pts[a].x, pts[a].y); ctx.lineTo(pts[b].x, pts[b].y); ctx.stroke();
          if (Math.random() < 0.0006) pk.push({ a: pts[a], b: pts[b], t: 0 }); }
      }
      for (var k = pk.length - 1; k >= 0; k--) { var q = pk[k]; q.t += 0.02; if (q.t > 1) { pk.splice(k, 1); continue; }
        ctx.fillStyle = "rgba(163,228,215,.95)"; ctx.beginPath(); ctx.arc(q.a.x + (q.b.x - q.a.x) * q.t, q.a.y + (q.b.y - q.a.y) * q.t, 2.5, 0, 7); ctx.fill(); }
      for (var j = 0; j < pts.length; j++) { ctx.fillStyle = "rgba(255,255,255,.55)"; ctx.beginPath(); ctx.arc(pts[j].x, pts[j].y, 1.6, 0, 7); ctx.fill(); }
      if (!reduce) requestAnimationFrame(tick);
    }
    tick();
  }
})();

/* ---- lightbox for figures and slide galleries */
(function () {
  var lb = document.getElementById("lightbox"); if (!lb) return;
  var img = lb.querySelector("img"), close = function () { lb.classList.remove("open"); };
  document.addEventListener("click", function (e) {
    var t = e.target;
    if (t.tagName === "IMG" && (t.classList.contains("zoom") || (t.closest && t.closest(".figure")))) { img.src = t.src; lb.classList.add("open"); }
  });
  lb.addEventListener("click", close);
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") close(); });
})();
