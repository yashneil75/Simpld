/* Ordered-dither fields drawn to a canvas: a procedural value field is
   quantised onto a short palette through an 8x8 Bayer matrix and drawn
   at a chunky pixel size. Pauses off-screen; draws one still frame
   when the visitor prefers reduced motion. */
(function () {
  "use strict";

  var BAYER = [
    [0, 32, 8, 40, 2, 34, 10, 42], [48, 16, 56, 24, 50, 18, 58, 26],
    [12, 44, 4, 36, 14, 46, 6, 38], [60, 28, 52, 20, 62, 30, 54, 22],
    [3, 35, 11, 43, 1, 33, 9, 41], [51, 19, 59, 27, 49, 17, 57, 25],
    [15, 47, 7, 39, 13, 45, 5, 37], [63, 31, 55, 23, 61, 29, 53, 21]
  ].map(function (row) { return row.map(function (n) { return (n + 0.5) / 64; }); });

  function rgb(hex) {
    var n = parseInt(hex.slice(1), 16);
    return [n >> 16 & 255, n >> 8 & 255, n & 255];
  }

  function hash(x, y) {
    var n = Math.sin(x * 127.1 + y * 311.7) * 43758.5453;
    return n - Math.floor(n);
  }

  function noise(x, y) {
    var ix = Math.floor(x), iy = Math.floor(y), fx = x - ix, fy = y - iy;
    var u = fx * fx * (3 - 2 * fx), v = fy * fy * (3 - 2 * fy);
    var a = hash(ix, iy), b = hash(ix + 1, iy), c = hash(ix, iy + 1), d = hash(ix + 1, iy + 1);
    return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v;
  }

  var fields = {
    dunes: function (x, y, t) {
      var horizon = 0.5 + 0.07 * Math.sin(x * 2.6 + t * 0.06) + 0.035 * Math.sin(x * 6.1 - t * 0.09 + 1.2) + 0.015 * Math.sin(x * 14 + t * 0.05);
      if (y < horizon) {
        var k = Math.max(0, (y - horizon + 0.35) / 0.35);
        return k * k * 0.28 + noise(x * 30, y * 30 + t * 0.03) * 0.04;
      }
      var d = y - horizon;
      var glow = Math.exp(-d * 55) * 0.55;
      var ripple = 0.12 * Math.sin(x * 9 + d * 26 - t * 0.12) * Math.exp(-d * 3);
      var grain = (noise(x * 70, y * 70 + t * 0.05) - 0.5) * 0.12;
      return Math.min(1, 0.32 + Math.min(1, d * 1.7) * 0.62 + glow + ripple + grain);
    },
    orbit: function (x, y, t) {
      var dx = (x - 0.5) * 1.7, dy = y - 1.25, r = Math.sqrt(dx * dx + dy * dy);
      var rings = 0.5 + 0.5 * Math.sin(r * 42 - t * 0.5);
      var disc = r < 0.62 ? 0.55 + (0.62 - r) * 1.2 : 0;
      var rim = Math.max(0, 1 - Math.abs(r - 0.62) * 9);
      var fade = Math.max(0, 1 - r * 0.95);
      var grain = (noise(x * 60, y * 60 + t * 0.05) - 0.5) * 0.08;
      return Math.min(1, Math.max(disc, rim * 0.85, rings * fade * 0.32) + grain);
    }
  };

  function mount(canvas, opts) {
    if (!canvas) return function () {};
    var ctx = canvas.getContext("2d");
    if (!ctx) return function () {};
    var field = opts.field || fields.dunes;
    var palette = opts.palette.map(rgb);
    var top = palette.length - 1;
    var pixel = opts.pixel || 3, speed = opts.speed || 1, fps = opts.fps || 24;
    var buffer = document.createElement("canvas"), bctx = buffer.getContext("2d");
    var reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
    var image, cols = 0, rows = 0, raf = 0, last = 0, visible = true, start = performance.now();

    function resize() {
      var box = canvas.getBoundingClientRect(), dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.max(1, Math.round(box.width * dpr));
      canvas.height = Math.max(1, Math.round(box.height * dpr));
      cols = Math.max(1, Math.ceil(box.width / pixel));
      rows = Math.max(1, Math.ceil(box.height / pixel));
      buffer.width = cols;
      buffer.height = rows;
      image = bctx.createImageData(cols, rows);
      draw(performance.now());
    }

    function draw(now) {
      if (!image) return;
      var t = (now - start) / 1000 * speed, data = image.data, i = 0;
      for (var y = 0; y < rows; y++) {
        var fy = y / rows, threshold = BAYER[y & 7];
        for (var x = 0; x < cols; x++) {
          var level = Math.max(0, Math.min(top, field(x / cols, fy, t) * top));
          var base = Math.floor(level);
          var c = palette[level - base > threshold[x & 7] ? Math.min(top, base + 1) : base];
          data[i++] = c[0]; data[i++] = c[1]; data[i++] = c[2]; data[i++] = 255;
        }
      }
      bctx.putImageData(image, 0, 0);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(buffer, 0, 0, canvas.width, canvas.height);
    }

    function loop(now) {
      raf = requestAnimationFrame(loop);
      if (!visible || now - last < 1000 / fps) return;
      last = now;
      draw(now);
    }

    var ro = new ResizeObserver(resize);
    ro.observe(canvas);
    var io = new IntersectionObserver(function (entries) { visible = entries[0].isIntersecting; }, { rootMargin: "100px" });
    io.observe(canvas);
    resize();
    if (!reduce.matches) raf = requestAnimationFrame(loop);
    return function () { cancelAnimationFrame(raf); ro.disconnect(); io.disconnect(); };
  }

  window.SimpldDither = { mount: mount, fields: fields };
})();
