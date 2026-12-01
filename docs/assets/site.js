/* Simpld site behaviour: sticker clusters, the hero demo, tabbed code
   panels, the closing terminal, reveal-on-scroll and build detection
   on the downloads page. Every block checks for its elements first,
   so one file serves both pages. */
(function () {
  "use strict";

  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var page = document.body.dataset.page;
  var REL = "https://github.com/yashneil75/Simpld/releases/latest/download/";

  /* ---------- syntax highlighting ---------- */
  var PATTERNS = {
    json: /("(?:\\.|[^"\\])*")(\s*:)?|(-?\b\d+(?:\.\d+)?(?:e[+-]?\d+)?\b)|(\btrue\b|\bfalse\b|\bnull\b)/gi,
    shell: /(#.*$)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(^|\s)(curl|chmod|open|start)\b|(\s--?[a-zA-Z][\w-]*)/gm
  };

  function span(cls, text) {
    var el = document.createElement("span");
    el.className = cls;
    el.textContent = text;
    return el;
  }

  function highlight(src, lang) {
    var frag = document.createDocumentFragment(), re = PATTERNS[lang] || PATTERNS.json, at = 0, m;
    re.lastIndex = 0;
    while ((m = re.exec(src))) {
      if (m[0] === "") { re.lastIndex++; continue; }
      frag.append(src.slice(at, m.index));
      if (lang === "json") {
        if (m[1]) { frag.append(span(m[2] ? "tk-key" : "tk-str", m[1])); if (m[2]) frag.append(m[2]); }
        else if (m[3]) frag.append(span("tk-num", m[3]));
        else frag.append(span("tk-lit", m[4]));
      } else {
        if (m[1]) frag.append(span("tk-com", m[1]));
        else if (m[2]) frag.append(span("tk-str", m[2]));
        else if (m[4]) { frag.append(m[3]); frag.append(span("tk-cmd", m[4])); }
        else frag.append(span("tk-flag", m[5]));
      }
      at = m.index + m[0].length;
    }
    frag.append(src.slice(at));
    return frag;
  }

  function paint(el, src, lang) { el.replaceChildren(highlight(src, lang)); }

  document.querySelectorAll("pre[data-lang]").forEach(function (el) {
    paint(el, el.textContent.replace(/^\n/, ""), el.dataset.lang);
  });

  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); return true; }
    catch (e) {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.append(ta);
      ta.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
      ta.remove();
      return ok;
    }
  }

  /* ---------- stickers ----------
     Clusters ([data-layout]) and single stickers ([data-art]) come from
     sticker-art.js, generated from the app's frontend/src/stickers/art.js.
     Intro: white frame, page fades in (~450 ms), stickers pop with a
     springy stagger, then confetti wobbles (JS rotate). */
  var S = window.SimpldStickerArt;
  var wobblers = [];
  if (S) {
    var confetti = {};
    S.confetti.forEach(function (k) { confetti[k] = true; });
    var pct = function (n) { return n + "%"; };
    document.querySelectorAll("[data-layout]").forEach(function (box, b) {
      var lay = S.layouts[box.dataset.layout];
      if (!lay) return;
      var base = box.closest(".hero") ? 450 : 0;
      lay.bg.forEach(function (c, i) {
        var el = document.createElement("span");
        el.className = "stk-bg";
        el.style.cssText = "left:" + pct(c[0] - c[2] / 2) + ";top:" + pct(c[1] - c[2] / 2) + ";width:" + pct(c[2]) + ";animation-delay:" + (base + i * 60) + "ms";
        box.append(el);
      });
      lay.items.forEach(function (it, i) {
        var el = document.createElement("span"), art = document.createElement("span");
        el.className = "stk" + (confetti[it[0]] ? " is-confetti" : "");
        el.style.cssText = "left:" + pct(it[1] - it[3] / 2) + ";top:" + pct(it[2] - it[3] / 2) + ";width:" + pct(it[3]) + ";animation-delay:" + (base + 120 + i * 70 + (b % 2) * 35) + "ms" + (it[5] ? ";color:" + it[5] : "");
        art.className = "stk-art";
        art.style.transform = "rotate(" + it[4] + "deg)";
        art.innerHTML = S.art[it[0]];
        if (confetti[it[0]]) wobblers.push({ el: art, base: it[4], phase: wobblers.length * 1.7, speed: 0.0011 + (wobblers.length % 3) * 0.00035 });
        el.append(art);
        box.append(el);
      });
      box.setAttribute("aria-hidden", "true");
    });
    document.querySelectorAll("[data-art]").forEach(function (el) {
      el.innerHTML = S.art[el.dataset.art] || "";
      el.setAttribute("aria-hidden", "true");
    });
  }
  requestAnimationFrame(function () {
    setTimeout(function () { document.body.classList.replace("intro", "ready"); }, reduce ? 0 : 120);
  });
  if (!reduce && wobblers.length) {
    (function wobble(t) {
      for (var i = 0; i < wobblers.length; i++) {
        var w = wobblers[i];
        w.el.style.transform = "rotate(" + (w.base + Math.sin(t * w.speed + w.phase) * 14) + "deg)";
      }
      requestAnimationFrame(wobble);
    })(0);
  }

  var year = document.getElementById("year");
  if (year) year.textContent = String(new Date().getFullYear());

  /* ---------- hero demo (landing) ---------- */
  var DEMO = {
    ask: {
      file: "you",
      input: "What's the difference between <mark>VRAM</mark> and <mark>system RAM</mark>, in one paragraph?",
      output: "VRAM is the memory on your graphics card. It sits right next to the GPU, which is why the model's weights live there while I answer.\n\nSystem RAM is your computer's general memory: bigger, slower, and shared with everything else you have open. When a model doesn't fit in VRAM, layers spill into RAM and answers slow down."
    },
    code: {
      file: "you · ~/projects/calendar",
      input: "Read <mark>src/date.ts</mark> and fix the off-by-one in <mark>daysBetween()</mark>.",
      output: "→ read_file  src/date.ts\n→ edit_file  src/date.ts\n\nFixed. daysBetween() counted the start day twice. It now returns 0 for the same date and 1 for consecutive days.\n\nWant me to add a test for the month boundary too?"
    },
    offline: {
      file: "you · Wi-Fi off",
      input: "The internet just dropped. Can you still help me <mark>draft the release notes</mark>?",
      output: "Yes. I run on your GPU, so nothing changes when the network goes away.\n\nPaste the commit list and I'll group it into Added, Fixed and Changed, written for people who don't read diffs."
    }
  };

  var demoIn = document.getElementById("demo-input");
  if (demoIn) {
    var demoOut = document.getElementById("demo-output");
    var demoFile = document.getElementById("demo-file");
    var modeTabs = Array.prototype.slice.call(document.querySelectorAll("[data-mode]"));
    var current = "ask", typeTimer = 0, cycleTimer = 0, touched = false;

    var renderOut = function (text) {
      var frag = document.createDocumentFragment();
      text.split(/(→ \w+)/).forEach(function (part) {
        frag.append(/^→ \w+$/.test(part) ? span("tk-key", part) : part);
      });
      return frag;
    };

    var type = function (text) {
      clearTimeout(typeTimer);
      if (reduce) { demoOut.replaceChildren(renderOut(text)); return; }
      var n = 0, caret = document.createElement("span");
      caret.className = "caret";
      var step = function () {
        n = Math.min(text.length, n + Math.max(2, Math.round(text.length / 90)));
        demoOut.replaceChildren(renderOut(text.slice(0, n)), caret);
        typeTimer = n < text.length ? setTimeout(step, 18) : setTimeout(function () { caret.remove(); }, 900);
      };
      demoOut.textContent = "";
      typeTimer = setTimeout(step, 380);
    };

    var show = function (mode) {
      current = mode;
      var d = DEMO[mode];
      modeTabs.forEach(function (t) { t.setAttribute("aria-selected", String(t.dataset.mode === mode)); });
      demoFile.textContent = d.file;
      var p = document.createElement("p");
      p.innerHTML = d.input;
      demoIn.replaceChildren(p);
      type(d.output);
    };

    var cycle = function () {
      clearTimeout(cycleTimer);
      if (reduce || touched) return;
      cycleTimer = setTimeout(function () {
        var order = ["ask", "code", "offline"];
        show(order[(order.indexOf(current) + 1) % order.length]);
        cycle();
      }, 7500);
    };

    modeTabs.forEach(function (t) {
      t.addEventListener("click", function () { touched = true; clearTimeout(cycleTimer); show(t.dataset.mode); });
    });
    show("ask");
    cycle();
  }

  /* ---------- tabbed code panel ---------- */
  var SNIPPETS = {
    windows: { lang: "shell", code: "# NVIDIA GPU → CUDA build\ncurl -LO " + REL + "Simpld-windows-cuda.exe\n\n# AMD or Intel GPU → Vulkan build\ncurl -LO " + REL + "Simpld-windows-vulkan.exe\n\n# First launch: SmartScreen → \"More info\" → \"Run anyway\"" },
    macos: { lang: "shell", code: "# Apple Silicon → Metal build\ncurl -LO " + REL + "Simpld-macos-metal.dmg\nopen Simpld-macos-metal.dmg\n\n# First launch: right-click the app → \"Open\"\n# Intel Macs are not supported yet" },
    linux: { lang: "shell", code: "# NVIDIA GPU → CUDA build\ncurl -LO " + REL + "Simpld-linux-cuda.AppImage\n\n# Anything else → Vulkan build\ncurl -LO " + REL + "Simpld-linux-vulkan.AppImage\n\nchmod +x Simpld-linux-*.AppImage" },
    bonsai: { lang: "json", code: JSON.stringify({ model: "Bonsai 2.5 27B", file: "Ternary-Bonsai-2.5-27B-Q2_0-mtp.gguf", download_gb: 7.67, min_vram_gb: 8, min_ram_gb: 10, context: 131072, default: true }, null, 2) },
    ornith: { lang: "json", code: JSON.stringify({ model: "Ornith 1.5 9B", file: "Ornith-1.5-9B-Q5_K_M.gguf", download_gb: 6.64, min_vram_gb: 8, min_ram_gb: 10, context: 131072, default: false }, null, 2) }
  };

  var snippet = document.getElementById("snippet");
  if (snippet) {
    var tabs = Array.prototype.slice.call(document.querySelectorAll("[data-tab]"));
    var active = tabs[0].dataset.tab;
    var select = function (key) {
      active = key;
      tabs.forEach(function (t) { t.setAttribute("aria-selected", String(t.dataset.tab === key)); });
      paint(snippet, SNIPPETS[key].code, SNIPPETS[key].lang);
    };
    tabs.forEach(function (t) { t.addEventListener("click", function () { select(t.dataset.tab); }); });
    var copyBtn = document.getElementById("copy-snippet");
    if (copyBtn) {
      copyBtn.addEventListener("click", async function () {
        var ok = await copyText(SNIPPETS[active].code);
        copyBtn.textContent = ok ? "Copied" : "Press Ctrl+C";
        setTimeout(function () { copyBtn.textContent = "Copy"; }, 1400);
      });
    }
    var guess = detectOS();
    select(tabs.some(function (t) { return t.dataset.tab === guess; }) ? guess : active);
  }

  /* ---------- closing terminal ---------- */
  var TERM = {
    home: [
      ['<span class="prompt">❯</span> chmod +x Simpld-linux-cuda.AppImage', 500],
      ['<span class="prompt">❯</span> ./Simpld-linux-cuda.AppImage', 700],
      ['<span class="dim">  → Settings → Models →</span> Bonsai 2.5 27B   <span class="dim">7.67 GB, once</span>', 520],
      ['<span class="dim">  → weights saved to</span> ~/.simpld', 520],
      ['<span class="dim">  → Wi-Fi switched off</span>       <span class="ok">✓ still answering</span>', 620],
      ['<span class="ok">  ✓ running on your GPU · $0.00</span>', 0]
    ],
    downloads: [
      ['<span class="prompt">❯</span> .\\Simpld-windows-cuda.exe', 600],
      ['<span class="dim">  → SmartScreen:</span> More info → Run anyway', 620],
      ['<span class="dim">  → Settings → Models →</span> Bonsai 2.5 27B   <span class="dim">7.67 GB, once</span>', 520],
      ['<span class="dim">  → weights saved to</span> %USERPROFILE%\\.simpld', 520],
      ['<span class="ok">  ✓ ready · no account · no cloud</span>', 0]
    ]
  };

  var term = document.getElementById("term");
  if (term) {
    var lines = TERM[page] || TERM.home, started = false;
    var run = function () {
      if (started) return;
      started = true;
      if (reduce) { term.innerHTML = lines.map(function (l) { return l[0]; }).join("\n"); return; }
      var i = 0;
      var next = function () {
        if (i >= lines.length) return;
        term.innerHTML += (i ? "\n" : "") + lines[i][0];
        setTimeout(next, lines[i++][1]);
      };
      next();
    };
    new IntersectionObserver(function (entries, obs) {
      if (entries.some(function (e) { return e.isIntersecting; })) { run(); obs.disconnect(); }
    }, { threshold: 0.4 }).observe(term);
  }

  /* ---------- build detection (downloads) ---------- */
  var BUILDS = {
    "windows-cuda": { file: "Simpld-windows-cuda.exe", label: "Windows · CUDA" },
    "windows-vulkan": { file: "Simpld-windows-vulkan.exe", label: "Windows · Vulkan" },
    "macos-metal": { file: "Simpld-macos-metal.dmg", label: "macOS · Metal" },
    "linux-cuda": { file: "Simpld-linux-cuda.AppImage", label: "Linux · CUDA" },
    "linux-vulkan": { file: "Simpld-linux-vulkan.AppImage", label: "Linux · Vulkan" }
  };

  function detectOS() {
    var p = ((navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || navigator.userAgent || "").toLowerCase();
    if (/win/.test(p)) return "windows";
    if (/mac|iphone|ipad/.test(p)) return "macos";
    if (/linux|x11|cros/.test(p) && !/android/.test(navigator.userAgent.toLowerCase())) return "linux";
    return null;
  }

  function detectNvidia() {
    try {
      var gl = document.createElement("canvas").getContext("webgl");
      if (!gl) return false;
      var ext = gl.getExtension("WEBGL_debug_renderer_info");
      var name = ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
      return /nvidia|geforce|quadro|rtx/i.test(String(name));
    } catch (e) { return false; }
  }

  var primary = document.getElementById("primary-download");
  if (primary || page === "downloads") {
    var os = detectOS();
    if (os) {
      var key = os === "macos" ? "macos-metal" : os + (detectNvidia() ? "-cuda" : "-vulkan");
      var col = document.querySelector('.build-col[data-os="' + os + '"]');
      if (col) {
        col.classList.add("is-you");
        var youTag = col.querySelector("[data-you]");
        if (youTag) youTag.hidden = false;
      }
      var row = document.querySelector('.build[data-build="' + key + '"]');
      if (row) {
        row.classList.add("is-rec");
        if (col) col.querySelectorAll(".build .btn").forEach(function (b) { b.classList.remove("btn-primary"); });
        row.querySelector(".btn").classList.add("btn-primary");
      }
      if (primary) {
        primary.href = REL + BUILDS[key].file;
        primary.querySelector("[data-label]").textContent = "Download for " + { windows: "Windows", macos: "macOS", linux: "Linux" }[os];
        primary.title = BUILDS[key].label + " · " + BUILDS[key].file;
      }
    }
  }

  /* ---------- reveal on scroll ---------- */
  if (!reduce && "IntersectionObserver" in window) {
    var targets = document.querySelectorAll(".section-head > *, .section .card, .build-col, .split > div:first-child > *, .term-card");
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); }
      });
    }, { rootMargin: "0px 0px -8% 0px" });
    targets.forEach(function (el, i) {
      el.classList.add("reveal");
      el.style.transitionDelay = (i % 4) * 60 + "ms";
      io.observe(el);
    });
  }
})();
