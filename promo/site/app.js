/* =====================================================================
   DeskPet · 产品介绍页 · 行为层

   1. 一格一格：滚轮 / 触控板两指 = 一次手势只走一屏，中间不停。
      触屏和键盘交给 CSS 的 scroll-snap，手势更自然。
   2. 演示页里的滚轮：iframe 自己收不到父页面的滚动，所以每个演示页
      把 wheel 转成 postMessage 发上来，这里并入同一套「一次一屏」。
   3. 圆点索引：几屏生成几个点，点了跳过去；到底撤掉下箭头。
   4. 待机动画：8 张原帧补成 24 张，30fps 播（一轮 0.8 秒），
      晃动交给 CSS。
   ===================================================================== */
(function () {
  var root = document.querySelector('[data-page-module="deskpet"]');
  if (!root) return;

  var panels = Array.prototype.slice.call(root.querySelectorAll('[data-panel]'));
  if (!panels.length) return;

  var dotsBox = root.querySelector('[data-dots]');
  var chevron = root.querySelector('[data-chevron]');
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)');
  var docEl = document.documentElement;

  var current = 0; // 现在停在第几屏
  var scrolling = false; // 正在被脚本推着走
  var raf = 0;

  function topOf(i) {
    return Math.round(panels[i].getBoundingClientRect().top + window.scrollY);
  }

  /* easeOutCubic：1-(1-t)³。起点斜率 3（等于替人接住这一下推力），
     终点斜率为 0（软着地），全屏翻页比 ease-in-out 更跟手。 */
  function easeOut(t) {
    return 1 - Math.pow(1 - t, 3);
  }

  function cancelTween() {
    if (raf) cancelAnimationFrame(raf);
    raf = 0;
    docEl.style.scrollSnapType = '';
    scrolling = false;
  }

  function goTo(i) {
    i = Math.max(0, Math.min(panels.length - 1, i));
    var to = topOf(i);
    var from = window.scrollY;
    var delta = to - from;
    current = i;
    if (Math.abs(delta) < 2) return;

    if (reduce.matches) {
      window.scrollTo(0, to);
      return;
    }

    // 补间期间摘掉吸附，否则浏览器会每帧跟脚本抢滚动位置
    cancelTween();
    scrolling = true;
    docEl.style.scrollSnapType = 'none';

    // 距离越远给的时间越长，但封顶 —— 一次跨三屏也不能慢得像卡住
    var dur = 520 + Math.min(340, Math.abs(delta) * 0.18);
    var t0 = 0;

    function frame(now) {
      if (!t0) t0 = now;
      var t = Math.min(1, (now - t0) / dur);
      window.scrollTo(0, Math.round(from + delta * easeOut(t)));
      if (t < 1) {
        raf = requestAnimationFrame(frame);
      } else {
        raf = 0;
        docEl.style.scrollSnapType = ''; // 交还给 CSS 吸附
        scrolling = false;
      }
    }
    raf = requestAnimationFrame(frame);
  }

  // 手一碰（拖滚动条、触屏、改窗口大小）就撒手，别跟人抢
  ['touchstart', 'pointerdown'].forEach(function (ev) {
    window.addEventListener(ev, cancelTween, { passive: true });
  });
  window.addEventListener('resize', cancelTween);

  /* ------------------------------------------------ 滚轮：一次手势一屏 */
  var acc = 0;
  var accTimer = 0;

  function step(dy) {
    if (scrolling) {
      acc = 0;
      return;
    }
    acc += dy;
    clearTimeout(accTimer);
    // 触控板两指是一串小 delta，静默 40ms 才算一次完整手势
    accTimer = setTimeout(function () {
      var sum = acc;
      acc = 0;
      if (Math.abs(sum) < 12) return; // 抖一下不算
      goTo(current + (sum > 0 ? 1 : -1));
    }, 40);
  }

  window.addEventListener(
    'wheel',
    function (e) {
      if (e.ctrlKey) return; // 双指缩放交给系统
      // 横滑不掺和（触控板的左滑手势）
      if (Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
      e.preventDefault();

      var d = e.deltaY;
      if (e.deltaMode === 1) d *= 16; // 行
      else if (e.deltaMode === 2) d *= window.innerHeight; // 页
      step(d);
    },
    { passive: false }
  );

  // 演示页的滚轮转上来的（见 assets/demo/*.html 末尾那段）
  window.addEventListener('message', function (e) {
    var m = e.data;
    if (!m || m.pager !== 'wheel') return;
    var dy = Number(m.dy);
    if (!isFinite(dy)) return;
    step(Math.max(-240, Math.min(240, dy)));
  });

  /* ------------------------------------------------ 圆点 */
  var dots = panels.map(function (panel, i) {
    var head = panel.querySelector('h1, h2');
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'dots__dot';
    btn.setAttribute(
      'aria-label',
      '第 ' + (i + 1) + ' 屏' + (head ? '：' + head.textContent.replace(/\s+/g, '') : '')
    );
    btn.addEventListener('click', function () {
      goTo(i);
    });
    if (dotsBox) dotsBox.appendChild(btn);
    return btn;
  });

  /* ------------------------------------------------ 演示页：翻到才开播 */
  /* 三个演示都是「从第 0 秒开始演」的动画，提前加载等于白演。所以一开始
     不挂 src，翻到那屏才载入；离开就换回空白页，回来重新从头播。 */
  var frameEls = Array.prototype.slice.call(root.querySelectorAll('.demo__frame iframe'));

  frameEls.forEach(function (fr) {
    fr.addEventListener('load', function () {
      if (fr.getAttribute('data-live') === '1') fr.classList.add('is-ready');
    });
  });

  function syncDemos(i) {
    frameEls.forEach(function (fr) {
      var src = fr.getAttribute('data-src');
      if (!src) return;
      var owner = panels.indexOf(fr.closest ? fr.closest('[data-panel]') : null);
      if (owner === i) {
        fr.setAttribute('data-live', '1');
        fr.classList.remove('is-ready');
        fr.setAttribute('src', src);
      } else if (fr.getAttribute('src')) {
        fr.removeAttribute('data-live');
        fr.classList.remove('is-ready');
        fr.setAttribute('src', 'about:blank');
      }
    });
  }

  /* ------------------------------------------------ 当前屏 */
  var active = -1;

  var duoPanel = root.querySelector('.duo');
  var duoIndex = duoPanel ? panels.indexOf(duoPanel) : -1;

  /* 第五屏的壁纸卡里嵌着演示页 iframe：只有翻到这一屏、且海岛那张在前台时
     才挂 src，其余情况换回空白页，别在后台空转。 */
  function syncPickFrames(on) {
    var live = root.querySelector('[data-live-frame]');
    if (!live) return;
    var fr = live.querySelector('iframe');
    if (!fr) return;
    var want = on && live.classList.contains('is-on');
    var src = fr.getAttribute('data-src');
    if (want) {
      if (fr.getAttribute('src') !== src) fr.setAttribute('src', src);
    } else if (fr.getAttribute('src')) {
      fr.setAttribute('src', 'about:blank');
    }
  }

  function setActive(i) {
    current = i;
    if (i === active) return;
    active = i;
    dots.forEach(function (d, n) {
      d.classList.toggle('is-active', n === i);
      if (n === i) d.setAttribute('aria-current', 'true');
      else d.removeAttribute('aria-current');
    });
    if (chevron) chevron.classList.toggle('is-hidden', i === panels.length - 1);
    syncDemos(i);
    syncPickFrames(i === duoIndex);
  }

  if ('IntersectionObserver' in window) {
    // 谁占屏幕一半以上就是「当前屏」
    var watcher = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (e) {
          if (e.isIntersecting) setActive(panels.indexOf(e.target));
        });
      },
      { threshold: 0.55 }
    );
    panels.forEach(function (p) {
      watcher.observe(p);
    });
  } else {
    var onScroll = function () {
      var mid = window.scrollY + window.innerHeight * 0.5;
      var near = 0;
      panels.forEach(function (p, i) {
        if (topOf(i) <= mid) near = i;
      });
      setActive(near);
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
  }

  setActive(0);

  /* ------------------------------------------------ 首屏按钮 / 页内跳转 */
  root.addEventListener('click', function (e) {
    var el = e.target.closest ? e.target.closest('[data-goto]') : null;
    if (!el || !root.contains(el)) return;
    e.preventDefault();
    var n = parseInt(el.getAttribute('data-goto'), 10);
    if (isFinite(n)) goTo(n);
  });

  // 外部直接用 #p-1 这样的锚点进来，落在对应那屏
  var hash = /^#p-(\d+)$/.exec(location.hash || '');
  if (hash) {
    var at = parseInt(hash[1], 10);
    if (at >= 0 && at < panels.length) {
      setTimeout(function () {
        goTo(at);
      }, 60);
    }
  }

  /* ------------------------------------------------ 外观 / 主题切换 */
  Array.prototype.forEach.call(root.querySelectorAll('[data-pick]'), function (box) {
    var imgs = Array.prototype.slice.call(box.querySelectorAll('.pick__img'));
    if (!imgs.length) return;
    var nameEl = box.querySelector('[data-name]');
    var dotsBox = box.querySelector('[data-pick-dots]');
    var vid = box.querySelector('video');
    var idx = 0;

    var dotEls = imgs.map(function (im, i) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'pick__dot';
      b.setAttribute('aria-label', im.getAttribute('data-label') || '第 ' + (i + 1) + ' 个');
      b.addEventListener('click', function () {
        show(i);
      });
      if (dotsBox) dotsBox.appendChild(b);
      return b;
    });

    function show(i) {
      idx = (i + imgs.length) % imgs.length;
      imgs.forEach(function (im, n) {
        im.classList.toggle('is-on', n === idx);
      });
      dotEls.forEach(function (d, n) {
        d.classList.toggle('is-on', n === idx);
        if (n === idx) d.setAttribute('aria-current', 'true');
        else d.removeAttribute('aria-current');
      });
      if (nameEl) nameEl.textContent = imgs[idx].getAttribute('data-label') || '';

      // 视频只在它那张在前台时播
      if (vid) {
        if (imgs[idx].contains(vid)) {
          var p = vid.play();
          if (p && p.catch) p.catch(function () {});
        } else {
          vid.pause();
        }
      }
      syncPickFrames(active === duoIndex);
    }

    box.addEventListener('click', function (e) {
      var btn = e.target.closest ? e.target.closest('[data-step]') : null;
      if (!btn) return;
      show(idx + parseInt(btn.getAttribute('data-step'), 10));
    });

    show(0);
  });

  /* ------------------------------------------------ 待机动画 */
  /* 8 张原帧补成 24 张（每两张中间插 2 张，预乘 alpha 混合），30fps 播：
     一轮 0.8 秒，比原图 260ms 的阶梯顺，又不像 8 帧直接 30fps 那样赶。
     补间帧生成脚本见 conversation；帧名固定 pet-frame-00..23。 */
  var pet = document.getElementById('pet');
  if (pet && !reduce.matches) {
    var frames = [];
    for (var n = 0; n < 24; n++) {
      frames.push('assets/img/pet-frame-' + (n < 10 ? '0' + n : n) + '.png');
    }
    // 先全解一遍，换图时不闪
    frames.forEach(function (src) {
      var im = new Image();
      im.src = src;
    });
    var HOLD_MS = 1000 / 30; // 30fps
    var f = 0;
    var lastSwap = -1;
    (function tick(now) {
      if (lastSwap < 0) lastSwap = now;
      if (now - lastSwap >= HOLD_MS) {
        f = (f + 1) % frames.length;
        pet.src = frames[f];
        lastSwap = now;
      }
      requestAnimationFrame(tick);
    })(0);
  }
})();
