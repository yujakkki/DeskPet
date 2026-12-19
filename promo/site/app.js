/* =====================================================================
   DeskPet · 产品介绍页 · 行为层

   1. 一格一格：滚轮 / 触控板两指 = 一次手势只走一屏，中间不停。
      触屏和键盘交给 CSS 的 scroll-snap，手势更自然。
   2. 演示页里的滚轮：iframe 自己收不到父页面的滚动，所以每个演示页
      把 wheel 转成 postMessage 发上来，这里并入同一套「一次一屏」。
   3. 圆点索引：几屏生成几个点，点了跳过去；到底撤掉下箭头。
   4. 待机动画：Not Gwen 的待机 3 轮 + 一次 tap，87ms 一帧，
      一轮 8.4 秒。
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

  /* 首屏右上角的图标倾倒：翻回首页重新倒一遍（只在这一屏播） */
  var heroPanel = root.querySelector('.hero');
  var heroIndex = heroPanel ? panels.indexOf(heroPanel) : -1;
  var heroMess = root.querySelector('.hero__mess');

  function playHeroIntro(on) {
    if (!heroMess) return;
    heroMess.classList.remove('is-in');
    if (!on || reduce.matches) return;
    void heroMess.offsetWidth; // 强制回流，动画才会重播
    heroMess.classList.add('is-in');
  }

  /* 左上角那堆图标：32 个带文件名的像素图标，按 4 × 8 的格子排。
     离左上角越近越规整（正好落在格子上、不歪不糊不淡），越远抖动越大、
     角度越斜、越模糊越淡 —— 像一桌越摊越乱的文件。随机数用固定种子，
     每次刷新都是同一张「乱」法，不会忽好忽坏。 */
  var MESS_ART = {
    doc: '<rect x="4" y="2" width="12" height="16" fill="#17130f"/><rect x="5" y="3" width="10" height="14" fill="#ede7df"/><rect x="5" y="3" width="2" height="14" fill="#a9a099"/><rect x="8" y="6" width="5" height="2" fill="#588dc2"/><rect x="8" y="10" width="6" height="1" fill="#a9a099"/><rect x="8" y="12" width="6" height="1" fill="#a9a099"/><rect x="8" y="14" width="4" height="1" fill="#a9a099"/>',
    pdf: '<rect x="4" y="2" width="12" height="16" fill="#17130f"/><rect x="5" y="3" width="10" height="14" fill="#fcf5d7"/><rect x="10" y="3" width="5" height="5" fill="#c9793c"/><rect x="10" y="3" width="5" height="1" fill="#e0a061"/><rect x="6" y="9" width="7" height="2" fill="#8a4620"/><rect x="6" y="12" width="7" height="2" fill="#8a4620"/><rect x="6" y="15" width="4" height="1" fill="#8a4620"/>',
    txt: '<rect x="4" y="2" width="12" height="16" fill="#17130f"/><rect x="5" y="3" width="10" height="14" fill="#ffffff"/><rect x="5" y="3" width="10" height="2" fill="#a9a099"/><rect x="7" y="7" width="6" height="1" fill="#7a736a"/><rect x="7" y="9" width="6" height="1" fill="#7a736a"/><rect x="7" y="11" width="6" height="1" fill="#7a736a"/><rect x="7" y="13" width="4" height="1" fill="#7a736a"/>',
    img: '<rect x="2" y="4" width="16" height="12" fill="#17130f"/><rect x="3" y="5" width="14" height="10" fill="#ede7df"/><rect x="3" y="5" width="14" height="3" fill="#71a5d4"/><rect x="4" y="9" width="3" height="3" fill="#c9793c"/><rect x="4" y="13" width="3" height="1" fill="#588dc2"/><rect x="7" y="12" width="4" height="2" fill="#588dc2"/><rect x="11" y="11" width="5" height="3" fill="#71a5d4"/>',
    zip: '<rect x="3" y="4" width="14" height="13" fill="#17130f"/><rect x="4" y="5" width="12" height="11" fill="#c9793c"/><rect x="4" y="5" width="12" height="1" fill="#e0a061"/><rect x="9" y="5" width="2" height="11" fill="#8a4620"/><rect x="9" y="7" width="2" height="2" fill="#fcf5d7"/><rect x="9" y="10" width="2" height="2" fill="#fcf5d7"/><rect x="9" y="13" width="2" height="2" fill="#fcf5d7"/>',
    audio: '<rect x="7" y="3" width="2" height="2" fill="#17130f"/><rect x="9" y="4" width="6" height="2" fill="#17130f"/><rect x="13" y="2" width="2" height="7" fill="#17130f"/><rect x="7" y="5" width="2" height="10" fill="#17130f"/><rect x="4" y="13" width="5" height="4" fill="#17130f"/><rect x="5" y="13" width="2" height="2" fill="#c9793c"/>',
    video: '<rect x="2" y="4" width="16" height="12" fill="#17130f"/><rect x="3" y="5" width="14" height="10" fill="#2a251f"/><rect x="8" y="7" width="2" height="6" fill="#fcf5d7"/><rect x="10" y="8" width="2" height="4" fill="#fcf5d7"/><rect x="12" y="9" width="1" height="2" fill="#fcf5d7"/>',
    exe: '<rect x="2" y="3" width="16" height="14" fill="#17130f"/><rect x="3" y="4" width="14" height="12" fill="#ede7df"/><rect x="3" y="4" width="14" height="3" fill="#588dc2"/><rect x="3" y="4" width="14" height="1" fill="#71a5d4"/><rect x="4" y="9" width="12" height="6" fill="#fcf5d7"/><rect x="4" y="9" width="6" height="2" fill="#c9793c"/><rect x="15" y="5" width="1" height="1" fill="#17130f"/>',
    sheet: '<rect x="3" y="2" width="14" height="16" fill="#17130f"/><rect x="4" y="3" width="12" height="14" fill="#ede7df"/><rect x="4" y="3" width="12" height="3" fill="#c9793c"/><rect x="4" y="3" width="12" height="1" fill="#e0a061"/><rect x="7" y="8" width="1" height="8" fill="#a9a099"/><rect x="10" y="8" width="1" height="8" fill="#a9a099"/><rect x="13" y="8" width="1" height="8" fill="#a9a099"/><rect x="5" y="8" width="10" height="1" fill="#a9a099"/><rect x="5" y="11" width="10" height="1" fill="#a9a099"/><rect x="5" y="14" width="10" height="1" fill="#a9a099"/>',
    psd: '<rect x="2" y="2" width="16" height="16" fill="#17130f"/><rect x="3" y="3" width="14" height="14" fill="#588dc2"/><rect x="5" y="5" width="10" height="10" fill="#3f6f9e"/><rect x="7" y="7" width="6" height="6" fill="#ede7df"/><rect x="9" y="9" width="2" height="2" fill="#c9793c"/>',
    folder: '<rect x="2" y="4" width="8" height="1" fill="#17130f"/><rect x="1" y="5" width="1" height="1" fill="#17130f"/><rect x="1" y="6" width="18" height="11" fill="#17130f"/><rect x="2" y="7" width="16" height="9" fill="#c9793c"/><rect x="2" y="7" width="16" height="1" fill="#e0a061"/><rect x="2" y="15" width="16" height="1" fill="#8a4620"/><rect x="3" y="9" width="4" height="1" fill="#fcf5d7"/>'
  };

  var MESS_ITEMS = [
    ['方案.docx', 'doc'], ['照片.heic', 'img'], ['清单.txt', 'txt'], ['素材包.zip', 'zip'],
    ['录音.mp3', 'audio'], ['截图.png', 'img'], ['报表.xlsx', 'sheet'], ['合同.pdf', 'pdf'],
    ['简历.docx', 'doc'], ['笔记.md', 'txt'], ['视频.mp4', 'video'], ['安装包.exe', 'exe'],
    ['桌面.lnk', 'exe'], ['音乐.wav', 'audio'], ['图片.jpg', 'img'], ['备份.rar', 'zip'],
    ['草稿.doc', 'doc'], ['数据.csv', 'sheet'], ['地图.png', 'img'], ['字体.ttf', 'doc'],
    ['脚本.py', 'exe'], ['配置.json', 'txt'], ['作品.psd', 'psd'], ['附件.eml', 'doc'],
    ['待办.txt', 'txt'], ['发票.pdf', 'pdf'], ['电影.mkv', 'video'], ['图标.ico', 'img'],
    ['素材源.zip', 'zip'], ['访谈.m4a', 'audio'], ['演示.pptx', 'doc'], ['表格.xls', 'sheet'],
    ['快照.raw', 'img'], ['设计稿.ai', 'psd'], ['账本.xls', 'sheet'], ['字幕.srt', 'txt'],
    ['录屏.avi', 'video'], ['组件.fig', 'psd'], ['密钥.pem', 'txt'], ['旧版.dmg', 'exe'],
    ['扫描件.pdf', 'pdf'], ['周报.docx', 'doc'], ['网页.html', 'txt'], ['壁纸.jpg', 'img'],
    ['安装包.msi', 'exe'], ['词典.json', 'txt'], ['相册.rar', 'zip'], ['混音.wav', 'audio']
  ];

  (function buildMess() {
    if (!heroMess) return;
    var W = 460; // 三角区：沿上边 460、沿左边 770，斜边连起来
    var H = 770;
    var CELL_X = 88;
    var CELL_Y = 74;
    var seed = 20261209;
    var seq = 0;
    function rnd() {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      return seed / 4294967296;
    }
    for (var row = 0; row * CELL_Y < H; row++) {
      for (var col = 0; col * CELL_X < W; col++) {
        var cx = col * CELL_X;
        var cy = row * CELL_Y;
        // 0 = 紧贴左上角，1 = 正好压在斜边上
        var d = cx / W + cy / H;
        if (d > 1) break; // 斜边外面不要
        // 越靠斜边越挤：一格从 1 个涨到 5 个，叠成一团
        var count = 1 + Math.round(d * d * 4);
        for (var k = 0; k < count; k++) {
          var item = document.createElement('span');
          item.className = 'mess__item';
          // 越乱偏移越大，格子只在角上还看得出来
          var jx = (rnd() - 0.5) * 40 * Math.pow(d, 1.6) + (k ? (rnd() - 0.5) * 46 : 0);
          var jy = (rnd() - 0.5) * 34 * Math.pow(d, 1.6) + (k ? (rnd() - 0.5) * 40 : 0);
          item.style.cssText =
            '--x:' + Math.round(cx + jx) + 'px;' +
            '--y:' + Math.round(cy + jy) + 'px;' +
            '--r:' + ((rnd() * 2 - 1) * 172 * Math.pow(d, 2.2)).toFixed(1) + 'deg;' +
            '--b:' + (d * d * 2.6).toFixed(2) + 'px;' +
            '--o:' + (1 - d * 0.86).toFixed(2) + ';' +
            '--d:' + (d * 0.85 + rnd() * 0.15).toFixed(2) + 's;';
          var art = MESS_ITEMS[seq++ % MESS_ITEMS.length];
          item.innerHTML =
            '<svg viewBox="0 0 20 20" shape-rendering="crispEdges" aria-hidden="true">' +
            (MESS_ART[art[1]] || MESS_ART.doc) +
            '</svg><span class="mess__name">' + art[0] + '</span>';
          heroMess.appendChild(item);
        }
      }
    }
  })();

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
    playHeroIntro(i === heroIndex);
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

    // 手机上左右箭头挤在画面边上，改成直接左右滑
    var stage = box.querySelector('.pick__stage');
    if (stage) {
      var startX = null;
      stage.addEventListener('pointerdown', function (e) {
        if (e.pointerType === 'mouse') return;
        startX = e.clientX;
      });
      stage.addEventListener('pointerup', function (e) {
        if (startX === null) return;
        var dx = e.clientX - startX;
        startX = null;
        if (Math.abs(dx) < 36) return;
        show(idx + (dx < 0 ? 1 : -1));
      });
      stage.addEventListener('pointercancel', function () {
        startX = null;
      });
    }

    show(0);
  });

  /* ------------------------------------------------ 待机动画 */
  /* Not Gwen：待机 24 帧循环，每 3 轮插一次 tap（8.4 秒一轮）；
     点她一下立刻播一整段 tap，播完回到待机。帧率照皮肤配置 87ms。
     以前边播边换 src，图还没解码完就显示上一帧，看起来像「卡停」。
     现在：整段帧全部下载完才开播；Image 引用一直握着（被 GC 掉会让
     请求作废、下次换图重新下载）；帧号按经过时间算，掉帧后自动追平。 */
  var pet = document.getElementById('pet');
  if (pet && !reduce.matches && heroPanel) {
    var CLIP_LEN = 24;
    var FRAME_MS = 87;
    var idleFrames = [];
    var tapFrames = [];
    var ready = 0;
    var TOTAL = CLIP_LEN * 2;
    var cur = idleFrames; // 正在播的那一组
    var f = -1; // 组内帧号
    var last = 0;
    var rafId = 0;
    var visible = true;
    var idleRounds = 0; // 待机播了几轮，到 3 轮自动来一次 tap
    var want = false; // 用户点了，下一轮结算时切 tap

    function frameSrc(group, i) {
      return 'assets/img/pet-ng-' + group + '-' + (i < 10 ? '0' + i : i) + '.png';
    }

    function advance() {
      f++;
      if (f >= CLIP_LEN) {
        f = 0;
        if (cur === tapFrames) {
          cur = idleFrames;
        } else if (want || idleRounds >= 2) {
          want = false;
          idleRounds = 0;
          cur = tapFrames;
        } else {
          idleRounds++;
        }
      }
      pet.src = cur[f].src;
    }

    function loop(now) {
      if (!last) last = now;
      var steps = Math.floor((now - last) / FRAME_MS);
      if (steps > 0) {
        last += steps * FRAME_MS;
        // 掉帧时最多补 3 帧，免得一下跳过整段动作
        steps = Math.min(steps, 3);
        while (steps--) advance();
      }
      rafId = requestAnimationFrame(loop);
    }

    function start() {
      if (rafId || !visible || ready < TOTAL) return;
      last = 0;
      rafId = requestAnimationFrame(loop);
    }

    function stop() {
      if (rafId) cancelAnimationFrame(rafId);
      rafId = 0;
    }

    // 点一下：立刻从 tap 第一帧开始播，播完自动回待机
    function poke() {
      if (cur === tapFrames) return; // 正在播就不打断
      want = false;
      idleRounds = 0;
      cur = tapFrames;
      f = 0;
      pet.src = cur[f].src;
      last = 0;
      start();
    }
    pet.addEventListener('click', poke);

    ['idle', 'tap'].forEach(function (group) {
      var list = group === 'idle' ? idleFrames : tapFrames;
      for (var n = 0; n < CLIP_LEN; n++) {
        (function (i) {
          var im = new Image();
          im.onload = im.onerror = function () {
            ready++;
            start();
          };
          im.src = frameSrc(group, i);
          list.push(im);
        })(n);
      }
    });

    // 翻到别的屏就停，省 CPU；翻回首页接着播
    if ('IntersectionObserver' in window) {
      new IntersectionObserver(
        function (entries) {
          entries.forEach(function (e) {
            visible = e.isIntersecting;
            if (visible) start();
            else stop();
          });
        },
        { threshold: 0.3 }
      ).observe(heroPanel);
    }
  }
})();
