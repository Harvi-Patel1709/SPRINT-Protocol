/* SPRINT live lab — simulation core (no DOM). A faithful JavaScript port of the
   protocol mechanics in sprint/*.py and the TCP+JSON baseline, driven tick by
   tick so the page can animate every packet, ack, loss, retransmission,
   prediction and reconciliation as it happens. */
(function (root) {
  "use strict";

  /* ------------------------------------------------------------ constants */
  var TICK_MS = 1000 / 60, SNAP_EVERY = 2, ARENA_W = 1000, ARENA_H = 600;
  var SPEED = 5, DASH_SPEED = 14, DASH_TICKS = 10, DASH_COOLDOWN = 60, PLAYER_R = 14, ORB_R = 10, N_ORBS = 6;
  var BTN = { UP: 1, DOWN: 2, LEFT: 4, RIGHT: 8, DASH: 16 };
  var UDP_OVERHEAD = 28, TCP_OVERHEAD = 40, HEADER = 12, ACK_WINDOW = 33;
  var K_MIN = 2, K_MAX = 12, K_START = 4, MIN_SAMPLES = 50, RATE_TARGET = 1e-4, BURST_TARGET = 1e-2;

  function mulberry32(a) {
    return function () {
      a |= 0; a = a + 0x6D2B79F5 | 0;
      var t = Math.imul(a ^ a >>> 15, 1 | a);
      t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
      return ((t ^ t >>> 14) >>> 0) / 4294967296;
    };
  }
  function clamp(v, lo, hi) { return v < lo ? lo : v > hi ? hi : v; }
  function pct(arr, p) {
    if (!arr.length) return 0;
    var s = arr.slice().sort(function (a, b) { return a - b; });
    return s[Math.min(s.length - 1, Math.floor(p * (s.length - 1)))];
  }
  function mean(arr) { if (!arr.length) return 0; var t = 0; for (var i = 0; i < arr.length; i++) t += arr[i]; return t / arr.length; }

  /* ------------------------------------------------------------ redundancy rule (sprint/client.py) */
  function chooseK(lossEst, samples, longestRun, meanRun) {
    var kBurst = longestRun ? longestRun + 1 : 0;
    if (meanRun > 1.05) {
      var q = (meanRun - 1) / meanRun;
      kBurst = Math.max(kBurst, Math.ceil(Math.log(BURST_TARGET) / Math.log(q)));
    }
    kBurst = Math.min(K_MAX, kBurst);
    if (samples < MIN_SAMPLES) return Math.max(K_START, kBurst);
    var p = Math.max(lossEst, 1e-3);
    var kRate = p >= 1 ? K_MAX : Math.ceil(Math.log(RATE_TARGET) / Math.log(p));
    return Math.max(K_MIN, Math.min(K_MAX, Math.max(kRate, kBurst)));
  }

  /* ------------------------------------------------------------ network emulator (sprint/netem.py) */
  function NetEm(delay, jitter, loss, burstLen, seed) {
    this.delay = delay; this.jitter = jitter; this.loss = loss; this.burstLen = burstLen || 0;
    this.rng = mulberry32(seed); this.bad = false;
  }
  NetEm.prototype.oneWay = function () { return Math.max(1, this.delay + (this.rng() * 2 - 1) * this.jitter); };
  NetEm.prototype.drop = function () {
    if (this.loss <= 0) return false;
    if (this.burstLen <= 1) return this.rng() < this.loss;
    var pgb = this.loss < 1 ? this.loss / (this.burstLen * (1 - this.loss)) : 1, pbg = 1 / this.burstLen;   // Gilbert-Elliott
    if (this.bad) { if (this.rng() < pbg) this.bad = false; } else if (this.rng() < pgb) this.bad = true;
    return this.bad;
  };

  /* ------------------------------------------------------------ game rules (sprint/game.py) */
  function applyInput(p, b) {
    var sp = SPEED;
    if (p.dashTicks > 0) { sp = DASH_SPEED; p.dashTicks--; }
    else if ((b & BTN.DASH) && p.dashCooldown === 0) { p.dashTicks = DASH_TICKS - 1; p.dashCooldown = DASH_COOLDOWN; sp = DASH_SPEED; }
    if (p.dashCooldown > 0 && p.dashTicks === 0) p.dashCooldown--;
    var dx = 0, dy = 0;
    if (b & BTN.UP) dy -= 1; if (b & BTN.DOWN) dy += 1; if (b & BTN.LEFT) dx -= 1; if (b & BTN.RIGHT) dx += 1;
    p.x = clamp(p.x + dx * sp, PLAYER_R, ARENA_W - PLAYER_R);
    p.y = clamp(p.y + dy * sp, PLAYER_R, ARENA_H - PLAYER_R);
  }
  function World(seed) {
    this.rng = mulberry32(seed); this.tick = 0; this.players = {}; this.orbs = {}; this.events = [];
    for (var i = 1; i <= N_ORBS; i++) this.orbs[i] = { id: i, x: 0, y: 0 }, this.respawn(i);
  }
  World.prototype.respawn = function (id) { this.orbs[id].x = 40 + Math.floor(this.rng() * (ARENA_W - 80)); this.orbs[id].y = 40 + Math.floor(this.rng() * (ARENA_H - 80)); };
  World.prototype.addPlayer = function (id, name, bot) { this.players[id] = { id: id, name: name, bot: !!bot, x: 100 + (id * 120) % (ARENA_W - 200), y: 100 + (id * 90) % (ARENA_H - 200), score: 0, dashTicks: 0, dashCooldown: 0, tgt: null }; return this.players[id]; };
  World.prototype.botButtons = function (p) {
    var best = null, bd = 1e9;
    for (var id in this.orbs) { var o = this.orbs[id], d = Math.abs(o.x - p.x) + Math.abs(o.y - p.y); if (d < bd) { bd = d; best = o; } }
    if (!best) return 0;
    var b = 0;
    if (best.x > p.x + 4) b |= BTN.RIGHT; else if (best.x < p.x - 4) b |= BTN.LEFT;
    if (best.y > p.y + 4) b |= BTN.DOWN; else if (best.y < p.y - 4) b |= BTN.UP;
    if (bd > 250 && p.dashCooldown === 0) b |= BTN.DASH;
    return b;
  };
  World.prototype.step = function () {
    this.tick++;
    for (var pid in this.players) {
      var p = this.players[pid];
      if (p.bot) applyInput(p, this.botButtons(p));
      for (var oid in this.orbs) {
        var o = this.orbs[oid];
        if (Math.abs(o.x - p.x) <= PLAYER_R + ORB_R && Math.abs(o.y - p.y) <= PLAYER_R + ORB_R) {
          p.score++; this.respawn(oid); this.events.push({ type: "ORB_COLLECTED", player: p.id, orb: +oid, score: p.score, tick: this.tick });
        }
      }
    }
  };
  World.prototype.freeze = function () {
    var s = { tick: this.tick, players: {}, orbs: {} };
    for (var pid in this.players) { var p = this.players[pid]; s.players[pid] = { id: p.id, name: p.name, x: p.x, y: p.y, score: p.score, dashing: p.dashTicks > 0 }; }
    for (var oid in this.orbs) s.orbs[oid] = { id: +oid, x: this.orbs[oid].x, y: this.orbs[oid].y };
    return s;
  };

  /* ------------------------------------------------------------ Channel: piggybacked acks, RTT, loss & bursts (sprint/reliability.py) */
  function Channel() {
    this.seq = 0; this.remoteSeq = -1; this.recvBits = 0; this.sent = {}; this.sentOrder = [];
    this.outcomes = []; this.lossEst = 0; this.runs = []; this.lastLost = null; this.curRun = 0;
    this.srtt = null; this.rttvar = 0; this.packetsLost = 0; this.packetsAcked = 0; this.duplicates = 0;
  }
  Channel.prototype.makeHeader = function (now) {
    var h = { seq: this.seq++, ack: this.remoteSeq, ackBits: this.recvBits >>> 0 };
    this.sent[h.seq] = now; this.sentOrder.push(h.seq);
    while (this.sentOrder.length > 256) delete this.sent[this.sentOrder.shift()];
    return h;
  };
  Channel.prototype.onReceive = function (h, now) {
    if (h.seq > this.remoteSeq) {
      var s = h.seq - this.remoteSeq;
      this.recvBits = s >= 32 ? 0 : (((this.recvBits << s) | (1 << (s - 1))) >>> 0);
      if (this.remoteSeq < 0) this.recvBits = 0;
      this.remoteSeq = h.seq;
    } else {
      var d = this.remoteSeq - h.seq;
      if (d === 0 || d > 32) { this.duplicates++; return false; }
      var bit = (1 << (d - 1)) >>> 0;
      if ((this.recvBits & bit) !== 0) { this.duplicates++; return false; }
      this.recvBits = (this.recvBits | bit) >>> 0;
    }
    if (h.ack >= 0) {
      var newest = null;
      var ackedSeqs = [h.ack];
      for (var i = 0; i < 32; i++) if ((h.ackBits >>> i) & 1) ackedSeqs.push(h.ack - 1 - i);
      for (var k = 0; k < ackedSeqs.length; k++) {
        var a = ackedSeqs[k];
        if (this.sent[a] !== undefined) {
          if (newest === null || a > newest) newest = a;
          this.outcomes.push(1); this.packetsAcked++;
          delete this.sent[a];
        }
      }
      if (newest !== null) {
        var sample = now - this._ackT(newest);
        if (this.srtt === null) { this.srtt = sample; this.rttvar = sample / 2; }
        else { this.rttvar = 0.75 * this.rttvar + 0.25 * Math.abs(this.srtt - sample); this.srtt = 0.875 * this.srtt + 0.125 * sample; }
      }
      // packets that fell out of the peer's ack window unacknowledged are lost
      var keep = [];
      for (var j = 0; j < this.sentOrder.length; j++) {
        var sq = this.sentOrder[j];
        if (this.sent[sq] === undefined) continue;
        if (h.ack - sq >= ACK_WINDOW) {
          delete this.sent[sq]; this.outcomes.push(0); this.packetsLost++;
          if (this.lastLost !== null && sq === this.lastLost + 1) this.curRun++; else this.curRun = 1;
          this.lastLost = sq; this.runs.push(this.curRun); if (this.runs.length > 40) this.runs.shift();
        } else keep.push(sq);
      }
      this.sentOrder = keep;
      while (this.outcomes.length > 100) this.outcomes.shift();
      var lost = 0; for (var q = 0; q < this.outcomes.length; q++) if (!this.outcomes[q]) lost++;
      this.lossEst = this.outcomes.length ? lost / this.outcomes.length : 0;
    }
    return true;
  };
  Channel.prototype._ackT = function (seq) { return this._times && this._times[seq] !== undefined ? this._times[seq] : 0; };
  // keep a parallel send-time table that survives the delete above
  var _mk = Channel.prototype.makeHeader;
  Channel.prototype.makeHeader = function (now) { var h = _mk.call(this, now); this._times = this._times || {}; this._times[h.seq] = now; if (h.seq > 300) delete this._times[h.seq - 300]; return h; };
  Channel.prototype.longestRun = function () { var m = 0; for (var i = 0; i < this.runs.length; i++) if (this.runs[i] > m) m = this.runs[i]; return m; };
  Channel.prototype.meanRun = function () { return this.runs.length ? mean(this.runs) : 1; };
  Channel.prototype.rtt = function () { return this.srtt === null ? 0 : this.srtt; };

  /* ------------------------------------------------------------ metrics */
  function Metrics() { this.reset(); }
  Metrics.prototype.reset = function () {
    this.inputs = {}; this.order = []; this.stateLat = []; this.bytesUp = []; this.bytesDown = []; this.corrections = []; this.undecodable = 0; this.snapshots = 0;
  };
  Metrics.prototype.gen = function (seq, t) { this.inputs[seq] = { t: t, d: null, v: null }; this.order.push(seq); while (this.order.length > 1200) delete this.inputs[this.order.shift()]; };
  Metrics.prototype.delivered = function (seq, t) { var r = this.inputs[seq]; if (r && r.d === null) r.d = t; };
  Metrics.prototype.visible = function (seq, t) { var r = this.inputs[seq]; if (r && r.v === null) r.v = t; };
  Metrics.prototype.window = function (now, span) {
    var del = [], vis = [], gen = 0, lost = 0;
    for (var i = 0; i < this.order.length; i++) {
      var r = this.inputs[this.order[i]];
      if (!r || r.t < now - span || r.t > now - 400) continue;      // ignore inputs still in flight
      gen++;
      if (r.d !== null) del.push(r.d - r.t); else lost++;
      if (r.v !== null) vis.push(r.v - r.t);
    }
    var up = 0, down = 0, cut = now - 2000;
    for (var a = this.bytesUp.length - 1; a >= 0 && this.bytesUp[a][0] > cut; a--) up += this.bytesUp[a][1];
    for (var b = this.bytesDown.length - 1; b >= 0 && this.bytesDown[b][0] > cut; b--) down += this.bytesDown[b][1];
    var sl = this.stateLat.filter(function (x) { return x[0] > now - span; }).map(function (x) { return x[1]; });
    return { inputMean: mean(del), inputP99: pct(del, 0.99), visualMean: mean(vis), lostPct: gen ? 100 * lost / gen : 0, gen: gen,
             stateMean: mean(sl), stateP99: pct(sl, 0.99), upKbps: up * 8 / 2000, downKbps: down * 8 / 2000,
             correction: this.corrections.length ? this.corrections[this.corrections.length - 1] : 0, undecodable: this.undecodable, snapshots: this.snapshots };
  };

  /* ------------------------------------------------------------ SPRINT */
  function SprintSim(net, seed) {
    this.name = "SPRINT"; this.net = net; this.m = new Metrics();
    this.world = new World(seed); this.world.addPlayer(1, "You"); this.world.addPlayer(2, "Bot A", true); this.world.addPlayer(3, "Bot B", true);
    this.srvCh = new Channel(); this.cliCh = new Channel();
    this.history = {};                   // server: tick -> frozen world
    this.clientAcked = {};               // server: snapshot seq -> tick (to find the client's acked baseline)
    this.lastProcessed = -1;             // server: newest input seq applied
    this.pendingEvents = [];             // server: reliable events awaiting ack {id, ev, sentIn:[seqs]}
    this.eventId = 0;
    this.cli = { seq: 0, inputs: [], K: K_START, me: { x: this.world.players[1].x, y: this.world.players[1].y, score: 0, dashTicks: 0, dashCooldown: 0 },
                 snapshots: [], lastProcessed: -1, world: null, events: [], deliveredEvents: {}, nextEvent: 0 };
    this.inFlight = []; this.log = []; this.tick = 0;
  }
  SprintSim.prototype.send = function (dir, pkt, now) {
    var ow = this.net[dir].oneWay(), lost = this.net[dir].drop();
    pkt.t0 = now;
    var f = { dir: dir, pkt: pkt, t0: now, t1: now + ow, lost: lost, lostAt: 0.35 + this.net[dir].rng() * 0.4, delivered: false };
    this.inFlight.push(f);
    var bytes = pkt.bytes + UDP_OVERHEAD;
    (dir === "up" ? this.m.bytesUp : this.m.bytesDown).push([now, bytes]);
    if (this.log.length > 60) this.log.shift();
    this.log.push({ t: now, dir: dir, pkt: pkt, lost: lost });
  };
  SprintSim.prototype.clientTick = function (now, buttons) {
    var c = this.cli, ch = this.cliCh;
    // 1. predict
    c.inputs.push({ seq: c.seq, b: buttons, t: now });
    while (c.inputs.length > 120) c.inputs.shift();
    applyInput(c.me, buttons);
    this.m.gen(c.seq, now); this.m.visible(c.seq, now);           // own move is visible immediately
    c.seq++;
    // 2. choose K and send INPUT with the last K inputs
    c.K = chooseK(ch.lossEst, ch.outcomes.length, ch.longestRun(), ch.meanRun());
    var K = Math.min(c.K, c.inputs.length), block = c.inputs.slice(c.inputs.length - K);
    var h = ch.makeHeader(now);
    this.send("up", { type: "INPUT", seq: h.seq, ack: h.ack, ackBits: h.ackBits, tick: this.tick, K: K, first: block[0].seq,
                      buttons: block.map(function (i) { return i.b; }), bytes: HEADER + 3 + K }, now);
  };
  SprintSim.prototype.serverTick = function (now) {
    var w = this.world; w.step();
    this.history[w.tick] = w.freeze(); delete this.history[w.tick - 256];
    for (var i = 0; i < w.events.length; i++) this.pendingEvents.push({ id: this.eventId++, ev: w.events[i], acked: false, sentIn: [] });
    w.events = [];
    if (w.tick % SNAP_EVERY === 0) {
      // delta against the newest snapshot the client has ACKED (and therefore decoded)
      var baseTick = -1, baseSeq = -1;
      for (var s in this.clientAcked) if (+s > baseSeq && this.history[this.clientAcked[s]]) { baseSeq = +s; baseTick = this.clientAcked[s]; }
      var cur = this.history[w.tick], base = baseTick >= 0 ? this.history[baseTick] : null, bytes = HEADER + 4 + 3, changed = [];
      for (var pid in cur.players) {
        var p = cur.players[pid], q = base ? base.players[pid] : null, mask = 0;
        if (!q || q.x !== p.x) mask |= 1; if (!q || q.y !== p.y) mask |= 2; if (!q || q.score !== p.score) mask |= 4; if (!q || q.dashing !== p.dashing) mask |= 8;
        if (mask) { changed.push(pid); bytes += 2 + ((mask & 1) ? 2 : 0) + ((mask & 2) ? 2 : 0) + ((mask & 4) ? 2 : 0) + ((mask & 8) ? 1 : 0); }
      }
      var orbsChanged = 0;
      for (var oid in cur.orbs) { var o = cur.orbs[oid], ob = base ? base.orbs[oid] : null; if (!ob || ob.x !== o.x || ob.y !== o.y) { orbsChanged++; bytes += 5; } }
      var h = this.srvCh.makeHeader(now), evs = [];
      this._snapTick = this._snapTick || {}; this._snapTick[h.seq] = w.tick; delete this._snapTick[h.seq - 200];
      for (var e = 0; e < this.pendingEvents.length && evs.length < 16; e++) if (!this.pendingEvents[e].acked) { evs.push(this.pendingEvents[e]); this.pendingEvents[e].sentIn.push(h.seq); bytes += 7; }
      this.send("down", { type: "SNAPSHOT", seq: h.seq, ack: h.ack, ackBits: h.ackBits, tick: w.tick, lastProcessed: this.lastProcessed, baseline: baseTick,
                          full: !base, changed: changed.length, orbsChanged: orbsChanged, state: cur, events: evs.map(function (x) { return { id: x.id, ev: x.ev }; }), bytes: bytes }, now);
    }
  };
  SprintSim.prototype.serverReceive = function (pkt, now) {
    var ch = this.srvCh;
    if (!ch.onReceive(pkt, now)) return;
    // which snapshots did the client just ack? remember their ticks as candidate baselines; retire acked reliable events
    var acked = [pkt.ack]; for (var i = 0; i < 32; i++) if ((pkt.ackBits >>> i) & 1) acked.push(pkt.ack - 1 - i);
    for (var k = 0; k < acked.length; k++) {
      var a = acked[k];
      if (this._snapTick && this._snapTick[a] !== undefined) this.clientAcked[a] = this._snapTick[a];
      for (var e = 0; e < this.pendingEvents.length; e++) if (this.pendingEvents[e].sentIn.indexOf(a) >= 0) this.pendingEvents[e].acked = true;
    }
    for (var s in this.clientAcked) if (+s < pkt.ack - 64) delete this.clientAcked[s];
    this.pendingEvents = this.pendingEvents.filter(function (x) { return !x.acked; });
    // apply every unseen input in order (duplicates are free)
    for (var j = 0; j < pkt.K; j++) {
      var seq = pkt.first + j;
      if (seq > this.lastProcessed) { applyInput(this.world.players[1], pkt.buttons[j]); this.lastProcessed = seq; this.m.delivered(seq, now); }
    }
  };
  SprintSim.prototype.clientReceive = function (pkt, now) {
    var c = this.cli, ch = this.cliCh;
    // can we decode it? (baseline must be a snapshot we hold) — only then acknowledge it
    if (!pkt.full && !c.snapshots.some(function (s) { return s.tick === pkt.baseline; })) { this.m.undecodable++; return; }
    if (!ch.onReceive(pkt, now)) return;
    this.m.snapshots++;
    this.m.stateLat.push([now, now - pkt.t0]); if (this.m.stateLat.length > 600) this.m.stateLat.shift();
    c.world = pkt.state; c.snapshots.push({ tick: pkt.tick, t: now, state: pkt.state }); while (c.snapshots.length > 40) c.snapshots.shift();
    // reliable events: deliver in order exactly once
    for (var e = 0; e < pkt.events.length; e++) { var ev = pkt.events[e]; if (!c.deliveredEvents[ev.id]) { c.deliveredEvents[ev.id] = true; c.events.push(ev.ev); if (c.events.length > 8) c.events.shift(); } }
    // reconcile: restart from the server's authoritative position at lastProcessed, replay newer inputs
    var sp = pkt.state.players[1];
    if (pkt.lastProcessed >= 0) {
      var re = { x: sp.x, y: sp.y, score: sp.score, dashTicks: c.me.dashTicks, dashCooldown: c.me.dashCooldown };
      for (var i = 0; i < c.inputs.length; i++) if (c.inputs[i].seq > pkt.lastProcessed) applyInput(re, c.inputs[i].b);
      var corr = Math.abs(re.x - c.me.x) + Math.abs(re.y - c.me.y);
      this.m.corrections.push(corr); if (this.m.corrections.length > 200) this.m.corrections.shift();
      c.me.x = re.x; c.me.y = re.y; c.me.score = sp.score;
      c.lastProcessed = pkt.lastProcessed;
    }
  };
  SprintSim.prototype.step = function (now, buttons) {
    this.tick++;
    // deliver arrivals
    var still = [];
    for (var i = 0; i < this.inFlight.length; i++) {
      var f = this.inFlight[i];
      if (f.t1 <= now && !f.delivered) {
        if (!f.lost) { if (f.dir === "up") this.serverReceive(f.pkt, now); else this.clientReceive(f.pkt, now); }
        f.delivered = true; f.tEnd = now;
      }
      if (!f.delivered || now - f.tEnd < 300) still.push(f);
    }
    this.inFlight = still;
    this.clientTick(now, buttons);
    this.serverTick(now);
  };

  /* ------------------------------------------------------------ TCP + JSON baseline */
  function TcpSim(net, seed) {
    this.name = "TCP baseline"; this.net = net; this.m = new Metrics();
    this.world = new World(seed); this.world.addPlayer(1, "You"); this.world.addPlayer(2, "Bot A", true); this.world.addPlayer(3, "Bot B", true);
    this.cli = { seq: 0, me: { x: this.world.players[1].x, y: this.world.players[1].y, score: 0 }, world: null, lastProcessed: -1, rtt: 0 };
    this.lastProcessed = -1; this.inFlight = []; this.log = []; this.tick = 0;
    this.stream = { up: { lastDeliver: 0 }, down: { lastDeliver: 0 } };
  }
  TcpSim.prototype.send = function (dir, pkt, now) {
    // TCP semantics on a lossy link: a lost segment is retransmitted after ~RTT + 3 intervals and every later
    // segment waits behind it (head-of-line blocking) - the same optimistic model as the Python emulator.
    var ne = this.net[dir], ow = ne.oneWay(), lost = ne.drop(), st = this.stream[dir];
    var arrive = now + ow, retx = null;
    if (lost) { retx = now + ow + 2 * ne.delay + 3 * TICK_MS - ow; arrive = retx + ow; }
    if (arrive < st.lastDeliver) arrive = st.lastDeliver;                 // in-order delivery
    st.lastDeliver = arrive;
    pkt.t0 = now;
    this.inFlight.push({ dir: dir, pkt: pkt, t0: now, t1: arrive, lost: lost, lostAt: 0.35 + ne.rng() * 0.4, retxAt: retx, ow: ow, delivered: false });
    (dir === "up" ? this.m.bytesUp : this.m.bytesDown).push([now, pkt.bytes + TCP_OVERHEAD]);
    if (this.log.length > 60) this.log.shift();
    this.log.push({ t: now, dir: dir, pkt: pkt, lost: lost });
  };
  TcpSim.prototype.step = function (now, buttons) {
    this.tick++;
    var still = [];
    for (var i = 0; i < this.inFlight.length; i++) {
      var f = this.inFlight[i];
      if (f.t1 <= now && !f.delivered) {
        if (f.dir === "up") { if (f.pkt.seq > this.lastProcessed) { applyInput(this.world.players[1], f.pkt.b); this.lastProcessed = f.pkt.seq; this.m.delivered(f.pkt.seq, now); } }
        else {
          var c = this.cli, sp = f.pkt.state.players[1];
          c.world = f.pkt.state; c.me.x = sp.x; c.me.y = sp.y; c.me.score = sp.score; c.rtt = now - f.pkt.t0 + f.pkt.upLat;
          this.m.stateLat.push([now, now - f.pkt.t0]); if (this.m.stateLat.length > 600) this.m.stateLat.shift();
          this.m.snapshots++;
          for (var s = c.lastProcessed + 1; s <= f.pkt.lastProcessed; s++) this.m.visible(s, now);   // own move becomes visible only now
          c.lastProcessed = f.pkt.lastProcessed;
        }
        f.delivered = true; f.tEnd = now;
      }
      if (!f.delivered || now - f.tEnd < 300) still.push(f);
    }
    this.inFlight = still;
    // client: one JSON input line per tick, no prediction
    this.m.gen(this.cli.seq, now);
    this.send("up", { type: "INPUT(json)", seq: this.cli.seq, b: buttons, bytes: 30 }, now);
    this.cli.seq++;
    // server
    var w = this.world; w.step(); w.events = [];
    if (w.tick % SNAP_EVERY === 0) {
      var st = w.freeze(), n = 0; for (var k in st.players) n++;
      var bytes = 125 + n * 62;                                            // JSON size measured in the Python baseline (248 B / 2 players, 371 B / 4)
      this.send("down", { type: "STATE(json)", seq: this.tick, tick: w.tick, lastProcessed: this.lastProcessed, state: st, bytes: bytes, upLat: 0 }, now);
    }
  };

  /* ------------------------------------------------------------ the lab: both protocols, one clock, one script */
  var SCRIPT = [[0, 0], [0.4, BTN.RIGHT], [1.3, BTN.RIGHT | BTN.DOWN], [1.9, BTN.DOWN], [2.4, BTN.LEFT | BTN.DASH], [2.7, BTN.LEFT], [3.6, BTN.UP],
                [4.3, BTN.UP | BTN.RIGHT], [4.9, BTN.RIGHT], [5.5, BTN.DOWN | BTN.DASH], [5.8, BTN.DOWN], [6.3, 0], [6.8, BTN.LEFT], [7.6, BTN.UP | BTN.LEFT], [8.2, 0]];
  var SCRIPT_LEN = 8.6;
  function scriptButtons(tSec) {
    var t = tSec % SCRIPT_LEN, b = 0;
    for (var i = 0; i < SCRIPT.length; i++) if (t >= SCRIPT[i][0]) b = SCRIPT[i][1];
    return b;
  }
  function Lab(opts) { this.configure(opts); }
  Lab.prototype.configure = function (o) {
    this.opts = o; this.now = 0; this.acc = 0;
    var seed = o.seed || 7, mk = function (s) { return new NetEm(o.delay, o.jitter, o.loss, o.burst, s); };
    this.sprint = new SprintSim({ up: mk(seed + 1), down: mk(seed + 2) }, seed);
    this.tcp = new TcpSim({ up: mk(seed + 3), down: mk(seed + 4) }, seed);
    this.series = [];              // [t, tcpVisual, sprintVisual, K, lossEst, tcpLostPct, sprintLostPct]
    this.lastSample = 0;
  };
  Lab.prototype.advance = function (dtMs, buttonsFn) {
    this.acc += dtMs;
    var steps = 0;
    while (this.acc >= TICK_MS && steps < 20) {
      this.acc -= TICK_MS; this.now += TICK_MS; steps++;
      var b = buttonsFn ? buttonsFn(this.now / 1000) : scriptButtons(this.now / 1000);
      this.sprint.step(this.now, b); this.tcp.step(this.now, b);
      if (this.now - this.lastSample >= 250) {
        this.lastSample = this.now;
        var ws = this.sprint.m.window(this.now, 4000), wt = this.tcp.m.window(this.now, 4000);
        this.series.push([this.now, wt.visualMean, ws.visualMean, this.sprint.cli.K, this.sprint.cliCh.lossEst * 100, wt.lostPct, ws.lostPct, wt.inputP99, ws.inputP99]);
        if (this.series.length > 240) this.series.shift();
      }
    }
    return steps;
  };
  Lab.prototype.stats = function () { return { sprint: this.sprint.m.window(this.now, 4000), tcp: this.tcp.m.window(this.now, 4000) }; };

  var api = { Lab: Lab, NetEm: NetEm, World: World, Channel: Channel, chooseK: chooseK, scriptButtons: scriptButtons, BTN: BTN, TICK_MS: TICK_MS,
              ARENA_W: ARENA_W, ARENA_H: ARENA_H, PLAYER_R: PLAYER_R, ORB_R: ORB_R, applyInput: applyInput };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.SprintLab = api;
})(typeof window !== "undefined" ? window : this);
