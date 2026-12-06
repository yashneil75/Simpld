/* Simpld site behaviour: sticker clusters, the hero demo, tabbed
   setup panels, the closing terminal, reveal-on-scroll and build detection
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

  function paint(el, src, lang) { el.replaceChildren(lang === "text" ? src : highlight(src, lang)); }

  document.querySelectorAll("pre[data-lang]").forEach(function (el) {
    paint(el, el.textContent.replace(/^\n/, ""), el.dataset.lang);
  });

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
      input: "Can you help me write a short <mark>thank-you note</mark> to my neighbor for watering my plants?",
      output: "Of course! Here's one you can use:\n\nHi Sam,\nThank you so much for looking after my plants while I was away. They look happier than when I left! I really appreciate it. Let me know if I can ever return the favor.\n\nWant it to sound more casual or more formal?"
    },
    code: {
      file: "you · Documents",
      input: "Read <mark>notes.txt</mark> and turn it into a tidy <mark>to-do list</mark>.",
      output: "→ Looked at notes.txt\n→ Created todo.txt\n\nDone! I found 7 things to do and sorted them by day:\n\nMonday: call the dentist, pay the water bill\nTuesday: return library books\n...\n\nWant me to add the due dates too?"
    },
    offline: {
      file: "you · Wi-Fi off",
      input: "The internet just went out. Can you still help me <mark>plan dinner</mark> with what's in my fridge?",
      output: "Yes! I run right on your computer, so I keep working without internet.\n\nTell me what you have, and I'll suggest a few easy dinners and the steps to make them."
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
      text.split(/(→ [^\n]+)/).forEach(function (part) {
        frag.append(/^→ /.test(part) ? span("tk-key", part) : part);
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

  /* ---------- tabbed setup / AI panel ---------- */
  var SNIPPETS = {
    windows: { lang: "text", code: "1. Click Download.\n2. Open the file you downloaded.\n3. If a blue warning shows up, click\n   \"More info\", then \"Run anyway\".\n4. Type a message and press Enter.\n\nThe first message takes a few minutes\nwhile Simpld downloads the AI." },
    macos: { lang: "text", code: "1. Click Download.\n2. Open the file and drag Simpld\n   into Applications.\n3. The first time, right-click Simpld\n   and choose \"Open\".\n4. Type a message and press Enter.\n\nNeeds a Mac with an Apple chip (M1 or newer)." },
    linux: { lang: "text", code: "1. Click Download.\n2. Right-click the file → Properties,\n   and allow it to run as a program.\n3. Double-click it to open Simpld.\n4. Type a message and press Enter.\n\nThe first message takes a few minutes\nwhile Simpld downloads the AI." },
    lfm3: { lang: "text", code: "LFM3 Omni 2B Heretic  (where everyone starts)

Tiny and quick, and it can see pictures.
Runs on almost any computer,
including laptops.

Download:  1.9 GB
Memory:    4 GB or more" },
    ornith: { lang: "text", code: "Ornith 1.5 9B\n\nA step up from the small one: better\nat writing and coding, and still quick\non a computer with a graphics card.\n\nDownload:  6.6 GB\nMemory:    10 GB or more" },
    bonsai: { lang: "text", code: "Bonsai 2.5 27B\n\nA big model squeezed into a small\ndownload. Good for tricky questions\nand longer jobs.\n\nDownload:  7.7 GB\nMemory:    10 GB or more, plus a\n           graphics card with 8 GB" },
    qwen4: { lang: "text", code: "Qwen 4 35B  (the smartest)\n\nQwen's newest large model. It only\nwakes a small part of itself for each\nword, so it is faster than its size.\nIts word table stays on your SSD.\n\nDownload:  56.5 GB\nMemory:    16 GB or more, or a\n           graphics card with 12 GB" }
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
    var guess = detectOS();
    select(tabs.some(function (t) { return t.dataset.tab === guess; }) ? guess : active);
  }

  /* ---------- closing terminal ---------- */
  var TERM = {
    home: [
      ['<span class="prompt">1</span> Download Simpld', 600],
      ['<span class="prompt">2</span> Open it', 600],
      ['<span class="prompt">3</span> Type: "Help me plan a birthday party"', 700],
      ['<span class="dim">  → getting the AI ready</span>   <span class="dim">first time only</span>', 620],
      ['<span class="dim">  → Wi-Fi switched off</span>      <span class="ok">✓ still answering</span>', 620],
      ['<span class="ok">  ✓ on your computer · $0</span>', 0]
    ],
    downloads: [
      ['<span class="prompt">1</span> Open the file you downloaded', 600],
      ['<span class="dim">  → warning? click</span> More info → Run anyway', 620],
      ['<span class="prompt">2</span> Type your first message', 600],
      ['<span class="dim">  → getting the AI ready</span>   <span class="dim">first time only</span>', 620],
      ['<span class="ok">  ✓ ready · no account · no fees</span>', 0]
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
    "windows-cuda": { file: "Simpld-windows-cuda.exe", label: "Windows · NVIDIA version" },
    "windows-vulkan": { file: "Simpld-windows-vulkan.exe", label: "Windows · Standard version" },
    "macos-metal": { file: "Simpld-macos-metal.dmg", label: "Mac version" },
    "linux-cuda": { file: "Simpld-linux-cuda.AppImage", label: "Linux · NVIDIA version" },
    "linux-vulkan": { file: "Simpld-linux-vulkan.AppImage", label: "Linux · Standard version" }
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
        primary.querySelector("[data-label]").textContent = "Download for " + { windows: "Windows", macos: "Mac", linux: "Linux" }[os];
        primary.title = BUILDS[key].label;
      }
    }
  }

  /* ---------- download counter ----------
     Sums installer downloads (.exe, .dmg, .AppImage) across every GitHub
     release. Cached for an hour so visitors stay under GitHub's limit of
     60 unauthenticated requests per hour; hidden if anything fails. */
  var counters = document.querySelectorAll("[data-download-count]");
  if (counters.length && window.fetch) {
    var CACHE = "simpld.downloadCount";
    var show = function (count) {
      if (!(count > 0)) return;
      counters.forEach(function (el) {
        el.querySelector("[data-count]").textContent = count.toLocaleString();
        el.hidden = false;
      });
    };
    var cached = null;
    try { cached = JSON.parse(localStorage.getItem(CACHE)); } catch (e) { /* Storage may be unavailable. */ }
    if (cached && cached.count) show(cached.count);
    if (!cached || Date.now() - cached.at > 3600e3) {
      var total = 0;
      var fetchPage = function (n) {
        return fetch("https://api.github.com/repos/yashneil75/Simpld/releases?per_page=100&page=" + n)
          .then(function (res) { if (!res.ok) throw new Error(res.status); return res.json(); })
          .then(function (releases) {
            releases.forEach(function (release) {
              release.assets.forEach(function (asset) {
                if (/\.(exe|dmg|AppImage)$/.test(asset.name)) total += asset.download_count;
              });
            });
            return releases.length === 100 ? fetchPage(n + 1) : total;
          });
      };
      fetchPage(1).then(function (count) {
        show(count);
        try { localStorage.setItem(CACHE, JSON.stringify({ count: count, at: Date.now() })); } catch (e) { /* Storage may be unavailable. */ }
      }).catch(function () { /* Keep the cached number, or stay hidden. */ });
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
