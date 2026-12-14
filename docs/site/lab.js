/* SPRINT live lab — rendering & controls (uses window.SprintLab from sim.js). */
(function () {
  "use strict";
  if (!window.SprintLab || !document.getElementById("labSprint")) return;
  var L = window.SprintLab, BTN = L.BTN;
  var $ = function (s) { return document.querySelector(s); };
  var css = function (n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim() || "#888"; };
  var TEAL = "#1abc9c", RED = "#e74c3c", NAVY = "#5d7fa3", AMBER = "#f39c12", GOLD = "#f1c40f", PURPLE = "#a78bfa";

  var opts = { delay: 40, jitter: 3, loss: 0.05, burst: 0, seed: 7 };
  var lab = new L.Lab(opts);
  var speed = 1, running = true, inputMode = "auto", keys = 0, lastFrame = null, visible = true;
  var cvT = $("#labTcp"), cvS = $("#labSprint"), ctxT = cvT.getContext("2d"), ctxS = cvS.getContext("2d");
  var W = cvT.width, H = cvT.height, AH = 336, SC = W / L.ARENA_W, trailT = [], trailS = [];

  /* ---------------------------------------------------------- controls */
  function applyNet() {
    var d = +$("#lRtt").value / 2, j = +$("#lJit").value, l = +$("#lLoss").value / 100, b = $("#lBurst").value === "burst" ? 3 : 0;
    [lab.sprint.net.up, lab.sprint.net.down, lab.tcp.net.up, lab.tcp.net.down].forEach(function (n) { n.delay = d; n.jitter = j; n.loss = l; n.burstLen = b; });
    $("#lRttV").textContent = $("#lRtt").value + " ms"; $("#lJitV").textContent = j + " ms"; $("#lLossV").textContent = $("#lLoss").value + " %";
  }
  ["#lRtt", "#lJit", "#lLoss"].forEach(function (s) { $(s).addEventListener("input", applyNet); });
  $("#lBurst").addEventListener("change", applyNet);
  $("#lSpeed").addEventListener("change", function () { speed = +$("#lSpeed").value; });
  $("#lInput").addEventListener("change", function () { inputMode = $("#lInput").value; $("#dpad").classList.toggle("show", inputMode === "keys"); });
  $("#lPlay").addEventListener("click", function () { running = !running; $("#lPlay").textContent = running ? "⏸ Pause" : "▶ Play"; lastFrame = null; });
  $("#lReset").addEventListener("click", function () {
    lab = new L.Lab({ delay: +$("#lRtt").value / 2, jitter: +$("#lJit").value, loss: +$("#lLoss").value / 100, burst: $("#lBurst").value === "burst" ? 3 : 0, seed: 7 });
    trailT = []; trailS = []; lastFrame = null;
  });
  document.querySelectorAll("#lPresets button").forEach(function (b) {
    b.addEventListener("click", function () {
      var p = b.getAttribute("data-preset").split(",");
      $("#lRtt").value = p[0]; $("#lJit").value = p[1]; $("#lLoss").value = p[2]; $("#lBurst").value = p[3];
      applyNet();
    });
  });
  applyNet();
  // keyboard + on-screen d-pad
  var keymap = { ArrowUp: BTN.UP, KeyW: BTN.UP, ArrowDown: BTN.DOWN, KeyS: BTN.DOWN, ArrowLeft: BTN.LEFT, KeyA: BTN.LEFT, ArrowRight: BTN.RIGHT, KeyD: BTN.RIGHT, Space: BTN.DASH, ShiftLeft: BTN.DASH };
  window.addEventListener("keydown", function (e) { if (inputMode !== "keys" || !visible) return; var b = keymap[e.code]; if (b) { keys |= b; e.preventDefault(); } });
  window.addEventListener("keyup", function (e) { var b = keymap[e.code]; if (b) keys &= ~b; });
  document.querySelectorAll("#dpad button").forEach(function (b) {
    var bit = +b.getAttribute("data-bit");
    var on = function (e) { keys |= bit; e.preventDefault(); }, off = function () { keys &= ~bit; };
    b.addEventListener("pointerdown", on); b.addEventListener("pointerup", off); b.addEventListener("pointerleave", off); b.addEventListener("pointercancel", off);
  });
  function buttonsFn(tSec) { return inputMode === "keys" ? keys : L.scriptButtons(tSec); }

  /* ---------------------------------------------------------- drawing */
  function interpolated(cli, now) {
    var snaps = cli.snapshots, target = now - 66;
    if (!snaps || !snaps.length) return cli.world ? cli.world.players : {};
    var a = null, b = null;
    for (var i = 0; i < snaps.length; i++) { if (snaps[i].t <= target) a = snaps[i]; else { b = snaps[i]; break; } }
    if (!a) a = snaps[0];
    if (!b) return a.state.players;
    var f = b.t > a.t ? Math.max(0, Math.min(1, (target - a.t) / (b.t - a.t))) : 0, out = {};
    for (var pid in b.state.players) {
      var p1 = b.state.players[pid], p0 = a.state.players[pid] || p1;
      out[pid] = { id: p1.id, name: p1.name, x: p0.x + (p1.x - p0.x) * f, y: p0.y + (p1.y - p0.y) * f, score: p1.score, dashing: p1.dashing };
    }
    return out;
  }
  function drawArena(ctx, sim, now, isSprint, trail, buttons) {
    var cli = sim.cli, state = cli.world;
    ctx.fillStyle = "#1e272e"; ctx.fillRect(0, 0, W, AH);
    ctx.strokeStyle = "#2a3642"; ctx.lineWidth = 1;
    for (var gx = 0; gx <= L.ARENA_W; gx += 100) { ctx.beginPath(); ctx.moveTo(gx * SC, 0); ctx.lineTo(gx * SC, AH); ctx.stroke(); }
    for (var gy = 0; gy <= L.ARENA_H; gy += 100) { ctx.beginPath(); ctx.moveTo(0, gy * SC); ctx.lineTo(W, gy * SC); ctx.stroke(); }
    if (state) {
      for (var oid in state.orbs) {
        var o = state.orbs[oid];
        ctx.fillStyle = GOLD; ctx.beginPath(); ctx.arc(o.x * SC, o.y * SC, L.ORB_R * SC * 1.2, 0, 7); ctx.fill();
        ctx.strokeStyle = "#fff"; ctx.lineWidth = 1; ctx.stroke();
      }
      var players = isSprint ? interpolated(cli, now) : state.players;
      for (var pid in players) {
        var p = players[pid]; if (+pid === 1) continue;
        ctx.fillStyle = +pid === 2 ? RED : PURPLE; ctx.beginPath(); ctx.arc(p.x * SC, p.y * SC, (L.PLAYER_R + (p.dashing ? 3 : 0)) * SC, 0, 7); ctx.fill();
        ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.5; ctx.stroke();
        ctx.fillStyle = "#eceff1"; ctx.font = "11px Inter, system-ui, sans-serif"; ctx.textAlign = "center"; ctx.fillText(p.name + " " + p.score, p.x * SC, p.y * SC - 14);
      }
      // server ghost of the local player (SPRINT: last confirmed position)
      if (isSprint && state.players[1]) {
        var g = state.players[1];
        ctx.strokeStyle = "#95a5a6"; ctx.lineWidth = 2; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.arc(g.x * SC, g.y * SC, L.PLAYER_R * SC, 0, 7); ctx.stroke(); ctx.setLineDash([]);
        ctx.fillStyle = "#95a5a6"; ctx.font = "10px Inter, system-ui, sans-serif"; ctx.textAlign = "center"; ctx.fillText("server", g.x * SC, g.y * SC + 22);
      }
    }
    // local player + trail
    var me = cli.me;
    trail.push([me.x, me.y]); if (trail.length > 40) trail.shift();
    for (var t = 0; t < trail.length; t++) {
      ctx.fillStyle = "rgba(26,188,156," + (0.05 + 0.35 * t / trail.length) + ")"; ctx.beginPath(); ctx.arc(trail[t][0] * SC, trail[t][1] * SC, 3, 0, 7); ctx.fill();
    }
    ctx.fillStyle = TEAL; ctx.beginPath(); ctx.arc(me.x * SC, me.y * SC, (L.PLAYER_R + (me.dashTicks > 0 ? 3 : 0)) * SC, 0, 7); ctx.fill();
    ctx.strokeStyle = "#fff"; ctx.lineWidth = 2.5; ctx.stroke();
    ctx.fillStyle = "#fff"; ctx.font = "600 11px Inter, system-ui, sans-serif"; ctx.textAlign = "center"; ctx.fillText("You " + me.score, me.x * SC, me.y * SC - 14);
    // key indicator
    var kx = W - 62, ky = 14, cells = [[BTN.UP, kx + 17, ky], [BTN.LEFT, kx, ky + 17], [BTN.DOWN, kx + 17, ky + 17], [BTN.RIGHT, kx + 34, ky + 17]];
    for (var c = 0; c < cells.length; c++) { ctx.fillStyle = (buttons & cells[c][0]) ? TEAL : "rgba(255,255,255,.12)"; ctx.fillRect(cells[c][1], cells[c][2], 15, 15); }
    ctx.fillStyle = (buttons & BTN.DASH) ? AMBER : "rgba(255,255,255,.12)"; ctx.fillRect(kx, ky + 36, 49, 11);
    ctx.fillStyle = "#eceff1"; ctx.font = "9px Inter, system-ui, sans-serif"; ctx.textAlign = "center"; ctx.fillText("DASH", kx + 24, ky + 45);
    ctx.textAlign = "left"; ctx.font = "600 12px Inter, system-ui, sans-serif";
    ctx.fillStyle = isSprint ? TEAL : RED; ctx.fillText(isSprint ? "own move shown at 0 ms (prediction) · others interpolated 66 ms back" : "own move shown only when the server's state arrives", 8, AH - 8);
  }
  function drawWire(ctx, sim, now, isSprint) {
    ctx.fillStyle = "#151c22"; ctx.fillRect(0, AH, W, H - AH);
    var x0 = 60, x1 = W - 60, yUp = AH + 44, yDn = AH + 100;
    ctx.strokeStyle = "#34495e"; ctx.lineWidth = 2;
    [yUp, yDn].forEach(function (y) { ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke(); });
    ctx.fillStyle = "#95a5a6"; ctx.font = "10px Inter, system-ui, sans-serif"; ctx.textAlign = "center";
    ctx.fillText("player", x0, AH + 16); ctx.fillText("server", x1, AH + 16);
    ctx.textAlign = "left"; ctx.fillText(isSprint ? "INPUT 60/s: last K inputs + ack bitfield" : "INPUT 60/s: JSON line over TCP", x0 + 6, yUp - 10);
    ctx.fillText(isSprint ? "SNAPSHOT 30/s: delta vs acked baseline" : "STATE 30/s: full world as JSON, in order", x0 + 6, yDn - 10);
    ctx.fillStyle = "#eceff1"; ctx.textAlign = "center"; ctx.font = "600 11px Inter, system-ui, sans-serif";
    ctx.beginPath(); ctx.arc(x0, yUp, 6, 0, 7); ctx.arc(x0, yDn, 6, 0, 7); ctx.fillStyle = TEAL; ctx.fill();
    ctx.beginPath(); ctx.arc(x1, yUp, 6, 0, 7); ctx.arc(x1, yDn, 6, 0, 7); ctx.fillStyle = NAVY; ctx.fill();
    for (var i = 0; i < sim.inFlight.length; i++) {
      var f = sim.inFlight[i], up = f.dir === "up", y = up ? yUp : yDn, from = up ? x0 : x1, to = up ? x1 : x0;
      var col = up ? (isSprint ? TEAL : RED) : (isSprint ? PURPLE : NAVY);
      if (f.lost) {
        var lostX = from + (to - from) * f.lostAt, tl = f.t0 + (f.retxAt ? f.ow : (f.t1 - f.t0)) * f.lostAt;
        if (now >= tl && now - tl < 900) {
          var a = 1 - (now - tl) / 900;
          ctx.strokeStyle = "rgba(231,76,60," + a + ")"; ctx.lineWidth = 2.5;
          ctx.beginPath(); ctx.moveTo(lostX - 6, y - 6); ctx.lineTo(lostX + 6, y + 6); ctx.moveTo(lostX + 6, y - 6); ctx.lineTo(lostX - 6, y + 6); ctx.stroke();
          ctx.fillStyle = "rgba(231,76,60," + a + ")"; ctx.font = "9px Inter, system-ui, sans-serif"; ctx.textAlign = "center"; ctx.fillText("lost", lostX, y - 12);
        } else if (now < tl) {
          var p0 = (now - f.t0) / ((f.retxAt ? f.ow : (f.t1 - f.t0)) || 1);
          dot(ctx, from + (to - from) * p0, y, col, up && isSprint ? "K=" + f.pkt.K : "");
        }
        if (f.retxAt && now >= f.retxAt) {                              // TCP retransmission of the lost segment
          var pr = Math.min(1, (now - f.retxAt) / (f.t1 - f.retxAt || 1));
          if (!f.delivered || now - f.tEnd < 120) dot(ctx, from + (to - from) * pr, y, AMBER, "retransmit");
        }
        if (isSprint && up && !f.delivered) { /* the next packet repairs it: nothing to retransmit */ }
      } else if (!f.delivered) {
        var p = Math.min(1, (now - f.t0) / (f.t1 - f.t0 || 1));
        var label = up ? (isSprint ? "K=" + f.pkt.K : "") : (isSprint ? (f.pkt.full ? "FULL" : "Δ" + f.pkt.bytes + "B") : f.pkt.bytes + "B");
        dot(ctx, from + (to - from) * p, y, col, label);
      } else if (now - f.tEnd < 200) {
        ctx.fillStyle = "rgba(255,255,255," + (1 - (now - f.tEnd) / 200) * 0.8 + ")"; ctx.beginPath(); ctx.arc(to, y, 9 - 6 * (now - f.tEnd) / 200, 0, 7); ctx.fill();
      }
    }
    if (!isSprint) { var st = sim.stream, q = Math.max(0, st.up.lastDeliver - now), q2 = Math.max(0, st.down.lastDeliver - now);
      if (q > 60 || q2 > 60) { ctx.fillStyle = RED; ctx.font = "600 11px Inter, system-ui, sans-serif"; ctx.textAlign = "right"; ctx.fillText("head-of-line stall: " + Math.round(Math.max(q, q2)) + " ms queued", W - 8, H - 8); } }
    else { ctx.fillStyle = TEAL; ctx.font = "600 11px Inter, system-ui, sans-serif"; ctx.textAlign = "right"; ctx.fillText("K = " + sim.cli.K + "   loss est " + (sim.cliCh.lossEst * 100).toFixed(1) + " %   burst " + sim.cliCh.longestRun(), W - 8, H - 8); }
  }
  function dot(ctx, x, y, col, label) {
    ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, 5.5, 0, 7); ctx.fill();
    if (label) { ctx.fillStyle = "#dfe6ec"; ctx.font = "9px JetBrains Mono, monospace"; ctx.textAlign = "center"; ctx.fillText(label, x, y + 15); }
  }

  /* ---------------------------------------------------------- HUD, charts, log */
  function hud(el, s, sim, isSprint) {
    var rows = [["felt lag (own move)", s.visualMean.toFixed(0) + " ms", isSprint ? "good" : "bad"], ["input delivery p99", s.inputP99.toFixed(0) + " ms", ""],
                ["inputs lost for good", s.lostPct.toFixed(2) + " %", s.lostPct > 0.5 ? "bad" : "good"], ["state freshness (mean)", s.stateMean.toFixed(0) + " ms", ""],
                ["bandwidth ↑ / ↓", s.upKbps.toFixed(0) + " / " + s.downKbps.toFixed(0) + " kbit/s", ""]];
    if (isSprint) rows.push(["K · loss est · longest burst", sim.cli.K + " · " + (sim.cliCh.lossEst * 100).toFixed(1) + " % · " + sim.cliCh.longestRun(), "good"],
                            ["RTT est · correction · undecodable", sim.cliCh.rtt().toFixed(0) + " ms · " + s.correction.toFixed(1) + " u · " + s.undecodable, ""]);
    else rows.push(["RTT (measured by client)", sim.cli.rtt.toFixed(0) + " ms", ""], ["queued behind a lost segment", Math.max(0, Math.round(sim.stream.down.lastDeliver - lab.now)) + " ms", ""]);
    el.innerHTML = rows.map(function (r) { return "<div><small>" + r[0] + "</small><b class='" + r[2] + "'>" + r[1] + "</b></div>"; }).join("");
  }
  function chart(cv, series, cols, ymax, labels, right) {
    var ctx = cv.getContext("2d"), w = cv.width, h = cv.height, L0 = 38, R0 = right ? 38 : 12, T0 = 22, B0 = 22;
    ctx.fillStyle = css("--bg3"); ctx.fillRect(0, 0, w, h);
    if (!series.length) return;
    var n = 160, data = series.slice(-n), tmin = data[0][0], tmax = Math.max(data[data.length - 1][0], tmin + 10000);
    ctx.strokeStyle = css("--line"); ctx.lineWidth = 1; ctx.fillStyle = css("--fg2"); ctx.font = "10px Inter, system-ui, sans-serif"; ctx.textAlign = "right";
    for (var g = 0; g <= 4; g++) { var y = T0 + (h - T0 - B0) * (1 - g / 4); ctx.beginPath(); ctx.moveTo(L0, y); ctx.lineTo(w - R0, y); ctx.stroke(); ctx.fillText(Math.round(ymax[0] * g / 4), L0 - 4, y + 3); if (right) { ctx.textAlign = "left"; ctx.fillText(Math.round(ymax[1] * g / 4), w - R0 + 4, y + 3); ctx.textAlign = "right"; } }
    cols.forEach(function (c, i) {
      var idx = c[0], color = c[1], ym = right && c[2] ? ymax[1] : ymax[0];
      ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.beginPath();
      for (var k = 0; k < data.length; k++) {
        var x = L0 + (data[k][0] - tmin) / (tmax - tmin) * (w - L0 - R0), yv = T0 + (h - T0 - B0) * (1 - Math.min(1, data[k][idx] / ym));
        if (k === 0) ctx.moveTo(x, yv); else ctx.lineTo(x, yv);
      }
      ctx.stroke();
      ctx.fillStyle = color; ctx.textAlign = "left"; ctx.font = "600 10px Inter, system-ui, sans-serif"; ctx.fillText(labels[i], L0 + 6 + i * 150, 12);
    });
  }
  function log(sim) {
    var out = [], items = sim.log.slice(-14).reverse();
    for (var i = 0; i < items.length; i++) {
      var l = items[i], p = l.pkt, s;
      if (l.dir === "up") s = "<span class='up'>↑ INPUT</span> seq " + p.seq + " ack " + p.ack + " bits " + ("00000000" + (p.ackBits >>> 0).toString(16)).slice(-8) + " K=" + p.K + " [" + p.buttons.map(function (b) { return ("00000" + b.toString(2)).slice(-5); }).join(" ") + "] " + p.bytes + " B";
      else s = "<span class='dn'>↓ SNAPSHOT</span> seq " + p.seq + " tick " + p.tick + " lp " + p.lastProcessed + (p.full ? " <b>FULL</b>" : " Δ vs tick " + p.baseline + " · " + p.changed + " players, " + p.orbsChanged + " orbs") + (p.events.length ? " · " + p.events.length + " event" : "") + " " + p.bytes + " B";
      if (l.lost) s += " <span class='lost'>✕ lost</span>";
      out.push("<div>" + (l.t / 1000).toFixed(2) + "s  " + s + "</div>");
    }
    $("#labLog").innerHTML = out.join("");
    var ev = sim.cli.events.slice().reverse().map(function (e) { var who = e.player === 1 ? "You" : (e.player === 2 ? "Bot A" : "Bot B"); return "<li>" + who + " collected orb " + e.orb + " → score " + e.score + " <span class='small'>(tick " + e.tick + ", delivered reliably, in order, once)</span></li>"; });
    $("#labEvents").innerHTML = ev.join("") || "<li class='small'>no pick-ups yet</li>";
  }

  /* ---------------------------------------------------------- main loop */
  var io = new IntersectionObserver(function (es) { es.forEach(function (e) { visible = e.isIntersecting; if (visible) lastFrame = null; }); }, { threshold: 0.05 });
  io.observe($("#lab"));
  var frames = 0;
  function frame(ts) {
    requestAnimationFrame(frame);
    if (!visible) return;
    if (lastFrame === null) lastFrame = ts;
    var dt = Math.min(60, ts - lastFrame); lastFrame = ts;
    if (running) lab.advance(dt * speed, buttonsFn);
    var now = lab.now, b = buttonsFn(now / 1000);
    drawArena(ctxT, lab.tcp, now, false, trailT, b); drawWire(ctxT, lab.tcp, now, false);
    drawArena(ctxS, lab.sprint, now, true, trailS, b); drawWire(ctxS, lab.sprint, now, true);
    if (frames++ % 6 === 0) {
      var st = lab.stats();
      hud($("#hudTcp"), st.tcp, lab.tcp, false); hud($("#hudSprint"), st.sprint, lab.sprint, true);
      var m1 = 200; for (var q = 0; q < lab.series.length; q++) m1 = Math.max(m1, lab.series[q][1] * 1.15, lab.series[q][7] * 1.15);
      chart($("#labChart1"), lab.series, [[1, RED], [2, TEAL], [7, "rgba(231,76,60,.45)"], [8, "rgba(26,188,156,.45)"]], [m1, 0], ["TCP felt lag", "SPRINT felt lag", "TCP input p99", "SPRINT input p99"]);
      chart($("#labChart2"), lab.series, [[3, TEAL, true], [4, "#95a5a6"], [6, AMBER]], [30, 12], ["K (right axis)", "loss estimate %", "SPRINT inputs lost %"], true);
      log(lab.sprint);
      $("#labClock").textContent = (now / 1000).toFixed(1) + " s simulated · " + (speed === 1 ? "real time" : "slow motion ×" + speed);
    }
  }
  requestAnimationFrame(frame);
})();
