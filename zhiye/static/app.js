/* 知页 · 前端应用（无构建，原生 JavaScript） */
(function () {
  'use strict';

  var state = {
    meta: null,
    settings: null,
    stats: null,
    documents: [],
    currentDoc: null,
    annotations: [],
    questions: [],
    questionFilter: { doc_id: '', type: '', search: '' },
    questionDrafts: {},
    questionFeedback: {},
    dialogues: [],
    dialogue: null,
    chatSending: false,
    selection: null,
    uploading: false,
    view: 'library',
    navHistory: [],
    readerFont: 18,
    docSearch: '',
    folders: [],
    folderFilter: '',
    theme: 'light',
    readerLayout: 'page',
    questionRequestSeq: 0,
    dialoguesLoaded: false,
    sync: {
      info: null
    },
    update: {
      info: null,
      checking: false,
      action: '',
      autoInstall: false,
      pollToken: 0,
      pollTimer: null,
      pollFailures: 0,
      pollErrorShown: false,
      dismissedVersion: ''
    },
    vocab: {
      overview: null,
      overviewError: '',
      loadingOverview: false,
      overviewSeq: 0,
      level: 'junior',
      mode: 'en2zh',
      review: false,
      question: null,
      result: null,
      selected: '',
      hintShown: false,
      loadingQuestion: false,
      submitting: false,
      requestSeq: 0,
      draftText: '',
      draftSentence: '',
      emptyTitle: '',
      emptyText: '',
      emptyAction: '',
      canStart: false
    },
    notes: {
      items: [],
      activeId: null,
      loaded: false,
      loading: false,
      dirty: false,
      changeSeq: 0,
      saveTimer: null,
      flushPromise: null
    },
    readerRestoring: false,
    dialogueLoading: false,
    modalStack: [],
    ink: {
      docId: null,
      pages: {},
      mode: false,
      tool: 'draw',
      color: 'ink',
      width: 2.5,
      layout: null,
      activeStroke: null,
      history: [],
      dirty: false,
      saving: false,
      saveAgain: false,
      savePromise: null,
      saveTimer: null
    },
    mindmap: {
      docId: null,
      title: '',
      nodes: [],
      source: 'manual',
      backView: 'library',
      selectedId: null,
      zoom: 1,
      panX: 0,
      panY: 0,
      dirty: false,
      saving: false,
      saveAgain: false,
      savePromise: null,
      saveTimer: null,
      saveError: false,
      loading: false,
      generating: false,
      needsFit: true
    }
  };

  var progressTimer = null;
  var progressDirty = false;
  var progressDwellTimer = null;
  var progressSaveSeq = 0;
  var readerLiveProgress = 0;
  var PROGRESS_DWELL_MS = 1200;
  var scrollFrame = 0;
  var dragDepth = 0;
  var busyButtons = typeof WeakMap === 'function' ? new WeakMap() : null;
  var inkRedrawFrame = 0;
  var inkPointerId = null;
  var inkTouchId = null;
  var inkMouseDown = false;
  var inkLastClient = null;
  var selectionGuardUntil = 0;
  var pageTouchStart = null;
  var readerSwipeSuppressUntil = 0;
  var nativePagingSyncLast = null;
  var MINDMAP_ROOT_WIDTH = 212;
  var MINDMAP_NODE_WIDTH = 184;
  var MINDMAP_H_GAP = 68;
  var MINDMAP_V_GAP = 16;
  var MINDMAP_MIN_ZOOM = 0.25;
  var MINDMAP_MAX_ZOOM = 2;
  var MINDMAP_FIT_MAX_ZOOM = 1.1;
  var MINDMAP_SAVE_DELAY = 800;
  var MINDMAP_COLORS = ['green', 'blue', 'amber', 'red', 'purple', 'teal'];
  var MINDMAP_MAX_NODES = 200;
  var mindmapReturnScrollY = 0;
  var mindmapNodeEls = {};
  var mindmapNodeHeights = {};
  var mindmapEdgeEls = [];
  var mindmapPointers = {};
  var mindmapPinch = null;
  var mindmapDrag = null;
  var mindmapPan = null;
  var mindmapNodeSeq = 0;
  var mindmapGenerateSeq = 0;
  var syncPollTimer = null;
  var syncInfoSeq = 0;
  var notesLoadSeq = 0;

  function byId(id) {
    return document.getElementById(id);
  }

  function esc(value) {
    var map = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
    return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, function (ch) {
      return map[ch];
    });
  }

  function icon(name) {
    return '<svg class="icon" aria-hidden="true"><use href="#i-' + name + '"></use></svg>';
  }

  function cpLen(text) {
    return Array.from(String(text || '')).length;
  }

  function cpSlice(text, start, end) {
    return Array.from(String(text || '')).slice(start, end).join('');
  }

  function nl2br(text) {
    return esc(text).replace(/\r\n?|\n/g, '<br>');
  }

  function formatNumber(value) {
    var n = Number(value);
    if (!isFinite(n)) return '0';
    return n.toLocaleString('zh-CN');
  }

  function fileSize(bytes) {
    var n = Number(bytes);
    if (!isFinite(n) || n <= 0) return '0 B';
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
    return (n / 1024 / 1024).toFixed(1) + ' MB';
  }

  function parseDate(value) {
    if (!value) return null;
    var s = String(value).trim();
    if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(s)) s = s.replace(' ', 'T');
    var d = new Date(s);
    return isNaN(d.getTime()) ? null : d;
  }

  function pad2(n) {
    return n < 10 ? '0' + n : String(n);
  }

  function formatDate(value) {
    var d = parseDate(value);
    if (!d) return '';
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
  }

  function formatDateTime(value) {
    var d = parseDate(value);
    if (!d) return '';
    return formatDate(d) + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }

  function relTime(value) {
    var d = parseDate(value);
    if (!d) return '';
    var diff = Date.now() - d.getTime();
    if (diff < 0) diff = 0;
    var minute = 60000;
    var hour = 3600000;
    var day = 86400000;
    if (diff < minute) return '刚刚';
    if (diff < hour) return Math.floor(diff / minute) + ' 分钟前';
    if (diff < day) return Math.floor(diff / hour) + ' 小时前';
    if (diff < day * 7) return Math.floor(diff / day) + ' 天前';
    return formatDate(value);
  }

  function safeHttpUrl(value) {
    var s = String(value || '').trim();
    if (!s) return '';
    try {
      var u = new URL(s, window.location.href);
      if (u.protocol !== 'http:' && u.protocol !== 'https:') return '';
      return u.href;
    } catch (e) {
      return '';
    }
  }

  function rawExt(value) {
    var s = String(value || '').trim().toLowerCase();
    if (!s) return '';
    var idx = s.lastIndexOf('.');
    if (idx >= 0) s = s.slice(idx);
    else s = '.' + s;
    return s;
  }

  function extClass(value) {
    var ext = rawExt(value).replace('.', '');
    if (ext === 'htm') ext = 'html';
    if (ext === 'doc') ext = 'docx';
    if (ext === 'ppt') ext = 'pptx';
    if (['pdf', 'epub', 'docx', 'pptx', 'txt', 'md', 'html'].indexOf(ext) === -1) return 'txt';
    return ext;
  }

  function extLabel(value) {
    var raw = rawExt(value);
    var formats = state.meta && state.meta.formats ? state.meta.formats : {};
    if (formats[raw]) return formats[raw];
    return raw ? raw.slice(1).toUpperCase() : '文件';
  }

  function setFormMessage(el, text, type) {
    if (!el) return;
    if (!text) {
      el.hidden = true;
      el.textContent = '';
      el.className = 'form-message';
      return;
    }
    el.hidden = false;
    el.className = 'form-message ' + (type || 'info');
    el.textContent = text;
  }

  function api(path, options) {
    options = options || {};
    var controller = new AbortController();
    var timeout = typeof options.timeout === 'number' ? options.timeout : 60000;
    var timer = setTimeout(function () { controller.abort(); }, timeout);
    var config = {
      method: options.method || 'GET',
      signal: controller.signal,
      headers: {}
    };
    if (options.body !== undefined && options.body !== null) {
      if (options.body instanceof FormData) {
        config.body = options.body;
      } else {
        config.headers['Content-Type'] = 'application/json';
        config.body = JSON.stringify(options.body);
      }
    }
    return fetch(path, config).then(function (res) {
      return res.text().then(function (text) {
        var data = null;
        if (text) {
          try { data = JSON.parse(text); }
          catch (e) { data = text; }
        }
        if (!res.ok) {
          var detail = data && data.detail !== undefined ? data.detail : data;
          if (Array.isArray(detail)) {
            detail = detail.map(function (item) {
              return item && (item.msg || item.message) ? (item.msg || item.message) : String(item);
            }).join('；');
          } else if (detail && typeof detail === 'object') {
            detail = detail.message || detail.msg || JSON.stringify(detail);
          }
          throw new Error(detail ? String(detail) : '请求失败（' + res.status + '）');
        }
        return data;
      });
    }).catch(function (err) {
      if (err && err.name === 'AbortError') throw new Error('请求超时了，请稍后重试。');
      if (err instanceof TypeError) throw new Error('无法连接到知页后端，请确认程序仍在运行。');
      throw err;
    }).finally(function () {
      clearTimeout(timer);
    });
  }

  function toast(message, type) {
    var root = byId('toast-root');
    if (!root || !message) return;
    var el = document.createElement('div');
    el.className = 'toast' + (type ? ' ' + type : '');
    el.textContent = message;
    root.appendChild(el);
    while (root.children.length > 3) root.removeChild(root.firstChild);
    setTimeout(function () {
      el.classList.add('leaving');
      setTimeout(function () {
        if (el.parentNode) el.parentNode.removeChild(el);
      }, 260);
    }, 3600);
  }

  function setBusy(btn, busy, label) {
    if (!btn) return;
    if (busy) {
      if (!btn._busyOriginal) {
        btn._busyOriginal = { html: btn.innerHTML, disabled: btn.disabled };
      }
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner small"></span>' + (label ? ' <span>' + esc(label) + '</span>' : '');
    } else {
      var original = btn._busyOriginal;
      if (original) {
        btn.disabled = original.disabled;
        btn.innerHTML = original.html;
        btn._busyOriginal = null;
      } else {
        btn.disabled = false;
      }
    }
  }

  function openModal(options) {
    options = options || {};
    var root = byId('modal-root');
    if (!root) return null;
    hideSelectionToolbar(true);
    var backdrop = document.createElement('div');
    backdrop.className = 'modal-backdrop';
    var sizeClass = options.size === 'wide' ? ' wide' : (options.size === 'small' ? ' small' : '');
    backdrop.innerHTML =
      '<section class="modal' + sizeClass + '" role="dialog" aria-modal="true">' +
        '<div class="modal-head">' +
          '<div>' +
            (options.eyebrow ? '<p class="eyebrow">' + esc(options.eyebrow) + '</p>' : '') +
            '<h2>' + esc(options.title || '') + '</h2>' +
          '</div>' +
          '<button type="button" class="icon-btn" data-modal-close aria-label="关闭">' + icon('x') + '</button>' +
        '</div>' +
        '<div class="modal-body"></div>' +
      '</section>';
    var modal = backdrop.querySelector('.modal');
    var body = backdrop.querySelector('.modal-body');
    if (options.body instanceof Node) body.appendChild(options.body);
    else body.innerHTML = options.body || '';
    root.appendChild(backdrop);

    var entry = {
      backdrop: backdrop,
      modal: modal,
      token: null,
      onClose: typeof options.onClose === 'function' ? options.onClose : null,
      locked: false
    };
    var token = {
      isOpen: function () {
        return state.modalStack.indexOf(entry) !== -1;
      },
      close: function (silent) {
        closeModal(token, silent);
      },
      lock: function (locked) {
        entry.locked = locked !== false;
      },
      modal: modal,
      body: body
    };
    entry.token = token;
    state.modalStack.push(entry);
    document.body.classList.add('modal-open');
    syncNativePaging();

    backdrop.addEventListener('click', function (e) {
      if (e.target === backdrop) closeModal(token);
    });
    backdrop.addEventListener('click', function (e) {
      var closer = e.target.closest ? e.target.closest('[data-modal-close]') : null;
      if (closer) {
        e.preventDefault();
        closeModal(token);
      }
    });

    if (typeof options.onMount === 'function') {
      try { options.onMount(body, token); }
      catch (err) { console.error('弹窗初始化失败', err); }
    }

    if (options.autofocus !== false) {
      setTimeout(function () {
        if (!token.isOpen()) return;
        var target = body.querySelector('input:not([type="hidden"]):not([disabled]), textarea:not([disabled]), select:not([disabled])');
        if (!target) target = modal.querySelector('[data-modal-close]');
        if (target) {
          try { target.focus(); } catch (e) {}
        }
      }, 40);
    }
    return token;
  }

  function closeModal(token, silent) {
    if (!token) return false;
    for (var i = state.modalStack.length - 1; i >= 0; i--) {
      var entry = state.modalStack[i];
      if (entry.token !== token) continue;
      if (entry.locked) return false;
      state.modalStack.splice(i, 1);
      if (entry.backdrop.parentNode) entry.backdrop.parentNode.removeChild(entry.backdrop);
      if (!state.modalStack.length) document.body.classList.remove('modal-open');
      syncNativePaging();
      if (!silent && typeof entry.onClose === 'function') {
        try { entry.onClose(); } catch (err) { console.error('弹窗关闭回调失败', err); }
      }
      return true;
    }
    return false;
  }

  function closeAllModals() {
    var guard = 0;
    while (state.modalStack.length && guard < 30) {
      guard++;
      var entry = state.modalStack[state.modalStack.length - 1];
      entry.locked = false;
      closeModal(entry.token);
    }
  }

  function confirmDialog(options) {
    options = options || {};
    return new Promise(function (resolve) {
      var settled = false;
      function settle(value) {
        if (settled) return;
        settled = true;
        resolve(value);
      }
      var token = openModal({
        title: options.title || '请确认',
        size: 'small',
        autofocus: false,
        body:
          '<p class="modal-confirm-text">' + esc(options.message || '') + '</p>' +
          '<div class="modal-actions">' +
            '<button type="button" class="btn ghost" data-modal-close>' + esc(options.cancelText || '取消') + '</button>' +
            '<button type="button" class="btn ' + (options.danger ? 'danger' : 'primary') + '" data-confirm-ok>' + esc(options.confirmText || '确定') + '</button>' +
          '</div>',
        onClose: function () {
          settle(false);
        },
        onMount: function (body, tok) {
          var ok = body.querySelector('[data-confirm-ok]');
          if (ok) ok.addEventListener('click', function () {
            settle(true);
            tok.close();
          });
        }
      });
      if (!token) settle(false);
    });
  }

  function hideSelectionToolbar(force) {
    if (!force && Date.now() < selectionGuardUntil) return;
    var bar = byId('selection-toolbar');
    if (bar) bar.hidden = true;
    state.selection = null;
  }

  function isAIConfigured() {
    return !!(state.settings && state.settings.ai_configured);
  }

  function updateAIStatus() {
    var ready = isAIConfigured();
    var dot = byId('ai-status-dot');
    if (dot) {
      dot.classList.toggle('on', ready);
      dot.classList.toggle('off', !ready);
    }
    var text = byId('ai-status-text');
    if (text) text.textContent = ready ? 'AI 已连接' : 'AI 未配置';
    var sub = byId('ai-status-sub');
    if (sub) sub.textContent = ready ? '翻译 · 出题 · 对话 · 导图' : '点击填写 API Key';
    var navDot = byId('nav-ai-dot');
    if (navDot) navDot.hidden = ready;
    var card = byId('sidebar-ai-card');
    if (card) card.setAttribute('aria-label', ready ? 'AI 已配置，点击打开设置' : 'AI 未配置，点击填写 API Key');
  }

  function renderStats() {
    var s = state.stats || {};
    var setText = function (id, value) {
      var el = byId(id);
      if (el) el.textContent = value;
    };
    setText('stat-docs', formatNumber(s.documents || 0));
    setText('stat-annotations', formatNumber(s.annotations || 0));
    setText('stat-questions', formatNumber(s.questions || 0));
    var attempts = Number(s.attempts || 0);
    var correct = Number(s.correct_attempts || 0);
    setText('stat-accuracy', attempts > 0 ? Math.round((correct / attempts) * 100) + '%' : '—');
    var navCount = byId('nav-q-count');
    if (navCount) {
      var count = Number(s.questions || 0);
      navCount.textContent = String(count);
      navCount.hidden = count <= 0;
    }
  }

  function loadTheme() {
    try { return window.localStorage.getItem('zhiye.theme') === 'dark' ? 'dark' : 'light'; }
    catch (e) { return 'light'; }
  }

  function applyTheme(theme) {
    theme = theme === 'dark' ? 'dark' : 'light';
    state.theme = theme;
    if (theme === 'dark') document.documentElement.setAttribute('data-theme', 'dark');
    else document.documentElement.removeAttribute('data-theme');
    document.documentElement.style.colorScheme = theme;
    var meta = byId('theme-color-meta');
    if (meta) meta.setAttribute('content', theme === 'dark' ? '#121813' : '#f5f0e6');
    var btn = byId('theme-toggle');
    if (btn) {
      btn.setAttribute('aria-pressed', theme === 'dark' ? 'true' : 'false');
      btn.setAttribute('title', theme === 'dark' ? '切换到日间模式' : '切换到夜间模式');
      btn.setAttribute('aria-label', theme === 'dark' ? '切换到日间模式' : '切换到夜间模式');
      var use = btn.querySelector('use');
      if (use) use.setAttribute('href', theme === 'dark' ? '#i-sun' : '#i-moon');
    }
    var label = byId('theme-toggle-label');
    if (label) label.textContent = theme === 'dark' ? '日间模式' : '夜间模式';
    if (state.view === 'reader' && state.currentDoc) queueInkRedraw();
  }

  function toggleTheme() {
    var next = state.theme === 'dark' ? 'light' : 'dark';
    applyTheme(next);
    try { window.localStorage.setItem('zhiye.theme', next); } catch (e) {}
  }

  function folderById(id) {
    var folders = state.folders || [];
    for (var i = 0; i < folders.length; i++) {
      if (folders[i].id === id) return folders[i];
    }
    return null;
  }

  function folderNameOf(id) {
    var folder = folderById(id);
    return folder ? folder.name : '';
  }

  function currentUploadFolderId() {
    if (!state.folderFilter || state.folderFilter === '__unfiled__') return null;
    return folderById(state.folderFilter) ? state.folderFilter : null;
  }

  function refreshFolders() {
    return api('/api/folders').then(function (data) {
      state.folders = data && Array.isArray(data.folders) ? data.folders : [];
      if (state.folderFilter && state.folderFilter !== '__unfiled__' && !folderById(state.folderFilter)) {
        state.folderFilter = '';
      }
      if (state.view === 'library') renderLibrary();
      return state.folders;
    }).catch(function (err) {
      console.warn('刷新文件夹失败', err);
    });
  }

  function renderFolderBar() {
    var tabs = byId('folder-tabs');
    if (!tabs) return;
    var docs = state.documents || [];
    var folders = state.folders || [];
    var total = docs.length;
    var unfiled = docs.filter(function (doc) { return !doc.folder_id; }).length;
    var html =
      '<button type="button" class="folder-tab' + (!state.folderFilter ? ' active' : '') + '" data-folder-filter="">全部<span class="folder-count">' + total + '</span></button>';
    folders.forEach(function (folder) {
      var count = docs.filter(function (doc) { return doc.folder_id === folder.id; }).length;
      html +=
        '<button type="button" class="folder-tab' + (state.folderFilter === folder.id ? ' active' : '') + '" data-folder-filter="' + esc(folder.id) + '">' +
          icon('folder') + '<span class="folder-tab-name">' + esc(folder.name) + '</span><span class="folder-count">' + count + '</span>' +
        '</button>';
    });
    html +=
      '<button type="button" class="folder-tab' + (state.folderFilter === '__unfiled__' ? ' active' : '') + '" data-folder-filter="__unfiled__">未分类<span class="folder-count">' + unfiled + '</span></button>';
    tabs.innerHTML = html;
    var hint = byId('folder-hint');
    if (hint) {
      var text = '';
      if (state.folderFilter === '__unfiled__') text = '新导入的资料会放入“未分类”。';
      else if (state.folderFilter) text = '新导入的资料会放入“' + folderNameOf(state.folderFilter) + '”。';
      hint.textContent = text;
      hint.hidden = !text;
    }
  }

  function folderManagerRowHtml(folder) {
    var count = (state.documents || []).filter(function (doc) { return doc.folder_id === folder.id; }).length;
    return (
      '<div class="folder-manage-row" data-folder-id="' + esc(folder.id) + '">' +
        '<input type="text" class="folder-name-input" maxlength="30" value="' + esc(folder.name) + '" aria-label="文件夹名称">' +
        '<span class="folder-manage-count">' + count + ' 份</span>' +
        '<button type="button" class="btn ghost folder-row-btn" data-folder-rename>保存</button>' +
        '<button type="button" class="btn ghost danger-ghost folder-row-btn" data-folder-delete>删除</button>' +
      '</div>'
    );
  }

  function renderFolderManager(body) {
    var list = body.querySelector('#folder-manage-list');
    if (!list) return;
    var folders = state.folders || [];
    list.innerHTML = folders.length
      ? folders.map(folderManagerRowHtml).join('')
      : '<p class="field-hint">还没有文件夹，先在上方新建一个。</p>';
  }

  function openFolderManager() {
    openModal({
      title: '管理文件夹',
      eyebrow: '书架分类',
      size: 'wide',
      body:
        '<p class="field-hint">资料只能放在一个文件夹里；删除文件夹不会删除资料，资料会回到“未分类”。</p>' +
        '<div class="folder-create-row">' +
          '<input id="new-folder-name" type="text" maxlength="30" placeholder="新文件夹名称" aria-label="新文件夹名称">' +
          '<button type="button" class="btn primary" id="create-folder-btn">新建文件夹</button>' +
        '</div>' +
        '<div class="folder-manage-list" id="folder-manage-list"></div>',
      onMount: function (body, token) {
        renderFolderManager(body);
        body.addEventListener('click', async function (e) {
          var target = e.target.closest ? e.target.closest('button') : null;
          if (!target) return;
          if (target.id === 'create-folder-btn') {
            var input = body.querySelector('#new-folder-name');
            var name = input ? input.value.trim() : '';
            if (!name) {
              toast('请先输入文件夹名称。', 'info');
              if (input) input.focus();
              return;
            }
            if (busyButtons && busyButtons.get(target)) return;
            setBusy(target, true, '创建中…');
            try {
              await api('/api/folders', { method: 'POST', body: { name: name } });
              await refreshFolders();
              renderFolderManager(body);
              if (input) input.value = '';
              toast('文件夹已创建', 'success');
            } catch (err) {
              toast(err.message || '创建文件夹失败', 'error');
            } finally {
              setBusy(target, false);
            }
            return;
          }
          var row = target.closest('.folder-manage-row');
          if (!row) return;
          var folderId = row.getAttribute('data-folder-id');
          if (target.hasAttribute('data-folder-rename')) {
            var nameInput = row.querySelector('.folder-name-input');
            var newName = nameInput ? nameInput.value.trim() : '';
            if (!newName) {
              toast('文件夹名称不能为空。', 'info');
              if (nameInput) nameInput.focus();
              return;
            }
            if (busyButtons && busyButtons.get(target)) return;
            setBusy(target, true, '保存中…');
            try {
              await api('/api/folders/' + encodeURIComponent(folderId), { method: 'PATCH', body: { name: newName } });
              await refreshFolders();
              renderFolderManager(body);
              toast('文件夹已重命名', 'success');
            } catch (err) {
              toast(err.message || '重命名失败', 'error');
            } finally {
              setBusy(target, false);
            }
            return;
          }
          if (target.hasAttribute('data-folder-delete')) {
            var folder = folderById(folderId);
            var count = (state.documents || []).filter(function (doc) { return doc.folder_id === folderId; }).length;
            var ok = await confirmDialog({
              title: '删除这个文件夹？',
              message: '“' + (folder ? folder.name : '文件夹') + '”将被删除。' +
                (count ? '里面的 ' + count + ' 份资料会移到“未分类”，资料和批注都不会删除。' : '文件夹是空的。'),
              confirmText: '删除文件夹',
              danger: true
            });
            if (!ok) return;
            if (busyButtons && busyButtons.get(target)) return;
            setBusy(target, true, '删除中…');
            try {
              var result = await api('/api/folders/' + encodeURIComponent(folderId), { method: 'DELETE' });
              if (state.folderFilter === folderId) state.folderFilter = '';
              await refreshDocuments();
              await refreshFolders();
              renderFolderManager(body);
              toast(result && result.moved_documents
                ? '文件夹已删除，' + result.moved_documents + ' 份资料已移到未分类'
                : '文件夹已删除', 'success');
            } catch (err) {
              toast(err.message || '删除文件夹失败', 'error');
            } finally {
              setBusy(target, false);
            }
          }
        });
        body.addEventListener('keydown', function (e) {
          if (e.key !== 'Enter') return;
          var t = e.target;
          if (t && t.id === 'new-folder-name') {
            e.preventDefault();
            var createBtn = body.querySelector('#create-folder-btn');
            if (createBtn) createBtn.click();
          } else if (t && t.classList.contains('folder-name-input')) {
            var row = t.closest('.folder-manage-row');
            var saveBtn = row ? row.querySelector('[data-folder-rename]') : null;
            if (saveBtn) {
              e.preventDefault();
              saveBtn.click();
            }
          }
        });
      }
    });
  }

  function openMoveFolderDialog(id) {
    var doc = state.documents.filter(function (d) { return d.id === id; })[0];
    if (!doc) return;
    var current = doc.folder_id || '';
    var options = [{ id: '', name: '未分类' }].concat((state.folders || []).map(function (folder) {
      return { id: folder.id, name: folder.name };
    }));
    var rows = options.map(function (opt) {
      var active = current === opt.id;
      return (
        '<button type="button" class="folder-pick' + (active ? ' active' : '') + '" data-move-target="' + esc(opt.id) + '" aria-pressed="' + (active ? 'true' : 'false') + '">' +
          icon(opt.id ? 'folder' : 'file') + '<span class="folder-pick-name">' + esc(opt.name) + '</span>' + (active ? icon('check') : '') +
        '</button>'
      );
    }).join('');
    openModal({
      title: '移动到文件夹',
      eyebrow: doc.title || '资料',
      size: 'small',
      body:
        '<p class="field-hint">选择这份资料要放入的文件夹。</p>' +
        '<div class="folder-pick-list">' + rows + '</div>',
      onMount: function (body, token) {
        body.addEventListener('click', async function (e) {
          var btn = e.target.closest ? e.target.closest('[data-move-target]') : null;
          if (!btn) return;
          var targetId = btn.getAttribute('data-move-target') || '';
          if (targetId === (doc.folder_id || '')) {
            token.close();
            return;
          }
          if (busyButtons && busyButtons.get(btn)) return;
          setBusy(btn, true);
          try {
            await api('/api/documents/' + encodeURIComponent(doc.id) + '/folder', { method: 'PATCH', body: { folder_id: targetId || null } });
            doc.folder_id = targetId || null;
            if (state.currentDoc && state.currentDoc.id === doc.id) state.currentDoc.folder_id = targetId || null;
            await refreshFolders();
            if (state.view === 'library') renderLibrary();
            token.close();
            toast('已移动到“' + (folderNameOf(targetId) || '未分类') + '”', 'success');
          } catch (err) {
            toast(err.message || '移动失败', 'error');
            setBusy(btn, false);
          }
        });
      }
    });
  }

  function refreshStats() {
    return api('/api/stats').then(function (data) {
      state.stats = data;
      renderStats();
      return data;
    }).catch(function (err) {
      console.warn('刷新统计失败', err);
    });
  }

  function refreshDocuments() {
    return api('/api/documents').then(function (data) {
      state.documents = data.documents || [];
      if (state.currentDoc) {
        var match = state.documents.filter(function (d) { return d.id === state.currentDoc.id; })[0];
        if (match) {
          ['last_opened_at', 'annotation_count', 'question_count', 'title', 'folder_id'].forEach(function (key) {
            if (match[key] !== undefined) state.currentDoc[key] = match[key];
          });
        }
      }
      if (state.view === 'library') renderLibrary();
      return state.documents;
    }).catch(function (err) {
      console.warn('刷新资料失败', err);
    });
  }

  function applyMeta() {
    var meta = state.meta || {};
    var chips = byId('hero-format-chips');
    if (chips) {
      var formats = meta.formats || {};
      var preferred = ['.pdf', '.docx', '.pptx', '.epub', '.txt', '.md', '.html'];
      var seen = {};
      var labels = [];
      preferred.forEach(function (ext) {
        if (formats[ext] && !seen[formats[ext]]) {
          seen[formats[ext]] = true;
          labels.push(formats[ext]);
        }
      });
      Object.keys(formats).forEach(function (ext) {
        if (!seen[formats[ext]]) {
          seen[formats[ext]] = true;
          labels.push(formats[ext]);
        }
      });
      chips.innerHTML = labels.map(function (label) {
        return '<span class="format-pill">' + esc(label) + '</span>';
      }).join('');
    }
    var input = byId('file-input');
    if (input && meta.supported_extensions) input.accept = meta.supported_extensions.join(',');
    var aboutVersion = byId('about-version');
    if (aboutVersion && meta.version) aboutVersion.textContent = '知页 ' + meta.version;
  }

  var NAV_HISTORY_LIMIT = 50;

  function currentNavSnapshot() {
    var view = state.view;
    if (!view) return null;
    var snapshot = { view: view, scrollY: window.scrollY || 0 };
    if (view === 'reader') {
      if (!state.currentDoc) return null;
      snapshot.docId = state.currentDoc.id;
    } else if (view === 'mindmap') {
      if (!state.mindmap.docId) return null;
      snapshot.docId = state.mindmap.docId;
      snapshot.backView = state.mindmap.backView;
    }
    return snapshot;
  }

  function updateNavBackButton() {
    var btn = byId('nav-back');
    if (!btn) return;
    btn.disabled = state.navHistory.length === 0;
  }

  function showView(view, options) {
    options = options || {};
    var allowed = ['library', 'reader', 'questions', 'dialogues', 'notes', 'vocab', 'sync', 'settings', 'mindmap'];
    if (allowed.indexOf(view) === -1) view = 'library';
    if (view === 'reader' && !state.currentDoc) view = 'library';
    if (view === 'mindmap' && !state.mindmap.docId) view = 'library';
    if (view !== state.view && !options.fromHistory) {
      var snapshot = currentNavSnapshot();
      if (snapshot) {
        state.navHistory.push(snapshot);
        while (state.navHistory.length > NAV_HISTORY_LIMIT) state.navHistory.shift();
      }
    }
    var leavingSync = state.view === 'sync' && view !== 'sync';
    if (leavingSync) stopSyncPolling();
    var leavingNotes = state.view === 'notes' && view !== 'notes';
    if (leavingNotes) flushNotesSave().catch(function () {});
    if (state.view === 'reader' && view !== 'reader') {
      flushProgress();
      closeAnnotationPanel();
      setInkMode(false);
      flushInkSave().catch(function () {});
      hideSelectionToolbar(true);
    }
    if (state.view === 'mindmap' && view !== 'mindmap') {
      cancelMindmapInteraction();
      state.mindmap.generating = false;
      mindmapGenerateSeq++;
      flushMindmapSave().catch(function () {});
    }
    if (view === 'library' && state.view === 'library' && options.force) {
      renderLibrary();
    }
    state.view = view;
    pageTouchStart = null;
    updateReaderPagingUi();
    updateInkVisibility();
    hideSelectionToolbar(true);
    document.querySelectorAll('.view').forEach(function (el) {
      el.classList.toggle('active', el.id === 'view-' + view);
    });
    var navFor = (view === 'reader' || view === 'mindmap') ? 'library' : view;
    document.querySelectorAll('.nav-item').forEach(function (el) {
      el.classList.toggle('active', el.getAttribute('data-view') === navFor);
    });
    if (view === 'library') renderLibrary();
    else if (view === 'questions') enterQuestions();
    else if (view === 'dialogues') enterDialogues();
    else if (view === 'notes') enterNotes();
    else if (view === 'vocab') enterVocab();
    else if (view === 'sync') enterSync();
    else if (view === 'settings') renderSettingsForm();
    else if (view === 'mindmap') renderMindmap();
    if (leavingSync) refreshSyncData();
    if (view !== 'reader' && options.scroll !== false) {
      window.scrollTo(0, 0);
    }
    if (view === 'reader') {
      updateInkUi();
      updateInkVisibility();
      refreshInkLayout();
      queueInkRedraw();
      requestAnimationFrame(function () {
        if (state.currentDoc) updateTocActive();
      });
    }
    updateNavBackButton();
  }

  function restoreNavSnapshot(snapshot) {
    if (!snapshot) return;
    var view = snapshot.view;
    var y = Number(snapshot.scrollY);
    if (!isFinite(y) || y < 0) y = 0;
    if (view === 'reader' && snapshot.docId) {
      openDocument(snapshot.docId, { fromHistory: true, scrollY: y });
      return;
    }
    if (view === 'mindmap' && snapshot.docId) {
      openMindmap(snapshot.docId, {
        backView: snapshot.backView,
        fromHistory: true,
        scrollY: y
      });
      return;
    }
    if (view === 'reader' || view === 'mindmap') view = 'library';
    showView(view, { fromHistory: true, scroll: false });
    requestAnimationFrame(function () {
      requestAnimationFrame(function () {
        if (state.view === view) window.scrollTo(0, y);
      });
    });
  }

  function navigateBack() {
    if (state.modalStack.length) {
      var entry = state.modalStack[state.modalStack.length - 1];
      if (entry.locked) {
        toast('正在保存，请稍候。');
        return true;
      }
      entry.token.close();
      return true;
    }
    if (annotationPanelOpen()) {
      closeAnnotationPanel();
      return true;
    }
    var bar = byId('selection-toolbar');
    if (bar && !bar.hidden) {
      hideSelectionToolbar(true);
      return true;
    }
    if (state.view === 'reader' && state.ink.mode) {
      setInkMode(false);
      return true;
    }
    if (state.view === 'vocab' && state.vocab.review) {
      if (state.vocab.submitting) {
        toast('正在提交答案，请稍候。');
        return true;
      }
      vocabExitReview();
      return true;
    }
    if (state.navHistory.length) {
      var snapshot = state.navHistory.pop();
      updateNavBackButton();
      restoreNavSnapshot(snapshot);
      return true;
    }
    return false;
  }

  window.zhiyeAndroidBack = function () {
    return navigateBack();
  };

  function bindNavigation() {
    document.querySelectorAll('.nav-item').forEach(function (item) {
      item.addEventListener('click', function () {
        var view = item.getAttribute('data-view');
        if (view) showView(view);
      });
    });
    var back = byId('nav-back');
    if (back) back.addEventListener('click', function () { navigateBack(); });
    var brand = byId('brand-home');
    if (brand) brand.addEventListener('click', function () { showView('library'); });
    var aiCard = byId('sidebar-ai-card');
    if (aiCard) aiCard.addEventListener('click', function () { showView('settings'); });
    var themeToggle = byId('theme-toggle');
    if (themeToggle) themeToggle.addEventListener('click', toggleTheme);
  }

  function docExtOf(doc) {
    return rawExt(doc.ext || doc.filename || '');
  }

  function renderLibrary() {
    renderFolderBar();
    var docs = state.documents || [];
    var query = (state.docSearch || '').trim().toLowerCase();
    var filter = state.folderFilter || '';
    var scoped = docs;
    if (filter === '__unfiled__') {
      scoped = docs.filter(function (d) { return !d.folder_id; });
    } else if (filter) {
      scoped = docs.filter(function (d) { return d.folder_id === filter; });
    }
    var filtered = scoped;
    if (query) {
      filtered = scoped.filter(function (d) {
        return String(d.title || '').toLowerCase().indexOf(query) !== -1 ||
          String(d.filename || '').toLowerCase().indexOf(query) !== -1;
      });
    }
    var grid = byId('document-grid');
    var empty = byId('library-empty');
    var count = byId('doc-count');
    if (!docs.length) {
      if (empty) empty.hidden = false;
      if (grid) grid.innerHTML = '';
      if (count) count.textContent = '还没有导入文件';
      return;
    }
    if (empty) empty.hidden = true;
    if (count) {
      var scopeLabel = filter === '__unfiled__' ? '未分类' : (filter ? folderNameOf(filter) : '');
      var text = '共 ' + docs.length + ' 份资料';
      if (scopeLabel) text += ' · ' + scopeLabel + ' ' + scoped.length + ' 份';
      if (query) text += ' · 找到 ' + filtered.length + ' 份';
      count.textContent = text;
    }
    if (!grid) return;
    if (!filtered.length) {
      if (!query && filter) {
        var emptyFolderName = filter === '__unfiled__' ? '未分类' : folderNameOf(filter);
        if (filter === '__unfiled__') {
          grid.innerHTML =
            '<div class="empty-panel">' +
              '<div class="empty-icon">' + icon('folder') + '</div>' +
              '<h3>还没有未分类的资料</h3>' +
              '<p>新导入的资料会放在这里，也可以在资料卡上移动到文件夹。</p>' +
              '<div class="empty-actions">' +
                '<button type="button" class="btn primary" data-folder-upload>导入资料</button>' +
              '</div>' +
            '</div>';
        } else {
          grid.innerHTML =
            '<div class="empty-panel">' +
              '<div class="empty-icon">' + icon('folder') + '</div>' +
              '<h3>“' + esc(emptyFolderName) + '”里还没有资料</h3>' +
              '<p>新导入的资料会放进这个文件夹，也可以把已有资料移进来。</p>' +
              '<div class="empty-actions">' +
                '<button type="button" class="btn primary" data-folder-upload>导入到这里</button>' +
                '<button type="button" class="btn ghost" data-open-folder-manager>管理文件夹</button>' +
              '</div>' +
            '</div>';
        }
        return;
      }
      grid.innerHTML =
        '<div class="empty-panel">' +
          '<div class="empty-icon">' + icon('search') + '</div>' +
          '<h3>没有找到匹配的资料</h3>' +
          '<p>换个关键词试试，或者清除搜索条件。</p>' +
          '<div class="empty-actions">' +
            '<button type="button" class="btn ghost" data-clear-doc-search>清除搜索</button>' +
          '</div>' +
        '</div>';
      return;
    }
    grid.innerHTML = filtered.map(function (doc) {
      var current = clamp01(doc.progress);
      var furthest = Math.max(current, clamp01(doc.furthest_progress));
      var percent = Math.round(furthest * 100);
      var currentPercent = Math.round(current * 100);
      var ext = rawExt(doc.ext || doc.filename || '');
      var label = extLabel(ext);
      var cls = extClass(ext);
      var folderName = doc.folder_id ? folderNameOf(doc.folder_id) : '';
      return (
        '<article class="doc-card" data-doc-id="' + esc(doc.id) + '" data-ext="' + cls + '" tabindex="0" role="button" aria-label="打开 ' + esc(doc.title) + '">' +
          '<div class="doc-top">' +
            '<span class="doc-ext">' + esc(label) + '</span>' +
            '<div class="doc-actions">' +
              '<button type="button" class="icon-btn doc-mindmap" data-doc-mindmap="' + esc(doc.id) + '" title="知识导图" aria-label="知识导图">' + icon('mindmap') + '</button>' +
              '<button type="button" class="icon-btn doc-move" data-doc-move="' + esc(doc.id) + '" title="移动到文件夹" aria-label="移动到文件夹">' + icon('folder') + '</button>' +
              '<button type="button" class="icon-btn danger doc-delete" data-doc-delete="' + esc(doc.id) + '" title="删除资料" aria-label="删除资料">' + icon('trash') + '</button>' +
            '</div>' +
          '</div>' +
          '<h3 class="doc-title">' + esc(doc.title || '未命名资料') + '</h3>' +
          '<p class="doc-file">' + esc(doc.filename || '') + '</p>' +
          (folderName ? '<p class="doc-folder">' + icon('folder') + '<span>' + esc(folderName) + '</span></p>' : '') +
          '<div class="doc-meta">' +
            '<span>' + icon('note') + formatNumber(doc.annotation_count || 0) + ' 条批注</span>' +
            '<span>' + icon('questions') + formatNumber(doc.question_count || 0) + ' 道题</span>' +
            '<span>' + icon('clock') + esc(relTime(doc.last_opened_at || doc.created_at)) + '</span>' +
          '</div>' +
          '<div class="doc-progress" title="已读最远 ' + percent + '%，当前位置 ' + currentPercent + '%"><span style="width: ' + percent + '%"></span>' +
            ((percent > 0 || currentPercent > 0) ? '<i class="doc-progress-current" style="left: ' + Math.max(1, Math.min(99, currentPercent)) + '%"></i>' : '') +
          '</div>' +
        '</article>'
      );
    }).join('');
  }

  function openFormatsHelp() {
    var formats = state.meta && state.meta.formats ? state.meta.formats : {};
    var items = Object.keys(formats).map(function (ext) {
      return '<li><strong>' + esc(formats[ext]) + '</strong><span>' + esc(ext) + '</span></li>';
    }).join('');
    openModal({
      title: '支持的文件格式',
      eyebrow: '导入与阅读',
      size: 'small',
      body:
        '<p class="notice info">资料会复制一份到本地资料库，原文件不会被修改。批注独立保存，可随时导出。</p>' +
        '<ul class="format-help-list">' + items + '</ul>' +
        '<p class="field-hint">旧版 .doc 和 .ppt 需要电脑上安装 LibreOffice，程序会自动调用它转换。</p>' +
        '<div class="modal-actions"><button type="button" class="btn primary" data-modal-close>知道了</button></div>'
    });
  }

  function showUploadFailures(failures) {
    var rows = failures.map(function (item) {
      return '<li><strong>' + esc(item.name) + '</strong><span>' + esc(item.error) + '</span></li>';
    }).join('');
    openModal({
      title: failures.length > 1 ? '部分文件未导入' : '文件未导入',
      eyebrow: '导入结果',
      size: failures.length > 4 ? 'wide' : '',
      body:
        '<p class="notice warn">' + failures.length + ' 个文件没有导入成功，其余文件不受影响。</p>' +
        '<ul class="upload-fail-list">' + rows + '</ul>' +
        '<div class="modal-actions"><button type="button" class="btn primary" data-modal-close>知道了</button></div>'
    });
  }

  async function handleFiles(fileList) {
    var files = Array.prototype.slice.call(fileList || []);
    if (!files.length) return;
    if (state.uploading) {
      toast('正在导入文件，请稍候。', 'info');
      return;
    }
    var meta = state.meta || {};
    var maxBytes = Number(meta.max_upload_mb || 80) * 1024 * 1024;
    var supported = meta.supported_extensions || [];
    var failures = [];
    var valid = [];
    files.forEach(function (file) {
      var ext = rawExt(file.name);
      if (supported.length && supported.indexOf(ext) === -1) {
        failures.push({ name: file.name, error: '不支持这种格式（支持 ' + supported.join(' ') + '）' });
      } else if (file.size > maxBytes) {
        failures.push({ name: file.name, error: '文件超过 ' + meta.max_upload_mb + ' MB 上限' });
      } else {
        valid.push(file);
      }
    });
    if (!valid.length) {
      showUploadFailures(failures);
      return;
    }
    state.uploading = true;
    var uploadFolderId = currentUploadFolderId();
    var uploadButtons = ['open-upload', 'hero-upload', 'empty-upload'].map(byId).filter(Boolean);
    uploadButtons.forEach(function (btn) { btn.disabled = true; });
    var count = byId('doc-count');
    var lastId = null;
    var success = 0;
    try {
      for (var i = 0; i < valid.length; i++) {
        var file = valid[i];
        if (count) count.textContent = '正在导入 ' + (i + 1) + ' / ' + valid.length + '：' + file.name;
        var fd = new FormData();
        fd.append('file', file);
        if (uploadFolderId) fd.append('folder_id', uploadFolderId);
        try {
          var data = await api('/api/documents', { method: 'POST', body: fd, timeout: 300000 });
          success++;
          if (data && data.document) {
            lastId = data.document.id;
            var existing = state.documents.filter(function (d) { return d.id === lastId; })[0];
            if (existing) {
              for (var k in data.document) if (Object.prototype.hasOwnProperty.call(data.document, k)) existing[k] = data.document[k];
            } else {
              state.documents.unshift(data.document);
            }
          }
        } catch (err) {
          failures.push({ name: file.name, error: err.message || '导入失败' });
        }
      }
    } finally {
      state.uploading = false;
      uploadButtons.forEach(function (btn) { btn.disabled = false; });
    }
    await refreshDocuments();
    await refreshFolders();
    await refreshStats();
    if (success > 0) {
      state.docSearch = '';
      var search = byId('doc-search');
      if (search) search.value = '';
    }
    renderLibrary();
    if (failures.length) {
      showUploadFailures(failures);
    } else if (lastId) {
      openDocument(lastId);
    }
  }

  function hasDraggedFiles(event) {
    var dt = event.dataTransfer;
    if (!dt || !dt.types) return false;
    return Array.prototype.indexOf.call(dt.types, 'Files') !== -1;
  }

  function showDropOverlay(show) {
    var overlay = byId('drop-overlay');
    if (overlay) overlay.classList.toggle('show', !!show);
  }

  function bindLibraryEvents() {
    ['open-upload', 'hero-upload', 'empty-upload'].forEach(function (id) {
      var btn = byId(id);
      if (btn) btn.addEventListener('click', function () {
        var input = byId('file-input');
        if (input) input.click();
      });
    });
    var input = byId('file-input');
    if (input) {
      input.addEventListener('change', function () {
        var files = Array.prototype.slice.call(input.files || []);
        input.value = '';
        if (files.length) handleFiles(files);
      });
    }
    var folderBar = byId('folder-bar');
    if (folderBar) {
      folderBar.addEventListener('click', function (e) {
        var filterBtn = e.target.closest('[data-folder-filter]');
        if (filterBtn) {
          state.folderFilter = filterBtn.getAttribute('data-folder-filter') || '';
          renderLibrary();
          return;
        }
        if (e.target.closest('#manage-folders')) openFolderManager();
      });
    }
    var search = byId('doc-search');
    if (search) {
      search.addEventListener('input', function () {
        state.docSearch = search.value;
        renderLibrary();
      });
    }
    var searchForm = byId('doc-search-form');
    if (searchForm) {
      searchForm.addEventListener('submit', function (e) {
        e.preventDefault();
        state.docSearch = search ? search.value : '';
        renderLibrary();
      });
    }
    var grid = byId('document-grid');
    if (grid) {
      grid.addEventListener('click', function (e) {
        var clear = e.target.closest('[data-clear-doc-search]');
        if (clear) {
          state.docSearch = '';
          if (search) search.value = '';
          renderLibrary();
          return;
        }
        var folderUpload = e.target.closest('[data-folder-upload]');
        if (folderUpload) {
          e.stopPropagation();
          var uploadInput = byId('file-input');
          if (uploadInput) uploadInput.click();
          return;
        }
        var folderManage = e.target.closest('[data-open-folder-manager]');
        if (folderManage) {
          e.stopPropagation();
          openFolderManager();
          return;
        }
        var mindmapBtn = e.target.closest('[data-doc-mindmap]');
        if (mindmapBtn) {
          e.stopPropagation();
          openMindmap(mindmapBtn.getAttribute('data-doc-mindmap'), { backView: 'library' });
          return;
        }
        var move = e.target.closest('[data-doc-move]');
        if (move) {
          e.stopPropagation();
          openMoveFolderDialog(move.getAttribute('data-doc-move'));
          return;
        }
        var del = e.target.closest('[data-doc-delete]');
        if (del) {
          e.stopPropagation();
          deleteDocument(del.getAttribute('data-doc-delete'));
          return;
        }
        var card = e.target.closest('.doc-card');
        if (card) {
          openDocument(card.getAttribute('data-doc-id'));
        }
      });
      grid.addEventListener('keydown', function (e) {
        if (e.key !== 'Enter' && e.key !== ' ') return;
        var card = e.target.closest('.doc-card');
        if (!card || e.target.closest('button')) return;
        e.preventDefault();
        openDocument(card.getAttribute('data-doc-id'));
      });
    }
    var formatsBtn = byId('hero-formats');
    if (formatsBtn) formatsBtn.addEventListener('click', openFormatsHelp);
    window.addEventListener('dragenter', function (e) {
      if (!hasDraggedFiles(e)) return;
      e.preventDefault();
      dragDepth++;
      showDropOverlay(true);
    });
    window.addEventListener('dragover', function (e) {
      if (!hasDraggedFiles(e)) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
    });
    window.addEventListener('dragleave', function (e) {
      if (!hasDraggedFiles(e)) return;
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) showDropOverlay(false);
    });
    window.addEventListener('drop', function (e) {
      if (!hasDraggedFiles(e)) return;
      e.preventDefault();
      dragDepth = 0;
      showDropOverlay(false);
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
        handleFiles(e.dataTransfer.files);
      }
    });
    window.addEventListener('blur', function () {
      dragDepth = 0;
      showDropOverlay(false);
    });
  }

  async function deleteDocument(id) {
    var doc = state.documents.filter(function (d) { return d.id === id; })[0];
    var title = doc ? doc.title : '这份资料';
    var ok = await confirmDialog({
      title: '删除这份资料？',
      message: '《' + title + '》将从书架移除，它的批注也会一起删除。由它生成的题目会保留在题库中，但不再关联这份资料。原文件不会被删除。',
      confirmText: '删除资料',
      danger: true
    });
    if (!ok) return;
    try {
      await api('/api/documents/' + encodeURIComponent(id), { method: 'DELETE' });
      state.documents = state.documents.filter(function (d) { return d.id !== id; });
      if (state.currentDoc && state.currentDoc.id === id) {
        state.currentDoc = null;
        state.annotations = [];
      }
      if (state.questionFilter.doc_id === id) {
        state.questionFilter.doc_id = '';
        if (state.view === 'questions') loadQuestions();
      }
      renderLibrary();
      refreshDocuments();
      refreshStats();
      if (state.view === 'reader' && state.currentDoc === null) showView('library');
      toast('资料已删除', 'success');
    } catch (err) {
      toast(err.message || '删除失败', 'error');
    }
  }

  var readerOpenSeq = 0;

  function validColor(color) {
    return ['red', 'amber', 'green', 'blue'].indexOf(color) !== -1 ? color : 'red';
  }

  async function openDocument(id, options) {
    options = options || {};
    var fromHistory = !!options.fromHistory;
    var restoreScrollY = typeof options.scrollY === 'number' && isFinite(options.scrollY) ? Math.max(0, options.scrollY) : null;
    var seq = ++readerOpenSeq;
    if (state.view === 'reader') flushProgress();
    closeAnnotationPanel();
    if (state.ink.mode) setInkMode(false);
    hideSelectionToolbar(true);
    try {
      await flushInkSave();
    } catch (err) {
      return;
    }
    if (seq !== readerOpenSeq) return;
    try {
      var results = await Promise.all([
        api('/api/documents/' + encodeURIComponent(id)),
        api('/api/documents/' + encodeURIComponent(id) + '/ink')
      ]);
      if (seq !== readerOpenSeq) return;
      var data = results[0];
      var inkData = results[1];
      var doc = data && data.document ? data.document : data;
      if (!doc) throw new Error('没有找到这份资料');
      var savedProgress = Math.max(0, Math.min(1, Number(doc.progress || 0)));
      doc.progress = savedProgress;
      var savedFurthest = doc.furthest_progress === undefined || doc.furthest_progress === null
        ? savedProgress
        : Math.max(0, Math.min(1, Number(doc.furthest_progress || 0)));
      doc.furthest_progress = Math.max(savedProgress, savedFurthest);
      readerLiveProgress = savedProgress;
      state.currentDoc = doc;
      state.annotations = doc.annotations || [];
      state.readerRestoring = true;
      adoptInkDocument(doc.id, inkData && inkData.pages ? inkData.pages : {});
      renderReaderHeader();
      renderPaper();
      renderToc();
      renderAnnotationPanel();
      applyReaderFont();
      showView('reader', { scroll: false, fromHistory: fromHistory });
      var targetProgress = savedProgress;
      updateReaderProgressUI(targetProgress);
      requestAnimationFrame(function () {
        requestAnimationFrame(function () {
          if (seq !== readerOpenSeq) return;
          var max = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
          var targetY = restoreScrollY !== null
            ? Math.min(restoreScrollY, max)
            : (max > 0 ? max * targetProgress : 0);
          window.scrollTo(0, targetY);
          setTimeout(function () {
            if (seq === readerOpenSeq) state.readerRestoring = false;
          }, 550);
        });
      });
      var listItem = state.documents.filter(function (d) { return d.id === doc.id; })[0];
      if (listItem) {
        listItem.last_opened_at = doc.last_opened_at || listItem.last_opened_at;
        listItem.annotation_count = state.annotations.length;
        if (doc.question_count !== undefined) listItem.question_count = doc.question_count;
        listItem.progress = savedProgress;
        listItem.furthest_progress = doc.furthest_progress;
      }
    } catch (err) {
      if (seq !== readerOpenSeq) return;
      state.readerRestoring = false;
      toast(err.message || '打开资料失败', 'error');
    }
  }

  function readerMetaText(furthestProgress, currentProgress) {
    var doc = state.currentDoc;
    if (!doc) return '';
    var furthest = Math.round(Math.max(0, Math.min(1, Number(furthestProgress || 0))) * 100);
    var current = Math.round(Math.max(0, Math.min(1, Number(currentProgress || 0))) * 100);
    var text = '已读最远 ' + furthest + '%';
    if (Math.abs(furthest - current) >= 1) text += ' · 当前 ' + current + '%';
    text += ' · 约 ' + formatNumber(doc.char_count || 0) + ' 字 · ' + state.annotations.length + ' 条批注';
    return text;
  }

  function renderReaderMeta() {
    var meta = byId('reader-meta');
    if (meta && state.currentDoc) meta.textContent = readerMetaText(docFurthestOf(state.currentDoc), readerLiveProgress);
  }

  function renderReaderHeader() {
    var doc = state.currentDoc;
    if (!doc) return;
    var ext = docExtOf(doc);
    var label = extLabel(ext);
    var badge = byId('reader-format-badge');
    if (badge) badge.textContent = label;
    var formatText = byId('reader-format-text');
    if (formatText) formatText.textContent = label + ' 文档';
    var title = byId('reader-title');
    if (title) title.textContent = doc.title || '未命名资料';
    renderReaderMeta();
    var annCount = byId('reader-ann-count');
    if (annCount) annCount.textContent = String(state.annotations.length);
    var exportLink = byId('reader-export');
    if (exportLink) {
      exportLink.href = '/api/documents/' + encodeURIComponent(doc.id) + '/export';
      var safeTitle = String(doc.title || '文档').replace(/[\\/:*?"<>|]/g, '_').slice(0, 80);
      exportLink.setAttribute('download', safeTitle + '-批注.md');
    }
    applyReaderFont();
  }

  function loadReaderFont() {
    var value = 18;
    try {
      var stored = parseInt(window.localStorage.getItem('zhiye.readerFont'), 10);
      if (!isNaN(stored)) value = stored;
    } catch (e) {}
    return Math.max(14, Math.min(30, value));
  }

  function applyReaderFont() {
    var paper = byId('reader-paper');
    if (paper) paper.style.setProperty('--reader-font', state.readerFont + 'px');
    var dec = byId('font-decrease');
    var inc = byId('font-increase');
    if (dec) dec.disabled = state.readerFont <= 14;
    if (inc) inc.disabled = state.readerFont >= 30;
    if (state.view === 'reader' && state.currentDoc) {
      refreshInkLayout();
      queueInkRedraw();
      updateReaderPagingUi();
    }
  }

  function changeReaderFont(delta) {
    state.readerFont = Math.max(14, Math.min(30, state.readerFont + delta));
    try { window.localStorage.setItem('zhiye.readerFont', String(state.readerFont)); } catch (e) {}
    applyReaderFont();
  }

  function loadReaderLayout() {
    try { return window.localStorage.getItem('zhiye.readerLayout') === 'scroll' ? 'scroll' : 'page'; }
    catch (e) { return 'page'; }
  }

  function readerPagingActive() {
    return state.view === 'reader' && !!state.currentDoc && state.readerLayout === 'page' && !state.ink.mode;
  }

  function readerPageStep() {
    var header = document.querySelector('.reader-top');
    if (!header) return Math.max(140, Math.round(window.innerHeight - 18));
    var cs = window.getComputedStyle(header);
    var stickyTop = 0;
    if (cs.position === 'sticky' || cs.position === 'fixed') stickyTop = parseFloat(cs.top) || 0;
    var headerHeight = header.getBoundingClientRect().height || header.offsetHeight || 0;
    // Always reserve the sticky header so the page count stays stable from the first screen onward.
    return Math.max(140, Math.round(window.innerHeight - Math.max(0, stickyTop) - headerHeight - 18));
  }

  function readerPageMetrics() {
    var step = readerPageStep();
    var max = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
    var total = Math.max(1, Math.ceil(max / step) + 1);
    var current = Math.max(1, Math.min(total, Math.floor((window.scrollY + step / 2) / step) + 1));
    return { step: step, max: max, total: total, current: current, y: window.scrollY };
  }

  function turnReaderPage(direction) {
    if (!readerPagingActive()) return false;
    var m = readerPageMetrics();
    if (direction > 0) {
      if (m.current >= m.total || m.y >= m.max) {
        toast('已经是最后一屏', 'info');
        return false;
      }
      window.scrollTo(0, Math.min(m.max, m.y + m.step));
    } else {
      if (m.current <= 1 || m.y <= 0) {
        toast('已经是第一屏', 'info');
        return false;
      }
      window.scrollTo(0, Math.max(0, m.y - m.step));
    }
    return true;
  }

  function updateReaderPagingUi() {
    var isReader = state.view === 'reader' && !!state.currentDoc;
    var paged = isReader && state.readerLayout === 'page';
    var pager = byId('reader-pager');
    if (pager) pager.hidden = !(paged && !state.ink.mode);
    var indicator = byId('reader-page-indicator');
    if (indicator) indicator.hidden = !paged;
    // Apply the indicator visibility before measuring the header height.
    var m = paged ? readerPageMetrics() : null;
    if (indicator && m) indicator.textContent = '第 ' + m.current + ' / ' + m.total + ' 屏';
    var toggle = byId('reader-layout-toggle');
    if (toggle) {
      var isPaged = state.readerLayout === 'page';
      toggle.classList.toggle('active', isPaged);
      toggle.setAttribute('aria-pressed', isPaged ? 'true' : 'false');
      toggle.setAttribute('title', isPaged ? '当前按屏翻页，点击切换到上下滚动' : '当前上下滚动，点击切换到按屏翻页');
    }
    var label = byId('reader-layout-label');
    if (label) label.textContent = state.readerLayout === 'page' ? '翻页' : '滚动';
    var prev = byId('reader-page-prev');
    var next = byId('reader-page-next');
    if (prev) prev.disabled = !m || m.current <= 1;
    if (next) next.disabled = !m || m.current >= m.total;
    syncNativePaging();
  }

  function applyReaderLayout(mode, persist) {
    state.readerLayout = mode === 'scroll' ? 'scroll' : 'page';
    if (persist) {
      try { window.localStorage.setItem('zhiye.readerLayout', state.readerLayout); } catch (e) {}
    }
    updateReaderPagingUi();
  }

  function syncNativePaging() {
    var enabled = state.view === 'reader' && !!state.currentDoc && state.readerLayout === 'page' &&
      !state.ink.mode && state.modalStack.length === 0 && !annotationPanelOpen();
    if (nativePagingSyncLast === enabled) return;
    if (!(window.ZhiyeAndroid && typeof window.ZhiyeAndroid.setVolumePaging === 'function')) return;
    try {
      window.ZhiyeAndroid.setVolumePaging(enabled);
      nativePagingSyncLast = enabled;
    } catch (e) {}
  }

  window.zhiyePageTurn = function (direction) {
    if (state.modalStack.length || annotationPanelOpen() || state.ink.mode) return false;
    return turnReaderPage(direction === 'prev' ? -1 : 1);
  };

  function blockTypeClass(type) {
    var allowed = ['paragraph', 'list', 'quote', 'code', 'table', 'page'];
    return 'r-' + (allowed.indexOf(type) !== -1 ? type : 'paragraph');
  }

  function appendBlockText(el, text, annotations) {
    if (!annotations.length) {
      el.appendChild(document.createTextNode(text));
      return;
    }
    var chars = Array.from(text);
    var cursor = 0;
    annotations.slice().sort(function (a, b) {
      return Number(a.start || 0) - Number(b.start || 0);
    }).forEach(function (ann) {
      var start = Math.max(0, Math.min(chars.length, Number(ann.start || 0)));
      var end = Math.max(0, Math.min(chars.length, Number(ann.end || 0)));
      if (end <= start) return;
      if (start < cursor) {
        if (end <= cursor) return;
        start = cursor;
      }
      if (start > cursor) {
        el.appendChild(document.createTextNode(chars.slice(cursor, start).join('')));
      }
      var mark = document.createElement('mark');
      mark.className = 'hl hl-' + validColor(ann.color);
      mark.setAttribute('data-annotation-id', String(ann.id));
      mark.textContent = chars.slice(start, end).join('');
      el.appendChild(mark);
      cursor = end;
    });
    if (cursor < chars.length) {
      el.appendChild(document.createTextNode(chars.slice(cursor).join('')));
    }
  }

  function renderPaper() {
    var paper = byId('reader-paper');
    var doc = state.currentDoc;
    if (!paper || !doc) return;
    hideSelectionToolbar(true);
    var savedScroll = window.scrollY;
    var blocks = doc.blocks || [];
    var anns = state.annotations || [];
    var byBlock = {};
    anns.forEach(function (ann) {
      if (!byBlock[ann.block_id]) byBlock[ann.block_id] = [];
      byBlock[ann.block_id].push(ann);
    });
    paper.innerHTML = '';
    var fragment = document.createDocumentFragment();
    blocks.forEach(function (block) {
      var type = block.type || 'paragraph';
      var text = block.text === null || block.text === undefined ? '' : String(block.text);
      var el = document.createElement('div');
      if (type === 'heading') {
        var level = Math.max(1, Math.min(4, Number(block.level || 1)));
        el.className = 'r-heading r-h' + level;
        el.style.whiteSpace = 'pre-wrap';
      } else {
        el.className = blockTypeClass(type);
        if (type !== 'code' && type !== 'table') el.style.whiteSpace = 'pre-wrap';
      }
      el.id = 'block-' + block.id;
      el.setAttribute('data-block-id', block.id);
      appendBlockText(el, text, byBlock[block.id] || []);
      fragment.appendChild(el);
    });
    paper.appendChild(fragment);
    if (state.view === 'reader') window.scrollTo(0, savedScroll);
    if (state.ink.docId === doc.id) {
      refreshInkLayout();
      updateInkUi();
      updateInkVisibility();
      queueInkRedraw();
    }
    updateReaderPagingUi();
  }

  function getTocItems() {
    var outline = state.currentDoc && state.currentDoc.outline ? state.currentDoc.outline : [];
    var headings = outline.filter(function (item) { return item.kind === 'heading'; });
    if (headings.length) return headings;
    return outline.filter(function (item) { return item.kind === 'page'; });
  }

  function tocItemHtml(item) {
    var level = Math.max(1, Math.min(4, Number(item.level || 1)));
    return '<button type="button" class="toc-item level-' + level + '" data-target="' + esc(item.block_id) + '">' + esc(item.title || '未命名章节') + '</button>';
  }

  function renderToc() {
    var toc = byId('toc-list');
    if (!toc) return;
    var items = getTocItems();
    if (!items.length) {
      toc.innerHTML = '<p class="toc-empty">这份资料没有可用的目录。</p>';
      return;
    }
    toc.innerHTML = items.map(tocItemHtml).join('');
  }

  function scrollToBlock(blockId, smooth) {
    var el = document.getElementById('block-' + blockId);
    if (!el) return false;
    el.scrollIntoView({ behavior: smooth === false ? 'auto' : 'smooth', block: 'start' });
    return true;
  }

  function updateTocActive() {
    var toc = byId('toc-list');
    if (!toc || !state.currentDoc) return;
    var items = toc.querySelectorAll('.toc-item');
    if (!items.length) return;
    var active = null;
    items.forEach(function (item) {
      var target = item.getAttribute('data-target');
      var el = document.getElementById('block-' + target);
      if (el && el.getBoundingClientRect().top <= 190) active = item;
    });
    if (!active) active = items[0];
    items.forEach(function (item) { item.classList.toggle('active', item === active); });
  }

  function openTocModal() {
    var items = getTocItems();
    var body = items.length
      ? '<div class="toc-modal-list">' + items.map(tocItemHtml).join('') + '</div>'
      : '<p class="toc-empty">这份资料没有可用的目录。</p>';
    openModal({
      title: '目录',
      eyebrow: '快速跳转',
      size: 'small',
      body: body,
      onMount: function (modalBody, token) {
        modalBody.addEventListener('click', function (e) {
          var item = e.target.closest('.toc-item');
          if (!item) return;
          var target = item.getAttribute('data-target');
          token.close();
          setTimeout(function () { scrollToBlock(target, false); }, 30);
        });
      }
    });
  }

  function clamp01(value) {
    var n = Number(value);
    if (!isFinite(n)) return 0;
    return Math.max(0, Math.min(1, n));
  }

  function docFurthestOf(doc) {
    if (!doc) return 0;
    var current = clamp01(doc.progress);
    if (doc.furthest_progress === undefined || doc.furthest_progress === null) return current;
    return Math.max(current, clamp01(doc.furthest_progress));
  }

  function syncDocumentProgress(doc) {
    if (!doc) return;
    var item = state.documents.filter(function (d) { return d.id === doc.id; })[0];
    if (!item) return;
    item.progress = clamp01(doc.progress);
    item.furthest_progress = docFurthestOf(doc);
  }

  function computeScrollProgress() {
    var docHeight = document.documentElement.scrollHeight;
    var max = docHeight - window.innerHeight;
    if (max <= 0) return 1;
    return Math.max(0, Math.min(1, window.scrollY / max));
  }

  function updateReaderProgressUI(progress) {
    var live = clamp01(progress === undefined ? readerLiveProgress : progress);
    readerLiveProgress = live;
    var doc = state.currentDoc;
    var furthest = doc ? docFurthestOf(doc) : 0;
    var bar = byId('reader-progress-bar');
    if (bar) bar.style.width = Math.round(furthest * 100) + '%';
    var marker = byId('reader-progress-current');
    if (marker) {
      var hasReading = furthest > 0 || live > 0;
      marker.hidden = !hasReading;
      if (hasReading) marker.style.left = Math.max(1, Math.min(99, Math.round(live * 100))) + '%';
    }
    var meta = byId('reader-meta');
    if (meta && doc) meta.textContent = readerMetaText(furthest, live);
    var jump = byId('reader-jump-furthest');
    if (jump) {
      var behind = doc ? Math.round(furthest * 100) - Math.round(live * 100) >= 1 : false;
      jump.hidden = !behind;
    }
  }

  function jumpToReaderFurthest() {
    if (state.view !== 'reader' || !state.currentDoc) return;
    var max = document.documentElement.scrollHeight - window.innerHeight;
    if (max <= 0) return;
    window.scrollTo(0, max * docFurthestOf(state.currentDoc));
  }

  function scheduleProgressCommit() {
    if (!state.currentDoc) return;
    if (progressDwellTimer) clearTimeout(progressDwellTimer);
    var docId = state.currentDoc.id;
    progressDwellTimer = setTimeout(function () {
      progressDwellTimer = null;
      if (state.view !== 'reader' || !state.currentDoc || state.currentDoc.id !== docId || state.readerRestoring) return;
      commitReaderProgress(computeScrollProgress());
    }, PROGRESS_DWELL_MS);
  }

  function commitReaderProgress(progress) {
    var doc = state.currentDoc;
    if (!doc) return;
    var p = clamp01(progress);
    var prev = clamp01(doc.progress);
    var oldFurthest = docFurthestOf(doc);
    var newFurthest = Math.max(oldFurthest, p);
    doc.progress = p;
    doc.furthest_progress = newFurthest;
    readerLiveProgress = p;
    if (Math.abs(p - prev) >= 0.0005 || newFurthest - oldFurthest >= 0.0005) {
      progressDirty = true;
      syncDocumentProgress(doc);
      queueProgressSave();
    }
    updateReaderProgressUI(p);
  }

  function onReaderScroll() {
    if (scrollFrame) return;
    scrollFrame = requestAnimationFrame(function () {
      scrollFrame = 0;
      if (state.view !== 'reader' || !state.currentDoc) return;
      hideSelectionToolbar();
      var p = computeScrollProgress();
      if (!state.readerRestoring) scheduleProgressCommit();
      updateReaderProgressUI(p);
      updateTocActive();
      updateReaderPagingUi();
      queueInkRedraw();
    });
  }

  function queueProgressSave() {
    if (progressTimer) clearTimeout(progressTimer);
    progressTimer = setTimeout(function () {
      progressTimer = null;
      saveProgressNow();
    }, 700);
  }

  function saveProgressNow() {
    if (!state.currentDoc || !progressDirty) return;
    var doc = state.currentDoc;
    var id = doc.id;
    var p = clamp01(doc.progress);
    var furthest = docFurthestOf(doc);
    progressDirty = false;
    var seq = ++progressSaveSeq;
    api('/api/documents/' + encodeURIComponent(id) + '/progress', {
      method: 'POST',
      body: { progress: p, furthest_progress: furthest },
      timeout: 15000
    }).then(function (res) {
      if (seq !== progressSaveSeq) return;
      var serverFurthest = res && res.furthest_progress !== undefined && res.furthest_progress !== null
        ? clamp01(res.furthest_progress)
        : furthest;
      var item = state.documents.filter(function (d) { return d.id === id; })[0];
      if (state.currentDoc && state.currentDoc.id === id) {
        state.currentDoc.furthest_progress = Math.max(docFurthestOf(state.currentDoc), serverFurthest);
        if (item) {
          item.progress = clamp01(state.currentDoc.progress);
          item.furthest_progress = docFurthestOf(state.currentDoc);
        }
        if (state.view === 'reader') updateReaderProgressUI(readerLiveProgress);
      } else if (item) {
        item.progress = p;
        item.furthest_progress = Math.max(docFurthestOf(item), serverFurthest);
      }
    }).catch(function (err) {
      if (seq === progressSaveSeq && state.currentDoc && state.currentDoc.id === id) progressDirty = true;
      console.warn('保存阅读进度失败', err);
    });
  }

  function flushProgress() {
    if (progressTimer) {
      clearTimeout(progressTimer);
      progressTimer = null;
    }
    if (progressDwellTimer) {
      clearTimeout(progressDwellTimer);
      progressDwellTimer = null;
    }
    if (!state.readerRestoring) saveProgressNow();
  }

  function openAnnotationPanel() {
    if (!state.currentDoc) return;
    if (state.ink.mode) setInkMode(false);
    hideSelectionToolbar(true);
    renderAnnotationPanel();
    var panel = byId('annotation-panel');
    var backdrop = byId('annotation-backdrop');
    if (panel) panel.hidden = false;
    if (backdrop) backdrop.hidden = false;
    document.body.classList.add('panel-open');
    syncNativePaging();
  }

  function closeAnnotationPanel() {
    var panel = byId('annotation-panel');
    var backdrop = byId('annotation-backdrop');
    if (panel) panel.hidden = true;
    if (backdrop) backdrop.hidden = true;
    document.body.classList.remove('panel-open');
    syncNativePaging();
  }

  function toggleAnnotationPanel() {
    var panel = byId('annotation-panel');
    if (panel && !panel.hidden) closeAnnotationPanel();
    else openAnnotationPanel();
  }

  function annotationPanelOpen() {
    var panel = byId('annotation-panel');
    return !!(panel && !panel.hidden);
  }

  function sortedAnnotations() {
    var order = {};
    var blocks = state.currentDoc && state.currentDoc.blocks ? state.currentDoc.blocks : [];
    blocks.forEach(function (block, index) { order[block.id] = index; });
    return state.annotations.slice().sort(function (a, b) {
      var oa = order[a.block_id] === undefined ? 9999 : order[a.block_id];
      var ob = order[b.block_id] === undefined ? 9999 : order[b.block_id];
      if (oa !== ob) return oa - ob;
      return Number(a.start || 0) - Number(b.start || 0);
    });
  }

  function renderAnnotationPanel() {
    var list = byId('annotation-list');
    if (!list) return;
    if (!state.annotations.length) {
      list.innerHTML =
        '<div class="panel-empty">' +
          '<div class="empty-icon">' + icon('note') + '</div>' +
          '<p><strong>还没有批注</strong></p>' +
          '<p>在正文中选中文字，点击红色圆点即可标记；也可以顺便写一句自己的理解。</p>' +
        '</div>';
      return;
    }
    list.innerHTML = sortedAnnotations().map(function (ann) {
      var color = validColor(ann.color);
      var note = String(ann.note || '');
      return (
        '<div class="annotation-card" data-annotation-id="' + esc(ann.id) + '">' +
          '<div class="ann-top">' +
            '<span class="ann-color-dot ann-' + color + '"></span>' +
            '<span class="ann-time">' + esc(relTime(ann.updated_at || ann.created_at)) + '</span>' +
            '<button type="button" class="icon-btn" data-ann-action="locate" title="定位到原文" aria-label="定位到原文">' + icon('bookmark') + '</button>' +
            '<button type="button" class="icon-btn danger" data-ann-action="delete" title="删除批注" aria-label="删除批注">' + icon('trash') + '</button>' +
          '</div>' +
          '<div class="ann-quote">' + esc(ann.quote || '') + '</div>' +
          '<div class="ann-note' + (note.trim() ? '' : ' empty') + '">' + (note.trim() ? esc(note) : '还没有写批注') + '</div>' +
          '<div class="ann-actions">' +
            '<button type="button" class="link-btn" data-ann-action="edit">编辑批注</button>' +
          '</div>' +
        '</div>'
      );
    }).join('');
  }

  function syncAnnotationCounts() {
    var n = state.annotations.length;
    if (state.currentDoc) state.currentDoc.annotation_count = n;
    var item = state.currentDoc ? state.documents.filter(function (d) { return d.id === state.currentDoc.id; })[0] : null;
    if (item) item.annotation_count = n;
  }

  async function removeAnnotation(ann) {
    await api('/api/annotations/' + encodeURIComponent(ann.id), { method: 'DELETE' });
    state.annotations = state.annotations.filter(function (a) { return a.id !== ann.id; });
    syncAnnotationCounts();
    renderPaper();
    renderReaderHeader();
    if (annotationPanelOpen()) renderAnnotationPanel();
    refreshStats();
  }

  async function deleteAnnotationFromPanel(ann) {
    var ok = await confirmDialog({
      title: '删除这条批注？',
      message: '“' + String(ann.quote || '').slice(0, 60) + '”上的标记和批注都会删除。',
      confirmText: '删除批注',
      danger: true
    });
    if (!ok) return;
    try {
      await removeAnnotation(ann);
      toast('批注已删除', 'success');
    } catch (err) {
      toast(err.message || '删除批注失败', 'error');
    }
  }

  function bindReaderEvents() {
    var back = byId('reader-back');
    if (back) back.addEventListener('click', function () {
      if (!navigateBack()) showView('library', { fromHistory: true });
    });
    var translateBtn = byId('reader-translate');
    if (translateBtn) translateBtn.addEventListener('click', function () {
      openTranslateModal({ text: '', autoRun: false });
    });
    var questionsBtn = byId('reader-questions');
    if (questionsBtn) questionsBtn.addEventListener('click', function () {
      if (!state.currentDoc) return;
      state.questionFilter = { doc_id: state.currentDoc.id, type: '', search: '' };
      showView('questions');
    });
    var mindmapBtn = byId('reader-mindmap');
    if (mindmapBtn) mindmapBtn.addEventListener('click', function () {
      if (!state.currentDoc) return;
      openMindmap(state.currentDoc.id, { backView: 'reader' });
    });
    var annBtn = byId('reader-annotations-toggle');
    if (annBtn) annBtn.addEventListener('click', toggleAnnotationPanel);
    var dec = byId('font-decrease');
    if (dec) dec.addEventListener('click', function () { changeReaderFont(-1); });
    var inc = byId('font-increase');
    if (inc) inc.addEventListener('click', function () { changeReaderFont(1); });
    var jumpFurthest = byId('reader-jump-furthest');
    if (jumpFurthest) jumpFurthest.addEventListener('click', jumpToReaderFurthest);
    var tocToggle = byId('reader-toc-toggle');
    if (tocToggle) tocToggle.addEventListener('click', openTocModal);
    var tocList = byId('toc-list');
    if (tocList) tocList.addEventListener('click', function (e) {
      var item = e.target.closest('.toc-item');
      if (!item) return;
      scrollToBlock(item.getAttribute('data-target'));
    });
    var annClose = byId('annotation-close');
    if (annClose) annClose.addEventListener('click', closeAnnotationPanel);
    var annBackdrop = byId('annotation-backdrop');
    if (annBackdrop) annBackdrop.addEventListener('click', closeAnnotationPanel);
    var annList = byId('annotation-list');
    if (annList) annList.addEventListener('click', function (e) {
      var card = e.target.closest('.annotation-card');
      if (!card) return;
      var ann = state.annotations.filter(function (a) { return String(a.id) === card.getAttribute('data-annotation-id'); })[0];
      if (!ann) return;
      var actionEl = e.target.closest('[data-ann-action]');
      var action = actionEl ? actionEl.getAttribute('data-ann-action') : 'edit';
      if (action === 'locate') {
        closeAnnotationPanel();
        scrollToBlock(ann.block_id);
      } else if (action === 'delete') {
        deleteAnnotationFromPanel(ann);
      } else {
        openAnnotationEdit(ann);
      }
    });
    var paper = byId('reader-paper');
    if (paper) paper.addEventListener('click', function (e) {
      if (state.ink.mode) return;
      if (Date.now() < readerSwipeSuppressUntil) return;
      var mark = e.target.closest('mark.hl');
      if (!mark) return;
      var sel = window.getSelection();
      if (sel && sel.toString().trim()) return;
      var annId = mark.getAttribute('data-annotation-id');
      var ann = state.annotations.filter(function (a) { return String(a.id) === annId; })[0];
      if (ann) openAnnotationEdit(ann);
    });
    window.addEventListener('scroll', onReaderScroll, { passive: true });
    window.addEventListener('resize', function () {
      hideSelectionToolbar(true);
      refreshInkLayout();
      queueInkRedraw();
      updateReaderPagingUi();
      updateChatTopicOverflow();
    });
    function scheduleHandleSelection(e) {
      var target = e.target;
      if (target && target.closest && target.closest('#selection-toolbar')) return;
      setTimeout(handleSelection, 0);
    }
    document.addEventListener('mouseup', scheduleHandleSelection);
    document.addEventListener('touchend', scheduleHandleSelection);
    document.addEventListener('keyup', scheduleHandleSelection);
    document.addEventListener('selectionchange', function () {
      if (Date.now() < selectionGuardUntil || state.ink.mode) return;
      var sel = window.getSelection();
      if (!sel || !sel.rangeCount || sel.isCollapsed) hideSelectionToolbar();
    });
    var toolbar = byId('selection-toolbar');
    if (toolbar) {
      function markToolbarInteraction() {
        selectionGuardUntil = Date.now() + 900;
      }
      toolbar.addEventListener('pointerdown', markToolbarInteraction);
      toolbar.addEventListener('touchstart', markToolbarInteraction, { passive: true });
      toolbar.addEventListener('mousedown', function (e) {
        markToolbarInteraction();
        e.preventDefault();
      });
      toolbar.addEventListener('click', function (e) {
        selectionGuardUntil = Date.now() + 600;
        var selection = state.selection;
        if (!selection) return;
        var colorBtn = e.target.closest('.sel-color');
        if (colorBtn) {
          addAnnotationFromSelection(colorBtn.getAttribute('data-color'));
          return;
        }
        var action = e.target.closest('.sel-action');
        if (!action) return;
        var name = action.getAttribute('data-action');
        if (name === 'translate-selection') {
          if (cpLen(selection.text) > 20000) {
            toast('选中的内容太长了，翻译一次最多支持 20000 字。', 'error');
            return;
          }
          openTranslateModal({ text: selection.text, autoRun: true });
        } else if (name === 'quiz-selection') {
          if (cpLen(selection.text) > 40000) {
            toast('选中的内容太长了，出题一次最多支持 40000 字。', 'error');
            return;
          }
          openGenerateModal({ text: selection.text, docId: state.currentDoc ? state.currentDoc.id : '', autoRun: false });
        }
      });
    }
    var prevPage = byId('reader-page-prev');
    if (prevPage) prevPage.addEventListener('click', function () { turnReaderPage(-1); });
    var nextPage = byId('reader-page-next');
    if (nextPage) nextPage.addEventListener('click', function () { turnReaderPage(1); });
    var layoutToggle = byId('reader-layout-toggle');
    if (layoutToggle) layoutToggle.addEventListener('click', function () {
      applyReaderLayout(state.readerLayout === 'page' ? 'scroll' : 'page', true);
    });
    document.addEventListener('keydown', function (e) {
      if (!readerPagingActive()) return;
      if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
      if (state.modalStack.length || annotationPanelOpen()) return;
      var t = e.target;
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return;
      if (e.key === 'ArrowRight' || e.key === 'PageDown') {
        e.preventDefault();
        turnReaderPage(1);
      } else if (e.key === 'ArrowLeft' || e.key === 'PageUp') {
        e.preventDefault();
        turnReaderPage(-1);
      }
    });
    var readerView = byId('view-reader');
    if (readerView) {
      readerView.addEventListener('touchstart', function (e) {
        if (!readerPagingActive() || e.touches.length !== 1) {
          pageTouchStart = null;
          return;
        }
        var target = e.target;
        if (target && target.closest) {
          if (target.closest('.reader-top, button, a, input, textarea, select, #selection-toolbar, #ink-toolbar, #annotation-panel, #reader-pager')) {
            pageTouchStart = null;
            return;
          }
        }
        pageTouchStart = { x: e.touches[0].clientX, y: e.touches[0].clientY, at: Date.now() };
      }, { passive: true });
      readerView.addEventListener('touchend', function (e) {
        if (!pageTouchStart || !readerPagingActive()) {
          pageTouchStart = null;
          return;
        }
        var touch = e.changedTouches && e.changedTouches[0];
        var start = pageTouchStart;
        pageTouchStart = null;
        if (!touch) return;
        var dx = touch.clientX - start.x;
        var dy = touch.clientY - start.y;
        if (Date.now() - start.at > 900) return;
        if (Math.abs(dx) < 60 || Math.abs(dx) < Math.abs(dy) * 1.4) return;
        var sel = window.getSelection();
        if (sel && !sel.isCollapsed && String(sel).trim()) return;
        if (turnReaderPage(dx < 0 ? 1 : -1)) {
          readerSwipeSuppressUntil = Date.now() + 350;
          hideSelectionToolbar(true);
        }
      }, { passive: true });
      readerView.addEventListener('touchcancel', function () { pageTouchStart = null; }, { passive: true });
    }
  }

  function blockFromNode(node) {
    if (!node) return null;
    var el = node.nodeType === 1 ? node : node.parentElement;
    if (!el) return null;
    return el.closest ? el.closest('[data-block-id]') : null;
  }

  function codepointOffsetInBlock(blockEl, node, offset) {
    try {
      var range = document.createRange();
      range.selectNodeContents(blockEl);
      range.setEnd(node, offset);
      return cpLen(range.toString());
    } catch (e) {
      return 0;
    }
  }

  function clearNativeSelection() {
    try {
      var sel = window.getSelection();
      if (sel) sel.removeAllRanges();
    } catch (e) {}
  }

  function positionSelectionToolbar(bar, range) {
    var rect = null;
    try { rect = range.getBoundingClientRect(); } catch (e) {}
    if (!rect || (!rect.width && !rect.height)) {
      try {
        var rects = range.getClientRects();
        if (rects.length) rect = rects[rects.length - 1];
      } catch (e) {}
    }
    if (!rect) {
      bar.hidden = true;
      state.selection = null;
      return;
    }
    var tw = bar.offsetWidth;
    var th = bar.offsetHeight;
    var left = rect.left + rect.width / 2 - tw / 2;
    var top = rect.top - th - 12;
    if (top < 8) top = rect.bottom + 12;
    left = Math.max(8, Math.min(Math.max(8, window.innerWidth - tw - 8), left));
    top = Math.max(8, Math.min(Math.max(8, window.innerHeight - th - 8), top));
    bar.style.left = Math.round(left) + 'px';
    bar.style.top = Math.round(top) + 'px';
  }

  function handleSelection() {
    if (state.ink.mode) return;
    if (Date.now() < selectionGuardUntil) return;
    if (state.view !== 'reader' || state.modalStack.length) {
      hideSelectionToolbar(true);
      return;
    }
    var sel = window.getSelection();
    if (!sel || !sel.rangeCount || sel.isCollapsed) {
      hideSelectionToolbar();
      return;
    }
    var range = sel.getRangeAt(0);
    if (!range || range.collapsed) {
      hideSelectionToolbar();
      return;
    }
    var paper = byId('reader-paper');
    var startBlock = blockFromNode(range.startContainer);
    var endBlock = blockFromNode(range.endContainer);
    if (!paper || !startBlock || !endBlock || !paper.contains(startBlock) || !paper.contains(endBlock)) {
      hideSelectionToolbar();
      return;
    }
    var chars = Array.from(range.toString());
    var a = 0;
    var b = chars.length;
    while (a < b && /\s/.test(chars[a])) a++;
    while (b > a && /\s/.test(chars[b - 1])) b--;
    if (a >= b) {
      hideSelectionToolbar();
      return;
    }
    var text = chars.slice(a, b).join('');
    var same = startBlock === endBlock;
    var blockId = same ? startBlock.getAttribute('data-block-id') : '';
    var start = 0;
    var end = 0;
    if (same) {
      var baseStart = codepointOffsetInBlock(startBlock, range.startContainer, range.startOffset);
      var baseEnd = codepointOffsetInBlock(startBlock, range.endContainer, range.endOffset);
      start = baseStart + a;
      end = baseEnd - (chars.length - b);
    }
    var markable = same;
    if (same) {
      var overlap = state.annotations.some(function (ann) {
        return ann.block_id === blockId && Number(ann.start) < end && Number(ann.end) > start;
      });
      if (overlap) markable = false;
    }
    state.selection = {
      blockId: blockId,
      start: start,
      end: end,
      text: text,
      cross: !same,
      markable: markable
    };
    var colors = byId('sel-colors');
    var divider = byId('sel-divider');
    if (colors) colors.hidden = !markable;
    if (divider) divider.hidden = !markable;
    var bar = byId('selection-toolbar');
    if (!bar) return;
    bar.hidden = false;
    positionSelectionToolbar(bar, range);
  }

  async function addAnnotationFromSelection(color) {
    var selection = state.selection;
    if (!selection) return;
    if (!selection.markable || selection.cross) {
      toast('只能在同一段文字内添加标记。', 'error');
      return;
    }
    if (selection.end <= selection.start) {
      toast('选区无效，请重新选择文字。', 'error');
      return;
    }
    if (cpLen(selection.text) > 5000) {
      toast('单条批注最多支持 5000 字，请缩小选区。', 'error');
      return;
    }
    var doc = state.currentDoc;
    if (!doc) return;
    hideSelectionToolbar(true);
    clearNativeSelection();
    try {
      var data = await api('/api/documents/' + encodeURIComponent(doc.id) + '/annotations', {
        method: 'POST',
        body: {
          block_id: selection.blockId,
          start: selection.start,
          end: selection.end,
          note: '',
          color: validColor(color)
        }
      });
      var ann = data && data.annotation ? data.annotation : data;
      if (!ann) throw new Error('没有返回批注内容');
      state.annotations.push(ann);
      syncAnnotationCounts();
      renderPaper();
      renderReaderHeader();
      if (annotationPanelOpen()) renderAnnotationPanel();
      refreshStats();
      openAnnotationEdit(ann);
    } catch (err) {
      toast(err.message || '添加标记失败', 'error');
    }
  }

  function openAnnotationEdit(ann) {
    var currentColor = validColor(ann.color);
    var colorOptions = [
      { key: 'red', label: '朱砂红' },
      { key: 'amber', label: '琥珀黄' },
      { key: 'green', label: '松石绿' },
      { key: 'blue', label: '靛青蓝' }
    ];
    var picker = colorOptions.map(function (option) {
      return '<button type="button" class="color-choice' + (option.key === currentColor ? ' active' : '') + '" data-color="' + option.key + '"><span class="dot ' + option.key + '"></span>' + option.label + '</button>';
    }).join('');
    var body =
      '<div class="ann-quote-large">' + esc(ann.quote || '') + '</div>' +
      '<div class="field">' +
        '<label>标记颜色</label>' +
        '<div class="color-picker">' + picker + '</div>' +
      '</div>' +
      '<div class="field">' +
        '<label for="ann-note-input">我的批注 <span class="optional">可选</span></label>' +
        '<textarea id="ann-note-input" rows="4" maxlength="5000" placeholder="写下理解、易错点或联想知识…">' + esc(ann.note || '') + '</textarea>' +
      '</div>' +
      '<p class="field-hint">批注独立保存在本地资料库，原文件不会被修改。</p>' +
      '<div id="ann-message" class="form-message" hidden></div>' +
      '<div class="modal-actions">' +
        '<button type="button" class="btn danger-ghost" data-ann-delete>删除</button>' +
        '<button type="button" class="btn ghost" data-modal-close>取消</button>' +
        '<button type="button" class="btn primary" data-ann-save>保存批注</button>' +
      '</div>';
    openModal({
      title: '编辑批注',
      eyebrow: '阅读标记',
      body: body,
      onMount: function (modalBody, token) {
        var noteInput = modalBody.querySelector('#ann-note-input');
        var message = modalBody.querySelector('#ann-message');
        var saveBtn = modalBody.querySelector('[data-ann-save]');
        var deleteBtn = modalBody.querySelector('[data-ann-delete]');
        var selectedColor = currentColor;
        modalBody.querySelectorAll('.color-choice').forEach(function (btn) {
          btn.addEventListener('click', function () {
            selectedColor = validColor(btn.getAttribute('data-color'));
            modalBody.querySelectorAll('.color-choice').forEach(function (other) {
              other.classList.toggle('active', other === btn);
            });
          });
        });
        saveBtn.addEventListener('click', async function () {
          var note = noteInput ? noteInput.value.trim() : '';
          if (cpLen(note) > 5000) {
            setFormMessage(message, '批注最多支持 5000 字。', 'error');
            return;
          }
          setFormMessage(message, '', '');
          setBusy(saveBtn, true, '保存中');
          token.lock(true);
          try {
            var data = await api('/api/annotations/' + encodeURIComponent(ann.id), {
              method: 'PATCH',
              body: { note: note, color: selectedColor }
            });
            var saved = data && data.annotation ? data.annotation : (data && data.id ? data : null);
            var idx = state.annotations.findIndex(function (a) { return a.id === ann.id; });
            if (idx !== -1) {
              var merged = {};
              for (var k in ann) if (Object.prototype.hasOwnProperty.call(ann, k)) merged[k] = ann[k];
              merged.note = note;
              merged.color = selectedColor;
              if (saved) {
                for (var j in saved) if (Object.prototype.hasOwnProperty.call(saved, j)) merged[j] = saved[j];
              }
              if (!merged.updated_at) merged.updated_at = new Date().toISOString();
              state.annotations[idx] = merged;
              ann = merged;
            }
            renderPaper();
            renderReaderHeader();
            if (annotationPanelOpen()) renderAnnotationPanel();
            refreshStats();
            setBusy(saveBtn, false);
            token.lock(false);
            token.close();
            toast('批注已保存', 'success');
          } catch (err) {
            setBusy(saveBtn, false);
            token.lock(false);
            setFormMessage(message, err.message || '保存批注失败', 'error');
          }
        });
        deleteBtn.addEventListener('click', async function () {
          var ok = await confirmDialog({
            title: '删除这条批注？',
            message: '标记和批注内容都会被删除，此操作不能撤销。',
            confirmText: '删除批注',
            danger: true
          });
          if (!ok) return;
          setFormMessage(message, '', '');
          setBusy(deleteBtn, true, '删除中');
          token.lock(true);
          try {
            await removeAnnotation(ann);
            setBusy(deleteBtn, false);
            token.lock(false);
            token.close();
            toast('批注已删除', 'success');
          } catch (err) {
            setBusy(deleteBtn, false);
            token.lock(false);
            setFormMessage(message, err.message || '删除批注失败', 'error');
          }
        });
      }
    });
  }

  function copyText(text) {
    function fallback() {
      return new Promise(function (resolve, reject) {
        try {
          var area = document.createElement('textarea');
          area.value = text;
          area.setAttribute('readonly', 'readonly');
          area.style.position = 'fixed';
          area.style.left = '-9999px';
          document.body.appendChild(area);
          area.select();
          var ok = document.execCommand('copy');
          document.body.removeChild(area);
          if (ok) resolve();
          else reject(new Error('浏览器不允许自动复制，请手动选择文字复制。'));
        } catch (err) {
          reject(err);
        }
      });
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).catch(fallback);
    }
    return fallback();
  }

  function docSelectOptions(selectedId, emptyLabel) {
    var html = '';
    if (emptyLabel) html += '<option value="">' + esc(emptyLabel) + '</option>';
    (state.documents || []).forEach(function (doc) {
      var selected = String(doc.id) === String(selectedId) ? ' selected' : '';
      html += '<option value="' + esc(doc.id) + '"' + selected + '>' + esc(doc.title || doc.filename || '未命名资料') + '</option>';
    });
    return html;
  }

  function translateDirectionLabel(direction) {
    if (direction === 'zh-en') return '中译英';
    if (direction === 'en-zh') return '英译中';
    return '自动检测';
  }

  function openTranslateModal(options) {
    options = options || {};
    var ready = isAIConfigured();
    var initialText = options.text || '';
    hideSelectionToolbar(true);
    clearNativeSelection();
    var body = '';
    if (!ready) {
      body += '<div class="notice warn">还没有配置 AI。填好 API Key 后即可翻译。<button type="button" class="link-btn" data-go-settings>去设置</button></div>';
    }
    body +=
      '<div class="field">' +
        '<label for="tr-text">原文 <span class="optional">最多 20000 字</span></label>' +
        '<textarea id="tr-text" rows="6" maxlength="20000" placeholder="输入或粘贴要翻译的文字…">' + esc(initialText) + '</textarea>' +
      '</div>' +
      '<div class="form-grid two">' +
        '<div class="field">' +
          '<label for="tr-direction">翻译方向</label>' +
          '<select id="tr-direction">' +
            '<option value="auto">自动检测</option>' +
            '<option value="zh-en">中译英</option>' +
            '<option value="en-zh">英译中</option>' +
          '</select>' +
        '</div>' +
        '<div class="field">' +
          '<label>说明</label>' +
          '<p class="field-hint">保留原文语气与术语；译文仅供参考，可对照原文检查。</p>' +
        '</div>' +
      '</div>' +
      '<div id="tr-result" class="translate-empty">译文会显示在这里。</div>' +
      '<div id="tr-message" class="form-message" hidden></div>' +
      '<div class="modal-actions">' +
        '<button type="button" class="btn ghost" data-modal-close>关闭</button>' +
        '<button type="button" class="btn primary" id="tr-run">开始翻译</button>' +
      '</div>';
    var token = openModal({
      title: '中英互译',
      eyebrow: 'TRANSLATE',
      size: 'wide',
      body: body,
      onMount: function (modalBody, tok) {
        var textEl = modalBody.querySelector('#tr-text');
        var directionEl = modalBody.querySelector('#tr-direction');
        var runBtn = modalBody.querySelector('#tr-run');
        var messageEl = modalBody.querySelector('#tr-message');
        var resultEl = modalBody.querySelector('#tr-result');
        var busy = false;
        var lastTranslation = '';
        if (!ready) {
          runBtn.disabled = true;
          runBtn.title = '请先配置 AI';
        }
        function showResult(data) {
          var translation = data && data.translation !== undefined ? String(data.translation) : '';
          lastTranslation = translation;
          resultEl.className = '';
          resultEl.innerHTML =
            '<div class="translate-result-head"><span>译文</span><span class="translate-meta">' + esc((data && data.model ? data.model : 'AI') + ' · ' + translateDirectionLabel(data && data.direction)) + '</span></div>' +
            '<div class="translate-result">' + esc(translation) + '</div>' +
            '<div class="translate-actions"><button type="button" class="btn small ghost" id="tr-copy">' + icon('check') + '复制译文</button></div>';
          var copyBtn = resultEl.querySelector('#tr-copy');
          if (copyBtn) copyBtn.addEventListener('click', function () {
            copyText(lastTranslation).then(function () {
              toast('译文已复制', 'success');
            }).catch(function (err) {
              toast(err.message || '复制失败', 'error');
            });
          });
        }
        async function runTranslation() {
          if (busy) return;
          if (!isAIConfigured()) {
            setFormMessage(messageEl, '还没有配置 AI，请先到设置页填写 API Key。', 'error');
            return;
          }
          var text = textEl.value.trim();
          if (!text) {
            setFormMessage(messageEl, '请先输入要翻译的文字。', 'info');
            textEl.focus();
            return;
          }
          if (cpLen(text) > 20000) {
            setFormMessage(messageEl, '一次最多翻译 20000 字，请缩短内容。', 'error');
            return;
          }
          setFormMessage(messageEl, '', '');
          busy = true;
          setBusy(runBtn, true, '翻译中');
          try {
            var data = await api('/api/translate', {
              method: 'POST',
              body: { text: text, direction: directionEl.value || 'auto' },
              timeout: 180000
            });
            if (!tok.isOpen()) return;
            showResult(data || {});
          } catch (err) {
            if (tok.isOpen()) setFormMessage(messageEl, err.message || '翻译失败', 'error');
          } finally {
            busy = false;
            setBusy(runBtn, false);
            if (!ready) runBtn.disabled = true;
          }
        }
        runBtn.addEventListener('click', runTranslation);
        textEl.addEventListener('keydown', function (e) {
          if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
            e.preventDefault();
            runTranslation();
          }
        });
        if (options.autoRun && initialText.trim() && ready) {
          setTimeout(runTranslation, 0);
        }
      }
    });
    return token;
  }

  function openGenerateModal(options) {
    options = options || {};
    var ready = isAIConfigured();
    var initialText = options.text || '';
    var presetDoc = options.docId || (state.currentDoc ? state.currentDoc.id : '');
    hideSelectionToolbar(true);
    clearNativeSelection();
    var hasDocs = (state.documents || []).length > 0;
    var aiOption = '<option value="ai"' + (ready ? '' : ' disabled') + '>AI 智能出题' + (ready ? '' : '（需配置 AI）') + '</option>';
    var localOption = '<option value="local">本地挖空（无需 Key）</option>';
    var body =
      (ready ? '' : '<div class="notice info">没有 AI 也可以使用「本地挖空」，它会从文本中挑选关键词自动挖空。</div>') +
      '<div class="form-grid three">' +
        '<div class="field">' +
          '<label for="gen-mode">出题方式</label>' +
          '<select id="gen-mode">' + (ready ? aiOption + localOption : localOption + aiOption) + '</select>' +
          '<p class="field-hint">AI 能理解语义；本地挖空不需要网络和 Key。</p>' +
        '</div>' +
        '<div class="field">' +
          '<label for="gen-count">题目数量</label>' +
          '<input id="gen-count" type="number" min="1" max="10" step="1" value="5">' +
        '</div>' +
        '<div class="field">' +
          '<label for="gen-difficulty">难度</label>' +
          '<select id="gen-difficulty">' +
            '<option value="easy">简单</option>' +
            '<option value="medium" selected>中等</option>' +
            '<option value="hard">困难</option>' +
          '</select>' +
        '</div>' +
      '</div>' +
      '<div class="field">' +
        '<label for="gen-doc">关联资料</label>' +
        '<select id="gen-doc">' + docSelectOptions(presetDoc, '不关联资料') + '</select>' +
        (hasDocs ? '' : '<p class="field-hint">书架还没有资料，可以直接粘贴文本出题。</p>') +
      '</div>' +
      '<div class="field">' +
        '<label for="gen-text">资料内容 <span class="optional">最多 40000 字</span></label>' +
        '<textarea id="gen-text" rows="8" maxlength="40000" placeholder="粘贴要出题的段落或知识点…">' + esc(initialText) + '</textarea>' +
        '<p class="field-hint">也可以在阅读器中选中文字，直接点「出题」。 <button type="button" class="link-btn" id="gen-fill"' + (hasDocs ? '' : ' disabled') + '>填入所选资料全文</button></p>' +
      '</div>' +
      '<div id="gen-message" class="form-message" hidden></div>' +
      '<div class="modal-actions">' +
        '<button type="button" class="btn ghost" data-modal-close>取消</button>' +
        '<button type="button" class="btn primary" id="gen-run">' + icon('sparkles') + '生成题目</button>' +
      '</div>';
    return openModal({
      title: '从文本出题',
      eyebrow: 'QUIZ ME',
      size: 'wide',
      body: body,
      onMount: function (modalBody, token) {
        var textEl = modalBody.querySelector('#gen-text');
        var modeEl = modalBody.querySelector('#gen-mode');
        var countEl = modalBody.querySelector('#gen-count');
        var difficultyEl = modalBody.querySelector('#gen-difficulty');
        var docEl = modalBody.querySelector('#gen-doc');
        var fillBtn = modalBody.querySelector('#gen-fill');
        var runBtn = modalBody.querySelector('#gen-run');
        var messageEl = modalBody.querySelector('#gen-message');
        var busy = false;
        function syncFillButton() {
          if (fillBtn) fillBtn.disabled = !docEl.value || busy;
        }
        if (docEl) docEl.addEventListener('change', syncFillButton);
        if (fillBtn) fillBtn.addEventListener('click', async function () {
          var docId = docEl.value;
          if (!docId) {
            setFormMessage(messageEl, '请先选择一份资料。', 'info');
            return;
          }
          setFormMessage(messageEl, '', '');
          setBusy(fillBtn, true, '读取中');
          try {
            var doc = null;
            if (state.currentDoc && String(state.currentDoc.id) === String(docId) && state.currentDoc.blocks) {
              doc = state.currentDoc;
            } else {
              var data = await api('/api/documents/' + encodeURIComponent(docId));
              doc = data.document || data;
            }
            var parts = (doc.blocks || []).filter(function (block) {
              return block && block.type !== 'page' && block.text;
            }).map(function (block) { return block.text; });
            var full = parts.join('\n\n');
            if (!full.trim()) {
              setFormMessage(messageEl, '这份资料里没有可读取的文本。', 'error');
              return;
            }
            var total = cpLen(full);
            textEl.value = cpSlice(full, 0, 40000);
            if (total > 40000) setFormMessage(messageEl, '资料较长，已填入前 40000 字。', 'info');
            else setFormMessage(messageEl, '已填入所选资料内容。', 'success');
            textEl.focus();
          } catch (err) {
            setFormMessage(messageEl, err.message || '读取资料失败', 'error');
          } finally {
            setBusy(fillBtn, false);
            syncFillButton();
          }
        });
        async function runGenerate() {
          if (busy) return;
          var text = textEl.value.trim();
          var mode = modeEl ? modeEl.value : 'local';
          var count = parseInt(countEl ? countEl.value : '5', 10);
          var difficulty = difficultyEl ? difficultyEl.value : 'medium';
          if (!text) {
            setFormMessage(messageEl, '请先输入或粘贴要出题的内容。', 'info');
            textEl.focus();
            return;
          }
          if (cpLen(text) > 40000) {
            setFormMessage(messageEl, '文本太长了，一次最多处理 40000 字，请删减一些。', 'error');
            return;
          }
          if (!(count >= 1 && count <= 10)) {
            setFormMessage(messageEl, '题目数量需要在 1 到 10 之间。', 'error');
            return;
          }
          if (['easy', 'medium', 'hard'].indexOf(difficulty) === -1) difficulty = 'medium';
          if (mode === 'ai' && !isAIConfigured()) {
            setFormMessage(messageEl, 'AI 出题需要先配置 API Key，也可以改用本地挖空。', 'error');
            return;
          }
          var payload = {
            text: text,
            count: count,
            difficulty: difficulty,
            mode: mode
          };
          if (docEl && docEl.value) payload.doc_id = docEl.value;
          setFormMessage(messageEl, '', '');
          busy = true;
          setBusy(runBtn, true, mode === 'ai' ? 'AI 出题中' : '生成中');
          syncFillButton();
          try {
            var data = await api('/api/questions/generate', {
              method: 'POST',
              body: payload,
              timeout: 240000
            });
            var generated = Number(data && data.generated || 0);
            var saved = Number(data && data.saved || 0);
            var skipped = Number(data && data.skipped_duplicates || 0);
            if (!token.isOpen()) {
              refreshStats();
              refreshDocuments();
              if (saved > 0) {
                toast('已新增 ' + saved + ' 道题' + (skipped > 0 ? '，另有 ' + skipped + ' 道重复已跳过' : ''), 'success');
              } else if (generated > 0) {
                toast('生成的内容与题库中已有题目重复，没有新增题目。', 'info');
              }
              return;
            }
            if (generated <= 0) {
              if (token.isOpen()) setFormMessage(messageEl, '这次没有生成有效题目，换一段更具体的文字或减少数量再试。', 'error');
              return;
            }
            var docFilter = docEl ? docEl.value : '';
            state.questionFilter = { doc_id: docFilter, type: '', search: '' };
            token.close();
            if (saved > 0) {
              toast('已新增 ' + saved + ' 道题' + (skipped > 0 ? '，另有 ' + skipped + ' 道重复已跳过' : ''), 'success');
            } else {
              toast('生成的内容与题库中已有题目重复，没有新增题目。', 'info');
            }
            showView('questions');
            refreshStats();
            refreshDocuments();
          } catch (err) {
            if (token.isOpen()) setFormMessage(messageEl, err.message || '出题失败', 'error');
          } finally {
            busy = false;
            setBusy(runBtn, false);
            syncFillButton();
          }
        }
        runBtn.addEventListener('click', runGenerate);
        textEl.addEventListener('keydown', function (e) {
          if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
            e.preventDefault();
            runGenerate();
          }
        });
        syncFillButton();
      }
    });
  }

  function engineLabel(engine) {
    if (engine === 'bing') return 'Bing';
    if (engine === 'duckduckgo' || engine === 'duck') return 'DuckDuckGo';
    if (!engine) return '网络搜索';
    return String(engine);
  }

  function openWebModal(options) {
    options = options || {};
    var ready = isAIConfigured();
    var presetDoc = options.docId || state.questionFilter.doc_id || '';
    var body =
      (ready ? '' : '<div class="notice warn">联网生成题目需要先配置 AI，用来阅读并整理网页内容；现在仍然可以搜索、查看结果。 <button type="button" class="link-btn" data-go-settings>去设置</button></div>') +
      '<div class="field">' +
        '<label for="web-query">搜索关键词</label>' +
        '<div class="search-input-row">' +
          '<input id="web-query" type="search" maxlength="200" placeholder="例如：初中英语 一般过去时 练习题" value="' + esc(options.query || '') + '">' +
          '<button type="button" class="btn primary" id="web-search">' + icon('search') + '搜索</button>' +
        '</div>' +
        '<p class="field-hint">知页会先在网络上搜索相关网页，再让 AI 读取其中最多 4 个页面并整理成题目。</p>' +
      '</div>' +
      '<div id="web-message" class="form-message" hidden></div>' +
      '<div class="search-meta" id="web-meta"></div>' +
      '<div id="web-results" class="search-results"><div class="search-empty">输入关键词并搜索，然后在结果中勾选最多 4 个网页作为出题依据。</div></div>' +
      '<div class="web-settings">' +
        '<div class="form-grid three">' +
          '<div class="field">' +
            '<label for="web-count">题目数量</label>' +
            '<input id="web-count" type="number" min="1" max="8" step="1" value="4">' +
          '</div>' +
          '<div class="field">' +
            '<label for="web-difficulty">难度</label>' +
            '<select id="web-difficulty">' +
              '<option value="easy">简单</option>' +
              '<option value="medium" selected>中等</option>' +
              '<option value="hard">困难</option>' +
            '</select>' +
          '</div>' +
          '<div class="field">' +
            '<label for="web-doc">关联资料</label>' +
            '<select id="web-doc">' + docSelectOptions(presetDoc, '不关联资料') + '</select>' +
          '</div>' +
        '</div>' +
      '</div>' +
      '<p class="field-hint">题目会保存来源链接，生成后可以在题库中作答和查看解析。</p>' +
      '<div class="modal-actions">' +
        '<button type="button" class="btn ghost" data-modal-close>取消</button>' +
        '<button type="button" class="btn primary" id="web-generate">' + icon('sparkles') + '生成题目</button>' +
      '</div>';
    return openModal({
      title: '联网搜题',
      eyebrow: 'SEARCH & QUIZ',
      size: 'wide',
      body: body,
      onMount: function (modalBody, token) {
        var queryEl = modalBody.querySelector('#web-query');
        var searchBtn = modalBody.querySelector('#web-search');
        var resultEl = modalBody.querySelector('#web-results');
        var metaEl = modalBody.querySelector('#web-meta');
        var messageEl = modalBody.querySelector('#web-message');
        var countEl = modalBody.querySelector('#web-count');
        var difficultyEl = modalBody.querySelector('#web-difficulty');
        var docEl = modalBody.querySelector('#web-doc');
        var generateBtn = modalBody.querySelector('#web-generate');
        var results = [];
        var selected = [];
        var activeQuery = '';
        var activeEngine = '';
        var searching = false;
        var generating = false;
        function updateMeta() {
          if (!metaEl) return;
          if (!results.length) {
            metaEl.textContent = '';
            return;
          }
          metaEl.textContent = '找到 ' + results.length + ' 条结果 · 已选 ' + selected.length + ' / 最多 4 个 · 来源：' + engineLabel(activeEngine);
        }
        function syncGenerate() {
          if (!generateBtn) return;
          var queryNow = queryEl.value.trim();
          generateBtn.disabled = !ready || searching || generating || !activeQuery || !selected.length || queryNow !== activeQuery;
          generateBtn.title = !ready ? '联网生成题目需要先配置 AI' : '';
        }
        function renderResults() {
          if (!results.length) {
            resultEl.innerHTML = '<div class="search-empty">没有找到相关结果，换个关键词或换一种说法再试试。</div>';
            updateMeta();
            syncGenerate();
            return;
          }
          resultEl.innerHTML = results.map(function (item, index) {
            var checked = selected.indexOf(index) !== -1;
            return '<label class="search-result' + (checked ? ' selected' : '') + '">' +
              '<input type="checkbox" data-web-index="' + index + '"' + (checked ? ' checked' : '') + '>' +
              '<span class="search-result-body">' +
                '<span class="search-result-title">' + esc(item.title || '（无标题）') + '</span>' +
                '<span class="search-result-url">' + esc(item.url) + '</span>' +
                '<span class="search-result-snippet">' + esc(item.snippet || '') + '</span>' +
              '</span>' +
            '</label>';
          }).join('');
          updateMeta();
          syncGenerate();
        }
        resultEl.addEventListener('change', function (e) {
          var checkbox = e.target.closest ? e.target.closest('input[type="checkbox"]') : null;
          if (!checkbox) return;
          var index = Number(checkbox.getAttribute('data-web-index'));
          if (checkbox.checked) {
            if (selected.length >= 4) {
              checkbox.checked = false;
              setFormMessage(messageEl, '最多选择 4 个网页，读太多网页会影响出题速度和质量。', 'info');
              return;
            }
            if (selected.indexOf(index) === -1) selected.push(index);
          } else {
            selected = selected.filter(function (i) { return i !== index; });
          }
          var label = checkbox.closest('.search-result');
          if (label) label.classList.toggle('selected', checkbox.checked);
          setFormMessage(messageEl, '', '');
          updateMeta();
          syncGenerate();
        });
        queryEl.addEventListener('input', syncGenerate);
        queryEl.addEventListener('keydown', function (e) {
          if (e.key === 'Enter') {
            e.preventDefault();
            doSearch();
          }
        });
        async function doSearch() {
          if (searching) return;
          var query = queryEl.value.trim();
          if (!query) {
            setFormMessage(messageEl, '请先输入搜索关键词。', 'info');
            queryEl.focus();
            return;
          }
          setFormMessage(messageEl, '', '');
          searching = true;
          activeQuery = '';
          activeEngine = '';
          results = [];
          selected = [];
          resultEl.innerHTML = '<div class="loading-row"><span class="spinner small"></span>正在搜索网页…</div>';
          metaEl.textContent = '';
          syncGenerate();
          setBusy(searchBtn, true, '搜索中');
          try {
            var data = await api('/api/search', {
              method: 'POST',
              body: { query: query, limit: 10 },
              timeout: 90000
            });
            if (!token.isOpen()) return;
            activeQuery = query;
            activeEngine = data && data.engine ? data.engine : '';
            results = ((data && data.results) || []).filter(function (item) {
              return item && safeHttpUrl(item.url);
            });
            selected = results.slice(0, 4).map(function (item, index) { return index; });
            renderResults();
            if (!results.length) setFormMessage(messageEl, '这次没有搜索到网页，可以换一个更具体的关键词。', 'info');
          } catch (err) {
            if (!token.isOpen()) return;
            activeQuery = '';
            activeEngine = '';
            results = [];
            selected = [];
            resultEl.innerHTML = '<div class="search-empty">搜索失败，可以稍后重试。</div>';
            updateMeta();
            setFormMessage(messageEl, err.message || '搜索失败', 'error');
          } finally {
            searching = false;
            setBusy(searchBtn, false);
            syncGenerate();
          }
        }
        searchBtn.addEventListener('click', doSearch);
        generateBtn.addEventListener('click', async function () {
          if (generating) return;
          if (!isAIConfigured()) {
            setFormMessage(messageEl, '联网生成题目需要先配置 AI，请到设置页填写 API Key。', 'error');
            return;
          }
          var queryNow = queryEl.value.trim();
          if (!activeQuery || queryNow !== activeQuery) {
            setFormMessage(messageEl, '请先搜索当前关键词，再从中选择网页生成题目。', 'info');
            return;
          }
          if (!selected.length) {
            setFormMessage(messageEl, '请至少勾选一个网页作为出题依据。', 'info');
            return;
          }
          var count = parseInt(countEl ? countEl.value : '4', 10);
          if (!(count >= 1 && count <= 8)) {
            setFormMessage(messageEl, '题目数量需要在 1 到 8 之间。', 'error');
            return;
          }
          var difficulty = difficultyEl ? difficultyEl.value : 'medium';
          if (['easy', 'medium', 'hard'].indexOf(difficulty) === -1) difficulty = 'medium';
          var chosen = selected.map(function (index) {
            var item = results[index];
            return { title: item.title || '', url: item.url, snippet: item.snippet || '' };
          }).filter(function (item) { return item && item.url; });
          if (!chosen.length) {
            setFormMessage(messageEl, '没有可用的网页，请重新搜索并勾选。', 'info');
            return;
          }
          var payload = {
            query: activeQuery,
            results: chosen,
            count: count,
            difficulty: difficulty
          };
          if (docEl && docEl.value) payload.doc_id = docEl.value;
          setFormMessage(messageEl, '', '');
          generating = true;
          setBusy(generateBtn, true, '阅读网页并出题');
          syncGenerate();
          try {
            var data = await api('/api/questions/from-web', {
              method: 'POST',
              body: payload,
              timeout: 240000
            });
            var generated = Number(data && data.generated || 0);
            var saved = Number(data && data.saved || 0);
            var skipped = Number(data && data.skipped_duplicates || 0);
            if (!token.isOpen()) {
              refreshStats();
              refreshDocuments();
              if (saved > 0) toast('已新增 ' + saved + ' 道题', 'success');
              return;
            }
            if (generated <= 0) {
              setFormMessage(messageEl, '这些网页里没有整理出有效题目，换几个网页或换个关键词再试。', 'error');
              return;
            }
            state.questionFilter = { doc_id: docEl ? docEl.value : '', type: '', search: '' };
            token.close();
            if (saved > 0) {
              toast('已新增 ' + saved + ' 道题' + (skipped > 0 ? '，另有 ' + skipped + ' 道重复已跳过' : ''), 'success');
            } else {
              toast('生成的内容与题库中已有题目重复，没有新增题目。', 'info');
            }
            showView('questions');
            refreshStats();
            refreshDocuments();
          } catch (err) {
            if (token.isOpen()) setFormMessage(messageEl, err.message || '联网出题失败', 'error');
          } finally {
            generating = false;
            setBusy(generateBtn, false);
            syncGenerate();
          }
        });
        syncGenerate();
      }
    });
  }

  function questionTypeLabel(type) {
    if (type === 'single_choice') return '单选题';
    if (type === 'true_false') return '判断题';
    return '填空题';
  }

  function questionOriginLabel(origin) {
    if (origin === 'local') return '本地挖空';
    if (origin === 'web') return '联网题目';
    if (origin === 'ai') return 'AI 生成';
    return '题目';
  }

  function questionDifficultyLabel(difficulty) {
    if (difficulty === 'easy') return '简单';
    if (difficulty === 'hard') return '困难';
    return '中等';
  }

  function questionTypeClass(type) {
    if (type === 'single_choice' || type === 'true_false' || type === 'fill_blank') return type;
    return 'fill_blank';
  }

  function questionOriginClass(origin) {
    if (origin === 'local' || origin === 'web' || origin === 'ai') return origin;
    return 'ai';
  }

  function questionDifficultyClass(difficulty) {
    if (difficulty === 'easy' || difficulty === 'hard' || difficulty === 'medium') return difficulty;
    return 'medium';
  }

  function questionFilterActive() {
    var filter = state.questionFilter || {};
    return !!(filter.doc_id || filter.type || filter.search);
  }

  function syncQuestionFilterInputs() {
    var filter = state.questionFilter || { doc_id: '', type: '', search: '' };
    var search = byId('q-search');
    if (search && search.value !== filter.search) search.value = filter.search || '';
    var type = byId('q-type-filter');
    if (type) type.value = filter.type || '';
    var doc = byId('q-doc-filter');
    if (doc) doc.value = filter.doc_id || '';
  }

  function enterQuestions() {
    var filter = state.questionFilter;
    var docSel = byId('q-doc-filter');
    if (filter.doc_id) {
      var exists = (state.documents || []).some(function (doc) {
        return String(doc.id) === String(filter.doc_id);
      });
      if (!exists) filter.doc_id = '';
    }
    if (docSel) {
      docSel.innerHTML = docSelectOptions(filter.doc_id, '全部文档');
      docSel.value = filter.doc_id || '';
    }
    syncQuestionFilterInputs();
    loadQuestions();
  }

  function loadQuestions() {
    var seq = ++state.questionRequestSeq;
    var list = byId('question-list');
    var empty = byId('questions-empty');
    var summary = byId('question-summary');
    if (summary) summary.textContent = '';
    if (empty) {
      empty.hidden = true;
      empty.innerHTML = '';
    }
    if (list) list.innerHTML = '<div class="loading-row"><span class="spinner small"></span>正在加载题目…</div>';
    var filter = state.questionFilter || {};
    var params = [];
    if (filter.doc_id) params.push('doc_id=' + encodeURIComponent(filter.doc_id));
    if (filter.type) params.push('type=' + encodeURIComponent(filter.type));
    if (filter.search) params.push('search=' + encodeURIComponent(filter.search));
    var url = '/api/questions' + (params.length ? '?' + params.join('&') : '');
    return api(url).then(function (data) {
      if (seq !== state.questionRequestSeq) return;
      state.questions = (data && data.questions) || [];
      renderQuestionCards();
    }).catch(function (err) {
      if (seq !== state.questionRequestSeq) return;
      state.questions = [];
      if (summary) summary.textContent = '';
      if (empty) {
        empty.hidden = true;
        empty.innerHTML = '';
      }
      if (list) {
        list.innerHTML =
          '<div class="empty-panel">' +
            '<span class="empty-icon">' + icon('info') + '</span>' +
            '<h3>题目加载失败</h3>' +
            '<p>' + esc(err.message || '请检查后端服务是否仍在运行。') + '</p>' +
            '<div class="empty-actions"><button type="button" class="btn small" data-q-retry>重试</button></div>' +
          '</div>';
      }
    });
  }

  function questionsEmptyHtml(filtered) {
    var title = filtered ? '没有符合筛选条件的题目' : '题库还是空的';
    var message = filtered
      ? '换一个关键词，或者清除筛选看看全部题目。'
      : '从一段文字生成填空题，或者联网搜索相关题目。';
    return '<span class="empty-icon">' + icon('questions') + '</span>' +
      '<h3>' + title + '</h3>' +
      '<p>' + message + '</p>' +
      '<div class="empty-actions">' +
        (filtered ? '<button type="button" class="btn small" data-q-empty-action="clear">' + icon('x') + '清除筛选</button>' : '') +
        '<button type="button" class="btn" data-q-empty-action="generate">' + icon('sparkles') + '从文本出题</button>' +
        '<button type="button" class="btn primary" data-q-empty-action="web">' + icon('globe') + '联网搜题</button>' +
      '</div>';
  }

  function displayAnswerText(question, answer) {
    if (question && question.type === 'single_choice' && answer) {
      var letter = String(answer).trim().charAt(0).toUpperCase();
      var idx = 'ABCDEFGH'.indexOf(letter);
      if (idx !== -1 && question.options && question.options[idx]) return question.options[idx];
    }
    return answer === undefined || answer === null ? '' : String(answer);
  }

  function questionSourceHtml(question) {
    var url = safeHttpUrl(question.source_url);
    var title = question.source_title || '';
    if (!url && !title) return '';
    var inner = '';
    if (url) {
      inner = '<a href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">' + esc(title || url) + '</a>';
    } else {
      inner = esc(title);
    }
    return '<div class="q-source">' + icon('globe') + '<span>来源：' + inner + '</span></div>';
  }

  function questionFeedbackHtml(question, fb) {
    if (!fb) return '';
    var correct = !!fb.correct;
    var submitted = displayAnswerText(question, fb.submitted);
    var expected = displayAnswerText(question, fb.answer);
    return '<div class="q-feedback ' + (correct ? 'correct' : 'wrong') + '">' +
      '<div class="q-feedback-title">' + icon(correct ? 'check' : 'x') + (correct ? '回答正确' : '再想一想') + '</div>' +
      '<div class="q-answer-line">你的答案：<strong>' + esc(submitted) + '</strong></div>' +
      '<div class="q-answer-line">正确答案：<strong>' + esc(expected) + '</strong></div>' +
      (fb.explanation ? '<div class="q-explanation">' + esc(fb.explanation) + '</div>' : '') +
    '</div>';
  }

  function renderQuestionCard(question) {
    var qid = String(question.id);
    var type = questionTypeClass(question.type);
    var origin = questionOriginClass(question.origin);
    var diff = questionDifficultyClass(question.difficulty);
    var draft = state.questionDrafts[qid];
    var fb = state.questionFeedback[qid];
    var tags =
      '<span class="tag type-' + type + '">' + questionTypeLabel(question.type) + '</span>' +
      '<span class="tag origin-' + origin + '">' + questionOriginLabel(question.origin) + '</span>' +
      '<span class="tag diff-' + diff + '">' + questionDifficultyLabel(question.difficulty) + '</span>';
    var optionsHtml = '';
    if (question.type === 'single_choice' && Array.isArray(question.options)) {
      optionsHtml = '<div class="q-options">' + question.options.map(function (option, index) {
        var letter = String.fromCharCode(65 + index);
        var checked = draft === letter ? ' checked' : '';
        return '<label class="q-option">' +
          '<input type="radio" name="q-opt-' + esc(qid) + '" value="' + letter + '" data-q-option' + checked + '>' +
          '<span>' + esc(option) + '</span>' +
        '</label>';
      }).join('') + '</div>';
    } else if (question.type === 'true_false') {
      var values = ['正确', '错误'];
      optionsHtml = '<div class="q-options">' + values.map(function (value) {
        var checked = draft === value ? ' checked' : '';
        return '<label class="q-option">' +
          '<input type="radio" name="q-tf-' + esc(qid) + '" value="' + value + '" data-q-option' + checked + '>' +
          '<span>' + value + '</span>' +
        '</label>';
      }).join('') + '</div>';
    } else {
      optionsHtml = '<div class="q-answer-row">' +
        '<label for="q-answer-' + esc(qid) + '">你的答案</label>' +
        '<input class="q-answer-input" id="q-answer-' + esc(qid) + '" type="text" maxlength="2000" placeholder="填写答案…" data-q-input value="' + esc(draft === undefined ? '' : draft) + '">' +
      '</div>';
    }
    return '<article class="q-card" data-question-id="' + esc(qid) + '">' +
      '<div class="q-head">' +
        '<div class="q-tags">' + tags + '</div>' +
        '<button type="button" class="icon-btn danger" data-q-delete title="删除题目" aria-label="删除题目">' + icon('trash') + '</button>' +
      '</div>' +
      '<div class="q-question">' + esc(question.question || '') + '</div>' +
      optionsHtml +
      '<div class="q-submit-row">' +
        '<button type="button" class="btn primary small" data-q-submit>' + (fb ? '再答一次' : '提交答案') + '</button>' +
        '<span class="q-hint">' + (fb ? '修改答案后可以再次提交。' : '提交后会显示正确答案与解析。') + '</span>' +
      '</div>' +
      questionFeedbackHtml(question, fb) +
      questionSourceHtml(question) +
      '<div class="q-foot">' +
        '<span>练习 ' + Number(question.attempts || 0) + ' 次</span>' +
        '<span>答对 ' + Number(question.correct_attempts || 0) + ' 次</span>' +
        '<span>添加于 ' + esc(formatDate(question.created_at)) + '</span>' +
      '</div>' +
    '</article>';
  }

  function renderQuestionCards() {
    var list = byId('question-list');
    var empty = byId('questions-empty');
    var summary = byId('question-summary');
    var questions = state.questions || [];
    var filter = state.questionFilter || {};
    var filtered = questionFilterActive();
    if (summary) {
      var parts = [];
      if (filter.doc_id) {
        var doc = (state.documents || []).filter(function (d) { return String(d.id) === String(filter.doc_id); })[0];
        parts.push('资料：' + esc(doc ? (doc.title || doc.filename) : '未知资料'));
      }
      if (filter.type) parts.push('题型：' + questionTypeLabel(filter.type));
      if (filter.search) parts.push('关键词：' + esc(filter.search));
      summary.innerHTML = '<span><strong>' + questions.length + '</strong> 道题</span>' +
        (parts.length ? '<span class="muted">' + parts.join(' · ') + '</span>' : '');
    }
    if (!questions.length) {
      if (list) list.innerHTML = '';
      if (empty) {
        empty.hidden = false;
        empty.innerHTML = questionsEmptyHtml(filtered);
      }
      return;
    }
    if (empty) {
      empty.hidden = true;
      empty.innerHTML = '';
    }
    if (list) list.innerHTML = questions.map(renderQuestionCard).join('');
  }

  function findQuestion(id) {
    return (state.questions || []).filter(function (item) {
      return String(item.id) === String(id);
    })[0] || null;
  }

  function clearQuestionFeedback(qid, card) {
    if (!state.questionFeedback[qid]) return;
    delete state.questionFeedback[qid];
    if (!card) return;
    var fb = card.querySelector('.q-feedback');
    if (fb && fb.parentNode) fb.parentNode.removeChild(fb);
    var submit = card.querySelector('[data-q-submit]');
    if (submit) submit.textContent = '提交答案';
    var hint = card.querySelector('.q-hint');
    if (hint) hint.textContent = '提交后会显示正确答案与解析。';
  }

  async function submitQuestion(question, button, card) {
    var qid = String(question.id);
    var answer = state.questionDrafts[qid];
    if (answer === undefined || answer === null) {
      var input = card ? card.querySelector('[data-q-input]') : null;
      if (input) {
        answer = input.value;
      } else {
        var checked = card ? card.querySelector('input[data-q-option]:checked') : null;
        if (checked) answer = checked.value;
      }
    }
    answer = answer === undefined || answer === null ? '' : String(answer).trim();
    if (!answer) {
      toast('先写下或选择一个答案。', 'info');
      var focusInput = card ? card.querySelector('[data-q-input]') : null;
      if (focusInput) focusInput.focus();
      return;
    }
    if (cpLen(answer) > 2000) {
      toast('答案太长了，请控制在 2000 字以内。', 'error');
      return;
    }
    setBusy(button, true, '批改中');
    try {
      var data = await api('/api/questions/' + encodeURIComponent(qid) + '/attempt', {
        method: 'POST',
        body: { answer: answer },
        timeout: 60000
      });
      state.questionDrafts[qid] = answer;
      state.questionFeedback[qid] = {
        correct: !!(data && data.correct),
        answer: data && data.answer !== undefined ? data.answer : '',
        explanation: data && data.explanation ? data.explanation : '',
        submitted: answer
      };
      if (data && data.attempts !== undefined) question.attempts = data.attempts;
      else question.attempts = Number(question.attempts || 0) + 1;
      if (data && data.correct_attempts !== undefined) question.correct_attempts = data.correct_attempts;
      else if (data && data.correct) question.correct_attempts = Number(question.correct_attempts || 0) + 1;
      renderQuestionCards();
      refreshStats();
    } catch (err) {
      setBusy(button, false);
      toast(err.message || '提交失败', 'error');
    }
  }

  async function deleteQuestion(id, button) {
    var question = findQuestion(id);
    if (!question) return;
    var preview = question.question || '';
    if (cpLen(preview) > 36) preview = cpSlice(preview, 0, 36) + '…';
    var ok = await confirmDialog({
      title: '删除这道题？',
      message: '「' + preview + '」将从题库移除，它的作答记录也会一起删除，此操作不能撤销。',
      confirmText: '删除题目',
      danger: true
    });
    if (!ok) return;
    setBusy(button, true, '删除中');
    try {
      await api('/api/questions/' + encodeURIComponent(String(id)), { method: 'DELETE' });
      state.questions = (state.questions || []).filter(function (item) {
        return String(item.id) !== String(id);
      });
      delete state.questionDrafts[String(id)];
      delete state.questionFeedback[String(id)];
      renderQuestionCards();
      refreshStats();
      refreshDocuments();
      toast('题目已删除', 'success');
    } catch (err) {
      setBusy(button, false);
      toast(err.message || '删除题目失败', 'error');
    }
  }

  function bindQuestionEvents() {
    var genBtn = byId('q-open-generate');
    if (genBtn) genBtn.addEventListener('click', function () {
      openGenerateModal({ text: '', docId: state.questionFilter.doc_id || '' });
    });
    var webBtn = byId('q-open-web');
    if (webBtn) webBtn.addEventListener('click', function () {
      openWebModal({ docId: state.questionFilter.doc_id || '' });
    });
    var docFilter = byId('q-doc-filter');
    if (docFilter) docFilter.addEventListener('change', function () {
      state.questionFilter.doc_id = docFilter.value;
      loadQuestions();
    });
    var typeFilter = byId('q-type-filter');
    if (typeFilter) typeFilter.addEventListener('change', function () {
      state.questionFilter.type = typeFilter.value;
      loadQuestions();
    });
    var searchInput = byId('q-search');
    var searchTimer = null;
    if (searchInput) searchInput.addEventListener('input', function () {
      state.questionFilter.search = searchInput.value.trim();
      if (searchTimer) clearTimeout(searchTimer);
      searchTimer = setTimeout(function () {
        if (state.view === 'questions') loadQuestions();
      }, 280);
    });
    var clearBtn = byId('q-clear-filter');
    if (clearBtn) clearBtn.addEventListener('click', function () {
      state.questionFilter = { doc_id: '', type: '', search: '' };
      if (searchTimer) clearTimeout(searchTimer);
      syncQuestionFilterInputs();
      loadQuestions();
    });
    var list = byId('question-list');
    if (list) {
      list.addEventListener('click', function (e) {
        var retry = e.target.closest('[data-q-retry]');
        if (retry) {
          loadQuestions();
          return;
        }
        var submit = e.target.closest('[data-q-submit]');
        if (submit) {
          var card = submit.closest('.q-card');
          if (!card) return;
          var question = findQuestion(card.getAttribute('data-question-id'));
          if (question) submitQuestion(question, submit, card);
          return;
        }
        var del = e.target.closest('[data-q-delete]');
        if (del) {
          var delCard = del.closest('.q-card');
          if (!delCard) return;
          deleteQuestion(delCard.getAttribute('data-question-id'), del);
        }
      });
      list.addEventListener('input', function (e) {
        var input = e.target.closest('[data-q-input]');
        if (!input) return;
        var card = input.closest('.q-card');
        if (!card) return;
        var qid = card.getAttribute('data-question-id');
        state.questionDrafts[qid] = input.value;
        clearQuestionFeedback(qid, card);
      });
      list.addEventListener('change', function (e) {
        var option = e.target.closest('[data-q-option]');
        if (!option) return;
        var card = option.closest('.q-card');
        if (!card) return;
        var qid = card.getAttribute('data-question-id');
        state.questionDrafts[qid] = option.value;
        clearQuestionFeedback(qid, card);
      });
    }
    var empty = byId('questions-empty');
    if (empty) {
      empty.addEventListener('click', function (e) {
        var action = e.target.closest('[data-q-empty-action]');
        if (!action) return;
        var name = action.getAttribute('data-q-empty-action');
        if (name === 'clear') {
          state.questionFilter = { doc_id: '', type: '', search: '' };
          syncQuestionFilterInputs();
          loadQuestions();
        } else if (name === 'generate') {
          openGenerateModal({ text: '', docId: state.questionFilter.doc_id || '' });
        } else if (name === 'web') {
          openWebModal({ docId: state.questionFilter.doc_id || '' });
        }
      });
    }
  }

  var dialogueListSeq = 0;
  var dialogueLoadSeq = 0;
  var dialogueTargetId = '';

  function dialogueExtraOf(msg) {
    if (!msg || !msg.extra) return {};
    var extra = msg.extra;
    if (typeof extra === 'string') {
      try { extra = JSON.parse(extra); } catch (err) { return {}; }
    }
    return extra && typeof extra === 'object' ? extra : {};
  }

  function chatRolesText(dialogue) {
    var parts = [];
    if (dialogue && dialogue.user_role) parts.push('你：' + dialogue.user_role);
    if (dialogue && dialogue.ai_role) parts.push('AI：' + dialogue.ai_role);
    return parts.join(' · ');
  }

  function dialogueMessageHtml(msg) {
    if (!msg) return '';
    var text = msg.content === null || msg.content === undefined ? '' : String(msg.content);
    if (msg.role === 'user') {
      return '<div class="msg msg-user' + (msg.pending ? ' msg-pending' : '') + '">' +
        '<div class="msg-body"><div class="msg-bubble">' + nl2br(text) + '</div></div>' +
        '<div class="msg-avatar">你</div>' +
      '</div>';
    }
    var extra = dialogueExtraOf(msg);
    var extras = '';
    if (extra.reply_zh) {
      extras += '<div class="msg-translation"><details><summary>中文参考</summary><div>' + nl2br(extra.reply_zh) + '</div></details></div>';
    }
    var corrections = Array.isArray(extra.corrections) ? extra.corrections : [];
    var correctionRows = corrections.map(function (raw) {
      var item = raw && typeof raw === 'object' ? raw : { original: raw };
      var original = item.original === null || item.original === undefined ? '' : String(item.original);
      var corrected = item.corrected === null || item.corrected === undefined ? '' : String(item.corrected);
      var why = item.why === null || item.why === undefined ? '' : String(item.why);
      if (!original && !corrected && !why) return '';
      return '<div class="correction-item">' +
        ((original || corrected) ? '<div class="correction-line">' +
          (original ? '<span class="correction-bad">' + esc(original) + '</span>' : '') +
          (corrected ? '<span class="correction-arrow">→</span><span class="correction-good">' + esc(corrected) + '</span>' : '') +
        '</div>' : '') +
        (why ? '<div class="correction-why">' + esc(why) + '</div>' : '') +
      '</div>';
    }).filter(function (row) { return !!row; }).join('');
    if (correctionRows) {
      extras += '<div class="feedback-card"><div class="feedback-title">表达修正</div>' + correctionRows + '</div>';
    }
    var suggestions = Array.isArray(extra.suggestions) ? extra.suggestions : [];
    var chips = suggestions.map(function (raw) {
      var suggestion = '';
      if (typeof raw === 'string') suggestion = raw;
      else if (raw && typeof raw === 'object') suggestion = raw.text || raw.suggestion || '';
      suggestion = String(suggestion || '').trim();
      if (!suggestion) return '';
      return '<button type="button" class="suggestion-chip" data-suggestion="' + esc(suggestion) + '">' + esc(suggestion) + '</button>';
    }).filter(function (chip) { return !!chip; }).join('');
    if (chips) {
      extras += '<div class="feedback-card"><div class="feedback-title">下一句可以这样说</div><div class="suggestion-chips">' + chips + '</div></div>';
    }
    return '<div class="msg msg-assistant">' +
      '<div class="msg-avatar">' + icon('sparkles') + '</div>' +
      '<div class="msg-body">' +
        '<div class="msg-bubble">' + nl2br(text) + '</div>' +
        extras +
      '</div>' +
    '</div>';
  }

  function scrollChatToBottom() {
    var el = byId('chat-messages');
    if (!el) return;
    window.requestAnimationFrame(function () {
      el.scrollTop = el.scrollHeight;
    });
  }

  function updateChatControls() {
    var ready = isAIConfigured();
    var sending = !!state.chatSending;
    var loading = !!state.dialogueLoading;
    var busy = sending || loading;
    var hasDialogue = !!state.dialogue;
    var input = byId('chat-input');
    var sendBtn = byId('chat-send');
    var deleteBtn = byId('chat-delete');
    var mainNewBtn = byId('d-new');
    var emptyNewBtn = byId('chat-new');
    if (deleteBtn) deleteBtn.disabled = busy || !hasDialogue;
    if (mainNewBtn) mainNewBtn.disabled = busy;
    if (emptyNewBtn) emptyNewBtn.disabled = busy;
    var items = document.querySelectorAll('#dialogue-list .dialogue-item');
    for (var i = 0; i < items.length; i++) items[i].disabled = busy;
    if (input) input.disabled = busy || !hasDialogue || !ready;
    if (sendBtn) {
      var text = input ? input.value.trim() : '';
      sendBtn.disabled = busy || !hasDialogue || !ready || !text || cpLen(text) > 2000;
    }
    var warning = byId('chat-warning');
    if (warning && !hasDialogue) {
      warning.hidden = true;
      warning.innerHTML = '';
    }
  }

  function updateChatTopicOverflow() {
    var btn = byId('chat-topic-open');
    if (!btn) return;
    if (!state.dialogue || window.innerWidth > 980) {
      btn.hidden = true;
      return;
    }
    var topicEl = byId('chat-topic');
    var scenarioEl = byId('chat-scenario');
    var clipped = (topicEl && topicEl.scrollHeight > topicEl.clientHeight + 1) ||
      (scenarioEl && !scenarioEl.hidden && scenarioEl.scrollHeight > scenarioEl.clientHeight + 1);
    btn.hidden = !clipped;
  }

  function openChatTopicModal() {
    var chat = state.dialogue;
    if (!chat) return;
    var body =
      '<div class="chat-topic-full">' +
        '<div class="chat-kicker"><span class="level-badge">' + esc(chat.level || 'B1') + '</span>' +
          '<span class="muted">' + esc(chatRolesText(chat)) + '</span></div>' +
        '<h3>' + esc(chat.topic || '未命名对话') + '</h3>' +
        (chat.scenario ? '<p>' + esc(chat.scenario) + '</p>' : '') +
      '</div>';
    openModal({ title: '完整主题', eyebrow: '情景对话', size: 'small', body: body });
  }

  function renderChat() {
    var emptyEl = byId('chat-empty');
    var activeEl = byId('chat-active');
    var warning = byId('chat-warning');
    var chat = state.dialogue;
    if (!chat) {
      if (emptyEl) emptyEl.hidden = false;
      if (activeEl) activeEl.hidden = true;
      if (warning) { warning.hidden = true; warning.innerHTML = ''; }
      updateChatControls();
      updateChatTopicOverflow();
      return;
    }
    if (emptyEl) emptyEl.hidden = true;
    if (activeEl) activeEl.hidden = false;
    var levelEl = byId('chat-level');
    if (levelEl) levelEl.textContent = chat.level || 'B1';
    var rolesEl = byId('chat-roles');
    if (rolesEl) rolesEl.textContent = chatRolesText(chat);
    var topicEl = byId('chat-topic');
    if (topicEl) topicEl.textContent = chat.topic || '未命名对话';
    var scenarioEl = byId('chat-scenario');
    if (scenarioEl) {
      scenarioEl.textContent = chat.scenario || '';
      scenarioEl.hidden = !chat.scenario;
    }
    if (warning) {
      if (!isAIConfigured()) {
        warning.hidden = false;
        warning.innerHTML = 'AI 尚未配置，当前无法继续对话。 <button type="button" class="link-btn" data-go-settings>去设置</button>';
      } else {
        warning.hidden = true;
        warning.innerHTML = '';
      }
    }
    var messagesEl = byId('chat-messages');
    if (messagesEl) {
      var messages = Array.isArray(chat.messages) ? chat.messages : [];
      var html = messages.map(dialogueMessageHtml).join('');
      if (state.chatSending) {
        html += '<div class="msg msg-assistant">' +
          '<div class="msg-avatar">' + icon('sparkles') + '</div>' +
          '<div class="msg-body"><div class="msg-bubble typing-bubble">' +
            '<span class="typing-dot"></span><span class="typing-dot"></span><span class="typing-dot"></span>' +
          '</div></div>' +
        '</div>';
      }
      if (!html) html = '<div class="list-empty">这场对话还没有消息。</div>';
      messagesEl.innerHTML = html;
    }
    updateChatControls();
    window.requestAnimationFrame(updateChatTopicOverflow);
  }

  function renderDialogueList() {
    var listEl = byId('dialogue-list');
    var countEl = byId('d-count');
    if (countEl) countEl.textContent = String((state.dialogues || []).length);
    if (!listEl) return;
    var items = Array.isArray(state.dialogues) ? state.dialogues : [];
    if (!items.length) {
      if (!state.dialoguesLoaded) {
        listEl.innerHTML = '<div class="loading-row"><span class="spinner small"></span>正在加载对话…</div>';
      } else {
        listEl.innerHTML = '<div class="list-empty">还没有练习记录。点「新建对话」，让 AI 先开口。</div>';
      }
      return;
    }
    var activeId = dialogueTargetId || (state.dialogue ? String(state.dialogue.id) : '');
    var busy = !!state.chatSending || !!state.dialogueLoading;
    listEl.innerHTML = items.map(function (item) {
      var id = String(item.id);
      var count = item.message_count === null || item.message_count === undefined ? 0 : Number(item.message_count) || 0;
      return '<button type="button" class="dialogue-item' + (id === activeId ? ' active' : '') + '" data-dialogue-id="' + esc(id) + '"' + (busy ? ' disabled' : '') + '>' +
        '<div class="dlg-top">' +
          '<span class="dlg-topic">' + esc(item.topic || '未命名对话') + '</span>' +
          '<span class="dlg-level">' + esc(item.level || 'B1') + '</span>' +
        '</div>' +
        '<div class="dlg-meta">' + count + ' 条消息 · ' + esc(relTime(item.updated_at || item.created_at)) + '</div>' +
      '</button>';
    }).join('');
  }

  function syncDialogueListItem(dialogue) {
    if (!dialogue || dialogue.id === null || dialogue.id === undefined) return;
    var item = {
      id: dialogue.id,
      topic: dialogue.topic || '',
      scenario: dialogue.scenario || '',
      level: dialogue.level || 'B1',
      ai_role: dialogue.ai_role || '',
      user_role: dialogue.user_role || '',
      created_at: dialogue.created_at || '',
      updated_at: dialogue.updated_at || dialogue.created_at || '',
      message_count: Array.isArray(dialogue.messages) ? dialogue.messages.length : 0
    };
    state.dialogues = [item].concat((state.dialogues || []).filter(function (other) {
      return String(other.id) !== String(dialogue.id);
    }));
  }

  async function loadDialogue(id) {
    if (state.chatSending) return;
    var wanted = String(id === null || id === undefined ? '' : id);
    if (!wanted) return;
    var seq = ++dialogueLoadSeq;
    dialogueTargetId = wanted;
    state.dialogueLoading = true;
    renderDialogueList();
    updateChatControls();
    try {
      var data = await api('/api/dialogues/' + encodeURIComponent(wanted), { timeout: 30000 });
      if (seq !== dialogueLoadSeq) return;
      var dialogue = data && data.dialogue ? data.dialogue : data;
      if (!dialogue || !dialogue.id) throw new Error('没有找到这组对话。');
      state.dialogue = dialogue;
      state.dialogueLoading = false;
      dialogueTargetId = '';
      var input = byId('chat-input');
      if (input) input.value = '';
      renderDialogueList();
      renderChat();
      scrollChatToBottom();
    } catch (err) {
      if (seq !== dialogueLoadSeq) return;
      state.dialogueLoading = false;
      dialogueTargetId = '';
      renderDialogueList();
      renderChat();
      toast((err && err.message) || '加载对话失败，请稍后重试。', 'error');
    }
  }

  function selectDialogue(id) {
    if (state.chatSending) {
      toast('请等这轮回复完成后再切换对话。', 'info');
      return;
    }
    if (state.dialogueLoading) return;
    if (state.dialogue && String(state.dialogue.id) === String(id)) return;
    loadDialogue(id);
  }

  async function refreshDialogueList() {
    var seq = ++dialogueListSeq;
    try {
      var data = await api('/api/dialogues', { timeout: 30000 });
      if (seq !== dialogueListSeq) return;
      state.dialogues = data && Array.isArray(data.dialogues) ? data.dialogues : [];
      state.dialoguesLoaded = true;
      renderDialogueList();
      if (state.chatSending) {
        renderChat();
        return;
      }
      if (state.dialogueLoading && dialogueTargetId) {
        renderDialogueList();
        return;
      }
      var currentId = state.dialogue ? String(state.dialogue.id) : '';
      if (currentId) {
        var exists = state.dialogues.some(function (item) { return String(item.id) === currentId; });
        if (exists) {
          renderDialogueList();
          renderChat();
          return;
        }
      }
      if (state.dialogues.length) {
        await loadDialogue(state.dialogues[0].id);
      } else {
        state.dialogue = null;
        state.dialogueLoading = false;
        dialogueTargetId = '';
        var input = byId('chat-input');
        if (input) input.value = '';
        renderDialogueList();
        renderChat();
      }
    } catch (err) {
      if (seq !== dialogueListSeq) return;
      state.dialoguesLoaded = true;
      var listEl = byId('dialogue-list');
      if (listEl) {
        listEl.innerHTML = '<div class="list-empty">对话列表加载失败。<br><button type="button" class="link-btn" data-dlg-reload>重试</button></div>';
      }
      var countEl = byId('d-count');
      if (countEl) countEl.textContent = String((state.dialogues || []).length);
      renderChat();
    }
  }

  function enterDialogues() {
    if (state.chatSending) {
      renderDialogueList();
      renderChat();
      return;
    }
    if (!state.dialoguesLoaded) {
      var listEl = byId('dialogue-list');
      if (listEl) listEl.innerHTML = '<div class="loading-row"><span class="spinner small"></span>正在加载对话…</div>';
    }
    refreshDialogueList();
  }

  function openNewDialogueModal() {
    if (state.chatSending || state.dialogueLoading) {
      toast('请稍等一下再新建对话。', 'info');
      return;
    }
    if (!isAIConfigured()) {
      openModal({
        title: '先连接 AI',
        eyebrow: '情景对话',
        size: 'small',
        body:
          '<div class="notice warn">' + icon('info') + '<div>新建情景对话需要 AI 扮演角色并回复，请先到设置页填写 API Key。</div></div>' +
          '<p class="modal-confirm-text">阅读、批注和本地挖空不需要 API Key，可以继续使用。</p>' +
          '<div class="modal-actions">' +
            '<button type="button" class="btn ghost" data-modal-close>稍后</button>' +
            '<button type="button" class="btn primary" data-go-settings>去设置</button>' +
          '</div>'
      });
      return;
    }
    var levels = state.meta && Array.isArray(state.meta.levels) && state.meta.levels.length ? state.meta.levels : ['A2', 'B1', 'B2', 'C1'];
    var levelOptions = levels.map(function (level) {
      return '<option value="' + esc(level) + '"' + (level === 'B1' ? ' selected' : '') + '>' + esc(level) + '</option>';
    }).join('');
    var body =
      '<form id="dlg-form">' +
        '<div class="field">' +
          '<label for="dlg-topic">对话主题</label>' +
          '<input id="dlg-topic" type="text" maxlength="200" placeholder="例如：在咖啡馆点单、机场问路、求职面试">' +
        '</div>' +
        '<div class="field">' +
          '<label for="dlg-scenario">场景补充 <span class="optional">可选</span></label>' +
          '<textarea id="dlg-scenario" rows="2" maxlength="500" placeholder="例如：你是第一次来伦敦的游客"></textarea>' +
        '</div>' +
        '<div class="form-grid two">' +
          '<div class="field">' +
            '<label for="dlg-level">英语难度</label>' +
            '<select id="dlg-level">' + levelOptions + '</select>' +
          '</div>' +
          '<div class="field">' +
            '<label for="dlg-user-role">你的角色 <span class="optional">可选</span></label>' +
            '<input id="dlg-user-role" type="text" maxlength="100" placeholder="例如：顾客">' +
          '</div>' +
        '</div>' +
        '<div class="field">' +
          '<label for="dlg-ai-role">AI 的角色 <span class="optional">可选</span></label>' +
          '<input id="dlg-ai-role" type="text" maxlength="100" placeholder="例如：咖啡店店员；留空由 AI 安排">' +
        '</div>' +
        '<div class="notice info">' + icon('info') + '<div>AI 会先开口。对话过程中会给出中文参考、表达修正和下一句建议。</div></div>' +
        '<div id="dlg-message" class="form-message" hidden></div>' +
        '<div class="modal-actions">' +
          '<button type="button" class="btn ghost" data-modal-close>取消</button>' +
          '<button type="submit" class="btn primary" id="dlg-create">' + icon('sparkles') + '开始对话</button>' +
        '</div>' +
      '</form>';
    openModal({
      title: '新建情景对话',
      eyebrow: 'NEW SCENE',
      size: 'wide',
      body: body,
      onMount: function (modalBody, token) {
        var form = modalBody.querySelector('#dlg-form');
        var topicInput = modalBody.querySelector('#dlg-topic');
        var scenarioInput = modalBody.querySelector('#dlg-scenario');
        var levelInput = modalBody.querySelector('#dlg-level');
        var userRoleInput = modalBody.querySelector('#dlg-user-role');
        var aiRoleInput = modalBody.querySelector('#dlg-ai-role');
        var message = modalBody.querySelector('#dlg-message');
        var createBtn = modalBody.querySelector('#dlg-create');
        var creating = false;
        if (!form) return;
        form.addEventListener('submit', async function (e) {
          e.preventDefault();
          if (creating) return;
          var topic = topicInput ? topicInput.value.trim() : '';
          if (!topic) {
            setFormMessage(message, '请先填写对话主题。', 'error');
            if (topicInput) topicInput.focus();
            return;
          }
          if (cpLen(topic) > 200) {
            setFormMessage(message, '对话主题最多 200 字。', 'error');
            return;
          }
          var payload = {
            topic: topic,
            scenario: scenarioInput ? scenarioInput.value.trim() : '',
            level: levelInput ? levelInput.value : 'B1',
            ai_role: aiRoleInput ? aiRoleInput.value.trim() : '',
            user_role: userRoleInput ? userRoleInput.value.trim() : ''
          };
          setFormMessage(message, '', '');
          creating = true;
          setBusy(createBtn, true, 'AI 正在准备开场…');
          try {
            var data = await api('/api/dialogues', { method: 'POST', body: payload, timeout: 120000 });
            var dialogue = data && data.dialogue ? data.dialogue : data;
            if (!dialogue || dialogue.id === null || dialogue.id === undefined) throw new Error('AI 没有返回对话内容。');
            var wasLoaded = !!state.dialoguesLoaded;
            dialogueListSeq++;
            syncDialogueListItem(dialogue);
            if (token.isOpen()) {
              token.close();
              state.dialogue = dialogue;
              state.dialogueLoading = false;
              dialogueTargetId = '';
              var input = byId('chat-input');
              if (input) input.value = '';
              renderDialogueList();
              renderChat();
              scrollChatToBottom();
            } else {
              if (!state.dialogue) {
                state.dialogue = dialogue;
                var hiddenInput = byId('chat-input');
                if (hiddenInput) hiddenInput.value = '';
                renderChat();
              }
              renderDialogueList();
              toast('新对话已创建，可以在列表中查看。', 'success');
            }
            if (!wasLoaded) refreshDialogueList();
          } catch (err) {
            if (token.isOpen()) setFormMessage(message, (err && err.message) || '创建对话失败，请稍后重试。', 'error');
            else toast((err && err.message) || '创建对话失败，请稍后重试。', 'error');
          } finally {
            creating = false;
            setBusy(createBtn, false);
          }
        });
      }
    });
  }

  async function sendChatMessage() {
    if (state.chatSending) return;
    var dialogue = state.dialogue;
    if (!dialogue || dialogue.id === null || dialogue.id === undefined) return;
    if (!isAIConfigured()) {
      toast('请先配置 AI 再继续对话。', 'info');
      return;
    }
    var input = byId('chat-input');
    var content = input ? input.value.trim() : '';
    if (!content) return;
    if (cpLen(content) > 2000) {
      toast('单条消息最多 2000 字。', 'error');
      return;
    }
    var dialogueId = String(dialogue.id);
    if (!Array.isArray(dialogue.messages)) dialogue.messages = [];
    var tempId = 'pending-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8);
    dialogue.messages.push({
      id: tempId,
      dialogue_id: dialogue.id,
      role: 'user',
      content: content,
      extra: {},
      created_at: new Date().toISOString(),
      pending: true
    });
    state.chatSending = true;
    if (input) input.value = '';
    renderChat();
    scrollChatToBottom();
    try {
      var data = await api('/api/dialogues/' + encodeURIComponent(dialogueId) + '/messages', {
        method: 'POST',
        body: { content: content },
        timeout: 120000
      });
      var updated = data && data.dialogue ? data.dialogue : data;
      if (!updated || updated.id === null || updated.id === undefined) throw new Error('没有收到 AI 的回复。');
      state.chatSending = false;
      state.dialogue = updated;
      syncDialogueListItem(updated);
      renderDialogueList();
      renderChat();
      scrollChatToBottom();
    } catch (err) {
      state.chatSending = false;
      if (state.dialogue && Array.isArray(state.dialogue.messages)) {
        state.dialogue.messages = state.dialogue.messages.filter(function (msg) { return msg.id !== tempId; });
      }
      if (input) input.value = content;
      renderChat();
      updateChatControls();
      toast((err && err.message) || '发送失败，请稍后重试。', 'error');
      if (input) {
        try { input.focus(); } catch (e) {}
      }
    }
  }

  async function deleteDialogueById(id) {
    if (state.chatSending) {
      toast('请等这轮回复完成后再删除对话。', 'info');
      return;
    }
    if (state.dialogueLoading) return;
    var targetId = String(id === null || id === undefined ? '' : id);
    if (!targetId) return;
    var item = (state.dialogues || []).filter(function (row) { return String(row.id) === targetId; })[0];
    var topic = item ? item.topic : ((state.dialogue && String(state.dialogue.id) === targetId) ? state.dialogue.topic : '这组对话');
    var confirmed = await confirmDialog({
      title: '删除这组对话？',
      message: '删除《' + (topic || '未命名对话') + '》后，对话和聊天记录会被永久删除，无法恢复。',
      confirmText: '删除对话',
      cancelText: '保留',
      danger: true
    });
    if (!confirmed) return;
    try {
      await api('/api/dialogues/' + encodeURIComponent(targetId), { method: 'DELETE', timeout: 30000 });
      state.dialogues = (state.dialogues || []).filter(function (row) { return String(row.id) !== targetId; });
      var wasCurrent = !!(state.dialogue && String(state.dialogue.id) === targetId);
      if (wasCurrent) {
        state.dialogue = null;
        state.dialogueLoading = false;
        dialogueTargetId = '';
        var input = byId('chat-input');
        if (input) input.value = '';
        renderDialogueList();
        if (state.dialogues.length) {
          await loadDialogue(state.dialogues[0].id);
        } else {
          renderChat();
        }
      } else {
        renderDialogueList();
      }
      toast('对话已删除。', 'success');
    } catch (err) {
      toast((err && err.message) || '删除对话失败，请稍后重试。', 'error');
    }
  }

  function bindDialogueEvents() {
    var mainNew = byId('d-new');
    if (mainNew) mainNew.addEventListener('click', openNewDialogueModal);
    var emptyNew = byId('chat-new');
    if (emptyNew) emptyNew.addEventListener('click', openNewDialogueModal);
    var topicOpen = byId('chat-topic-open');
    if (topicOpen) topicOpen.addEventListener('click', openChatTopicModal);
    var listEl = byId('dialogue-list');
    if (listEl) {
      listEl.addEventListener('click', function (e) {
        var reload = e.target.closest('[data-dlg-reload]');
        if (reload) {
          enterDialogues();
          return;
        }
        var item = e.target.closest('.dialogue-item');
        if (!item) return;
        selectDialogue(item.getAttribute('data-dialogue-id'));
      });
    }
    var chatInput = byId('chat-input');
    if (chatInput) {
      chatInput.addEventListener('input', function () { updateChatControls(); });
      chatInput.addEventListener('keydown', function (e) {
        if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;
        e.preventDefault();
        sendChatMessage();
      });
    }
    var sendBtn = byId('chat-send');
    if (sendBtn) sendBtn.addEventListener('click', sendChatMessage);
    var deleteBtn = byId('chat-delete');
    if (deleteBtn) {
      deleteBtn.addEventListener('click', function () {
        if (state.dialogue) deleteDialogueById(state.dialogue.id);
      });
    }
    var messagesEl = byId('chat-messages');
    if (messagesEl) {
      messagesEl.addEventListener('click', function (e) {
        var chip = e.target.closest('[data-suggestion]');
        if (!chip) return;
        if (state.chatSending || !isAIConfigured()) return;
        var input = byId('chat-input');
        if (!input || input.disabled) return;
        input.value = chip.getAttribute('data-suggestion') || '';
        updateChatControls();
        try { input.focus(); } catch (err) {}
      });
    }
  }

  var SETTINGS_ENV_LABELS = {
    api_key: 'ZHIYE_API_KEY',
    base_url: 'ZHIYE_BASE_URL',
    chat_model: 'ZHIYE_CHAT_MODEL',
    translate_model: 'ZHIYE_TRANSLATE_MODEL'
  };

  function providerPresets() {
    var meta = state.meta || {};
    var presets = meta.provider_presets;
    if (!presets || typeof presets !== 'object' || Array.isArray(presets)) return {};
    return presets;
  }

  function renderProviderList() {
    var list = byId('provider-list');
    if (!list) return;
    var presets = providerPresets();
    var keys = Object.keys(presets);
    if (!keys.length) {
      list.innerHTML = '<li><strong>兼容 OpenAI 的服务</strong><code>任何 /chat/completions 接口</code></li>';
      return;
    }
    list.innerHTML = keys.map(function (key) {
      var item = presets[key] || {};
      var address = item.base_url || '自定义兼容地址';
      return '<li><strong>' + esc(item.label || key) + '</strong><code>' + esc(address) + '</code></li>';
    }).join('');
  }

  function renderEnvNote() {
    var note = byId('env-note');
    if (!note) return;
    var settings = state.settings || {};
    var keys = Array.isArray(settings.env_override_keys) ? settings.env_override_keys : [];
    var names = [];
    keys.forEach(function (key) {
      var label = SETTINGS_ENV_LABELS[key] || ('ZHIYE_' + String(key).toUpperCase());
      if (names.indexOf(label) === -1) names.push(label);
    });
    if (!names.length) {
      note.hidden = true;
      note.textContent = '';
      return;
    }
    note.hidden = false;
    note.textContent = '检测到环境变量覆盖：' + names.join('、') + '。它们会优先于这里保存的设置；如需以页面设置为准，请移除对应环境变量并重启知页。';
  }

  function setKeyVisibility(show) {
    var input = byId('set-api-key');
    var toggle = byId('set-toggle-key');
    if (input) input.type = show ? 'text' : 'password';
    if (toggle) {
      toggle.innerHTML = icon(show ? 'eye-off' : 'eye') + '<span>' + (show ? '隐藏' : '显示') + '</span>';
      toggle.setAttribute('aria-label', show ? '隐藏 Key' : '显示 Key');
    }
  }

  function renderSettingsForm() {
    var settings = state.settings || {};
    var presets = providerPresets();
    var keys = Object.keys(presets);
    var provider = String(settings.provider || 'deepseek');
    var select = byId('set-provider');
    var activeProvider = provider;
    if (select) {
      var options = keys.map(function (key) {
        var item = presets[key] || {};
        return '<option value="' + esc(key) + '">' + esc(item.label || key) + '</option>';
      }).join('');
      if (keys.indexOf(provider) === -1) {
        var fallbackLabel = provider === 'custom' ? '自定义 / 其他兼容服务' : provider;
        options += '<option value="' + esc(provider) + '">' + esc(fallbackLabel) + '</option>';
      }
      if (!options) options = '<option value="custom">自定义 / 其他兼容服务</option>';
      select.innerHTML = options;
      select.value = provider;
      if (select.value !== provider) {
        var fallback = presets.custom ? 'custom' : (keys[0] || 'custom');
        select.value = fallback;
      }
      activeProvider = select.value;
      select.setAttribute('data-prev', activeProvider);
    }
    var preset = presets[activeProvider] || {};
    var hint = byId('provider-hint');
    if (hint) hint.textContent = preset.hint || '';

    var baseInput = byId('set-base-url');
    if (baseInput) {
      baseInput.value = String(settings.base_url || '');
      baseInput.placeholder = preset.base_url || 'https://api.example.com/v1';
    }
    var chatInput = byId('set-chat-model');
    if (chatInput) {
      chatInput.value = String(settings.chat_model || '');
      chatInput.placeholder = preset.chat_model || '模型名称';
    }
    var translateInput = byId('set-translate-model');
    if (translateInput) translateInput.value = String(settings.translate_model || '');

    var temperature = Number(settings.temperature);
    if (!isFinite(temperature)) temperature = 0.7;
    temperature = Math.max(0, Math.min(2, Math.round(temperature * 100) / 100));
    var tempInput = byId('set-temperature');
    if (tempInput) tempInput.value = String(temperature);
    var tempLabel = byId('temp-value');
    if (tempLabel) tempLabel.textContent = temperature.toFixed(2);

    var timeout = Number(settings.timeout);
    if (!isFinite(timeout)) timeout = 60;
    timeout = Math.max(5, Math.min(300, Math.round(timeout)));
    var timeoutInput = byId('set-timeout');
    if (timeoutInput) timeoutInput.value = String(timeout);

    var keyInput = byId('set-api-key');
    if (keyInput) {
      keyInput.value = '';
      keyInput.placeholder = settings.has_api_key ? '留空保持不变，粘贴新 Key 可替换' : '粘贴你的 API Key';
    }
    var clearInput = byId('set-clear-key');
    if (clearInput) clearInput.checked = false;
    setKeyVisibility(false);

    var keyHint = byId('set-key-hint');
    if (keyHint) {
      if (settings.api_key_source === 'env') {
        keyHint.textContent = '当前使用环境变量 ZHIYE_API_KEY 提供的 Key' +
          (settings.api_key_masked ? '（' + settings.api_key_masked + '）' : '') +
          '。环境变量优先于本页设置；移除环境变量并重启知页后，才会使用这里保存的 Key。';
      } else if (settings.api_key_source === 'settings') {
        keyHint.textContent = '已保存在本机' +
          (settings.api_key_masked ? '（' + settings.api_key_masked + '）' : '') +
          '。输入框留空表示保持不变；粘贴新 Key 并保存即可替换。';
      } else {
        keyHint.textContent = '还没有可用的 API Key。留空也可以保存其他设置，但翻译、AI 出题、联网搜题和情景对话需要 Key。';
      }
    }

    renderProviderList();
    renderEnvNote();

    var form = byId('settings-form');
    if (form) form.noValidate = true;
    var message = byId('settings-message');
    if (message) setFormMessage(message, '', '');
  }

  function applyProviderPreset() {
    var select = byId('set-provider');
    if (!select) return;
    var next = select.value;
    var prev = select.getAttribute('data-prev') || '';
    var presets = providerPresets();
    var target = presets[next] || {};
    var previous = presets[prev] || null;
    var baseInput = byId('set-base-url');
    if (baseInput) {
      var currentBase = baseInput.value.trim();
      var oldBase = previous ? String(previous.base_url || '') : '';
      if (!currentBase || (previous && currentBase === oldBase)) baseInput.value = String(target.base_url || '');
      baseInput.placeholder = target.base_url || 'https://api.example.com/v1';
    }
    var chatInput = byId('set-chat-model');
    if (chatInput) {
      var currentChat = chatInput.value.trim();
      var oldChat = previous ? String(previous.chat_model || '') : '';
      if (!currentChat || (previous && currentChat === oldChat)) chatInput.value = String(target.chat_model || '');
      chatInput.placeholder = target.chat_model || '模型名称';
    }
    var hint = byId('provider-hint');
    if (hint) hint.textContent = target.hint || '';
    select.setAttribute('data-prev', next);
  }

  function collectSettingsForm(forTest) {
    var select = byId('set-provider');
    var baseInput = byId('set-base-url');
    var keyInput = byId('set-api-key');
    var clearInput = byId('set-clear-key');
    var chatInput = byId('set-chat-model');
    var translateInput = byId('set-translate-model');
    var tempInput = byId('set-temperature');
    var timeoutInput = byId('set-timeout');
    var provider = select && select.value ? select.value : 'custom';
    var baseUrl = baseInput ? baseInput.value.trim() : '';
    var apiKey = keyInput ? keyInput.value.trim() : '';
    var clearKey = !!(clearInput && clearInput.checked);
    var chatModel = chatInput ? chatInput.value.trim() : '';
    var translateModel = translateInput ? translateInput.value.trim() : '';
    var temperature = tempInput ? Number(tempInput.value) : 0.7;
    var timeout = timeoutInput ? Number(timeoutInput.value) : 60;

    if (!baseUrl) throw new Error('请填写 API 地址。');
    if (!/^https?:\/\//i.test(baseUrl)) throw new Error('API 地址格式不正确，应以 https:// 或 http:// 开头。');
    var parsed = null;
    try { parsed = new URL(baseUrl); } catch (e) { parsed = null; }
    if (!parsed || (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') || !parsed.hostname) {
      throw new Error('API 地址格式不正确，应以 https:// 或 http:// 开头。');
    }
    if (!chatModel) throw new Error('请填写对话模型名称。');
    if (cpLen(chatModel) > 200) throw new Error('对话模型名称最多 200 字。');
    if (cpLen(translateModel) > 200) throw new Error('翻译模型名称最多 200 字。');
    if (cpLen(apiKey) > 500) throw new Error('API Key 过长，请检查是否粘贴了多余内容。');
    if (clearKey && apiKey) throw new Error('请勿同时填写新 Key 并勾选清除已保存的 Key。');
    if (!isFinite(temperature) || temperature < 0 || temperature > 2) {
      throw new Error('生成温度需要在 0 到 2 之间。');
    }
    if (!isFinite(timeout) || timeout < 5 || timeout > 300 || Math.floor(timeout) !== timeout) {
      throw new Error('请求超时需要在 5 到 300 秒之间（整数）。');
    }
    if (forTest) {
      var envHasKey = !!(state.settings && Array.isArray(state.settings.env_override_keys) &&
        state.settings.env_override_keys.indexOf('api_key') !== -1);
      var hasUsableKey = !!apiKey || envHasKey || (!!(state.settings && state.settings.has_api_key) && !clearKey);
      if (!hasUsableKey) throw new Error('测试连接前，请先填写可用的 API Key。');
    }
    return {
      provider: provider,
      base_url: baseUrl,
      api_key: apiKey,
      chat_model: chatModel,
      translate_model: translateModel,
      temperature: temperature,
      timeout: Math.round(timeout),
      clear_api_key: clearKey
    };
  }

  async function saveSettings() {
    var saveBtn = byId('settings-save');
    var testBtn = byId('settings-test');
    var messageEl = byId('settings-message');
    if (saveBtn && saveBtn.disabled) return;
    var payload;
    try {
      payload = collectSettingsForm(false);
    } catch (err) {
      setFormMessage(messageEl, err.message || '设置填写有误。', 'error');
      return;
    }
    var testWasDisabled = testBtn ? testBtn.disabled : false;
    if (saveBtn) setBusy(saveBtn, true, '保存中…');
    if (testBtn) testBtn.disabled = true;
    setFormMessage(messageEl, '', '');
    try {
      var data = await api('/api/settings', {
        method: 'PUT',
        body: payload,
        timeout: 60000
      });
      state.settings = data || {};
      renderSettingsForm();
      updateAIStatus();
      var after = state.settings || {};
      var envKeys = Array.isArray(after.env_override_keys) ? after.env_override_keys : [];
      var text = '设置已保存。';
      var type = 'success';
      if (!after.has_api_key) {
        text = '设置已保存；但还没有可用的 API Key，翻译、AI 出题和情景对话暂时不可用。';
        type = 'info';
      } else if (!after.ai_configured) {
        text = '设置已保存；但当前配置还不完整，AI 功能暂时不可用。';
        type = 'info';
      }
      if (envKeys.length) text += ' 注意：环境变量仍在覆盖部分配置。';
      setFormMessage(byId('settings-message'), text, type);
      toast('设置已保存', 'success');
    } catch (err) {
      setFormMessage(byId('settings-message'), err.message || '保存失败，请稍后重试。', 'error');
    } finally {
      if (saveBtn) setBusy(saveBtn, false);
      if (testBtn) testBtn.disabled = testWasDisabled;
    }
  }

  async function testSettings() {
    var saveBtn = byId('settings-save');
    var testBtn = byId('settings-test');
    var messageEl = byId('settings-message');
    if (testBtn && testBtn.disabled) return;
    var payload;
    try {
      payload = collectSettingsForm(true);
    } catch (err) {
      setFormMessage(messageEl, err.message || '设置填写有误。', 'error');
      return;
    }
    var saveWasDisabled = saveBtn ? saveBtn.disabled : false;
    if (saveBtn) saveBtn.disabled = true;
    if (testBtn) setBusy(testBtn, true, '测试中…');
    setFormMessage(messageEl, '', '');
    try {
      var data = await api('/api/settings/test', {
        method: 'POST',
        body: payload,
        timeout: Math.max(90000, payload.timeout * 1000 + 10000)
      });
      if (data && data.ok === false) throw new Error(data.error || data.detail || '连接测试没有通过。');
      var model = (data && data.model) ? String(data.model) : payload.chat_model;
      var elapsed = Number(data && data.elapsed);
      var text = '连接成功：模型 ' + model;
      if (isFinite(elapsed)) text += '，耗时 ' + elapsed.toFixed(2) + ' 秒';
      var reply = data && data.reply ? String(data.reply).replace(/\s+/g, ' ').trim() : '';
      if (reply) {
        var shortReply = cpLen(reply) > 180 ? cpSlice(reply, 0, 180) + '…' : reply;
        text += '，模型回复：' + shortReply;
      }
      text += '。测试不会保存设置，请点击“保存设置”使其生效。';
      setFormMessage(messageEl, text, 'success');
    } catch (err) {
      setFormMessage(messageEl, err.message || '连接测试失败，请检查 Key、API 地址和网络。', 'error');
    } finally {
      if (saveBtn) saveBtn.disabled = saveWasDisabled;
      if (testBtn) setBusy(testBtn, false);
    }
  }

  function bindSettingsEvents() {
    var form = byId('settings-form');
    if (form) {
      form.noValidate = true;
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        saveSettings();
      });
    }
    var testBtn = byId('settings-test');
    if (testBtn) testBtn.addEventListener('click', testSettings);
    var providerSelect = byId('set-provider');
    if (providerSelect) providerSelect.addEventListener('change', applyProviderPreset);
    var toggle = byId('set-toggle-key');
    if (toggle) {
      toggle.addEventListener('click', function () {
        var input = byId('set-api-key');
        if (!input) return;
        setKeyVisibility(input.type === 'password');
        try { input.focus(); } catch (e) {}
      });
    }
    var temp = byId('set-temperature');
    if (temp) {
      temp.addEventListener('input', function () {
        var label = byId('temp-value');
        var value = Number(temp.value);
        if (label) label.textContent = (isFinite(value) ? value : 0.7).toFixed(2);
      });
    }
  }

  function notesActiveItem() {
    var notes = state.notes;
    for (var i = 0; i < notes.items.length; i++) {
      if (String(notes.items[i].id) === String(notes.activeId)) return notes.items[i];
    }
    return null;
  }

  function setNotesSaveState(text, type) {
    var el = byId('notes-save-state');
    if (!el) return;
    el.textContent = text || '';
    el.className = 'notes-save-state' + (type ? ' ' + type : '');
  }

  function setNotesMessage(text, type) {
    setFormMessage(byId('notes-message'), text, type);
  }

  function notesExcerpt(text) {
    var clean = String(text || '').replace(/\s+/g, ' ').trim();
    if (!clean) return '暂无内容';
    return cpSlice(clean, 0, 96);
  }

  function renderNotesDocOptions(selectedId, activeItem) {
    var select = byId('notes-doc');
    if (!select) return;
    var docs = Array.isArray(state.documents) ? state.documents : [];
    var html = '<option value="">不关联资料</option>';
    var seen = {};
    docs.forEach(function (doc) {
      if (!doc || !doc.id) return;
      seen[String(doc.id)] = true;
      html += '<option value="' + esc(doc.id) + '">' + esc(doc.title || '未命名资料') + '</option>';
    });
    if (selectedId && !seen[String(selectedId)]) {
      var label = activeItem && activeItem.doc_title ? activeItem.doc_title : '已关联的资料';
      html += '<option value="' + esc(selectedId) + '">' + esc(label) + '</option>';
    }
    select.innerHTML = html;
    select.value = selectedId ? String(selectedId) : '';
  }

  function notesUpdateDocButton() {
    var select = byId('notes-doc');
    var btn = byId('notes-open-doc');
    if (!btn) return;
    var hasDoc = !!(select && select.value);
    btn.hidden = !hasDoc;
    btn.disabled = !hasDoc;
  }

  function renderNotesList() {
    var notes = state.notes;
    var list = byId('notes-list');
    var count = byId('notes-count');
    if (count) count.textContent = formatNumber(notes.items.length) + ' 条';
    if (!list) return;
    if (!notes.items.length) {
      list.innerHTML = '<p class="notes-list-empty">还没有记事。点击“新建记事”开始写第一条。</p>';
      return;
    }
    list.innerHTML = notes.items.map(function (item) {
      var active = String(item.id) === String(notes.activeId);
      var link = item.doc_id
        ? '<span class="notes-item-link">' + icon('file') + '<span>' + esc(item.doc_title || '已关联的资料') + '</span></span>'
        : '';
      return '<button class="notes-item' + (active ? ' active' : '') + '" type="button" data-note-id="' + esc(item.id) + '"' + (active ? ' aria-current="true"' : '') + '>' +
        '<span class="notes-item-top"><strong>' + esc(item.title || '未命名记事') + '</strong><time>' + esc(relTime(item.updated_at || item.created_at)) + '</time></span>' +
        '<span class="notes-item-excerpt">' + esc(notesExcerpt(item.content)) + '</span>' +
        link +
      '</button>';
    }).join('');
  }

  function renderNotesEditor() {
    var notes = state.notes;
    var item = notesActiveItem();
    var empty = byId('notes-empty');
    var form = byId('notes-form');
    if (!empty || !form) return;
    if (!item) {
      empty.hidden = false;
      form.hidden = true;
      setNotesSaveState('', '');
      var updatedEmpty = byId('notes-updated');
      if (updatedEmpty) updatedEmpty.textContent = '';
      var openEmpty = byId('notes-open-doc');
      if (openEmpty) openEmpty.hidden = true;
      renderNotesList();
      return;
    }
    empty.hidden = true;
    form.hidden = false;
    var titleInput = byId('notes-title');
    var contentInput = byId('notes-content');
    if (titleInput) titleInput.value = item.title || '';
    if (contentInput) contentInput.value = item.content || '';
    renderNotesDocOptions(item.doc_id || '', item);
    notesUpdateDocButton();
    var updated = byId('notes-updated');
    if (updated) updated.textContent = item.updated_at ? '最近编辑 ' + formatDateTime(item.updated_at) : '';
    setNotesSaveState('已保存', '');
    renderNotesList();
  }

  function notesApplyItems(items, options) {
    options = options || {};
    var notes = state.notes;
    notes.items = items || [];
    notes.loaded = true;
    var activeExists = false;
    for (var i = 0; i < notes.items.length; i++) {
      if (String(notes.items[i].id) === String(notes.activeId)) {
        activeExists = true;
        break;
      }
    }
    if (!activeExists) {
      notes.activeId = null;
      notes.dirty = false;
    }
    if (!notes.activeId && notes.items.length && options.selectFirst !== false) {
      notes.activeId = notes.items[0].id;
    }
    if (state.view === 'notes' && !notes.dirty) renderNotesEditor();
    else renderNotesList();
  }

  async function loadNotes(options) {
    options = options || {};
    var seq = ++notesLoadSeq;
    state.notes.loading = true;
    try {
      var data = await api('/api/notes', { timeout: 20000 });
      if (seq !== notesLoadSeq) return null;
      var items = data && Array.isArray(data.notes) ? data.notes : [];
      notesApplyItems(items, options);
      return items;
    } catch (err) {
      if (seq !== notesLoadSeq) return null;
      if (!options.silent) {
        setNotesMessage(err && err.message ? err.message : '读取记事失败，请稍后重试。', 'error');
      }
      return null;
    } finally {
      if (seq === notesLoadSeq) state.notes.loading = false;
    }
  }

  function scheduleNotesSave() {
    var notes = state.notes;
    if (!notes.activeId) return;
    notes.dirty = true;
    notes.changeSeq++;
    setNotesSaveState('未保存', 'pending');
    if (notes.saveTimer) window.clearTimeout(notes.saveTimer);
    notes.saveTimer = window.setTimeout(function () {
      notes.saveTimer = null;
      flushNotesSave().catch(function () {});
    }, 900);
  }

  async function flushNotesSave() {
    var notes = state.notes;
    if (notes.saveTimer) {
      window.clearTimeout(notes.saveTimer);
      notes.saveTimer = null;
    }
    if (notes.flushPromise) return notes.flushPromise;
    if (!notes.dirty) return null;
    notes.flushPromise = (async function () {
      try {
        while (notes.dirty) {
          var item = notesActiveItem();
          if (!item) {
            notes.dirty = false;
            break;
          }
          var titleInput = byId('notes-title');
          var contentInput = byId('notes-content');
          var docSelect = byId('notes-doc');
          var payload = {
            title: titleInput ? titleInput.value : '',
            content: contentInput ? contentInput.value : '',
            doc_id: docSelect && docSelect.value ? docSelect.value : null
          };
          var seq = notes.changeSeq;
          var id = item.id;
          setNotesSaveState('保存中…', '');
          var result = await api('/api/notes/' + encodeURIComponent(id), {
            method: 'PUT',
            body: payload
          });
          var saved = result && result.note ? result.note : null;
          var target = null;
          for (var i = 0; i < notes.items.length; i++) {
            if (String(notes.items[i].id) === String(id)) target = notes.items[i];
          }
          if (saved && target) {
            ['title', 'content', 'doc_id', 'doc_title', 'created_at', 'updated_at'].forEach(function (key) {
              if (saved[key] !== undefined) target[key] = saved[key];
            });
          }
          if (notes.changeSeq === seq) notes.dirty = false;
          if (String(notes.activeId) === String(id)) {
            if (saved && saved.updated_at) {
              var updatedEl = byId('notes-updated');
              if (updatedEl) updatedEl.textContent = '最近编辑 ' + formatDateTime(saved.updated_at);
            }
            setNotesSaveState(notes.changeSeq === seq ? '已保存' : '未保存', notes.changeSeq === seq ? '' : 'pending');
          }
          renderNotesList();
          if (notes.changeSeq !== seq) notes.dirty = true;
        }
      } catch (err) {
        if (state.view === 'notes') setNotesSaveState('保存失败，请重试', 'error');
        throw err;
      } finally {
        notes.flushPromise = null;
      }
    })();
    return notes.flushPromise;
  }

  function saveNotesNow() {
    var btn = byId('notes-save');
    setBusy(btn, true, '保存中…');
    return flushNotesSave().then(function () {
      toast('记事已保存', 'success');
      return true;
    }).catch(function (err) {
      toast(err && err.message ? err.message : '保存记事失败。', 'error');
      return false;
    }).finally(function () {
      setBusy(btn, false);
    });
  }

  function triggerExportDownload(url) {
    var link = document.createElement('a');
    link.href = url;
    link.setAttribute('download', '');
    link.style.display = 'none';
    document.body.appendChild(link);
    try {
      link.click();
    } finally {
      window.setTimeout(function () {
        if (link.parentNode) link.parentNode.removeChild(link);
      }, 1000);
    }
  }

  async function exportNotes() {
    var notes = state.notes;
    if (!notes.loaded || notes.loading) {
      toast('记事还在加载，请稍后再试。', 'info');
      return;
    }
    if (!notes.items.length) {
      toast('还没有可以导出的记事。', 'info');
      return;
    }
    var btn = byId('notes-export');
    try {
      await flushNotesSave();
    } catch (err) {
      setNotesMessage(err && err.message ? err.message : '保存记事失败，请稍后重试。', 'error');
      return;
    }
    setBusy(btn, true, '准备导出…');
    try {
      triggerExportDownload('/api/notes/export.zip');
      setNotesMessage('已开始导出记事本 ZIP：按关联资料分文件夹整理全部记事，每篇记事为 .txt 纯文本。', 'success');
      toast('已开始导出记事本 ZIP（.txt 纯文本）。', 'success');
    } finally {
      setBusy(btn, false);
    }
  }

  function selectNote(id) {
    var notes = state.notes;
    if (!id || String(id) === String(notes.activeId)) return Promise.resolve();
    return flushNotesSave().then(function () {
      if (String(notes.activeId) === String(id)) return;
      notes.activeId = id;
      notes.dirty = false;
      notes.changeSeq++;
      renderNotesEditor();
    }, function () {
      return null;
    });
  }

  async function createNote() {
    try {
      await flushNotesSave();
    } catch (err) {
      return;
    }
    var buttons = [byId('notes-new'), byId('notes-empty-new')];
    buttons.forEach(function (btn) { setBusy(btn, true, '新建中…'); });
    try {
      var result = await api('/api/notes', {
        method: 'POST',
        body: { title: '', content: '', doc_id: null }
      });
      var note = result && result.note ? result.note : null;
      if (!note) throw new Error('没有返回新建的记事。');
      state.notes.items.unshift(note);
      state.notes.activeId = note.id;
      state.notes.dirty = false;
      state.notes.changeSeq++;
      renderNotesEditor();
      var title = byId('notes-title');
      if (title) {
        try { title.focus(); } catch (e) {}
      }
      setNotesMessage('', 'info');
    } catch (err) {
      setNotesMessage(err && err.message ? err.message : '新建记事失败。', 'error');
    } finally {
      buttons.forEach(function (btn) { setBusy(btn, false); });
    }
  }

  async function deleteActiveNote() {
    var item = notesActiveItem();
    if (!item) return;
    var ok = await confirmDialog({
      title: '删除这条记事？',
      message: '删除后，这条记事会从本机和之后同步的设备中移除。',
      confirmText: '删除',
      danger: true
    });
    if (!ok) return;
    try {
      await flushNotesSave();
    } catch (err) {}
    var btn = byId('notes-delete');
    setBusy(btn, true, '删除中…');
    try {
      await api('/api/notes/' + encodeURIComponent(item.id), { method: 'DELETE' });
      state.notes.items = state.notes.items.filter(function (note) {
        return String(note.id) !== String(item.id);
      });
      state.notes.activeId = state.notes.items.length ? state.notes.items[0].id : null;
      state.notes.dirty = false;
      state.notes.changeSeq++;
      renderNotesEditor();
      setNotesMessage('记事已删除。', 'success');
    } catch (err) {
      setNotesMessage(err && err.message ? err.message : '删除记事失败。', 'error');
    } finally {
      setBusy(btn, false);
    }
  }

  function openActiveNoteDocument() {
    var select = byId('notes-doc');
    var docId = select ? select.value : '';
    if (!docId) {
      toast('这条记事还没有关联资料。', 'info');
      return;
    }
    flushNotesSave().then(function () {
      setNotesMessage('', 'info');
      openDocument(docId);
    }).catch(function (err) {
      setNotesMessage(err && err.message ? err.message : '保存记事失败，暂时无法打开资料。', 'error');
    });
  }

  function enterNotes() {
    setNotesMessage('', 'info');
    flushNotesSave().then(function () {
      return loadNotes();
    }).catch(function (err) {
      setNotesMessage(err && err.message ? err.message : '保存记事失败，请稍后重试。', 'error');
    });
  }

  function bindNotesEvents() {
    var exportBtn = byId('notes-export');
    if (exportBtn) exportBtn.addEventListener('click', exportNotes);
    var newBtn = byId('notes-new');
    if (newBtn) newBtn.addEventListener('click', createNote);
    var emptyNew = byId('notes-empty-new');
    if (emptyNew) emptyNew.addEventListener('click', createNote);
    var form = byId('notes-form');
    if (form) {
      form.noValidate = true;
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        saveNotesNow();
      });
      var title = byId('notes-title');
      if (title) title.addEventListener('input', scheduleNotesSave);
      var content = byId('notes-content');
      if (content) content.addEventListener('input', scheduleNotesSave);
      var docSelect = byId('notes-doc');
      if (docSelect) {
        docSelect.addEventListener('change', function () {
          notesUpdateDocButton();
          scheduleNotesSave();
        });
      }
      form.addEventListener('keydown', function (e) {
        if ((e.ctrlKey || e.metaKey) && (e.key === 's' || e.key === 'S')) {
          e.preventDefault();
          saveNotesNow();
        }
      });
    }
    var list = byId('notes-list');
    if (list) {
      list.addEventListener('click', function (e) {
        var btn = e.target && e.target.closest ? e.target.closest('[data-note-id]') : null;
        if (!btn) return;
        selectNote(btn.getAttribute('data-note-id') || '');
      });
    }
    var deleteBtn = byId('notes-delete');
    if (deleteBtn) deleteBtn.addEventListener('click', deleteActiveNote);
    var openBtn = byId('notes-open-doc');
    if (openBtn) openBtn.addEventListener('click', openActiveNoteDocument);
    ['notes-title', 'notes-content', 'notes-doc'].forEach(function (id) {
      var el = byId(id);
      if (!el) return;
      el.addEventListener('blur', function () {
        if (state.notes.dirty) flushNotesSave().catch(function () {});
      });
    });
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'hidden' && state.view === 'notes') {
        flushNotesSave().catch(function () {});
      }
    });
    window.addEventListener('pagehide', function () {
      if (state.view === 'notes') flushNotesSave().catch(function () {});
    });
  }

  function renderSyncLast(last) {
    if (!last || !last.at) {
      return '<p class="sync-placeholder">还没有同步记录。</p>';
    }
    var peer = last.peer && last.peer.name ? last.peer.name : '另一台设备';
    var role = last.role === 'host' ? '另一台设备同步到本机' : '本机同步到另一台设备';
    var meta = [];
    var when = formatDateTime(last.at);
    if (when) meta.push(when);
    if (last.role === 'client') {
      meta.push('上传 ' + Number(last.files_uploaded || 0) + ' 个文件');
      meta.push('下载 ' + Number(last.files_downloaded || 0) + ' 个文件');
    }
    return '<div class="sync-last-main"><strong>' + esc(peer) + '</strong><span>' + esc(role) + '</span></div>' +
      (meta.length ? '<div class="sync-last-meta">' + meta.map(function (item) { return '<span>' + esc(item) + '</span>'; }).join('') + '</div>' : '');
  }

  function renderSyncInfo(info) {
    info = info || {};
    state.sync.info = info;
    var host = info.host || {};
    var running = !!host.running;
    var device = info.device || {};
    var nameEl = byId('sync-device-name');
    if (nameEl) nameEl.textContent = device.name || '本机';
    var stateEl = byId('sync-host-state');
    if (stateEl) {
      stateEl.textContent = running ? '运行中' : '未开启';
      stateEl.classList.toggle('is-on', running);
    }
    var toggle = byId('sync-host-toggle');
    if (toggle) {
      toggle.innerHTML = icon(running ? 'x' : 'sync') + '<span>' + (running ? '停止同步中心' : '开启同步中心') + '</span>';
      toggle.classList.toggle('primary', !running);
      toggle.classList.toggle('danger-ghost', running);
      toggle.setAttribute('aria-label', running ? '停止同步中心' : '开启同步中心');
    }
    var codeEl = byId('sync-code-value');
    if (codeEl) codeEl.textContent = host.code || '--------';
    var listEl = byId('sync-address-list');
    if (listEl) {
      var urls = Array.isArray(host.urls) ? host.urls.filter(function (url) { return !!url; }) : [];
      if (!running) {
        listEl.innerHTML = '<p class="sync-placeholder">开启同步中心后显示可用地址</p>';
      } else if (!urls.length) {
        listEl.innerHTML = '<p class="sync-placeholder">未找到局域网地址，请确认本机已连接 Wi-Fi。</p>';
      } else {
        listEl.innerHTML = urls.map(function (url) {
          return '<div class="sync-address-row"><code>' + esc(url) + '</code><button class="btn small ghost sync-copy-address" type="button" data-copy-url="' + esc(url) + '">复制</button></div>';
        }).join('');
      }
    }
    var stats = info.stats || {};
    var setStat = function (id, value) {
      var el = byId(id);
      if (el) el.textContent = formatNumber(value || 0);
    };
    setStat('sync-stat-docs', stats.documents);
    setStat('sync-stat-annotations', stats.annotations);
    setStat('sync-stat-mindmaps', stats.mindmaps);
    setStat('sync-stat-questions', stats.questions);
    setStat('sync-stat-notes', stats.notes);
    var lastEl = byId('sync-last-sync');
    if (lastEl) lastEl.innerHTML = renderSyncLast(info.last_sync);
    var copyCodeBtn = byId('sync-copy-code');
    if (copyCodeBtn) copyCodeBtn.disabled = !host.code;
  }

  function loadSyncInfo(options) {
    options = options || {};
    var seq = ++syncInfoSeq;
    return api('/api/sync/info', { timeout: 20000 }).then(function (info) {
      if (seq !== syncInfoSeq) return info;
      var previousAt = state.sync.info && state.sync.info.last_sync ? state.sync.info.last_sync.at : '';
      renderSyncInfo(info);
      var nextAt = info && info.last_sync ? info.last_sync.at : '';
      if (options.fromPoll && nextAt && nextAt !== previousAt) {
        refreshSyncData();
        if (info.last_sync.role === 'host') {
          var peerName = info.last_sync.peer && info.last_sync.peer.name ? info.last_sync.peer.name : '另一台设备';
          setFormMessage(byId('sync-message'), '已接收来自“' + peerName + '”的同步，数据已刷新。', 'success');
        }
      }
      return info;
    }).catch(function (err) {
      if (seq !== syncInfoSeq) return null;
      if (!options.silent) {
        setFormMessage(byId('sync-message'), err && err.message ? err.message : '读取同步状态失败。', 'error');
      }
      return null;
    });
  }

  function startSyncPolling() {
    stopSyncPolling();
    syncPollTimer = window.setInterval(function () {
      if (state.view !== 'sync') return;
      loadSyncInfo({ silent: true, fromPoll: true });
    }, 4000);
  }

  function stopSyncPolling() {
    if (syncPollTimer) {
      window.clearInterval(syncPollTimer);
      syncPollTimer = null;
    }
  }

  function refreshSyncData() {
    return Promise.all([
      api('/api/documents'),
      api('/api/folders'),
      api('/api/stats'),
      api('/api/notes')
    ]).then(function (results) {
      state.documents = results[0] && Array.isArray(results[0].documents) ? results[0].documents : [];
      state.folders = results[1] && Array.isArray(results[1].folders) ? results[1].folders : [];
      state.stats = results[2] || {};
      var noteItems = results[3] && Array.isArray(results[3].notes) ? results[3].notes : [];
      notesApplyItems(noteItems);
      if (state.folderFilter && state.folderFilter !== '__unfiled__' && !folderById(state.folderFilter)) {
        state.folderFilter = '';
      }
      if (state.questionFilter && state.questionFilter.doc_id) {
        var filterDocExists = state.documents.some(function (doc) {
          return String(doc.id) === String(state.questionFilter.doc_id);
        });
        if (!filterDocExists) state.questionFilter.doc_id = '';
      }
      if (state.currentDoc) {
        var current = state.documents.filter(function (doc) {
          return doc.id === state.currentDoc.id;
        })[0];
        if (!current) {
          state.currentDoc = null;
          state.annotations = [];
        } else {
          ['last_opened_at', 'annotation_count', 'question_count', 'title', 'folder_id', 'progress', 'furthest_progress'].forEach(function (key) {
            if (current[key] !== undefined) state.currentDoc[key] = current[key];
          });
        }
      }
      renderStats();
      if (state.view === 'library') renderLibrary();
      return results;
    }).catch(function (err) {
      console.warn('刷新同步后的本机数据失败', err);
      return null;
    });
  }

  function enterSync() {
    if (state.sync.info) renderSyncInfo(state.sync.info);
    setFormMessage(byId('sync-message'), '', 'info');
    loadSyncInfo();
    refreshSyncData();
    startSyncPolling();
  }

  function refreshSyncView() {
    var btn = byId('sync-refresh-info');
    setFormMessage(byId('sync-message'), '', 'info');
    setBusy(btn, true, '刷新中…');
    return Promise.all([loadSyncInfo(), refreshSyncData()]).then(function (results) {
      if (results[0]) toast('同步状态已刷新', 'success');
      return results[0];
    }).finally(function () {
      setBusy(btn, false);
    });
  }

  function toggleSyncHost() {
    var host = state.sync.info && state.sync.info.host ? state.sync.info.host : {};
    var running = !!host.running;
    var btn = byId('sync-host-toggle');
    var request = running ? { method: 'POST' } : { method: 'POST', body: {} };
    setFormMessage(byId('sync-message'), '', 'info');
    setBusy(btn, true, running ? '正在停止…' : '正在开启…');
    api(running ? '/api/sync/host/stop' : '/api/sync/host/start', request).then(function () {
      return loadSyncInfo();
    }).then(function (info) {
      if (!info) return;
      if (info.host && info.host.running) {
        setFormMessage(byId('sync-message'), '同步中心已开启。请把地址和配对码填到另一台设备；另一台设备完成同步后，本页会自动刷新。', 'success');
      } else if (running) {
        setFormMessage(byId('sync-message'), '同步中心已停止。', 'success');
      }
    }).catch(function (err) {
      setFormMessage(byId('sync-message'), err && err.message ? err.message : '操作同步中心失败。', 'error');
    }).finally(function () {
      setBusy(btn, false);
      if (state.sync.info) renderSyncInfo(state.sync.info);
    });
  }

  function refreshSyncCode() {
    confirmDialog({
      title: '刷新配对码？',
      message: '刷新后，旧配对码会立即失效。已经在另一台设备上填写旧码时，需要更新为新的配对码才能同步。',
      confirmText: '刷新配对码'
    }).then(function (ok) {
      if (!ok) return;
      var btn = byId('sync-refresh-code');
      setFormMessage(byId('sync-message'), '', 'info');
      setBusy(btn, true, '刷新中…');
      return api('/api/sync/host/refresh', { method: 'POST' }).then(function () {
        return loadSyncInfo();
      }).then(function (info) {
        if (info) setFormMessage(byId('sync-message'), '配对码已刷新，旧配对码已失效。', 'success');
      }).catch(function (err) {
        setFormMessage(byId('sync-message'), err && err.message ? err.message : '刷新配对码失败。', 'error');
      }).finally(function () {
        setBusy(btn, false);
      });
    });
  }

  function copySyncCode() {
    var el = byId('sync-code-value');
    var code = el ? el.textContent.trim() : '';
    if (!code || code === '--------') {
      toast('还没有可复制的配对码。', 'info');
      return;
    }
    copyText(code).then(function () {
      toast('配对码已复制', 'success');
    }).catch(function (err) {
      toast(err && err.message ? err.message : '复制失败，请手动选择配对码。', 'error');
    });
  }

  function copySyncAddress(text) {
    if (!text) return;
    copyText(text).then(function () {
      toast('地址已复制', 'success');
    }).catch(function (err) {
      toast(err && err.message ? err.message : '复制失败，请手动选择地址。', 'error');
    });
  }

  function submitSync() {
    var urlInput = byId('sync-url');
    var codeInput = byId('sync-code');
    var url = urlInput ? urlInput.value.trim() : '';
    var code = codeInput ? codeInput.value.trim() : '';
    var message = byId('sync-message');
    if (!url) {
      setFormMessage(message, '请填写另一台设备的同步中心地址。', 'error');
      if (urlInput) urlInput.focus();
      return;
    }
    if (!code) {
      setFormMessage(message, '请填写另一台设备显示的 8 位配对码。', 'error');
      if (codeInput) codeInput.focus();
      return;
    }
    var btn = byId('sync-connect-btn');
    setBusy(btn, true, '正在同步…');
    setFormMessage(message, '正在与另一台设备同步，请保持两台设备都开启知页……', 'info');
    api('/api/sync/connect', {
      method: 'POST',
      body: { url: url, code: code },
      timeout: 600000
    }).then(function (result) {
      var summary = result && result.summary ? result.summary : {};
      var peer = result && result.peer && result.peer.name ? result.peer.name : '另一台设备';
      var text = '已与“' + peer + '”完成同步：资料 ' + Number(summary.documents || 0) + ' 份，批注 ' + Number(summary.annotations || 0) + ' 条，导图 ' + Number(summary.mindmaps || 0) + ' 张，题目 ' + Number(summary.questions || 0) + ' 道，记事 ' + Number(summary.notes || 0) + ' 条。';
      if (Number(summary.files_uploaded || 0) || Number(summary.files_downloaded || 0)) {
        text += '文件上传 ' + Number(summary.files_uploaded || 0) + ' 个，下载 ' + Number(summary.files_downloaded || 0) + ' 个。';
      }
      setFormMessage(message, text, 'success');
      toast('双端同步完成', 'success');
      loadSyncInfo({ silent: true });
      refreshSyncData();
    }).catch(function (err) {
      setFormMessage(message, err && err.message ? err.message : '同步失败，请检查地址、配对码和 Wi-Fi 连接。', 'error');
    }).finally(function () {
      setBusy(btn, false);
    });
  }

  function bindSyncEvents() {
    var form = byId('sync-connect-form');
    if (form) {
      form.noValidate = true;
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        submitSync();
      });
    }
    var toggle = byId('sync-host-toggle');
    if (toggle) toggle.addEventListener('click', toggleSyncHost);
    var refreshCode = byId('sync-refresh-code');
    if (refreshCode) refreshCode.addEventListener('click', refreshSyncCode);
    var copyCode = byId('sync-copy-code');
    if (copyCode) copyCode.addEventListener('click', copySyncCode);
    var refreshInfo = byId('sync-refresh-info');
    if (refreshInfo) refreshInfo.addEventListener('click', refreshSyncView);
    var addressList = byId('sync-address-list');
    if (addressList) {
      addressList.addEventListener('click', function (e) {
        var btn = e.target && e.target.closest ? e.target.closest('[data-copy-url]') : null;
        if (!btn) return;
        copySyncAddress(btn.getAttribute('data-copy-url') || '');
      });
    }
  }

  var INK_STROKE_COLORS = {
    ink: '#2e2b24',
    red: '#c14a35',
    blue: '#2c5fa8',
    green: '#3f7a4b',
    amber: '#b7791f'
  };

  var INK_DARK_STROKE_COLORS = {
    ink: '#ece5d6',
    red: '#e07a67',
    blue: '#7fa8e0',
    green: '#7fbf8e',
    amber: '#e0b25c'
  };

  function hasInk() {
    var pages = state.ink.pages;
    if (!pages) return false;
    for (var key in pages) {
      if (Object.prototype.hasOwnProperty.call(pages, key) && Array.isArray(pages[key]) && pages[key].length) return true;
    }
    return false;
  }

  function adoptInkDocument(docId, pages) {
    var ink = state.ink;
    if (ink.saveTimer) {
      clearTimeout(ink.saveTimer);
      ink.saveTimer = null;
    }
    ink.pages = {};
    if (pages && typeof pages === 'object' && !Array.isArray(pages)) {
      Object.keys(pages).forEach(function (key) {
        var list = pages[key];
        if (!Array.isArray(list) || !list.length) return;
        var clean = [];
        list.forEach(function (stroke) {
          var points = stroke && Array.isArray(stroke.points) ? stroke.points : [];
          if (!points.length) return;
          clean.push({
            color: typeof stroke.color === 'string' ? stroke.color : 'ink',
            width: Number(stroke.width) || 2.5,
            points: points.map(function (point) { return [point[0], point[1]]; })
          });
        });
        if (clean.length) ink.pages[key] = clean;
      });
    }
    ink.docId = docId;
    ink.mode = false;
    ink.tool = 'draw';
    ink.activeStroke = null;
    ink.history = [];
    ink.dirty = false;
    ink.saving = false;
    ink.saveAgain = false;
    ink.savePromise = null;
    ink.layout = null;
    inkPointerId = null;
    inkTouchId = null;
    inkMouseDown = false;
    inkLastClient = null;
    document.body.classList.remove('ink-mode');
  }

  function refreshInkLayout() {
    var ink = state.ink;
    var paper = byId('reader-paper');
    if (!paper || !state.currentDoc || ink.docId !== state.currentDoc.id || state.view !== 'reader') {
      ink.layout = null;
      return null;
    }
    var rect = paper.getBoundingClientRect();
    var style = window.getComputedStyle(paper);
    var bl = parseFloat(style.borderLeftWidth) || 0;
    var br = parseFloat(style.borderRightWidth) || 0;
    var bt = parseFloat(style.borderTopWidth) || 0;
    var bb = parseFloat(style.borderBottomWidth) || 0;
    var pl = parseFloat(style.paddingLeft) || 0;
    var pr = parseFloat(style.paddingRight) || 0;
    var pt = parseFloat(style.paddingTop) || 0;
    var pb = parseFloat(style.paddingBottom) || 0;
    var scrollX = window.scrollX || 0;
    var scrollY = window.scrollY || 0;
    var leftDoc = rect.left + scrollX + bl + pl;
    var right = rect.right - br - pr;
    var width = Math.max(1, right - (rect.left + bl + pl));
    var contentTop = rect.top + scrollY + bt + pt;
    var contentBottom = rect.bottom + scrollY - bb - pb;
    var markers = paper.querySelectorAll('.r-page[data-block-id]');
    var pages = [];
    if (markers.length) {
      for (var i = 0; i < markers.length; i++) {
        var marker = markers[i];
        var next = markers[i + 1];
        var topDoc = i === 0 ? contentTop : marker.getBoundingClientRect().top + scrollY;
        var bottomDoc = next ? next.getBoundingClientRect().top + scrollY : contentBottom;
        pages.push({
          key: marker.getAttribute('data-block-id'),
          topDoc: topDoc,
          bottomDoc: Math.max(bottomDoc, topDoc + 1)
        });
      }
    } else {
      pages.push({ key: 'doc', topDoc: contentTop, bottomDoc: Math.max(contentBottom, contentTop + 1) });
    }
    ink.layout = { leftDoc: leftDoc, width: width, topDoc: contentTop, pages: pages };
    return ink.layout;
  }

  function inkPageAt(docY) {
    var layout = state.ink.layout;
    if (!layout) return null;
    for (var i = 0; i < layout.pages.length; i++) {
      var page = layout.pages[i];
      if (docY >= page.topDoc && docY <= page.bottomDoc) return page;
    }
    return null;
  }

  function inkPointFor(clientX, clientY, page, layout) {
    var x = (clientX + (window.scrollX || 0) - layout.leftDoc) / layout.width;
    var height = Math.max(1, page.bottomDoc - page.topDoc);
    var y = (clientY + (window.scrollY || 0) - page.topDoc) / height;
    x = Math.max(0, Math.min(1, x));
    y = Math.max(0, Math.min(1, y));
    return [Math.round(x * 10000) / 10000, Math.round(y * 10000) / 10000];
  }

  function updateInkUi() {
    var ink = state.ink;
    var toggle = byId('reader-ink-toggle');
    if (toggle) {
      toggle.classList.toggle('active', !!ink.mode);
      toggle.setAttribute('aria-pressed', ink.mode ? 'true' : 'false');
    }
    var toolbar = byId('ink-toolbar');
    if (toolbar) toolbar.hidden = !ink.mode;
    document.body.classList.toggle('ink-mode', !!ink.mode);
    document.querySelectorAll('.ink-color').forEach(function (el) {
      el.classList.toggle('active', el.getAttribute('data-ink-color') === ink.color);
    });
    document.querySelectorAll('.ink-width').forEach(function (el) {
      var value = parseFloat(el.getAttribute('data-ink-width'));
      el.classList.toggle('active', Math.abs(value - ink.width) < 0.001);
    });
    document.querySelectorAll('.ink-mode').forEach(function (el) {
      el.classList.toggle('active', el.getAttribute('data-ink-tool') === ink.tool);
    });
    var undo = byId('ink-undo');
    if (undo) undo.disabled = !!ink.activeStroke || ink.history.length === 0;
    var clear = byId('ink-clear');
    if (clear) clear.disabled = !!ink.activeStroke || !hasInk();
  }

  function updateInkVisibility() {
    var canvas = byId('ink-canvas');
    if (!canvas) return;
    var ink = state.ink;
    var current = state.view === 'reader' && !!state.currentDoc && ink.docId === state.currentDoc.id;
    var visible = !!(current && (ink.mode || hasInk()));
    canvas.hidden = !visible;
    canvas.classList.toggle('ink-active', !!(visible && ink.mode && ink.tool === 'draw'));
    if (!visible) {
      var ctx = canvas.getContext('2d');
      if (ctx) {
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.clearRect(0, 0, canvas.width, canvas.height);
      }
    }
  }

  function queueInkRedraw() {
    if (inkRedrawFrame) return;
    inkRedrawFrame = requestAnimationFrame(function () {
      inkRedrawFrame = 0;
      drawInkNow();
    });
  }

  function drawInkStroke(ctx, stroke, originX, originY, width, height) {
    var points = stroke && Array.isArray(stroke.points) ? stroke.points : [];
    if (!points.length) return;
    var palette = state.theme === 'dark' ? INK_DARK_STROKE_COLORS : INK_STROKE_COLORS;
    var color = palette[stroke.color] || palette.ink;
    var lineWidth = Number(stroke.width) || 2.5;
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = lineWidth;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    if (points.length === 1) {
      var dot = points[0];
      ctx.beginPath();
      ctx.arc(originX + dot[0] * width, originY + dot[1] * height, Math.max(1, lineWidth / 2), 0, Math.PI * 2);
      ctx.fill();
      return;
    }
    ctx.beginPath();
    ctx.moveTo(originX + points[0][0] * width, originY + points[0][1] * height);
    for (var i = 1; i < points.length - 1; i++) {
      var current = points[i];
      var next = points[i + 1];
      var midX = originX + ((current[0] + next[0]) / 2) * width;
      var midY = originY + ((current[1] + next[1]) / 2) * height;
      ctx.quadraticCurveTo(originX + current[0] * width, originY + current[1] * height, midX, midY);
    }
    var last = points[points.length - 1];
    ctx.lineTo(originX + last[0] * width, originY + last[1] * height);
    ctx.stroke();
  }

  function drawInkNow() {
    var canvas = byId('ink-canvas');
    if (!canvas) return;
    var ctx = canvas.getContext('2d');
    if (!ctx) return;
    var cssW = Math.max(1, window.innerWidth);
    var cssH = Math.max(1, window.innerHeight);
    var dpr = window.devicePixelRatio || 1;
    var targetW = Math.round(cssW * dpr);
    var targetH = Math.round(cssH * dpr);
    if (canvas.width !== targetW) canvas.width = targetW;
    if (canvas.height !== targetH) canvas.height = targetH;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);
    var ink = state.ink;
    if (canvas.hidden || state.view !== 'reader' || !state.currentDoc || ink.docId !== state.currentDoc.id) return;
    if (!ink.layout) refreshInkLayout();
    var layout = ink.layout;
    if (!layout) return;
    var scrollX = window.scrollX || 0;
    var scrollY = window.scrollY || 0;
    var viewTop = scrollY - 80;
    var viewBottom = scrollY + window.innerHeight + 80;
    var originX = layout.leftDoc - scrollX;
    for (var i = 0; i < layout.pages.length; i++) {
      var page = layout.pages[i];
      if (page.bottomDoc < viewTop || page.topDoc > viewBottom) continue;
      var strokes = ink.pages[page.key];
      if (!strokes || !strokes.length) continue;
      var originY = page.topDoc - scrollY;
      var pageHeight = Math.max(1, page.bottomDoc - page.topDoc);
      for (var j = 0; j < strokes.length; j++) {
        drawInkStroke(ctx, strokes[j], originX, originY, layout.width, pageHeight);
      }
    }
  }

  function queueInkSave() {
    var ink = state.ink;
    if (!ink.docId) return;
    if (ink.saveTimer) clearTimeout(ink.saveTimer);
    ink.saveTimer = setTimeout(function () {
      ink.saveTimer = null;
      saveInkNow().catch(function () {});
    }, 800);
  }

  function flushInkSave() {
    var ink = state.ink;
    if (ink.saveTimer) {
      clearTimeout(ink.saveTimer);
      ink.saveTimer = null;
    }
    if (ink.saving || ink.dirty) return saveInkNow();
    return Promise.resolve();
  }

  function saveInkNow() {
    var ink = state.ink;
    if (!ink.docId) return Promise.resolve();
    if (ink.saving) {
      ink.saveAgain = true;
      return ink.savePromise || Promise.resolve();
    }
    if (!ink.dirty) return Promise.resolve();
    var docId = ink.docId;
    var pages = {};
    Object.keys(ink.pages).forEach(function (key) {
      var list = ink.pages[key];
      if (!Array.isArray(list) || !list.length) return;
      pages[key] = list.map(function (stroke) {
        return {
          color: stroke.color,
          width: stroke.width,
          points: (stroke.points || []).map(function (point) { return [point[0], point[1]]; })
        };
      });
    });
    ink.dirty = false;
    ink.saving = true;
    ink.saveAgain = false;
    var promise = api('/api/documents/' + encodeURIComponent(docId) + '/ink', {
      method: 'PUT',
      body: { pages: pages },
      timeout: 20000
    }).then(function (result) {
      if (ink.docId === docId) {
        ink.saving = false;
        ink.savePromise = null;
        if (ink.saveAgain && ink.dirty) {
          ink.saveAgain = false;
          return saveInkNow();
        }
        ink.saveAgain = false;
      }
      return result;
    }, function (err) {
      if (ink.docId === docId) {
        ink.saving = false;
        ink.savePromise = null;
        ink.saveAgain = false;
        ink.dirty = true;
        toast('签批保存失败：' + (err && err.message ? err.message : '未知错误'), 'error');
      }
      throw err;
    });
    ink.savePromise = promise;
    return promise;
  }

  function inkCanDraw() {
    return state.view === 'reader' && state.ink.mode && state.ink.tool === 'draw' &&
      !!state.currentDoc && !state.modalStack.length;
  }

  function inkTouchById(list, id) {
    if (!list) return null;
    for (var i = 0; i < list.length; i++) {
      if (list[i].identifier === id) return list[i];
    }
    return null;
  }

  function beginInkStroke(clientX, clientY) {
    var ink = state.ink;
    if (!ink.mode || ink.tool !== 'draw' || ink.activeStroke) return false;
    if (!ink.layout) refreshInkLayout();
    var layout = ink.layout;
    if (!layout) return false;
    var page = inkPageAt(clientY + (window.scrollY || 0));
    if (!page) return false;
    var strokes = ink.pages[page.key];
    if (!strokes) strokes = ink.pages[page.key] = [];
    if (strokes.length >= 3000) {
      toast('这一页的签批笔迹已经很多了，请撤销或换一页。', 'error');
      return false;
    }
    var stroke = {
      color: ink.color,
      width: ink.width,
      points: [inkPointFor(clientX, clientY, page, layout)]
    };
    strokes.push(stroke);
    ink.activeStroke = { pageKey: page.key, stroke: stroke };
    ink.dirty = true;
    inkLastClient = { x: clientX, y: clientY };
    updateInkUi();
    queueInkRedraw();
    return true;
  }

  function appendInkPoint(clientX, clientY) {
    var ink = state.ink;
    var active = ink.activeStroke;
    if (!active) return;
    var layout = ink.layout;
    if (!layout) return;
    var page = null;
    for (var i = 0; i < layout.pages.length; i++) {
      if (layout.pages[i].key === active.pageKey) {
        page = layout.pages[i];
        break;
      }
    }
    if (!page) return;
    if (inkLastClient) {
      var dx = clientX - inkLastClient.x;
      var dy = clientY - inkLastClient.y;
      if (dx * dx + dy * dy < 2.25) return;
    }
    var stroke = active.stroke;
    if (!stroke || !stroke.points || stroke.points.length >= 2000) return;
    stroke.points.push(inkPointFor(clientX, clientY, page, layout));
    inkLastClient = { x: clientX, y: clientY };
    queueInkRedraw();
  }

  function finishInkStroke() {
    var ink = state.ink;
    var active = ink.activeStroke;
    if (!active) return;
    ink.activeStroke = null;
    inkLastClient = null;
    var stroke = active.stroke;
    if (stroke && stroke.points && stroke.points.length) {
      ink.history.push({ pageKey: active.pageKey, stroke: stroke });
      ink.dirty = true;
    }
    updateInkUi();
    queueInkRedraw();
    queueInkSave();
  }

  function onInkPointerDown(event) {
    var canvas = byId('ink-canvas');
    if (!canvas || !inkCanDraw()) return;
    if (event.isPrimary === false) return;
    if (event.pointerType === 'mouse' && event.button !== 0) return;
    if (inkPointerId !== null || inkTouchId !== null || inkMouseDown) return;
    event.preventDefault();
    if (!beginInkStroke(event.clientX, event.clientY)) return;
    inkPointerId = event.pointerId;
    try { canvas.setPointerCapture(event.pointerId); } catch (err) {}
  }

  function onInkPointerMove(event) {
    if (inkPointerId === null || event.pointerId !== inkPointerId) return;
    if (!state.ink.activeStroke) return;
    event.preventDefault();
    appendInkPoint(event.clientX, event.clientY);
  }

  function onInkPointerEnd(event) {
    if (inkPointerId === null || event.pointerId !== inkPointerId) return;
    event.preventDefault();
    inkPointerId = null;
    var canvas = byId('ink-canvas');
    if (canvas && canvas.releasePointerCapture) {
      try { canvas.releasePointerCapture(event.pointerId); } catch (err) {}
    }
    finishInkStroke();
  }

  function onInkTouchStart(event) {
    var canvas = byId('ink-canvas');
    if (!canvas || !inkCanDraw()) return;
    if (inkTouchId !== null || inkPointerId !== null || inkMouseDown) return;
    var touch = event.changedTouches && event.changedTouches[0];
    if (!touch) return;
    event.preventDefault();
    if (!beginInkStroke(touch.clientX, touch.clientY)) return;
    inkTouchId = touch.identifier;
  }

  function onInkTouchMove(event) {
    if (inkTouchId === null) return;
    var touch = inkTouchById(event.changedTouches, inkTouchId) || inkTouchById(event.touches, inkTouchId);
    if (!touch) return;
    event.preventDefault();
    appendInkPoint(touch.clientX, touch.clientY);
  }

  function onInkTouchEnd(event) {
    if (inkTouchId === null) return;
    var touch = inkTouchById(event.changedTouches, inkTouchId);
    if (!touch) return;
    event.preventDefault();
    inkTouchId = null;
    finishInkStroke();
  }

  function onInkMouseDown(event) {
    if (event.button !== 0 || !inkCanDraw()) return;
    if (inkMouseDown || inkPointerId !== null || inkTouchId !== null) return;
    event.preventDefault();
    if (!beginInkStroke(event.clientX, event.clientY)) return;
    inkMouseDown = true;
  }

  function onInkMouseMove(event) {
    if (!inkMouseDown) return;
    event.preventDefault();
    appendInkPoint(event.clientX, event.clientY);
  }

  function onInkMouseUp() {
    if (!inkMouseDown) return;
    inkMouseDown = false;
    finishInkStroke();
  }

  function undoInk() {
    var ink = state.ink;
    if (ink.activeStroke || !ink.history.length) return;
    var entry = ink.history.pop();
    var list = ink.pages[entry.pageKey];
    if (list) {
      var index = list.indexOf(entry.stroke);
      if (index !== -1) list.splice(index, 1);
      if (!list.length) delete ink.pages[entry.pageKey];
    }
    ink.dirty = true;
    updateInkUi();
    updateInkVisibility();
    queueInkRedraw();
    queueInkSave();
  }

  function clearInk() {
    var ink = state.ink;
    if (ink.activeStroke || !hasInk()) return;
    var docId = ink.docId;
    confirmDialog({
      title: '清空签批',
      message: '清空后，这份资料里的全部手写笔迹都会被删除，且无法恢复。确定清空吗？',
      confirmText: '清空',
      cancelText: '保留',
      danger: true
    }).then(function (ok) {
      if (!ok || ink.docId !== docId) return;
      ink.pages = {};
      ink.history = [];
      ink.dirty = true;
      updateInkUi();
      updateInkVisibility();
      queueInkRedraw();
      saveInkNow().catch(function () {});
    });
  }

  function setInkMode(on) {
    var ink = state.ink;
    on = !!on;
    if (on === ink.mode) {
      if (!on) flushInkSave().catch(function () {});
      updateInkUi();
      updateInkVisibility();
      updateReaderPagingUi();
      return;
    }
    if (!on) {
      if (ink.activeStroke) finishInkStroke();
      inkPointerId = null;
      inkTouchId = null;
      inkMouseDown = false;
      inkLastClient = null;
    } else {
      if (state.view !== 'reader' || !state.currentDoc || ink.docId !== state.currentDoc.id) return;
      if (annotationPanelOpen()) closeAnnotationPanel();
      hideSelectionToolbar(true);
      clearNativeSelection();
      ink.tool = ink.tool === 'scroll' ? 'scroll' : 'draw';
    }
    ink.mode = on;
    document.body.classList.toggle('ink-mode', on);
    updateInkUi();
    refreshInkLayout();
    updateInkVisibility();
    queueInkRedraw();
    updateReaderPagingUi();
    if (!on) flushInkSave().catch(function () {});
  }

  function bindInkEvents() {
    var toggle = byId('reader-ink-toggle');
    if (toggle) toggle.addEventListener('click', function () { setInkMode(!state.ink.mode); });
    var toolbar = byId('ink-toolbar');
    if (toolbar) {
      toolbar.addEventListener('click', function (e) {
        var target = e.target && e.target.closest ? e.target.closest('button') : null;
        if (!target) return;
        if (state.ink.activeStroke) finishInkStroke();
        var color = target.getAttribute('data-ink-color');
        if (color) {
          state.ink.color = color;
          updateInkUi();
          return;
        }
        var width = target.getAttribute('data-ink-width');
        if (width) {
          state.ink.width = parseFloat(width) || 2.5;
          updateInkUi();
          return;
        }
        var modeTool = target.getAttribute('data-ink-tool');
        if (modeTool) {
          state.ink.tool = modeTool === 'scroll' ? 'scroll' : 'draw';
          updateInkUi();
          updateInkVisibility();
          queueInkRedraw();
          return;
        }
        var id = target.id;
        if (id === 'ink-undo') {
          undoInk();
        } else if (id === 'ink-clear') {
          clearInk();
        } else if (id === 'ink-done') {
          setInkMode(false);
        }
      });
    }
    var canvas = byId('ink-canvas');
    if (!canvas) return;
    if (window.PointerEvent) {
      canvas.addEventListener('pointerdown', onInkPointerDown);
      window.addEventListener('pointermove', onInkPointerMove, { passive: false });
      window.addEventListener('pointerup', onInkPointerEnd, { passive: false });
      window.addEventListener('pointercancel', onInkPointerEnd, { passive: false });
    } else {
      canvas.addEventListener('touchstart', onInkTouchStart, { passive: false });
      window.addEventListener('touchmove', onInkTouchMove, { passive: false });
      window.addEventListener('touchend', onInkTouchEnd, { passive: false });
      window.addEventListener('touchcancel', onInkTouchEnd, { passive: false });
      canvas.addEventListener('mousedown', onInkMouseDown);
      window.addEventListener('mousemove', onInkMouseMove);
      window.addEventListener('mouseup', onInkMouseUp);
    }
  }

  function mindmapClamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  function mindmapNodeById(id) {
    var nodes = state.mindmap.nodes || [];
    for (var i = 0; i < nodes.length; i++) {
      if (String(nodes[i].id) === String(id)) return nodes[i];
    }
    return null;
  }

  function mindmapIsRoot(node) {
    return !node || node.parent_id === null || node.parent_id === undefined || node.parent_id === '';
  }

  function mindmapNodeWidth(node) {
    return mindmapIsRoot(node) ? MINDMAP_ROOT_WIDTH : MINDMAP_NODE_WIDTH;
  }

  function mindmapNodeHeight(node) {
    var h = node ? mindmapNodeHeights[node.id] : 0;
    return h > 0 ? h : mindmapEstimateHeight(node);
  }

  function mindmapEstimateHeight(node) {
    if (!node) return 44;
    var chars = cpLen(node.text);
    var perLine = mindmapIsRoot(node) ? 12 : 10;
    var lines = Math.max(1, Math.ceil(chars / perLine));
    return lines * 22 + 28;
  }

  function mindmapTree() {
    var nodes = state.mindmap.nodes || [];
    var map = Object.create(null);
    var children = Object.create(null);
    var root = null;
    nodes.forEach(function (node) {
      map[node.id] = node;
      children[node.id] = [];
    });
    nodes.forEach(function (node) {
      if (mindmapIsRoot(node)) {
        if (!root) root = node;
      } else if (children[node.parent_id]) {
        children[node.parent_id].push(node);
      }
    });
    return { map: map, children: children, root: root };
  }

  function mindmapDescendantIds(id) {
    var tree = mindmapTree();
    var out = [];
    var queue = [id];
    var guard = 0;
    while (queue.length && guard < 500) {
      guard++;
      var current = queue.shift();
      out.push(current);
      var kids = tree.children[current] || [];
      for (var i = 0; i < kids.length; i++) queue.push(kids[i].id);
    }
    return out;
  }

  function mindmapNormalizeLocalNodes(nodes) {
    if (!Array.isArray(nodes)) return [];
    return nodes.map(function (node) {
      node = node || {};
      var x = Number(node.x);
      var y = Number(node.y);
      return {
        id: String(node.id),
        text: String(node.text === null || node.text === undefined ? '' : node.text),
        parent_id: node.parent_id === null || node.parent_id === undefined || node.parent_id === '' ? null : String(node.parent_id),
        color: MINDMAP_COLORS.indexOf(node.color) === -1 ? 'green' : node.color,
        x: isFinite(x) ? x : 0,
        y: isFinite(y) ? y : 0
      };
    });
  }

  function mindmapNodeMeta(docId) {
    var list = state.documents || [];
    var target = String(docId);
    for (var i = 0; i < list.length; i++) {
      if (String(list[i].id) === target) return list[i];
    }
    if (state.currentDoc && String(state.currentDoc.id) === target) return state.currentDoc;
    return null;
  }

  function applyMindmapTransform() {
    var mm = state.mindmap;
    var viewport = byId('mindmap-viewport');
    if (viewport) {
      viewport.style.transform = 'translate(' + mm.panX + 'px, ' + mm.panY + 'px) scale(' + mm.zoom + ')';
    }
    var label = byId('mindmap-zoom-label');
    if (label) label.textContent = Math.round(mm.zoom * 100) + '%';
  }

  function setMindmapZoom(nextZoom, clientX, clientY) {
    var mm = state.mindmap;
    var stage = byId('mindmap-stage');
    if (!stage) return;
    var rect = stage.getBoundingClientRect();
    var anchorX = typeof clientX === 'number' ? clientX - rect.left : rect.width / 2;
    var anchorY = typeof clientY === 'number' ? clientY - rect.top : rect.height / 2;
    var oldZoom = mm.zoom || 1;
    var newZoom = mindmapClamp(nextZoom, MINDMAP_MIN_ZOOM, MINDMAP_MAX_ZOOM);
    if (Math.abs(newZoom - oldZoom) < 0.0001) return;
    var worldX = (anchorX - mm.panX) / oldZoom;
    var worldY = (anchorY - mm.panY) / oldZoom;
    mm.zoom = newZoom;
    mm.panX = anchorX - worldX * newZoom;
    mm.panY = anchorY - worldY * newZoom;
    applyMindmapTransform();
  }

  function fitMindmapView() {
    var mm = state.mindmap;
    var stage = byId('mindmap-stage');
    if (!stage || !mm.nodes.length) {
      mm.needsFit = false;
      applyMindmapTransform();
      return;
    }
    var rect = stage.getBoundingClientRect();
    var width = rect.width;
    var height = rect.height;
    if (width < 20 || height < 20) return;
    var minX = Infinity;
    var minY = Infinity;
    var maxX = -Infinity;
    var maxY = -Infinity;
    mm.nodes.forEach(function (node) {
      var w = mindmapNodeWidth(node);
      var h = mindmapNodeHeight(node);
      minX = Math.min(minX, node.x);
      minY = Math.min(minY, node.y);
      maxX = Math.max(maxX, node.x + w);
      maxY = Math.max(maxY, node.y + h);
    });
    var boundsW = Math.max(1, maxX - minX);
    var boundsH = Math.max(1, maxY - minY);
    var padding = window.innerWidth <= 900 ? 28 : 56;
    var availableW = Math.max(40, width - padding * 2);
    var availableH = Math.max(40, height - padding * 2);
    var scale = Math.min(availableW / boundsW, availableH / boundsH, MINDMAP_FIT_MAX_ZOOM);
    scale = mindmapClamp(scale, MINDMAP_MIN_ZOOM, MINDMAP_MAX_ZOOM);
    mm.zoom = scale;
    mm.panX = (width - boundsW * scale) / 2 - minX * scale;
    mm.panY = (height - boundsH * scale) / 2 - minY * scale;
    mm.needsFit = false;
    applyMindmapTransform();
  }

  function updateMindmapSaveState() {
    var mm = state.mindmap;
    var el = byId('mindmap-save-state');
    if (!el) return;
    var text = '';
    var work = mm.nodes.length > 0 || mm.dirty || mm.saving || mm.saveError;
    if (mm.docId && (work || mm.loading || mm.generating)) {
      if (mm.loading) text = '加载中…';
      else if (mm.generating) text = 'AI 生成中…';
      else if (mm.saving) text = '保存中…';
      else if (mm.saveError) text = '保存失败';
      else if (mm.dirty) text = '有未保存修改';
      else text = '已保存';
    }
    el.textContent = text;
    el.hidden = !text;
    el.classList.toggle('is-error', !!(mm.saveError && !mm.saving && !mm.dirty));
    el.classList.toggle('is-saving', !!(mm.saving || mm.dirty || mm.loading || mm.generating));
  }

  function updateMindmapSelectionUi() {
    var mm = state.mindmap;
    var node = mm.selectedId ? mindmapNodeById(mm.selectedId) : null;
    if (!node) mm.selectedId = null;
    Object.keys(mindmapNodeEls).forEach(function (id) {
      var el = mindmapNodeEls[id];
      if (el) el.classList.toggle('selected', !!(node && String(node.id) === String(id)));
    });
    var bar = byId('mindmap-selection');
    if (!bar) return;
    var busy = mm.loading || mm.generating;
    bar.hidden = !node || busy;
    if (!node) return;
    var text = byId('mindmap-selected-text');
    if (text) text.textContent = node.text;
    var del = byId('mindmap-delete-selected');
    if (del) del.hidden = mindmapIsRoot(node);
    document.querySelectorAll('#mindmap-selection [data-mm-color]').forEach(function (btn) {
      btn.classList.toggle('active', btn.getAttribute('data-mm-color') === node.color);
    });
  }

  function renderMindmapChrome() {
    var mm = state.mindmap;
    var hasNodes = mm.nodes.length > 0;
    var busy = mm.loading || mm.generating;
    var title = byId('mindmap-title');
    if (title) title.textContent = mm.title || '知识导图';
    var backLabel = byId('mindmap-back-label');
    if (backLabel) backLabel.textContent = mm.backView === 'reader' ? '阅读' : '书架';
    var sub = byId('mindmap-sub');
    if (sub) {
      if (mm.loading) sub.textContent = '正在读取这篇资料的导图…';
      else if (mm.generating) sub.textContent = 'AI 正在阅读并整理这篇资料…';
      else if (!hasNodes) sub.textContent = '让 AI 根据本篇资料一键整理，或从空白开始自己画。';
      else sub.textContent = mm.nodes.length + ' 个节点 · 拖动节点或双指缩放，双击节点可改文字。';
    }
    var empty = byId('mindmap-empty');
    if (empty) empty.hidden = !(!hasNodes && !busy);
    var stage = byId('mindmap-stage');
    if (stage) stage.hidden = !hasNodes;
    var loading = byId('mindmap-loading');
    if (loading) loading.hidden = !busy;
    var loadingText = byId('mindmap-loading-text');
    if (loadingText) loadingText.textContent = mm.generating ? 'AI 正在阅读这篇资料并整理导图…' : '正在加载导图…';
    var controls = byId('mindmap-controls');
    if (controls) controls.hidden = !(hasNodes && !busy);
    var ai = byId('mindmap-ai');
    if (ai) ai.disabled = busy;
    var aiLabel = byId('mindmap-ai-label');
    if (aiLabel) aiLabel.textContent = mm.generating ? '生成中…' : (hasNodes ? 'AI 重新生成' : 'AI 生成导图');
    var emptyAi = byId('mindmap-empty-ai');
    if (emptyAi) emptyAi.disabled = busy;
    var blank = byId('mindmap-empty-blank');
    if (blank) blank.disabled = busy;
    var arrange = byId('mindmap-arrange');
    if (arrange) arrange.disabled = !hasNodes || busy;
    var exportBtn = byId('mindmap-export');
    if (exportBtn) exportBtn.disabled = busy;
    updateMindmapSaveState();
    updateMindmapSelectionUi();
  }

  function mindmapEdgeD(parent, child) {
    var parentWidth = mindmapNodeWidth(parent);
    var childWidth = mindmapNodeWidth(child);
    var parentHeight = mindmapNodeHeight(parent);
    var childHeight = mindmapNodeHeight(child);
    var parentMid = parent.x + parentWidth / 2;
    var childMid = child.x + childWidth / 2;
    var dir = childMid >= parentMid ? 1 : -1;
    var startX = dir > 0 ? parent.x + parentWidth : parent.x;
    var endX = dir > 0 ? child.x : child.x + childWidth;
    var startY = parent.y + parentHeight / 2;
    var endY = child.y + childHeight / 2;
    var dx = Math.max(36, Math.abs(endX - startX) * 0.55);
    var values = [startX, startY, startX + dir * dx, startY, endX - dir * dx, endY, endX, endY];
    values = values.map(function (v) { return Math.round(v * 100) / 100; });
    return 'M ' + values[0] + ' ' + values[1] + ' C ' + values[2] + ' ' + values[3] + ', ' + values[4] + ' ' + values[5] + ', ' + values[6] + ' ' + values[7];
  }

  function drawMindmapEdges() {
    var svg = byId('mindmap-edges');
    mindmapEdgeEls = [];
    if (!svg) return;
    var nodes = state.mindmap.nodes || [];
    var map = Object.create(null);
    nodes.forEach(function (node) { map[node.id] = node; });
    var parts = [];
    nodes.forEach(function (node) {
      if (mindmapIsRoot(node)) return;
      var parent = map[node.parent_id];
      if (!parent) return;
      parts.push('<path class="mindmap-edge mindmap-edge-' + esc(node.color) + '" d="' + mindmapEdgeD(parent, node) + '"></path>');
    });
    svg.innerHTML = parts.join('');
    mindmapEdgeEls = Array.prototype.slice.call(svg.querySelectorAll('path'));
  }

  function updateMindmapEdges() {
    if (!mindmapEdgeEls.length) return;
    var nodes = state.mindmap.nodes || [];
    var map = Object.create(null);
    nodes.forEach(function (node) { map[node.id] = node; });
    var index = 0;
    nodes.forEach(function (node) {
      if (mindmapIsRoot(node)) return;
      var parent = map[node.parent_id];
      if (!parent) return;
      var path = mindmapEdgeEls[index];
      if (path) path.setAttribute('d', mindmapEdgeD(parent, node));
      index++;
    });
  }

  function renderMindmapNodes() {
    var mm = state.mindmap;
    var nodesEl = byId('mindmap-nodes');
    var svg = byId('mindmap-edges');
    mindmapNodeEls = Object.create(null);
    mindmapNodeHeights = Object.create(null);
    mindmapEdgeEls = [];
    if (!nodesEl) return;
    if (!mm.nodes.length) {
      nodesEl.innerHTML = '';
      if (svg) svg.innerHTML = '';
      updateMindmapSelectionUi();
      return;
    }
    nodesEl.innerHTML = mm.nodes.map(function (node) {
      var root = mindmapIsRoot(node);
      var classes = 'mindmap-node mindmap-node-' + esc(node.color) + (root ? ' mindmap-node-root' : ' mindmap-node-branch') + (String(mm.selectedId) === String(node.id) ? ' selected' : '');
      return '<div class="' + classes + '" data-node-id="' + esc(node.id) + '" tabindex="0" role="button" aria-label="' + esc(node.text) + '" title="双击编辑，拖动调整位置" style="left: ' + node.x + 'px; top: ' + node.y + 'px;"><span class="mindmap-node-text">' + esc(node.text) + '</span></div>';
    }).join('');
    nodesEl.querySelectorAll('.mindmap-node').forEach(function (el) {
      var id = el.getAttribute('data-node-id');
      mindmapNodeEls[id] = el;
    });
    mm.nodes.forEach(function (node) {
      var el = mindmapNodeEls[node.id];
      mindmapNodeHeights[node.id] = el && el.offsetHeight ? el.offsetHeight : mindmapEstimateHeight(node);
    });
    drawMindmapEdges();
    updateMindmapSelectionUi();
  }

  function updateMindmapNodePositions() {
    var nodes = state.mindmap.nodes || [];
    for (var i = 0; i < nodes.length; i++) {
      var node = nodes[i];
      var el = mindmapNodeEls[node.id];
      if (!el) continue;
      el.style.left = node.x + 'px';
      el.style.top = node.y + 'px';
    }
  }

  function renderMindmap() {
    var mm = state.mindmap;
    renderMindmapChrome();
    renderMindmapNodes();
    if (mm.nodes.length && mm.needsFit) fitMindmapView();
    else applyMindmapTransform();
    updateMindmapSaveState();
  }

  function mindmapSubtreeHeights(tree) {
    var heights = Object.create(null);
    function visit(id) {
      if (heights[id] !== undefined) return heights[id];
      var node = tree.map[id];
      if (!node) return 0;
      var own = mindmapNodeHeight(node);
      var kids = tree.children[id] || [];
      if (!kids.length) {
        heights[id] = own;
        return own;
      }
      var total = 0;
      for (var i = 0; i < kids.length; i++) {
        total += visit(kids[i].id);
        if (i > 0) total += MINDMAP_V_GAP;
      }
      heights[id] = Math.max(own, total);
      return heights[id];
    }
    Object.keys(tree.map).forEach(function (id) { visit(id); });
    return heights;
  }

  function mindmapApplyAutoLayout() {
    var mm = state.mindmap;
    if (!mm.nodes.length) return;
    var tree = mindmapTree();
    if (!tree.root) return;
    var heights = mindmapSubtreeHeights(tree);
    function placeBranch(id, x, top, dir) {
      var node = tree.map[id];
      if (!node) return;
      var own = mindmapNodeHeight(node);
      var subHeight = heights[id] || own;
      node.x = Math.round(x);
      node.y = Math.round(top + (subHeight - own) / 2);
      var kids = tree.children[id] || [];
      if (!kids.length) return;
      var childTotal = 0;
      for (var i = 0; i < kids.length; i++) {
        childTotal += heights[kids[i].id] || mindmapNodeHeight(kids[i]);
        if (i > 0) childTotal += MINDMAP_V_GAP;
      }
      var cursor = top + (subHeight - childTotal) / 2;
      for (var j = 0; j < kids.length; j++) {
        var child = kids[j];
        var childX = dir > 0
          ? node.x + mindmapNodeWidth(node) + MINDMAP_H_GAP
          : node.x - MINDMAP_H_GAP - mindmapNodeWidth(child);
        placeBranch(child.id, childX, cursor, dir);
        cursor += (heights[child.id] || mindmapNodeHeight(child)) + MINDMAP_V_GAP;
      }
    }
    var root = tree.root;
    var rootHeight = mindmapNodeHeight(root);
    root.x = 0;
    root.y = Math.round(-rootHeight / 2);
    var branchNodes = tree.children[root.id] || [];
    var branches = branchNodes.map(function (node) {
      return { id: node.id, height: heights[node.id] || mindmapNodeHeight(node) };
    });
    var left = [];
    var right = [];
    var leftLoad = 0;
    var rightLoad = 0;
    branches.forEach(function (branch) {
      if (leftLoad < rightLoad) {
        left.push(branch);
        leftLoad += branch.height + MINDMAP_V_GAP;
      } else {
        right.push(branch);
        rightLoad += branch.height + MINDMAP_V_GAP;
      }
    });
    function sideHeight(list) {
      if (!list.length) return 0;
      var total = 0;
      for (var i = 0; i < list.length; i++) {
        total += list[i].height;
        if (i > 0) total += MINDMAP_V_GAP;
      }
      return total;
    }
    var cursorLeft = -sideHeight(left) / 2;
    for (var li = 0; li < left.length; li++) {
      placeBranch(left[li].id, -MINDMAP_H_GAP - MINDMAP_NODE_WIDTH, cursorLeft, -1);
      cursorLeft += left[li].height + MINDMAP_V_GAP;
    }
    var cursorRight = -sideHeight(right) / 2;
    for (var ri = 0; ri < right.length; ri++) {
      placeBranch(right[ri].id, MINDMAP_ROOT_WIDTH + MINDMAP_H_GAP, cursorRight, 1);
      cursorRight += right[ri].height + MINDMAP_V_GAP;
    }
    var minY = Infinity;
    mm.nodes.forEach(function (node) {
      node.x = mindmapClamp(Math.round(node.x), -1000000, 1000000);
      node.y = mindmapClamp(Math.round(node.y), -1000000, 1000000);
      minY = Math.min(minY, node.y);
    });
    if (isFinite(minY)) {
      mm.nodes.forEach(function (node) {
        node.y = mindmapClamp(Math.round(node.y - minY), -1000000, 1000000);
      });
    }
  }

  function applyAutoMindmapLayout(options) {
    options = options || {};
    var mm = state.mindmap;
    if (!mm.nodes.length) return;
    mindmapApplyAutoLayout();
    updateMindmapNodePositions();
    updateMindmapEdges();
    if (options.fit !== false) fitMindmapView();
    else applyMindmapTransform();
    if (options.save !== false) queueMindmapSave();
    updateMindmapSelectionUi();
  }

  function revealMindmapNode(nodeId) {
    var mm = state.mindmap;
    var node = mindmapNodeById(nodeId);
    var stage = byId('mindmap-stage');
    if (!node || !stage) return;
    var rect = stage.getBoundingClientRect();
    if (rect.width < 20 || rect.height < 20) return;
    var left = node.x * mm.zoom + mm.panX;
    var top = node.y * mm.zoom + mm.panY;
    var right = left + mindmapNodeWidth(node) * mm.zoom;
    var bottom = top + mindmapNodeHeight(node) * mm.zoom;
    var margin = Math.min(90, rect.width * 0.22);
    if (right - left > rect.width - margin * 2) margin = 8;
    if (left < margin) mm.panX += margin - left;
    else if (right > rect.width - margin) mm.panX -= right - (rect.width - margin);
    if (top < margin) mm.panY += margin - top;
    else if (bottom > rect.height - margin) mm.panY -= bottom - (rect.height - margin);
    applyMindmapTransform();
  }

  function selectMindmapNode(id) {
    state.mindmap.selectedId = id || null;
    updateMindmapSelectionUi();
  }

  function queueMindmapSave() {
    var mm = state.mindmap;
    if (!mm.docId) return;
    mm.dirty = true;
    mm.saveError = false;
    updateMindmapSaveState();
    if (mm.saveTimer) clearTimeout(mm.saveTimer);
    var docId = mm.docId;
    mm.saveTimer = setTimeout(function () {
      mm.saveTimer = null;
      if (mm.docId === docId) saveMindmapNow().catch(function () {});
    }, MINDMAP_SAVE_DELAY);
  }

  function flushMindmapSave() {
    var mm = state.mindmap;
    if (mm.saveTimer) {
      clearTimeout(mm.saveTimer);
      mm.saveTimer = null;
    }
    if (mm.saving || mm.dirty) return saveMindmapNow();
    return Promise.resolve();
  }

  function saveMindmapNow() {
    var mm = state.mindmap;
    if (!mm.docId) return Promise.resolve();
    if (mm.saving) {
      mm.saveAgain = true;
      return mm.savePromise || Promise.resolve();
    }
    if (!mm.dirty) return Promise.resolve();
    var docId = mm.docId;
    var payload = {
      title: mm.title || '',
      source: mm.source === 'ai' ? 'ai' : 'manual',
      nodes: mm.nodes.map(function (node) {
        return {
          id: node.id,
          text: node.text,
          parent_id: node.parent_id === undefined ? null : node.parent_id,
          color: node.color,
          x: node.x,
          y: node.y
        };
      })
    };
    mm.dirty = false;
    mm.saving = true;
    mm.saveAgain = false;
    updateMindmapSaveState();
    var promise = api('/api/documents/' + encodeURIComponent(docId) + '/mindmap', {
      method: 'PUT',
      body: payload,
      timeout: 30000
    }).then(function (result) {
      if (mm.docId === docId) {
        var map = result && result.mindmap;
        if (map) {
          if (map.title) mm.title = map.title;
          if (map.source === 'ai' || map.source === 'manual') mm.source = map.source;
        }
        mm.saving = false;
        mm.savePromise = null;
        mm.saveError = false;
        if (mm.saveAgain && mm.dirty) {
          mm.saveAgain = false;
          return saveMindmapNow();
        }
        mm.saveAgain = false;
        updateMindmapSaveState();
      }
      return result;
    }, function (err) {
      if (mm.docId === docId) {
        mm.saving = false;
        mm.savePromise = null;
        mm.saveAgain = false;
        mm.dirty = true;
        mm.saveError = true;
        updateMindmapSaveState();
        toast('导图保存失败：' + (err && err.message ? err.message : '未知错误'), 'error');
      }
      throw err;
    });
    mm.savePromise = promise;
    return promise;
  }

  async function openMindmap(docId, options) {
    options = options || {};
    var fromHistory = !!options.fromHistory;
    var restoreScrollY = typeof options.scrollY === 'number' && isFinite(options.scrollY) ? Math.max(0, options.scrollY) : null;
    var mm = state.mindmap;
    if (state.view === 'mindmap' && String(mm.docId) === String(docId)) return;
    if (mm.saveTimer) {
      clearTimeout(mm.saveTimer);
      mm.saveTimer = null;
    }
    if (mm.dirty || mm.saving) {
      try {
        await flushMindmapSave();
      } catch (err) {
        return;
      }
    }
    if (state.view !== 'mindmap') mindmapReturnScrollY = window.scrollY || 0;
    mindmapGenerateSeq++;
    var meta = mindmapNodeMeta(docId);
    var title = meta && meta.title ? meta.title : '知识导图';
    var backView = options.backView === 'reader' ? 'reader' : 'library';
    mm.docId = docId;
    mm.title = title;
    mm.nodes = [];
    mm.source = 'manual';
    mm.backView = backView;
    mm.selectedId = null;
    mm.zoom = 1;
    mm.panX = 0;
    mm.panY = 0;
    mm.dirty = false;
    mm.saving = false;
    mm.saveAgain = false;
    mm.savePromise = null;
    mm.saveError = false;
    mm.loading = true;
    mm.generating = false;
    mm.needsFit = true;
    cancelMindmapInteraction();
    showView('mindmap', { fromHistory: fromHistory });
    renderMindmap();
    if (restoreScrollY !== null) {
      requestAnimationFrame(function () {
        requestAnimationFrame(function () {
          if (state.view === 'mindmap') window.scrollTo(0, restoreScrollY);
        });
      });
    }
    try {
      var result = await api('/api/documents/' + encodeURIComponent(docId) + '/mindmap', { timeout: 20000 });
      if (String(mm.docId) !== String(docId)) return;
      var map = result && result.mindmap;
      if (map && Array.isArray(map.nodes) && map.nodes.length) {
        mm.title = map.title || title;
        mm.nodes = mindmapNormalizeLocalNodes(map.nodes);
        mm.source = map.source === 'ai' ? 'ai' : 'manual';
      } else {
        mm.title = title;
        mm.nodes = [];
        mm.source = 'manual';
      }
      mm.loading = false;
      mm.needsFit = true;
    } catch (err) {
      if (String(mm.docId) !== String(docId)) return;
      mm.loading = false;
      if (state.view === 'mindmap') {
        toast('加载导图失败：' + (err && err.message ? err.message : '未知错误'), 'error');
        returnToMindmapBackView();
      }
      return;
    }
    if (String(mm.docId) === String(docId) && state.view === 'mindmap') renderMindmap();
  }

  function returnToMindmapBackView() {
    if (navigateBack()) return;
    var mm = state.mindmap;
    var view = mm.backView === 'reader' && state.currentDoc ? 'reader' : 'library';
    var y = mindmapReturnScrollY || 0;
    showView(view, { fromHistory: true, scroll: false });
    requestAnimationFrame(function () {
      requestAnimationFrame(function () {
        if (state.view === view) window.scrollTo(0, y);
      });
    });
  }

  function openMindmapTextModal(initialText, options) {
    options = options || {};
    return new Promise(function (resolve) {
      var settled = false;
      function settle(value) {
        if (settled) return;
        settled = true;
        resolve(value);
      }
      var token = openModal({
        title: options.title || '编辑节点',
        size: 'small',
        eyebrow: 'MIND MAP',
        autofocus: true,
        body:
          '<div class="field">' +
            '<label for="mindmap-node-input">节点文字</label>' +
            '<textarea id="mindmap-node-input" rows="3" maxlength="120" placeholder="写下一个概念或要点"></textarea>' +
            '<p class="field-hint">最多 120 个字。</p>' +
          '</div>' +
          '<p class="form-message error" id="mindmap-node-error" hidden></p>' +
          '<div class="modal-actions">' +
            '<button type="button" class="btn ghost" data-mm-node-cancel>取消</button>' +
            '<button type="button" class="btn primary" data-mm-node-save>保存</button>' +
          '</div>',
        onClose: function () { settle(null); },
        onMount: function (body, tok) {
          var input = body.querySelector('#mindmap-node-input');
          var error = body.querySelector('#mindmap-node-error');
          var cancel = body.querySelector('[data-mm-node-cancel]');
          var save = body.querySelector('[data-mm-node-save]');
          if (input) input.value = initialText || '';
          function showError(message) {
            if (!error) return;
            error.textContent = message;
            error.hidden = false;
          }
          function submit() {
            var text = String(input ? input.value : '').replace(/[ \t\r\n]+/g, ' ').trim();
            if (!text) {
              showError('请输入节点文字。');
              if (input) input.focus();
              return;
            }
            if (cpLen(text) > 120) {
              showError('节点文字最多 120 字。');
              if (input) input.focus();
              return;
            }
            settle(text);
            tok.close();
          }
          if (cancel) cancel.addEventListener('click', function () { tok.close(); });
          if (save) save.addEventListener('click', submit);
          if (input) input.addEventListener('keydown', function (e) {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
              e.preventDefault();
              submit();
            }
          });
        }
      });
      if (!token) settle(null);
    });
  }

  async function editMindmapNode(id) {
    var mm = state.mindmap;
    if (mm.loading || mm.generating) return;
    var node = mindmapNodeById(id);
    if (!node) return;
    var text = await openMindmapTextModal(node.text);
    if (text === null) return;
    var current = mindmapNodeById(id);
    if (!current) return;
    if (current.text === text) return;
    current.text = text;
    renderMindmapNodes();
    applyMindmapTransform();
    queueMindmapSave();
  }

  function mindmapNewNodeId() {
    var guard = 0;
    var id = '';
    do {
      guard++;
      mindmapNodeSeq++;
      id = 'n' + Date.now().toString(36) + mindmapNodeSeq.toString(36);
    } while (mindmapNodeById(id) && guard < 200);
    return id;
  }

  async function addMindmapChild(parentId) {
    var mm = state.mindmap;
    if (mm.loading || mm.generating) return;
    var parent = mindmapNodeById(parentId);
    if (!parent) return;
    if (mm.nodes.length >= MINDMAP_MAX_NODES) {
      toast('知识导图最多支持 ' + MINDMAP_MAX_NODES + ' 个节点。', 'error');
      return;
    }
    var text = await openMindmapTextModal('', { title: '添加子节点' });
    if (text === null) return;
    var currentParent = mindmapNodeById(parentId);
    if (!currentParent) return;
    if (mm.nodes.length >= MINDMAP_MAX_NODES) {
      toast('知识导图最多支持 ' + MINDMAP_MAX_NODES + ' 个节点。', 'error');
      return;
    }
    var siblings = mm.nodes.filter(function (node) {
      return String(node.parent_id) === String(parentId);
    });
    var dir = 1;
    if (siblings.length) {
      dir = siblings[0].x >= currentParent.x ? 1 : -1;
    } else if (!mindmapIsRoot(currentParent)) {
      dir = currentParent.x >= 0 ? 1 : -1;
    }
    var x = dir > 0
      ? currentParent.x + mindmapNodeWidth(currentParent) + MINDMAP_H_GAP
      : currentParent.x - MINDMAP_H_GAP - MINDMAP_NODE_WIDTH;
    var y = currentParent.y;
    if (siblings.length) {
      var bottom = -Infinity;
      siblings.forEach(function (sibling) {
        bottom = Math.max(bottom, sibling.y + mindmapNodeHeight(sibling));
      });
      if (isFinite(bottom)) y = bottom + MINDMAP_V_GAP;
    }
    var node = {
      id: mindmapNewNodeId(),
      text: text,
      parent_id: currentParent.id,
      color: currentParent.color,
      x: mindmapClamp(Math.round(x), -1000000, 1000000),
      y: mindmapClamp(Math.round(y), -1000000, 1000000)
    };
    mm.nodes.push(node);
    mm.selectedId = node.id;
    mm.needsFit = false;
    renderMindmapNodes();
    applyMindmapTransform();
    updateMindmapSelectionUi();
    revealMindmapNode(node.id);
    queueMindmapSave();
  }

  async function deleteMindmapNode(id) {
    var mm = state.mindmap;
    if (mm.loading || mm.generating) return;
    var node = mindmapNodeById(id);
    if (!node) return;
    if (mindmapIsRoot(node)) {
      toast('根节点不能删除。', 'info');
      return;
    }
    var parentId = node.parent_id;
    var confirmed = await confirmDialog({
      title: '删除这个节点？',
      message: '“' + node.text + '”以及它下面的子节点都会被删除。',
      confirmText: '删除',
      danger: true
    });
    if (!confirmed) return;
    if (!mindmapNodeById(id)) return;
    var removeIds = mindmapDescendantIds(id);
    mm.nodes = mm.nodes.filter(function (item) {
      return removeIds.indexOf(item.id) === -1;
    });
    mm.selectedId = parentId && mindmapNodeById(parentId) ? parentId : null;
    mm.needsFit = false;
    renderMindmapNodes();
    applyMindmapTransform();
    updateMindmapSelectionUi();
    queueMindmapSave();
  }

  function recolorMindmapNode(color) {
    var mm = state.mindmap;
    if (mm.loading || mm.generating) return;
    if (MINDMAP_COLORS.indexOf(color) === -1) return;
    var node = mm.selectedId ? mindmapNodeById(mm.selectedId) : null;
    if (!node) return;
    var ids = mindmapDescendantIds(node.id);
    var changed = false;
    mm.nodes.forEach(function (item) {
      if (ids.indexOf(item.id) !== -1 && item.color !== color) {
        item.color = color;
        changed = true;
      }
    });
    if (!changed) return;
    renderMindmapNodes();
    applyMindmapTransform();
    queueMindmapSave();
  }

  function startBlankMindmap() {
    var mm = state.mindmap;
    if (mm.loading || mm.generating || !mm.docId) return;
    var meta = mindmapNodeMeta(mm.docId);
    var title = mm.title || (meta && meta.title) || '中心主题';
    var text = cpSlice(title, 0, 120).trim() || '中心主题';
    mm.title = title;
    mm.nodes = [{
      id: mindmapNewNodeId(),
      text: text,
      parent_id: null,
      color: 'green',
      x: 0,
      y: 0
    }];
    mm.source = 'manual';
    mm.selectedId = mm.nodes[0].id;
    mm.zoom = 1;
    mm.panX = 0;
    mm.panY = 0;
    mm.needsFit = true;
    mm.saveError = false;
    cancelMindmapInteraction();
    renderMindmap();
    applyAutoMindmapLayout({ fit: true, save: false });
    queueMindmapSave();
    toast('已创建空白导图，双击节点可以改字', 'success');
  }

  async function generateMindmapFromAI() {
    var mm = state.mindmap;
    if (!mm.docId) return;
    if (mm.generating) return;
    if (mm.loading) {
      toast('导图还在加载，请稍候。', 'info');
      return;
    }
    if (!isAIConfigured()) {
      var goSettings = await confirmDialog({
        title: '还没有配置 AI',
        message: '生成知识导图需要先在 AI 设置里填写 API Key。现在去设置吗？',
        confirmText: '去设置',
        cancelText: '先不用'
      });
      if (goSettings) showView('settings');
      return;
    }
    if (mm.nodes.length) {
      var replace = await confirmDialog({
        title: '重新生成导图？',
        message: 'AI 会替换当前导图，手动做的修改会丢失。',
        confirmText: '重新生成',
        danger: true
      });
      if (!replace) return;
    }
    if (mm.generating || mm.loading) return;
    var docId = mm.docId;
    var seq = ++mindmapGenerateSeq;
    mm.generating = true;
    mm.saveError = false;
    renderMindmapChrome();
    try {
      if (mm.dirty || mm.saving) await flushMindmapSave();
    } catch (err) {
      if (seq === mindmapGenerateSeq && String(mm.docId) === String(docId)) {
        mm.generating = false;
        if (state.view === 'mindmap') renderMindmapChrome();
      }
      return;
    }
    if (seq !== mindmapGenerateSeq || String(mm.docId) !== String(docId) || state.view !== 'mindmap' || !mm.generating) return;
    try {
      var result = await api('/api/documents/' + encodeURIComponent(docId) + '/mindmap/generate', {
        method: 'POST',
        timeout: 180000
      });
      if (seq !== mindmapGenerateSeq || String(mm.docId) !== String(docId) || state.view !== 'mindmap') return;
      var map = result && result.mindmap;
      if (!map || !Array.isArray(map.nodes) || !map.nodes.length) {
        throw new Error('AI 返回的知识导图是空的，请重试一次。');
      }
      var wasTruncated = !!map.truncated;
      mm.title = map.title || mm.title || '知识导图';
      mm.nodes = mindmapNormalizeLocalNodes(map.nodes);
      mm.source = 'ai';
      mm.selectedId = null;
      mm.generating = false;
      mm.needsFit = false;
      renderMindmap();
      applyAutoMindmapLayout({ fit: true, save: false });
      queueMindmapSave();
      toast(wasTruncated
        ? '知识导图已生成（内容较多，已精简为 ' + mm.nodes.length + ' 个节点）'
        : '知识导图已生成', 'success');
    } catch (err) {
      if (seq === mindmapGenerateSeq && String(mm.docId) === String(docId) && state.view === 'mindmap') {
        mm.generating = false;
        renderMindmapChrome();
        applyMindmapTransform();
        toast('生成导图失败：' + (err && err.message ? err.message : '未知错误'), 'error');
      }
    }
  }

  function cancelMindmapInteraction() {
    mindmapPointers = {};
    mindmapPinch = null;
    mindmapDrag = null;
    mindmapPan = null;
  }

  function mindmapActivePointers() {
    return Object.keys(mindmapPointers).map(function (key) { return mindmapPointers[key]; });
  }

  function startMindmapPinch() {
    var list = mindmapActivePointers();
    if (list.length < 2) return;
    var stage = byId('mindmap-stage');
    if (!stage) return;
    var mm = state.mindmap;
    var rect = stage.getBoundingClientRect();
    var a = list[0];
    var b = list[1];
    var centerX = (a.x + b.x) / 2;
    var centerY = (a.y + b.y) / 2;
    var distance = Math.sqrt(Math.pow(b.x - a.x, 2) + Math.pow(b.y - a.y, 2)) || 1;
    mindmapPinch = {
      startDist: distance,
      startZoom: mm.zoom,
      worldX: (centerX - rect.left - mm.panX) / mm.zoom,
      worldY: (centerY - rect.top - mm.panY) / mm.zoom
    };
  }

  function onMindmapPointerDown(e) {
    if (state.view !== 'mindmap') return;
    var mm = state.mindmap;
    if (mm.loading || mm.generating) return;
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    var stage = byId('mindmap-stage');
    if (!stage) return;
    if (Object.keys(mindmapPointers).length >= 2) return;
    mindmapPointers[String(e.pointerId)] = { x: e.clientX, y: e.clientY, pointerId: e.pointerId };
    var count = Object.keys(mindmapPointers).length;
    if (count === 1) {
      var nodeEl = e.target.closest ? e.target.closest('.mindmap-node') : null;
      if (nodeEl) {
        var nodeId = nodeEl.getAttribute('data-node-id');
        var node = mindmapNodeById(nodeId);
        if (node) {
          selectMindmapNode(nodeId);
          mindmapDrag = {
            pointerId: e.pointerId,
            id: nodeId,
            startX: e.clientX,
            startY: e.clientY,
            nodeX: node.x,
            nodeY: node.y,
            moved: false
          };
        }
      } else {
        selectMindmapNode(null);
        mindmapPan = {
          pointerId: e.pointerId,
          startX: e.clientX,
          startY: e.clientY,
          panX: mm.panX,
          panY: mm.panY
        };
      }
    } else if (count === 2) {
      if (mindmapDrag) {
        var drag = mindmapDrag;
        if (drag.moved) queueMindmapSave();
        mindmapDrag = null;
      }
      mindmapPan = null;
      startMindmapPinch();
    }
  }

  function onMindmapPointerMove(e) {
    if (state.view !== 'mindmap') return;
    var pointer = mindmapPointers[String(e.pointerId)];
    if (!pointer) return;
    pointer.x = e.clientX;
    pointer.y = e.clientY;
    var mm = state.mindmap;
    if (mindmapPinch) {
      var list = mindmapActivePointers();
      if (list.length >= 2) {
        var stage = byId('mindmap-stage');
        if (!stage) return;
        var rect = stage.getBoundingClientRect();
        var a = list[0];
        var b = list[1];
        var distance = Math.sqrt(Math.pow(b.x - a.x, 2) + Math.pow(b.y - a.y, 2)) || 1;
        var centerX = (a.x + b.x) / 2 - rect.left;
        var centerY = (a.y + b.y) / 2 - rect.top;
        var newZoom = mindmapClamp(mindmapPinch.startZoom * (distance / mindmapPinch.startDist), MINDMAP_MIN_ZOOM, MINDMAP_MAX_ZOOM);
        mm.zoom = newZoom;
        mm.panX = centerX - mindmapPinch.worldX * newZoom;
        mm.panY = centerY - mindmapPinch.worldY * newZoom;
        applyMindmapTransform();
      }
      e.preventDefault();
      return;
    }
    if (mindmapDrag && mindmapDrag.pointerId === e.pointerId) {
      var node = mindmapNodeById(mindmapDrag.id);
      if (!node) return;
      var dx = e.clientX - mindmapDrag.startX;
      var dy = e.clientY - mindmapDrag.startY;
      if (Math.abs(dx) > 3 || Math.abs(dy) > 3) mindmapDrag.moved = true;
      if (mindmapDrag.moved) {
        node.x = Math.round(mindmapClamp(mindmapDrag.nodeX + dx / mm.zoom, -1000000, 1000000));
        node.y = Math.round(mindmapClamp(mindmapDrag.nodeY + dy / mm.zoom, -1000000, 1000000));
        updateMindmapNodePositions();
        updateMindmapEdges();
      }
      e.preventDefault();
      return;
    }
    if (mindmapPan && mindmapPan.pointerId === e.pointerId) {
      mm.panX = mindmapPan.panX + (e.clientX - mindmapPan.startX);
      mm.panY = mindmapPan.panY + (e.clientY - mindmapPan.startY);
      applyMindmapTransform();
      e.preventDefault();
    }
  }

  function onMindmapPointerEnd(e) {
    if (state.view !== 'mindmap') return;
    var key = String(e.pointerId);
    delete mindmapPointers[key];
    if (mindmapPinch) {
      if (Object.keys(mindmapPointers).length < 2) {
        mindmapPinch = null;
        mindmapDrag = null;
        mindmapPan = null;
        mindmapPointers = {};
      }
      return;
    }
    if (mindmapDrag && mindmapDrag.pointerId === e.pointerId) {
      var drag = mindmapDrag;
      mindmapDrag = null;
      if (drag.moved) queueMindmapSave();
    }
    if (mindmapPan && mindmapPan.pointerId === e.pointerId) mindmapPan = null;
  }

  function onMindmapWheel(e) {
    if (state.view !== 'mindmap') return;
    var mm = state.mindmap;
    if (mm.loading || mm.generating) return;
    e.preventDefault();
    var factor = e.deltaY < 0 ? 1.1 : 1 / 1.1;
    setMindmapZoom(mm.zoom * factor, e.clientX, e.clientY);
  }

  async function exportMindmaps() {
    var mm = state.mindmap;
    if (mm.loading || mm.generating) {
      toast(mm.generating ? 'AI 正在生成导图，请稍后再导出。' : '知识导图还在加载，请稍后再试。', 'info');
      return;
    }
    var btn = byId('mindmap-export');
    try {
      await flushMindmapSave();
    } catch (err) {
      return;
    }
    setBusy(btn, true, '准备导出…');
    try {
      triggerExportDownload('/api/mindmaps/export.zip');
      toast('已开始导出知识导图 ZIP。', 'success');
    } finally {
      setBusy(btn, false);
    }
  }

  function bindMindmapEvents() {
    var back = byId('mindmap-back');
    if (back) back.addEventListener('click', returnToMindmapBackView);
    var exportBtn = byId('mindmap-export');
    if (exportBtn) exportBtn.addEventListener('click', exportMindmaps);
    var arrange = byId('mindmap-arrange');
    if (arrange) arrange.addEventListener('click', function () {
      if (!state.mindmap.nodes.length) return;
      applyAutoMindmapLayout({ fit: true, save: true });
    });
    var ai = byId('mindmap-ai');
    if (ai) ai.addEventListener('click', function () { generateMindmapFromAI(); });
    var emptyAi = byId('mindmap-empty-ai');
    if (emptyAi) emptyAi.addEventListener('click', function () { generateMindmapFromAI(); });
    var blank = byId('mindmap-empty-blank');
    if (blank) blank.addEventListener('click', startBlankMindmap);
    var edit = byId('mindmap-edit-selected');
    if (edit) edit.addEventListener('click', function () {
      if (state.mindmap.selectedId) editMindmapNode(state.mindmap.selectedId);
    });
    var add = byId('mindmap-add-child');
    if (add) add.addEventListener('click', function () {
      if (state.mindmap.selectedId) addMindmapChild(state.mindmap.selectedId);
    });
    var del = byId('mindmap-delete-selected');
    if (del) del.addEventListener('click', function () {
      if (state.mindmap.selectedId) deleteMindmapNode(state.mindmap.selectedId);
    });
    var selection = byId('mindmap-selection');
    if (selection) selection.addEventListener('click', function (e) {
      var btn = e.target.closest ? e.target.closest('[data-mm-color]') : null;
      if (!btn) return;
      recolorMindmapNode(btn.getAttribute('data-mm-color'));
    });
    var zoomOut = byId('mindmap-zoom-out');
    if (zoomOut) zoomOut.addEventListener('click', function () { setMindmapZoom(state.mindmap.zoom * 0.8); });
    var zoomIn = byId('mindmap-zoom-in');
    if (zoomIn) zoomIn.addEventListener('click', function () { setMindmapZoom(state.mindmap.zoom * 1.25); });
    var fit = byId('mindmap-fit');
    if (fit) fit.addEventListener('click', fitMindmapView);
    var stage = byId('mindmap-stage');
    if (stage) {
      if (window.PointerEvent) {
        stage.addEventListener('pointerdown', onMindmapPointerDown);
        window.addEventListener('pointermove', onMindmapPointerMove, { passive: false });
        window.addEventListener('pointerup', onMindmapPointerEnd);
        window.addEventListener('pointercancel', onMindmapPointerEnd);
      }
      stage.addEventListener('wheel', onMindmapWheel, { passive: false });
      stage.addEventListener('dblclick', function (e) {
        var nodeEl = e.target.closest ? e.target.closest('.mindmap-node') : null;
        if (!nodeEl) return;
        e.preventDefault();
        editMindmapNode(nodeEl.getAttribute('data-node-id'));
      });
      stage.addEventListener('keydown', function (e) {
        if (e.key !== 'Enter' && e.key !== 'Delete' && e.key !== 'Backspace') return;
        var nodeEl = e.target.closest ? e.target.closest('.mindmap-node') : null;
        if (!nodeEl) return;
        var node = mindmapNodeById(nodeEl.getAttribute('data-node-id'));
        if (!node) return;
        if (e.key === 'Enter') {
          e.preventDefault();
          editMindmapNode(node.id);
        } else if (!mindmapIsRoot(node)) {
          e.preventDefault();
          deleteMindmapNode(node.id);
        }
      });
    }
    window.addEventListener('resize', function () {
      if (state.view === 'mindmap') applyMindmapTransform();
    });
  }

  function bindGlobalEvents() {
    document.addEventListener('click', function (e) {
      var target = e.target;
      var go = target && target.closest ? target.closest('[data-go-settings]') : null;
      if (!go) return;
      e.preventDefault();
      closeAllModals();
      hideSelectionToolbar(true);
      if (annotationPanelOpen()) closeAnnotationPanel();
      showView('settings');
      setTimeout(function () {
        if (state.view !== 'settings') return;
        var input = byId('set-api-key');
        if (input && !input.disabled) {
          try { input.focus(); } catch (err) {}
        }
      }, 80);
    });

    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape') return;
      if (state.modalStack.length) {
        var entry = state.modalStack[state.modalStack.length - 1];
        if (entry.locked) return;
        e.preventDefault();
        entry.token.close();
        return;
      }
      if (annotationPanelOpen()) {
        e.preventDefault();
        closeAnnotationPanel();
        return;
      }
      var bar = byId('selection-toolbar');
      if (bar && !bar.hidden) {
        e.preventDefault();
        hideSelectionToolbar(true);
      }
    });

    document.addEventListener('mousedown', function (e) {
      var bar = byId('selection-toolbar');
      if (!bar || bar.hidden) return;
      var target = e.target;
      if (target && target.closest && (target.closest('#selection-toolbar') || target.closest('#reader-paper'))) return;
      hideSelectionToolbar();
    });

    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'hidden') {
        if (state.view === 'reader') flushProgress();
        finishInkStroke();
        flushInkSave().catch(function () {});
        flushMindmapSave().catch(function () {});
      }
    });
    window.addEventListener('pagehide', function () {
      if (state.view === 'reader') flushProgress();
      finishInkStroke();
      flushInkSave().catch(function () {});
      flushMindmapSave().catch(function () {});
    });
  }

  var UPDATE_DOWNLOAD_PAGE = 'https://wa366.github.io/zhiye-download/';
  var UPDATE_DISMISS_KEY = 'zhiye.update.dismissed';

  function updatePercent(info) {
    var value = info && info.progress ? Number(info.progress.percent) : 0;
    if (!isFinite(value)) value = 0;
    return Math.max(0, Math.min(100, Math.round(value)));
  }

  function updateVersionLabel(version) {
    return version ? 'v' + String(version) : '';
  }

  function updateStatusText(info) {
    if (!info || !info.state || info.state === 'idle') return '尚未检查更新。';
    if (info.state === 'checking') return '正在检查更新…';
    if (info.state === 'error') return info.error || info.message || '检查更新失败，请稍后重试。';
    if (info.state === 'up_to_date') return '当前已是最新版本（' + updateVersionLabel(info.current) + '）。';
    if (info.state === 'available') return '发现新版本 ' + updateVersionLabel(info.latest) + '（当前 ' + updateVersionLabel(info.current) + '）。';
    if (info.state === 'downloading') return '正在下载 ' + updateVersionLabel(info.latest) + '… ' + updatePercent(info) + '%';
    if (info.state === 'ready') return '新版本 ' + updateVersionLabel(info.latest) + ' 已下载并通过校验。';
    if (info.state === 'installing') return info.message || '正在安装更新…';
    return info.message || '';
  }

  function updateBannerText(info) {
    if (!info || !info.has_update) return '';
    if (info.state === 'error') return info.error || info.message || '更新时遇到问题，请稍后重试。';
    if (info.state === 'downloading') return '正在下载更新包… ' + updatePercent(info) + '%';
    if (info.state === 'ready') {
      if (info.install_mode === 'apk') return '更新包已下载并通过校验，点击安装后请在系统界面确认。';
      return '更新包已下载并通过校验。安装时知页会退出，完成后自动重新启动。';
    }
    if (info.state === 'installing') return info.message || '正在安装更新…';
    if (info.state === 'available') {
      return '当前版本 ' + updateVersionLabel(info.current) + '，最新版本 ' + updateVersionLabel(info.latest) + '。';
    }
    return info.message || '';
  }

  function updateActionLabel(info) {
    if (!info || !info.has_update) return '';
    if (!info.can_install) return '前往下载网站';
    if (state.update.action === 'download') return '准备下载…';
    if (state.update.action === 'install') return '准备安装…';
    if (info.state === 'downloading') {
      var percent = updatePercent(info);
      return percent > 0 ? '下载中 ' + percent + '%' : '下载中…';
    }
    if (info.state === 'ready') return '安装更新';
    if (info.state === 'installing') return '正在安装…';
    return '立即更新';
  }

  function updateActionDisabled(info) {
    if (!info || !info.has_update) return true;
    if (!info.can_install) return false;
    return !!state.update.action || !!state.update.checking || info.state === 'checking' ||
      info.state === 'downloading' || info.state === 'installing';
  }

  function updateCheckDisabled(info) {
    return !!state.update.checking || !!state.update.action ||
      !!(info && (info.state === 'checking' || info.state === 'downloading' || info.state === 'installing'));
  }

  function readDismissedUpdateVersion() {
    if (state.update.dismissedVersion) return state.update.dismissedVersion;
    try {
      var stored = window.sessionStorage.getItem(UPDATE_DISMISS_KEY);
      if (stored) {
        state.update.dismissedVersion = stored;
        return stored;
      }
    } catch (e) {}
    return '';
  }

  function dismissUpdateBanner() {
    var info = state.update.info || {};
    var latest = info.latest ? String(info.latest) : '';
    if (latest) {
      state.update.dismissedVersion = latest;
      try { window.sessionStorage.setItem(UPDATE_DISMISS_KEY, latest); } catch (e) {}
    }
    var banner = byId('update-banner');
    if (banner) banner.hidden = true;
  }

  function renderUpdate() {
    var info = state.update.info;
    var data = info || {};
    var latest = data.latest ? String(data.latest) : '';
    var current = data.current || (state.meta && state.meta.version) || '';
    var hasUpdate = !!data.has_update;

    var status = byId('update-status');
    if (status) {
      status.textContent = updateStatusText(info);
      status.classList.toggle('is-error', !!info && info.state === 'error');
    }

    var meta = byId('update-meta');
    if (meta) {
      var parts = [];
      if (current) parts.push('当前版本 ' + updateVersionLabel(current));
      if (latest) parts.push('最新版本 ' + updateVersionLabel(latest));
      meta.textContent = parts.join(' · ');
      meta.hidden = parts.length === 0;
    }

    var percent = updatePercent(data);
    if (data.state === 'ready' || data.state === 'installing') percent = 100;
    var showProgress = hasUpdate && (data.state === 'downloading' || data.state === 'ready' || data.state === 'installing');
    var progress = byId('update-progress');
    var fill = byId('update-progress-fill');
    if (progress) {
      progress.hidden = !showProgress;
      if (showProgress) progress.setAttribute('aria-valuenow', String(percent));
      if (fill) fill.style.width = showProgress ? percent + '%' : '0%';
    }

    var hint = byId('update-hint');
    if (hint) {
      var hintText = hasUpdate ? (data.install_hint || '') : '';
      hint.textContent = hintText;
      hint.hidden = !hintText;
    }

    var installBtn = byId('update-install-btn');
    if (installBtn) {
      installBtn.hidden = !hasUpdate;
      installBtn.textContent = hasUpdate ? updateActionLabel(data) : '';
      installBtn.disabled = updateActionDisabled(data);
    }

    var releaseLink = byId('update-release-link');
    if (releaseLink) {
      var showRelease = !!latest;
      releaseLink.hidden = !showRelease;
      if (showRelease) {
        var releaseUrl = /^https?:\/\//i.test(String(data.release_url || ''))
          ? String(data.release_url)
          : 'https://github.com/Wa366/zhiye-download/releases/latest';
        releaseLink.setAttribute('href', releaseUrl);
      }
    }

    var actions = byId('update-actions');
    if (actions) actions.hidden = !hasUpdate && !latest;

    var checkBtn = byId('update-check-btn');
    if (checkBtn) {
      checkBtn.textContent = state.update.checking ? '检查中…' : '检查更新';
      checkBtn.disabled = updateCheckDisabled(info);
    }

    var banner = byId('update-banner');
    var dismissed = readDismissedUpdateVersion();
    var showBanner = hasUpdate && !!latest && dismissed !== latest;
    if (banner) banner.hidden = !showBanner;
    if (showBanner) {
      var bannerTitle = byId('update-banner-title');
      if (bannerTitle) {
        bannerTitle.textContent = data.state === 'error'
          ? '新版本 ' + updateVersionLabel(latest) + ' 更新遇到问题'
          : '发现新版本 ' + updateVersionLabel(latest);
      }
      var bannerText = byId('update-banner-text');
      if (bannerText) bannerText.textContent = updateBannerText(data);
      var bannerPrimary = byId('update-banner-primary');
      if (bannerPrimary) {
        bannerPrimary.textContent = updateActionLabel(data);
        bannerPrimary.disabled = updateActionDisabled(data);
      }
    }
  }

  function openExternalUpdateUrl(url) {
    var target = String(url || '');
    if (!/^https?:\/\//i.test(target)) target = UPDATE_DOWNLOAD_PAGE;
    var bridge = window.ZhiyeAndroid;
    if (bridge && typeof bridge.openExternalUrl === 'function') {
      try {
        bridge.openExternalUrl(target);
        return;
      } catch (e) {}
    }
    window.open(target, '_blank', 'noopener');
  }

  function openUpdateDownloadPage() {
    var info = state.update.info || {};
    openExternalUpdateUrl(info.download_page || UPDATE_DOWNLOAD_PAGE);
  }

  function stopUpdatePolling() {
    state.update.pollToken += 1;
    if (state.update.pollTimer) {
      clearTimeout(state.update.pollTimer);
      state.update.pollTimer = null;
    }
    state.update.pollFailures = 0;
    state.update.pollErrorShown = false;
  }

  function startUpdatePolling() {
    stopUpdatePolling();
    var token = state.update.pollToken;

    function tick() {
      if (token !== state.update.pollToken) return;
      state.update.pollTimer = null;
      api('/api/update/status', { timeout: 15000 }).then(function (result) {
        if (token !== state.update.pollToken) return;
        state.update.pollFailures = 0;
        state.update.pollErrorShown = false;
        state.update.info = result || {};
        renderUpdate();
        if (state.update.info.state === 'downloading') {
          state.update.pollTimer = setTimeout(tick, 700);
        } else if (state.update.info.state === 'ready' && state.update.autoInstall && state.update.info.can_install) {
          state.update.autoInstall = false;
          installUpdateNow();
        } else {
          state.update.autoInstall = false;
        }
      }).catch(function () {
        if (token !== state.update.pollToken) return;
        state.update.pollFailures += 1;
        if (state.update.pollFailures >= 3 && !state.update.pollErrorShown) {
          state.update.pollErrorShown = true;
          toast('无法获取更新进度，正在重试。', 'info');
        }
        state.update.pollTimer = setTimeout(tick, 1500);
      });
    }

    state.update.pollTimer = setTimeout(tick, 300);
  }

  async function refreshUpdateStatus() {
    try {
      var result = await api('/api/update/status', { timeout: 20000 });
      state.update.info = result || {};
      renderUpdate();
      if (state.update.info.state === 'downloading') startUpdatePolling();
    } catch (e) {}
  }

  async function checkForUpdate(force, silent) {
    if (state.update.checking) return;
    var info = state.update.info || {};
    if (state.update.action || info.state === 'downloading' || info.state === 'installing') return;
    state.update.checking = true;
    renderUpdate();
    try {
      var result = await api('/api/update/check' + (force ? '?force=1' : ''), { timeout: 20000 });
      state.update.info = result || {};
      state.update.checking = false;
      renderUpdate();
      var next = state.update.info;
      if (!silent) {
        if (next.has_update) toast('发现新版本 ' + updateVersionLabel(next.latest) + '。', 'info');
        else if (next.state === 'up_to_date') toast('当前已是最新版本。', 'success');
        else if (next.state === 'error') toast(next.error || '检查更新失败，请稍后重试。', 'error');
      }
    } catch (err) {
      state.update.checking = false;
      renderUpdate();
      if (!silent) toast((err && err.message) || '检查更新失败，请稍后重试。', 'error');
    }
  }

  async function installUpdateNow() {
    var info = state.update.info || {};
    if (!info.has_update || !info.can_install) return;
    if (state.update.action) return;
    state.update.action = 'install';
    renderUpdate();
    try {
      var result = await api('/api/update/install', { method: 'POST', timeout: 60000 });
      state.update.action = '';
      state.update.info = result || {};
      renderUpdate();
      if (result && result.action === 'android') {
        var bridge = window.ZhiyeAndroid;
        if (bridge && typeof bridge.installUpdate === 'function') {
          try {
            bridge.installUpdate(String(result.install_path || ''));
            toast('已打开系统安装界面，请按提示确认。', 'success');
          } catch (e) {
            toast('无法打开系统安装界面，请前往官方下载网站下载。', 'error');
            openUpdateDownloadPage();
          }
        } else {
          toast('无法打开系统安装界面，请前往官方下载网站下载。', 'error');
          openUpdateDownloadPage();
        }
      }
    } catch (err) {
      state.update.action = '';
      renderUpdate();
      toast((err && err.message) || '安装更新失败，请稍后重试。', 'error');
      await refreshUpdateStatus();
    }
  }

  async function startUpdateFlow() {
    var info = state.update.info || {};
    if (!info.has_update) return;
    if (!info.can_install) {
      openUpdateDownloadPage();
      return;
    }
    if (state.update.checking || state.update.action) return;
    if (info.state === 'downloading' || info.state === 'installing') return;
    if (info.state === 'ready') {
      await installUpdateNow();
      return;
    }
    state.update.action = 'download';
    state.update.autoInstall = true;
    renderUpdate();
    try {
      var result = await api('/api/update/download', { method: 'POST', timeout: 60000 });
      state.update.info = result || {};
      state.update.action = '';
      renderUpdate();
      if (state.update.info.state === 'ready') {
        state.update.autoInstall = false;
        await installUpdateNow();
      } else if (state.update.info.state === 'downloading') {
        startUpdatePolling();
      } else {
        state.update.autoInstall = false;
        renderUpdate();
      }
    } catch (err) {
      state.update.action = '';
      state.update.autoInstall = false;
      renderUpdate();
      toast((err && err.message) || '无法开始下载更新。', 'error');
      await refreshUpdateStatus();
    }
  }

  function bindUpdateEvents() {
    var checkBtn = byId('update-check-btn');
    if (checkBtn) {
      checkBtn.addEventListener('click', function () {
        checkForUpdate(true, false);
      });
    }
    var installBtn = byId('update-install-btn');
    if (installBtn) {
      installBtn.addEventListener('click', function () {
        startUpdateFlow();
      });
    }
    var bannerPrimary = byId('update-banner-primary');
    if (bannerPrimary) {
      bannerPrimary.addEventListener('click', function () {
        startUpdateFlow();
      });
    }
    var bannerClose = byId('update-banner-close');
    if (bannerClose) bannerClose.addEventListener('click', dismissUpdateBanner);
  }

  var VOCAB_FALLBACK_LEVELS = [
    { id: 'junior', name: '初中', label: '初中 1500', count: 1500 },
    { id: 'senior', name: '高中', label: '高中 3500', count: 3500 },
    { id: 'cet4', name: '四级', label: '四级', count: 3812 },
    { id: 'cet6', name: '六级', label: '六级', count: 5370 }
  ];
  var VOCAB_FALLBACK_MODES = [
    { id: 'en2zh', name: '英译汉' },
    { id: 'zh2en', name: '汉译英' },
    { id: 'spelling', name: '拼写' },
    { id: 'sentence', name: '造句' },
    { id: 'mixed', name: '混合' }
  ];

  function vocabErrText(err) {
    return err && err.message ? err.message : '操作失败，请稍后重试。';
  }

  function vocabPhoneticText(value) {
    var text = String(value || '').trim();
    if (!text) return '';
    if (text.charAt(0) === '/') text = text.slice(1);
    if (text.charAt(text.length - 1) === '/') text = text.slice(0, -1);
    return text ? '/' + text + '/' : '';
  }

  function vocabPhoneticHtml(value) {
    var text = vocabPhoneticText(value);
    return text ? '<p class="vocab-phonetic">' + esc(text) + '</p>' : '';
  }

  function renderVocabPicker() {
    var st = state.vocab;
    var overview = st.overview;
    var levelsEl = byId('vocab-levels');
    if (levelsEl) {
      var levels = overview && Array.isArray(overview.levels) && overview.levels.length ? overview.levels : VOCAB_FALLBACK_LEVELS;
      levelsEl.innerHTML = levels.map(function (level) {
        var active = st.level === level.id;
        var progress;
        if (overview && level.count !== undefined && level.count !== null) {
          progress = '已练 ' + Number(level.seen || 0) + ' / ' + Number(level.count || 0);
        } else {
          progress = st.loadingOverview ? '加载中…' : '已练 —';
        }
        return '<button type="button" class="vocab-pill' + (active ? ' is-active' : '') + '" data-vocab-level="' + esc(level.id) + '" aria-pressed="' + (active ? 'true' : 'false') + '">' +
          '<span class="vocab-pill-name">' + esc(level.label || level.name || level.id) + '</span>' +
          '<span class="vocab-pill-sub">' + esc(progress) + '</span></button>';
      }).join('');
    }
    var modesEl = byId('vocab-modes');
    if (modesEl) {
      var modes = overview && Array.isArray(overview.modes) && overview.modes.length ? overview.modes : VOCAB_FALLBACK_MODES;
      modesEl.innerHTML = modes.map(function (mode) {
        var active = st.mode === mode.id;
        return '<button type="button" class="vocab-pill vocab-mode-pill' + (active ? ' is-active' : '') + '" data-vocab-mode="' + esc(mode.id) + '" aria-pressed="' + (active ? 'true' : 'false') + '">' +
          esc(mode.name || mode.id) + '</button>';
      }).join('');
    }
  }

  function renderVocabReview() {
    var st = state.vocab;
    var overview = st.overview;
    var statsEl = byId('vocab-stats');
    var nextEl = byId('vocab-next-due');
    var stagesEl = byId('vocab-stages');
    var dueEl = byId('vocab-due');
    var attrEl = byId('vocab-attribution');
    if (attrEl) {
      attrEl.innerHTML = esc((overview && overview.attribution) || '词义与音标来自 ECDICT（MIT）；英语例句来自 Tatoeba（CC BY 2.0 FR），部分例句为知页原创。') + ' <a class="vocab-notice-link" href="/static/third-party-notices.txt" target="_blank" rel="noopener">数据来源与许可</a>';
    }
    if (!overview) {
      if (statsEl) {
        statsEl.innerHTML =
          '<div class="vocab-stat"><span>已练</span><strong>—</strong></div>' +
          '<div class="vocab-stat"><span>待复习</span><strong>—</strong></div>' +
          '<div class="vocab-stat"><span>学习中</span><strong>—</strong></div>' +
          '<div class="vocab-stat"><span>已掌握</span><strong>—</strong></div>';
      }
      if (nextEl) nextEl.textContent = st.loadingOverview ? '正在读取复习进度…' : '';
      if (stagesEl) stagesEl.innerHTML = '';
      if (dueEl) dueEl.innerHTML = st.overviewError ? '<p class="vocab-due-error">复习进度加载失败：' + esc(st.overviewError) + '</p>' : '';
      return;
    }
    var review = overview.review || {};
    var learned = Number(review.learned || 0);
    var dueCount = Number(review.due || 0);
    if (statsEl) {
      statsEl.innerHTML =
        '<div class="vocab-stat"><span>已练</span><strong>' + learned + '</strong></div>' +
        '<div class="vocab-stat"><span>待复习</span><strong>' + dueCount + '</strong></div>' +
        '<div class="vocab-stat"><span>学习中</span><strong>' + Number(review.learning || 0) + '</strong></div>' +
        '<div class="vocab-stat"><span>已掌握</span><strong>' + Number(review.mastered || 0) + '</strong></div>';
    }
    if (nextEl) {
      var nextText;
      if (dueCount > 0) nextText = '现在有 ' + dueCount + ' 个单词到期待复习。';
      else if (review.next_due_at) nextText = '下次复习：' + formatDateTime(review.next_due_at);
      else if (learned > 0) nextText = '目前没有到期的复习。';
      else nextText = '还没有练习记录，答过的单词会按计划回来。';
      nextEl.textContent = nextText;
    }
    if (stagesEl) {
      var intervals = Array.isArray(overview.intervals) ? overview.intervals : [];
      var stageRows = Array.isArray(review.stages) ? review.stages : [];
      var counts = {};
      stageRows.forEach(function (item) {
        counts[String(item.stage)] = Number(item.count || 0);
      });
      if (!intervals.length) {
        intervals = stageRows.map(function (item) {
          return { stage: item.stage, label: item.label };
        });
      }
      stagesEl.innerHTML = '<div class="vocab-stage-title">复习阶梯</div><div class="vocab-stage-grid">' +
        intervals.map(function (item) {
          var count = Number(counts[String(item.stage)] || 0);
          return '<div class="vocab-stage' + (count > 0 ? ' has-words' : '') + '"><span class="vocab-stage-label">' + esc(item.label || '') + '</span><strong>' + count + '</strong></div>';
        }).join('') + '</div>';
    }
    if (dueEl) {
      var dueHtml = '';
      if (st.overviewError) dueHtml += '<p class="vocab-due-error">复习进度刷新失败：' + esc(st.overviewError) + '</p>';
      if (dueCount > 0) {
        var dueWords = Array.isArray(review.due_words) ? review.due_words : [];
        var shown = dueWords.slice(0, 10);
        dueHtml += '<div class="vocab-due-head"><span>到期待复习</span><strong>' + dueCount + '</strong></div>';
        if (shown.length) {
          dueHtml += '<ul class="vocab-due-list">' + shown.map(function (item) {
            return '<li class="vocab-due-item">' +
              '<span class="vocab-due-word">' + esc(item.word || '') + '</span>' +
              '<span class="vocab-due-brief" title="' + esc(item.brief || '') + '">' + esc(item.brief || '') + '</span>' +
              '<span class="vocab-due-stage">第 ' + (Number(item.stage || 0) + 1) + ' 阶</span>' +
              '</li>';
          }).join('') + '</ul>';
          var extra = dueCount - shown.length;
          if (extra > 0) dueHtml += '<p class="vocab-due-note">仅展示前 ' + shown.length + ' 个，还有 ' + extra + ' 个到期。</p>';
        }
      } else {
        dueHtml += '<div class="vocab-due-empty">' + (learned > 0 ? '目前没有到期的复习。' : '还没有到期单词。答过的单词会进入复习计划。') + '</div>';
      }
      dueEl.innerHTML = dueHtml;
    }
  }

  function renderVocabHint() {
    var st = state.vocab;
    var q = st.question;
    var btn = byId('vocab-hint-btn');
    var box = byId('vocab-hint');
    var text = byId('vocab-hint-text');
    if (!btn || !box || !text) return;
    if (!q || !q.hint) {
      btn.hidden = true;
      box.hidden = true;
      return;
    }
    btn.hidden = false;
    btn.textContent = st.hintShown ? '隐藏英文整句提示' : '显示英文整句提示';
    btn.setAttribute('aria-expanded', st.hintShown ? 'true' : 'false');
    box.hidden = !st.hintShown;
    text.textContent = q.hint;
  }

  function renderVocabQuestion() {
    var st = state.vocab;
    var loadingEl = byId('vocab-loading');
    var emptyEl = byId('vocab-empty');
    var quizEl = byId('vocab-quiz');
    if (!loadingEl || !emptyEl || !quizEl) return;
    if (st.loadingQuestion) {
      loadingEl.hidden = false;
      emptyEl.hidden = true;
      quizEl.hidden = true;
      return;
    }
    if (!st.question) {
      loadingEl.hidden = true;
      emptyEl.hidden = false;
      quizEl.hidden = true;
      var title = byId('vocab-empty-title');
      var text = byId('vocab-empty-text');
      var startBtn = byId('vocab-empty-btn');
      if (title) title.textContent = st.emptyTitle || '暂时没有题目';
      if (text) text.textContent = st.emptyText || '';
      if (startBtn) {
        startBtn.hidden = !st.canStart;
        startBtn.textContent = st.emptyAction || '开始练习';
      }
      return;
    }
    loadingEl.hidden = true;
    emptyEl.hidden = true;
    quizEl.hidden = false;
    var q = st.question;
    var res = st.result;
    var prompt = q.prompt || {};
    var badgeEl = byId('vocab-badge');
    if (badgeEl) {
      badgeEl.textContent = q.review ? '综合复习' : (q.is_new ? '新词' : '练习');
      badgeEl.className = 'vocab-badge' + (q.review ? ' is-review' : (q.is_new ? ' is-new' : ''));
    }
    var metaEl = byId('vocab-meta');
    if (metaEl) metaEl.textContent = (q.mode_name || '') + (q.review ? '' : ' · ' + (q.level_name || ''));
    var exitBtn = byId('vocab-exit-review');
    if (exitBtn) exitBtn.hidden = !q.review;
    var instructionEl = byId('vocab-instruction');
    if (instructionEl) instructionEl.textContent = q.instruction || '';
    var promptEl = byId('vocab-prompt');
    if (promptEl) {
      var promptHtml;
      if (q.mode === 'en2zh') {
        promptHtml = '<div class="vocab-word">' + esc(prompt.word || '') + '</div>' + vocabPhoneticHtml(prompt.phonetic);
      } else if (q.mode === 'zh2en') {
        promptHtml = '<p class="vocab-meaning">' + esc(prompt.meaning || '') + '</p>';
      } else if (q.mode === 'spelling') {
        var spellPhon = vocabPhoneticText(prompt.phonetic);
        promptHtml = '<p class="vocab-meaning">' + esc(prompt.meaning || '') + '</p>' +
          '<p class="vocab-submeta">' + (spellPhon ? esc(spellPhon) + ' · ' : '') + '共 ' + esc(prompt.length || 0) + ' 个字母</p>';
      } else {
        promptHtml = '<div class="vocab-word">' + esc(prompt.word || '') + '</div>' + vocabPhoneticHtml(prompt.phonetic) +
          '<p class="vocab-meaning">' + esc(prompt.meaning || '') + '</p>';
      }
      promptEl.innerHTML = promptHtml;
    }
    var isChoice = q.input_type === 'choice';
    var choicesEl = byId('vocab-choices');
    if (choicesEl) {
      choicesEl.hidden = !isChoice;
      if (isChoice) {
        var options = Array.isArray(q.options) ? q.options : [];
        choicesEl.innerHTML = options.map(function (opt) {
          var cls = 'vocab-option';
          if (res) {
            if (res.correct_option === opt.id) cls += ' is-correct';
            else if (res.your_option === opt.id) cls += ' is-wrong';
          } else if (st.selected === opt.id) {
            cls += ' is-selected';
          }
          var disabled = (res || st.submitting) ? ' disabled' : '';
          return '<button type="button" class="' + cls + '" data-vocab-option="' + esc(opt.id) + '" aria-pressed="' + (st.selected === opt.id ? 'true' : 'false') + '"' + disabled + '>' +
            '<span class="vocab-option-key">' + esc(String(opt.id || '').toUpperCase()) + '</span>' +
            '<span class="vocab-option-text">' + esc(opt.text || '') + '</span></button>';
        }).join('');
      } else {
        choicesEl.innerHTML = '';
      }
    }
    var answerForm = byId('vocab-answer-form');
    if (answerForm) answerForm.hidden = isChoice || !!res;
    var answerInput = byId('vocab-answer-input');
    if (answerInput) {
      answerInput.hidden = q.input_type !== 'text';
      answerInput.disabled = !!res || st.submitting;
      if (q.input_type === 'text' && answerInput.value !== st.draftText) answerInput.value = st.draftText;
    }
    var sentenceInput = byId('vocab-sentence-input');
    if (sentenceInput) {
      sentenceInput.hidden = q.input_type !== 'sentence';
      sentenceInput.disabled = !!res || st.submitting;
      if (q.input_type === 'sentence' && sentenceInput.value !== st.draftSentence) sentenceInput.value = st.draftSentence;
    }
    var submitBtn = byId('vocab-submit');
    if (submitBtn) {
      submitBtn.disabled = !!res || st.submitting;
      submitBtn.textContent = st.submitting ? '提交中…' : '提交答案';
    }
    renderVocabHint();
    var feedbackEl = byId('vocab-feedback');
    if (feedbackEl) {
      if (!res) {
        feedbackEl.hidden = true;
        feedbackEl.innerHTML = '';
      } else {
        feedbackEl.hidden = false;
        var correct = !!res.correct;
        var phon = vocabPhoneticText(res.phonetic);
        var html = '<div class="vocab-feedback-head' + (correct ? ' is-correct' : ' is-wrong') + '">' +
          '<span class="vocab-feedback-mark"><svg class="icon" aria-hidden="true"><use href="#i-' + (correct ? 'check' : 'x') + '"></use></svg></span>' +
          '<strong>' + (correct ? '答对了' : '再看一遍') + '</strong></div>';
        html += '<div class="vocab-feedback-answer">' +
          '<p class="vocab-feedback-word"><strong>' + esc(res.word || '') + '</strong>' + (phon ? ' <span class="vocab-feedback-phonetic">' + esc(phon) + '</span>' : '') + '</p>' +
          '<p class="vocab-feedback-meaning">' + esc(res.meaning || '') + '</p>';
        if (isChoice) {
          html += '<p class="vocab-feedback-line">正确答案：<strong>' + esc(res.answer || '') + '</strong></p>';
          if (!correct && res.your_answer) html += '<p class="vocab-feedback-line">你的选择：' + esc(res.your_answer) + '</p>';
        } else if (q.mode === 'spelling') {
          html += '<p class="vocab-feedback-line">正确拼写：<strong>' + esc(res.word || '') + '</strong></p>';
          if (!correct && res.your_answer) html += '<p class="vocab-feedback-line">你的拼写：' + esc(res.your_answer) + '</p>';
        } else {
          html += '<p class="vocab-feedback-line">目标单词：<strong>' + esc(res.word || '') + '</strong></p>';
          if (res.your_answer) html += '<p class="vocab-feedback-line">你的句子：' + esc(res.your_answer) + '</p>';
        }
        html += '</div>';
        if (res.example) html += '<div class="vocab-feedback-example"><span class="eyebrow">参考例句</span><p>' + esc(res.example) + '</p></div>';
        if (res.feedback) html += '<p class="vocab-feedback-note">' + esc(res.feedback) + '</p>';
        var dueText = formatDateTime(res.next_due_at);
        html += '<p class="vocab-feedback-schedule">下次复习：' + esc(dueText) + (res.next_interval_label ? '（' + esc(res.next_interval_label) + '后）' : '') + (res.mastered ? ' · 已掌握' : '') + '</p>';
        feedbackEl.innerHTML = html;
      }
    }
    var nextBtn = byId('vocab-next');
    if (nextBtn) {
      nextBtn.hidden = !res;
      nextBtn.disabled = st.submitting;
      nextBtn.textContent = q.review ? '下一道复习' : '下一题';
    }
  }

  async function loadVocabOverview() {
    var st = state.vocab;
    st.overviewSeq += 1;
    var seq = st.overviewSeq;
    st.loadingOverview = true;
    st.overviewError = '';
    try {
      var data = await api('/api/vocab/overview', { timeout: 30000 });
      if (seq !== st.overviewSeq) return;
      st.overview = data || null;
    } catch (err) {
      if (seq !== st.overviewSeq) return;
      st.overviewError = vocabErrText(err);
    } finally {
      if (seq === st.overviewSeq) {
        st.loadingOverview = false;
        renderVocabPicker();
        renderVocabReview();
      }
    }
  }

  async function startVocabQuestion() {
    var st = state.vocab;
    if (st.submitting) return;
    st.requestSeq += 1;
    var seq = st.requestSeq;
    st.loadingQuestion = true;
    st.question = null;
    st.result = null;
    st.selected = '';
    st.draftText = '';
    st.draftSentence = '';
    st.hintShown = false;
    st.emptyTitle = '';
    st.emptyText = '';
    st.emptyAction = '';
    st.canStart = false;
    renderVocabQuestion();
    try {
      var data = await api('/api/vocab/question', {
        method: 'POST',
        body: { level: st.level, mode: st.mode, review: !!st.review },
        timeout: 30000
      });
      if (seq !== st.requestSeq) return;
      st.loadingQuestion = false;
      st.question = data || null;
      st.hintShown = false;
      renderVocabQuestion();
    } catch (err) {
      if (seq !== st.requestSeq) return;
      st.loadingQuestion = false;
      var message = vocabErrText(err);
      var noDue = message.indexOf('没有到期的复习单词') !== -1;
      if (st.review && noDue) {
        st.review = false;
        st.emptyTitle = '现在没有到期的复习';
        st.emptyText = message;
        st.emptyAction = '开始练习';
        loadVocabOverview();
      } else {
        st.emptyTitle = st.review ? '复习题没有准备好' : '题目没有准备好';
        st.emptyText = message;
        st.emptyAction = '再试一次';
      }
      st.canStart = true;
      renderVocabQuestion();
    }
  }

  function enterVocab() {
    var st = state.vocab;
    loadVocabOverview();
    renderVocabPicker();
    renderVocabReview();
    if (!st.question && !st.loadingQuestion) {
      if (!st.submitting) startVocabQuestion();
      else renderVocabQuestion();
    } else {
      renderVocabQuestion();
    }
  }

  function vocabChooseLevel(levelId) {
    var st = state.vocab;
    if (!levelId || st.submitting) return;
    if (st.level === levelId && !st.review) return;
    st.level = levelId;
    st.review = false;
    st.emptyTitle = '';
    st.emptyText = '';
    st.emptyAction = '';
    st.canStart = false;
    renderVocabPicker();
    startVocabQuestion();
  }

  function vocabChooseMode(modeId) {
    var st = state.vocab;
    if (!modeId || st.submitting) return;
    if (st.mode === modeId && !st.review) return;
    st.mode = modeId;
    st.review = false;
    st.emptyTitle = '';
    st.emptyText = '';
    st.emptyAction = '';
    st.canStart = false;
    renderVocabPicker();
    startVocabQuestion();
  }

  function vocabStartReview() {
    var st = state.vocab;
    if (st.submitting) return;
    st.review = true;
    st.emptyTitle = '';
    st.emptyText = '';
    st.emptyAction = '';
    st.canStart = false;
    startVocabQuestion();
  }

  function vocabExitReview() {
    var st = state.vocab;
    if (st.submitting) return;
    st.review = false;
    startVocabQuestion();
  }

  async function submitVocabAnswer(value) {
    var st = state.vocab;
    var q = st.question;
    if (!q || st.submitting || st.result) return;
    var answer = '';
    if (q.input_type === 'choice') {
      if (!value) return;
      answer = String(value);
      st.selected = answer;
    } else if (q.input_type === 'text') {
      answer = String(st.draftText || '').trim();
    } else {
      answer = String(st.draftSentence || '').trim();
    }
    if (!answer) {
      toast(q.input_type === 'sentence' ? '请先写一个英文句子。' : '请先输入答案。', 'error');
      return;
    }
    st.submitting = true;
    renderVocabQuestion();
    try {
      var result = await api('/api/vocab/answer', {
        method: 'POST',
        body: { question_id: q.question_id, answer: answer },
        timeout: 30000
      });
      if (st.question !== q) return;
      st.submitting = false;
      st.result = result || null;
      renderVocabQuestion();
      loadVocabOverview();
    } catch (err) {
      if (st.question !== q) return;
      st.submitting = false;
      st.selected = '';
      renderVocabQuestion();
      toast(vocabErrText(err), 'error');
    }
  }

  function bindVocabEvents() {
    var levelsEl = byId('vocab-levels');
    if (levelsEl) {
      levelsEl.addEventListener('click', function (event) {
        var target = event.target && event.target.closest ? event.target.closest('[data-vocab-level]') : null;
        if (target) vocabChooseLevel(target.getAttribute('data-vocab-level'));
      });
    }
    var modesEl = byId('vocab-modes');
    if (modesEl) {
      modesEl.addEventListener('click', function (event) {
        var target = event.target && event.target.closest ? event.target.closest('[data-vocab-mode]') : null;
        if (target) vocabChooseMode(target.getAttribute('data-vocab-mode'));
      });
    }
    var choicesEl = byId('vocab-choices');
    if (choicesEl) {
      choicesEl.addEventListener('click', function (event) {
        var target = event.target && event.target.closest ? event.target.closest('[data-vocab-option]') : null;
        if (!target || target.disabled) return;
        submitVocabAnswer(target.getAttribute('data-vocab-option'));
      });
    }
    var textInput = byId('vocab-answer-input');
    if (textInput) {
      textInput.addEventListener('input', function () {
        state.vocab.draftText = textInput.value;
      });
    }
    var sentenceInput = byId('vocab-sentence-input');
    if (sentenceInput) {
      sentenceInput.addEventListener('input', function () {
        state.vocab.draftSentence = sentenceInput.value;
      });
      sentenceInput.addEventListener('keydown', function (event) {
        if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
          event.preventDefault();
          submitVocabAnswer('');
        }
      });
    }
    var form = byId('vocab-answer-form');
    if (form) {
      form.addEventListener('submit', function (event) {
        event.preventDefault();
        var st = state.vocab;
        if (!st.question || st.submitting || st.result || st.question.input_type === 'choice') return;
        submitVocabAnswer('');
      });
    }
    var hintBtn = byId('vocab-hint-btn');
    if (hintBtn) {
      hintBtn.addEventListener('click', function () {
        state.vocab.hintShown = !state.vocab.hintShown;
        renderVocabHint();
      });
    }
    var nextBtn = byId('vocab-next');
    if (nextBtn) nextBtn.addEventListener('click', function () { startVocabQuestion(); });
    var emptyBtn = byId('vocab-empty-btn');
    if (emptyBtn) emptyBtn.addEventListener('click', function () { startVocabQuestion(); });
    var reviewStart = byId('vocab-review-start');
    if (reviewStart) reviewStart.addEventListener('click', vocabStartReview);
    var exitBtn = byId('vocab-exit-review');
    if (exitBtn) exitBtn.addEventListener('click', vocabExitReview);
  }

  async function init() {
    try {
      var results = await Promise.all([
        api('/api/meta'),
        api('/api/settings'),
        api('/api/stats'),
        api('/api/documents'),
        api('/api/folders')
      ]);
      state.meta = results[0] || {};
      state.settings = results[1] || {};
      state.stats = results[2] || {};
      state.documents = results[3] && Array.isArray(results[3].documents) ? results[3].documents : [];
      state.folders = results[4] && Array.isArray(results[4].folders) ? results[4].folders : [];
      state.readerFont = loadReaderFont();
      state.readerLayout = loadReaderLayout();
      applyTheme(loadTheme());
      applyMeta();
      bindNavigation();
      bindLibraryEvents();
      bindReaderEvents();
      bindInkEvents();
      bindMindmapEvents();
      bindQuestionEvents();
      bindDialogueEvents();
      bindNotesEvents();
      bindVocabEvents();
      bindSyncEvents();
      bindUpdateEvents();
      bindSettingsEvents();
      bindGlobalEvents();
      applyReaderFont();
      updateAIStatus();
      renderStats();
      showView('library', { scroll: false });
      var boot = byId('boot-screen');
      if (boot) boot.classList.add('hide');
      window.setTimeout(function () {
        checkForUpdate(false, true);
      }, 800);
    } catch (err) {
      console.error('知页启动失败', err);
      var bootInner = document.querySelector('.boot-inner');
      if (bootInner) bootInner.classList.add('is-error');
      var bootText = byId('boot-text');
      if (bootText) {
        bootText.textContent = '启动失败：' + (err && err.message ? err.message : '未知错误') + '。请确认程序仍在运行后刷新页面。';
      }
    }
  }

  init();
})();
