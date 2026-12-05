/*
 * <wafy-presence>: the living Wafy mark. One file, no dependencies.
 * Works as an ES module or a classic <script>. Spec: brand/agent/AGENT.md.
 *
 *   <script src="wafy-presence.js"></script>
 *   <wafy-presence state="listening" size="168"></wafy-presence>
 *   el.level = conversation.getInputVolume();   // 0..1, up to 60 times a second
 *
 * The tick is "proved". The blue dot is "the ask", and it is the agent's voice.
 * Every value moves on a critically damped spring (no overshoot), so any state
 * can interrupt any other without a jump. Only transform, opacity and one
 * stroke-dashoffset (the pen) change per frame, inside one small SVG.
 */
(() => {
  if (typeof window === "undefined" || !window.customElements || customElements.get("wafy-presence")) return;

  // ---- geometry: the mark from brand/build.py, mark_parts(100, pad=4) --------------------------
  const A = [12.418, 65.926], B = [30.276, 83.784], C = [62.744, 45.091];
  const STROKE = 16.837;                      // U, the tick's stroke width
  const D = [83.793, 20.005];                 // centre of the ask dot (the dot of the ف in وفي)
  const RD = 12.2;                            // the dot's radius (24.41 wide)
  const DOT_PATH = "M82.02 31.86Q77.42 31.86 74.51 29.03Q71.59 26.2 71.59 20Q71.59 13.81 74.51 10.98Q77.42 8.15 82.02 8.15H85.56Q90.16 8.15 93.08 10.98Q96 13.81 96 20Q96 26.2 93.08 29.03Q90.16 31.86 85.56 31.86Z";
  const TICK_PATH = `M${A}L${B}L${C}`;
  const L_AB = Math.hypot(B[0] - A[0], B[1] - A[1]);
  const L_BC = Math.hypot(C[0] - B[0], C[1] - B[1]);
  const LEN = L_AB + L_BC;
  const AXIS = [(B[0] - C[0]) / L_BC, (B[1] - C[1]) / L_BC]; // from the dot back down the long arm
  const GAP = Math.hypot(D[0] - C[0], D[1] - C[1]) - STROKE / 2 - RD; // clear space between cap and dot
  const VIEW = "-26 -26 152 152";             // the mark is centred; the margin is room for the voice

  const STATES = ["idle", "connecting", "listening", "thinking", "speaking", "recorded", "ended", "error"];
  const SAYS = {
    idle: "ready", connecting: "connecting", listening: "listening", thinking: "checking",
    speaking: "speaking", recorded: "answer saved for approval", ended: "call ended", error: "connection problem",
  };

  // ---- motion -----------------------------------------------------------------------------------
  // Critically damped spring, solved exactly per frame (stable at any frame time).
  // `response` is roughly the time to settle, in seconds (Apple's "response", damping 1.0).
  class Spring {
    constructor(x, response) { this.x = x; this.v = 0; this.t = x; this.r = response; }
    to(t, response) { this.t = t; if (response) this.r = response; return this; }
    snap(x) { this.x = this.t = x; this.v = 0; return this; }
    step(dt) {
      const w = (2 * Math.PI) / this.r, d = this.x - this.t, e = Math.exp(-w * dt), k = (this.v + w * d) * dt;
      this.x = this.t + (d + k) * e;
      this.v = (this.v - w * k) * e;
    }
    get done() { return Math.abs(this.x - this.t) < 1e-3 && Math.abs(this.v) < 1e-3; }
  }
  const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
  const inOut = (x) => { x = clamp(x); return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; }; // ease-in-out cubic
  const out = (x) => 1 - Math.pow(1 - clamp(x), 4);                                                       // ease-out quart
  const breath = (t, period) => 0.5 - 0.5 * Math.cos((2 * Math.PI * t) / period);                         // 0..1, smooth
  const knee = (x) => 1 - Math.exp(-4 * clamp(x));   // soft-knee: speech volumes of 0.1–0.4 read as 0.33–0.8

  const CSS = `
    :host{display:inline-block;width:var(--_s,168px);height:var(--_s,168px);vertical-align:middle;contain:layout paint style;
      --_ink:var(--wafy-ink,var(--color-text,#1a1a1a));--_ask:var(--wafy-ask,var(--color-ask,#2f4bd8));
      --_muted:var(--wafy-muted,var(--color-open,#6b6b6b));
      --_err:var(--wafy-error,var(--color-error,#b42318))}
    :host([tone=dark]){--_ink:var(--wafy-ink,#fff);--_ask:var(--wafy-ask,var(--color-ask-on-dark,#8fa0ff));
      --_muted:var(--wafy-muted,#8c8c8c);--_err:var(--wafy-error,#f2877c)}
    :host([hidden]){display:none}
    svg{display:block;width:100%;height:100%;overflow:visible}
    .tick,.pen{fill:none;stroke:var(--_ink);stroke-width:${STROKE};stroke-linecap:round;stroke-linejoin:round}
    .ask{fill:var(--_ask)} .mute{fill:var(--_muted)}
    .ring{fill:none;stroke:var(--_ask);vector-effect:non-scaling-stroke}
    .err{fill:none;stroke:var(--_err);vector-effect:non-scaling-stroke}
    .halo{fill:var(--_ask)}`;

  const svgEl = (tag, attrs) => {
    const n = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    return n;
  };

  class WafyPresence extends HTMLElement {
    static get observedAttributes() { return ["state", "size", "label"]; }

    constructor() {
      super();
      const root = this.attachShadow({ mode: "open" });
      const style = document.createElement("style");
      style.textContent = CSS;
      const svg = svgEl("svg", { viewBox: VIEW, "aria-hidden": "true", focusable: "false" });
      const at = (x, y) => `translate(${x} ${y})`;
      const disc = (cls, r) => svgEl("circle", { class: cls, r, cx: 0, cy: 0 });
      this.$ = {
        halo: disc("halo", RD),
        ringA: disc("ring", RD), ringB: disc("ring", RD), ripple: disc("ring", RD),
        err: disc("err", RD),
        tick: svgEl("path", { class: "tick", d: TICK_PATH }),
        pen: svgEl("path", { class: "pen", d: TICK_PATH, "stroke-dasharray": `0 ${LEN + 40}` }),
        dot: svgEl("g", {}),
      };
      const dotInner = svgEl("g", { transform: at(-D[0], -D[1]) });
      dotInner.append(svgEl("path", { class: "ask", d: DOT_PATH }), (this.$.mute = svgEl("path", { class: "mute", d: DOT_PATH, opacity: 0 })));
      this.$.dot.append(dotInner);
      const voice = svgEl("g", { transform: at(D[0], D[1]) });
      const $ = this.$;
      voice.append($.halo, $.ringB, $.ringA, $.ripple, $.err);
      svg.append(voice, $.tick, $.pen, $.dot);
      root.append(style, svg);

      // springs: s.<name>.x is the live value
      const S = (x, r) => new Spring(x, r);
      this.s = {
        tick: S(1, 0.35),      // opacity of the resting tick
        pen: S(0, 0.3),        // opacity of the pen stroke (connecting, thinking)
        dot: S(1, 0.45),       // dot opacity
        dotScale: S(1, 0.5),
        mute: S(0, 0.6),       // 0 = blue dot, 1 = grey dot (ended)
        nod: S(0, 0.45),       // dot travel toward the tick, in units of GAP (recorded)
        idle: S(1, 0.8), listen: S(0, 0.5), speak: S(0, 0.45), pulse: S(0, 0.6),
        err: S(0, 0.6),
        lvl: S(0, 0.14),       // the smoothed, compressed audio level
      };
      this._env = 0;           // envelope follower on the raw level
      this._raw = 0;
      this._state = "idle";
      this._t0 = 0;            // when the current state began (s)
      this._now = 0;
      this._raf = 0;
      this._last = 0;
      this._visible = true;
      this._settled = false;
      this._frame = this._frame.bind(this);
      this._mq = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
      this._onMQ = () => this._enter(this._state, true);
    }

    // ---- public API -------------------------------------------------------------------------
    get state() { return this._state; }
    set state(v) { this.setAttribute("state", v); }
    get level() { return this._raw; }
    set level(v) {
      const n = Number(v);
      this._raw = Number.isFinite(n) ? clamp(n) : 0;
      if ((this._state === "listening" || this._state === "speaking") && !this._reduced) this._wake();
    }
    get size() { return Number(this.getAttribute("size")) || 168; }
    set size(v) { this.setAttribute("size", v); }

    connectedCallback() {
      if (!this.hasAttribute("role")) this.setAttribute("role", "img");
      this._applySize();
      this._label();
      if (this._mq) (this._mq.addEventListener ? this._mq.addEventListener("change", this._onMQ) : this._mq.addListener(this._onMQ));
      if ("IntersectionObserver" in window) {
        this._io = new IntersectionObserver((es) => { this._visible = es[es.length - 1].isIntersecting; if (this._visible) this._wake(); });
        this._io.observe(this);
      }
      this._enter(this.getAttribute("state") || "idle", true);
    }
    disconnectedCallback() {
      cancelAnimationFrame(this._raf); this._raf = 0;
      if (this._mq) (this._mq.removeEventListener ? this._mq.removeEventListener("change", this._onMQ) : this._mq.removeListener(this._onMQ));
      if (this._io) this._io.disconnect();
    }
    attributeChangedCallback(name, old, val) {
      if (!this.isConnected) return;
      if (name === "size") this._applySize();
      if (name === "label") this._label();
      if (name === "state" && val !== this._state) this._enter(val, false);
    }

    // ---- internals ----------------------------------------------------------------------------
    get _reduced() { return !!(this._mq && this._mq.matches); }

    _applySize() {
      const px = this.size;
      this.style.setProperty("--_s", px + "px");
      // hairlines stay hairlines at every size: 1 px at 48, 1.6 px at 168, 2.3 px at 240
      const w = Math.max(1, px * 0.0095).toFixed(2);
      for (const k of ["ringA", "ringB", "ripple", "err"]) this.$[k].setAttribute("stroke-width", w);
    }

    _label() {
      const name = this.getAttribute("label") || "Wafy";
      this.setAttribute("aria-label", `${name}, ${SAYS[this._state] || this._state}`);
    }

    _enter(state, first) {
      if (!STATES.includes(state)) state = "idle";
      const prev = this._state;
      this._state = state;
      this._t0 = this._now;
      this._settled = false;
      this._skip = !!first;    // a state that is already there on first paint does not replay its entrance
      this._label();
      const s = this.s, is = (x) => (state === x ? 1 : 0);

      // targets shared by every state; the timeline in _frame adds the rest
      s.idle.to(is("idle"));
      s.listen.to(is("listening"));
      s.speak.to(is("speaking"));
      s.pulse.to(is("connecting") ? 1 : 0);
      s.err.to(is("error"));
      s.mute.to(is("ended"));
      s.nod.to(0, 0.6);
      s.pen.to(state === "thinking" || state === "connecting" ? 1 : 0, 0.3);
      s.tick.to(state === "thinking" ? 0.22 : state === "ended" ? 0.4 : 1, 0.45);
      s.dot.to(state === "error" ? 0.32 : state === "ended" ? 0.7 : 1, 0.45);
      s.dotScale.to({ listening: 0.9, thinking: 0.92, ended: 0.9, error: 0.88 }[state] || 1, 0.5);

      if (state === "connecting") {
        // The pen redraws the tick over a faint ghost; the dot leaves and arrives once it is drawn.
        s.tick.to(0.14, 0.2);
        s.dot.to(0, 0.18);
        s.dotScale.to(0.72, 0.18);
      }

      if (first || this._reduced) {
        // first paint and reduced motion: go straight to the pose of the state
        for (const k in s) s[k].snap(s[k].t);
        if (this._reduced) {
          if (state === "connecting") { s.tick.snap(1); s.dot.snap(0.5); s.dotScale.snap(1); s.pen.snap(0); }
          if (state === "thinking") { s.tick.snap(0.45); s.pen.snap(0); }
        }
        if (state === "recorded") this._fireSettled();
        this._draw(0);
        this._wake();
        return;
      }
      if (prev !== state) this._wake();
    }

    _fireSettled() {
      if (this._settled) return;
      this._settled = true;
      queueMicrotask(() => this.dispatchEvent(new CustomEvent("presence-settled", { bubbles: true, composed: true, detail: { state: "recorded" } })));
    }

    _wake() {
      if (this._raf || !this.isConnected || this._reduced) return;
      this._last = 0;
      this._raf = requestAnimationFrame(this._frame);
    }

    _frame(ts) {
      this._raf = 0;
      const dt = this._last ? Math.min(0.1, (ts - this._last) / 1000) : 1 / 60;
      this._last = ts;
      this._now += dt;
      const s = this.s, st = this._state, t = this._now - this._t0;

      // ---- state timelines (absolute time since the state began) ----
      if (st === "connecting") {
        if (t > 0.95) { s.dot.to(1, 0.5); s.dotScale.to(1, 0.55); s.tick.to(1, 0.4); }
      }
      if (st === "recorded" && !this._skip) {
        // a nod: the dot dips toward the tick (kept), then settles home and goes still.
        // At rest the presence is the logo itself: the proved tick, and one ask held for a person.
        s.nod.to(t < 0.5 ? 0.55 : 0, t < 0.5 ? 0.4 : 0.9);
      }

      // ---- audio level: fast attack, slow release, then a soft knee and a spring ----
      const target = st === "listening" || st === "speaking" ? this._raw : 0;
      const tau = target > this._env ? 0.045 : 0.24;
      this._env += (target - this._env) * (1 - Math.exp(-dt / tau));
      s.lvl.to(knee(this._env));

      for (const k in s) s[k].step(dt);
      this._draw(t);

      // ---- keep running only while something moves ----
      const ambient = this._visible && (st === "idle" || st === "connecting" || st === "listening" || st === "thinking" || st === "speaking");
      let busy = ambient || this._env > 1e-3;
      if (!busy) for (const k in s) if (!s[k].done) { busy = true; break; }
      if (st === "recorded" && t < 2.2) busy = true;
      if (st === "recorded" && !busy) this._fireSettled();
      if (busy) this._raf = requestAnimationFrame(this._frame);
    }

    _draw(t) {
      const still = this._reduced;
      const s = this.s, $ = this.$, st = this._state, now = this._now;
      const lv = s.lvl.x;
      const op = (n, v) => n.setAttribute("opacity", Math.max(0, v).toFixed(3));
      const sc = (n, k) => n.setAttribute("transform", `scale(${Math.max(0.001, k).toFixed(4)})`);

      // tick + pen
      op($.tick, s.tick.x);
      let head = 1, tail = 0;
      if (st === "connecting" && !still) {
        // stroke by stroke: the short arm, a beat at the corner, then the long arm
        const p1 = inOut(t / 0.34) * L_AB;
        const p2 = inOut((t - 0.4) / 0.52) * L_BC;
        head = (p1 + Math.max(0, p2)) / LEN;
        tail = 0;
      } else if (st === "thinking" && !still) {
        // checking: the pen re-traces the tick, lifts, and passes again. Never a spinner.
        const c = t % 2.4;                    // 2.4 s a pass
        head = inOut(c / 1.1);
        tail = inOut((c - 1.35) / 0.9);
      }
      const hl = head * LEN, tl = tail * LEN;
      $.pen.setAttribute("stroke-dasharray", `${Math.max(0, hl - tl).toFixed(2)} ${LEN + 40}`);
      $.pen.setAttribute("stroke-dashoffset", (-tl).toFixed(2));
      op($.pen, hl - tl < 0.05 ? 0 : s.pen.x);

      // the dot: its own breath (idle), its pulse (connecting), its voice (speaking)
      const idleB = breath(now, 4.2) * s.idle.x;
      const pulse = breath(now, 1.6) * s.pulse.x;
      const speakB = breath(now, 2.4) * s.speak.x;
      const k = s.dotScale.x * (1 + 0.07 * idleB + 0.03 * speakB + 0.3 * lv * s.speak.x - 0.04 * lv * s.listen.x);
      const nod = s.nod.x * GAP;
      $.dot.setAttribute("transform", `translate(${(D[0] + AXIS[0] * nod).toFixed(3)} ${(D[1] + AXIS[1] * nod).toFixed(3)}) scale(${k.toFixed(4)})`);
      op($.dot, s.dot.x * (1 - 0.4 * pulse));
      op($.mute, s.mute.x);

      // speaking: a flat halo of the dot's own colour follows the voice out
      const sp = s.speak.x;
      sc($.halo, 1 + (0.42 + 1.05 * lv + 0.06 * speakB) * sp);
      op($.halo, sp * (0.13 + 0.05 * lv));

      // listening: two hairline rings open toward the person as they speak
      const li = s.listen.x, drift = breath(now, 3.2);
      sc($.ringA, 1.7 + 0.6 * lv + 0.05 * drift);
      op($.ringA, li * (0.26 + 0.42 * lv));
      sc($.ringB, 2.35 + 1.0 * lv + 0.08 * drift);
      op($.ringB, li * (0.1 + 0.26 * lv));

      // recorded: one calm ripple as the dot lands
      if (st === "recorded" && !still && !this._skip && t > 0.32 && t < 1.9) {
        const r = (t - 0.32) / 1.5;
        sc($.ripple, 1.15 + 2.0 * out(r));
        op($.ripple, 0.55 * (1 - out(r)));
      } else op($.ripple, 0);

      // error: the dot dims, one thin ring in the error colour, nothing flashes
      sc($.err, 1.6);
      op($.err, 0.8 * s.err.x);
    }
  }

  customElements.define("wafy-presence", WafyPresence);
  window.WafyPresence = WafyPresence;
})();
