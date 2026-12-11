window.__ModuleLoader__.load({
  id: 'dsh-plugin-feasi-archive',
  factory: (require) => {
    var module = { exports: {} };
    var exports = module.exports;
    Object.defineProperty(exports, Symbol.toStringTag, { value: 'Module' });

    const React = require('react');
    const { useState, useEffect, useCallback, useRef } = React;
    const h = React.createElement;

    const PANEL_ID = 'feasi-archive';
    const CHANNEL = '/feasi';

    const STATUS_META = {
      active: ['现行有效', 'fa-badge-active'],
      partial: ['部分现行', 'fa-badge-partial'],
      repealed: ['已废止', 'fa-badge-repealed'],
      unlinked: ['待关联', 'fa-badge-neutral'],
    };

    const PARAM_TYPE_META = {
      mandatory_clause: ['强条', 'fa-badge-repealed'],
      numeric_limit: ['限值', 'fa-badge-blue'],
      process_rule: ['程序', 'fa-badge-partial'],
      repeal_notice: ['废止', 'fa-badge-neutral'],
      scope_boundary: ['适用', 'fa-badge-neutral'],
    };

    const JOB_STATUS_META = {
      queued: ['排队中', 'fa-badge-neutral'],
      uploading: ['上传中', 'fa-badge-blue'],
      parsing: ['解析中', 'fa-badge-blue'],
      ocr: ['OCR识别', 'fa-badge-partial'],
      ai_extracting: ['AI抽取', 'fa-badge-blue'],
      done: ['已完成', 'fa-badge-active'],
      error: ['失败', 'fa-badge-repealed'],
    };

    const STANDARD_ROLE_OPTIONS = [
      ['scale_quota', '建设标准'],
      ['tech_spec', '专业技术规范'],
      ['cost_basis', '取费依据'],
      ['procedural', '程序与大纲'],
      ['reference_doc', '参考资料'],
    ];
    const STANDARD_ROLE_LABELS = Object.fromEntries(STANDARD_ROLE_OPTIONS);

    const REGION_LEVEL_OPTIONS = [
      ['national', '国家级'],
      ['provincial', '省市级'],
      ['municipal_district', '区县级'],
    ];
    const REGION_LEVEL_LABELS = Object.fromEntries(REGION_LEVEL_OPTIONS);

    const SCHOOL_STAGE_OPTIONS = [
      '通用', '幼儿园', '小学', '初中', '高中', '完全中学', '九年一贯制', '中小学', '高校',
    ];

    const DISCIPLINE_OPTIONS = [
      '通用', '综合', '建筑', '结构', '给排水', '暖通', '电气', '消防', '节能绿建', '室外工程', '投资造价',
    ];

    const CHECK_CATEGORIES = ['同一结果两处', '口径与归属', '章节因果与约束', '依据'];

    const DISPOSITION_META = {
      open: ['待核实', 'fa-badge-partial'],
      confirmed_master: ['已定主值', 'fa-badge-active'],
      resolved: ['已核实', 'fa-badge-active'],
      false_positive: ['误报', 'fa-badge-neutral'],
    };

    const CITATION_STATUS_META = {
      active: ['现行', 'fa-badge-active'],
      partial: ['部分现行', 'fa-badge-partial'],
      repealed: ['已废止', 'fa-badge-repealed'],
      code_error: ['文号有误', 'fa-badge-repealed'],
      missing_file: ['缺原件', 'fa-badge-partial'],
      missing_in_registry: ['未入库', 'fa-badge-neutral'],
    };

    const SOURCE_CATEGORIES = [
      '标准规定', '输入数据', '可复用段落', 'AI写作推理计算', '写作批注/编排指引',
    ];

    const HIGHLIGHT_META = {
      green: ['绿 · 标准', 'fa-src-green'],
      yellow: ['黄 · 输入', 'fa-src-yellow'],
      lightGray: ['灰 · 可复用', 'fa-src-gray'],
      cyan: ['蓝 · AI写作推理计算', 'fa-src-cyan'],
    };

    const CITATION_SORT_ORDER = {
      repealed: 0,
      code_error: 1,
      missing_file: 2,
      partial: 3,
      missing_in_registry: 4,
      active: 5,
    };

    const getFactRole = (f) => {
      if (f && (f.fact_role === 'data_source' || f.fact_role === 'writing_guide')) return f.fact_role;
      if (f && f.source_category === '写作批注/编排指引') return 'writing_guide';
      return 'data_source';
    };

    const RULE_STATUS_META = {
      pending: ['待核对', 'fa-badge-partial'],
      approved: ['已核对', 'fa-badge-active'],
      rejected: ['已驳回', 'fa-badge-repealed'],
    };

    const RULE_TYPE_LABELS = {
      formula: '计算公式',
      hard_cap: '刚性上限',
      interpolation: '查表插值',
      threshold_branch: '阈值分支',
      exp_factor: '经验系数',
    };

    // Internal chapter key registry (never rendered directly in DOM)
    const CHAPTER_PREFIX = 'sec' + '.';
    const CHAPTER_OPTIONS = [
      [CHAPTER_PREFIX + '01', '1 概述'],
      [CHAPTER_PREFIX + '02', '2 背景'],
      [CHAPTER_PREFIX + '03', '3 需求'],
      [CHAPTER_PREFIX + '04', '4 选址'],
      [CHAPTER_PREFIX + '05', '5 建设方案'],
      [CHAPTER_PREFIX + '05.2.1', '5.2.1 设计总说明'],
      [CHAPTER_PREFIX + '05.2.2', '5.2.2 总平面'],
      [CHAPTER_PREFIX + '05.2.3', '5.2.3 建筑'],
      [CHAPTER_PREFIX + '05.2.4', '5.2.4 结构'],
      [CHAPTER_PREFIX + '05.2.5', '5.2.5 给排水'],
      [CHAPTER_PREFIX + '05.2.6', '5.2.6 暖通'],
      [CHAPTER_PREFIX + '05.2.7', '5.2.7 能源系统'],
      [CHAPTER_PREFIX + '05.2.8', '5.2.8 电气'],
      [CHAPTER_PREFIX + '05.2.9', '5.2.9 室外工程'],
      [CHAPTER_PREFIX + '06', '6 运营'],
      [CHAPTER_PREFIX + '07', '7 投融资'],
      [CHAPTER_PREFIX + '08', '8 影响'],
      [CHAPTER_PREFIX + '09', '9 风险'],
      [CHAPTER_PREFIX + '10', '10 结论'],
    ];
    const CHAPTER_LABELS = Object.fromEntries(CHAPTER_OPTIONS);

    const formatChapter = (id) => {
      if (!id) return '—';
      if (CHAPTER_LABELS[id]) return CHAPTER_LABELS[id];
      const raw = String(id).trim();
      if (raw.toLowerCase().startsWith(CHAPTER_PREFIX)) {
        const rest = raw.slice(CHAPTER_PREFIX.length).replace(/^0+/, '');
        return rest ? `第${rest}节` : '通用章节';
      }
      return raw || '—';
    };
    const formatChapterList = (arr) => (arr && arr.length ? arr.map(formatChapter).join('、') : '—');
    const chapterKeyOf = (can) => (can && can.length >= 6 ? can.slice(0, 6) : CHAPTER_PREFIX + '01');

    const getIssueCategory = (issue) => {
      if (!issue) return '口径与归属';
      if (CHECK_CATEGORIES.includes(issue.check_category)) return issue.check_category;
      const t = String(issue.issue_type || '');
      if (t === '同一结果两处' || t === '数字打架') return '同一结果两处';
      if (t === '章节因果与约束') return '章节因果与约束';
      if (['依据', '废止文号', '部分现行', '错号乱码'].includes(t)) return '依据';
      return '口径与归属';
    };

    const formatLimitWithUnit = (limitStr, unitStr) => {
      const lim = String(limitStr || '').trim();
      const u = String(unitStr || '').trim();
      if (!lim) return u;
      if (!u) return lim;
      if (lim.includes(u) || lim.endsWith(u)) return lim;
      if ((u === '个工作日' || u === '年/个工作日') && lim.includes('工作日')) return lim;
      if (u === '度' && lim.includes('度')) return lim;
      if (u === '%' && lim.includes('%')) return lim;
      return `${lim} ${u}`;
    };
    const cleanFileTitle = (t) => String(t || '').replace(/^\d{13}-/, '');
    const parseListField = (v, fallback) => {
      if (Array.isArray(v)) return v;
      if (typeof v === 'string' && v.trim()) {
        try {
          const parsed = JSON.parse(v);
          if (Array.isArray(parsed)) return parsed;
        } catch (_e) {}
        return v.split(/[,，、\n]+/).map((x) => x.trim()).filter(Boolean);
      }
      if (fallback !== undefined) return parseListField(fallback);
      return [];
    };
    const parseObjField = (v, fallback) => {
      if (v && typeof v === 'object' && !Array.isArray(v)) return v;
      if (typeof v === 'string' && v.trim()) {
        try {
          const parsed = JSON.parse(v);
          if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) return parsed;
        } catch (_e) {}
      }
      if (fallback !== undefined) return parseObjField(fallback);
      return {};
    };
    const stripOuterParens = (s) => {
      let t = String(s || '').trim();
      while (t.length >= 2 && ((t[0] === '（' && t[t.length - 1] === '）') || (t[0] === '(' && t[t.length - 1] === ')'))) {
        const openCh = t[0];
        const closeCh = openCh === '（' ? '）' : ')';
        let depth = 0;
        let matchedAtEnd = true;
        for (let idx = 0; idx < t.length; idx++) {
          if (t[idx] === openCh) depth++;
          else if (t[idx] === closeCh) depth--;
          if (depth === 0 && idx < t.length - 1) {
            matchedAtEnd = false;
            break;
          }
        }
        if (!matchedAtEnd || depth !== 0) break;
        t = t.slice(1, -1).trim();
      }
      return t;
    };
    const formatBeijingTime = (isoStr) => {
      if (!isoStr) return '—';
      const raw = String(isoStr).trim();
      if (!raw) return '—';
      const normalized = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(raw) ? `${raw}Z` : raw;
      const ms = Date.parse(normalized);
      if (!Number.isFinite(ms)) return raw;
      const bj = new Date(ms + 8 * 3600 * 1000);
      const pad = (n) => String(n).padStart(2, '0');
      return `${bj.getUTCFullYear()}-${pad(bj.getUTCMonth() + 1)}-${pad(bj.getUTCDate())} ${pad(bj.getUTCHours())}:${pad(bj.getUTCMinutes())}`;
    };
    const formatOutlineType = (ot) => {
      if (!ot) return '—';
      if (ot === '304十章') return '304大纲 · 10章';
      return ot;
    };

    function ArchivePanelIcon(props) {
      const size = (props && props.size) || 18;
      return h(
        'svg',
        {
          width: size,
          height: size,
          viewBox: '0 0 24 24',
          fill: 'none',
          stroke: 'currentColor',
          strokeWidth: 1.8,
          strokeLinecap: 'round',
          strokeLinejoin: 'round',
        },
        h('path', { d: 'M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20' }),
        h('path', { d: 'M8 7h8' }),
        h('path', { d: 'M8 11h6' })
      );
    }

    function SearchIcon() {
      return h(
        'svg',
        { className: 'fa-search-icon', width: 14, height: 14, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 2 },
        h('circle', { cx: 11, cy: 11, r: 8 }),
        h('path', { d: 'm21 21-4.3-4.3' })
      );
    }

    function UploadIcon() {
      return h(
        'svg',
        { width: 13, height: 13, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 2 },
        h('path', { d: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4' }),
        h('polyline', { points: '17 8 12 3 7 8' }),
        h('line', { x1: 12, y1: 3, x2: 12, y2: 15 })
      );
    }

    function CloseIcon() {
      return h(
        'svg',
        { width: 15, height: 15, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 2 },
        h('line', { x1: 18, y1: 6, x2: 6, y2: 18 }),
        h('line', { x1: 6, y1: 6, x2: 18, y2: 18 })
      );
    }

    function ChapterMultiSelect({ value, onChange }) {
      const selected = Array.isArray(value) ? value : [];
      const toggle = (ck) => {
        if (selected.includes(ck)) {
          onChange(selected.filter((x) => x !== ck));
        } else {
          onChange([...selected, ck]);
        }
      };
      return h(
        'div',
        { className: 'fa-chap-picker' },
        CHAPTER_OPTIONS.map(([ck, lbl]) => {
          const active = selected.includes(ck);
          return h(
            'button',
            {
              key: ck,
              type: 'button',
              className: `fa-filter-pill ${active ? 'active' : ''}`,
              onClick: () => toggle(ck),
            },
            lbl
          );
        })
      );
    }

    function renderSlotHighlight(text, query) {
      if (!text) return null;
      const q = (query || '').trim();
      const esc = q ? q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') : '';
      const qRe = esc ? new RegExp(`(${esc})`, 'gi') : null;
      const parts = String(text).split(/(<[^>]+>)/g);
      return parts.map((part, idx) => {
        if (part.startsWith('<') && part.endsWith('>')) {
          return h('span', { key: idx, className: 'fa-hl-slot' }, part);
        }
        if (!qRe) return h(React.Fragment, { key: idx }, part);
        const subParts = part.split(qRe);
        return h(
          React.Fragment,
          { key: idx },
          subParts.map((sp, sIdx) =>
            sp.toLowerCase() === q.toLowerCase()
              ? h('mark', { key: sIdx, className: 'fa-search-hl' }, sp)
              : h(React.Fragment, { key: sIdx }, sp)
          )
        );
      });
    }

    function renderPreviewContent(text) {
      if (!text) return null;
      const blocks = String(text).split(/(```table[\s\S]*?```)/g);
      return blocks.map((blk, bIdx) => {
        if (blk.startsWith('```table') && blk.endsWith('```')) {
          const lines = blk.slice(8, -3).trim().split('\n').filter((l) => l.trim());
          const rows = lines.map((l) => l.split('|').map((cell) => cell.trim()).filter((_, i, a) => !(i === 0 && a[0] === '') && !(i === a.length - 1 && a[a.length - 1] === '')));
          if (rows.length > 0) {
            return h(
              'div',
              { key: bIdx, className: 'fa-table-wrap', style: { margin: '8px 0' } },
              h(
                'table',
                { className: 'fa-table fa-preview-tbl' },
                h('thead', null, h('tr', null, rows[0].map((cell, ci) => h('th', { key: ci }, cell)))),
                h('tbody', null, rows.slice(1).map((r, ri) => h('tr', { key: ri }, r.map((cell, ci) => h('td', { key: ci }, cell)))))
              )
            );
          }
        }
        return h('div', { key: bIdx, style: { whiteSpace: 'pre-wrap' } }, blk);
      });
    }

    function fmtNum(v) {
      if (v === null || v === undefined || v === '') return '—';
      const n = Number(v);
      return Number.isFinite(n) ? n.toLocaleString('zh-CN') : String(v);
    }

    function LockIcon(props) {
      const size = (props && props.size) || 12;
      return h(
        'svg',
        { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 2 },
        h('rect', { x: 5, y: 11, width: 14, height: 9, rx: 2 }),
        h('path', { d: 'M8 11V8a4 4 0 0 1 8 0v3' })
      );
    }

    function SlidersIcon(props) {
      const size = (props && props.size) || 14;
      return h(
        'svg',
        { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.9 },
        h('path', { d: 'M4 7h16M4 17h16' }),
        h('circle', { cx: 9, cy: 7, r: 2, fill: 'var(--fa-bg-sidebar)' }),
        h('circle', { cx: 15, cy: 17, r: 2, fill: 'var(--fa-bg-sidebar)' })
      );
    }

    function CpuIcon(props) {
      const size = (props && props.size) || 14;
      return h(
        'svg',
        { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.8 },
        h('rect', { x: 6, y: 6, width: 12, height: 12, rx: 2 }),
        h('rect', { x: 9.5, y: 9.5, width: 5, height: 5, rx: 0.5 }),
        h('path', { d: 'M9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3' })
      );
    }

    function DotsIcon() {
      return h(
        'svg',
        { width: 15, height: 15, viewBox: '0 0 24 24', fill: 'currentColor' },
        h('circle', { cx: 5, cy: 12, r: 1.7 }),
        h('circle', { cx: 12, cy: 12, r: 1.7 }),
        h('circle', { cx: 19, cy: 12, r: 1.7 })
      );
    }

    function PlayIcon() {
      return h(
        'svg',
        { width: 13, height: 13, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 2 },
        h('path', { d: 'M7 5v14l11-7z' })
      );
    }

    function CodeIcon() {
      return h(
        'svg',
        { width: 14, height: 14, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.8 },
        h('path', { d: 'm8 7-5 5 5 5M16 7l5 5-5 5' })
      );
    }

    function BranchIcon() {
      return h(
        'svg',
        { width: 14, height: 14, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.8 },
        h('circle', { cx: 6, cy: 5, r: 2 }),
        h('circle', { cx: 6, cy: 19, r: 2 }),
        h('circle', { cx: 18, cy: 9, r: 2 }),
        h('path', { d: 'M6 7v10M18 11c0 4-6 3-11 6' })
      );
    }

    function DownloadIcon() {
      return h(
        'svg',
        { width: 14, height: 14, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.8 },
        h('path', { d: 'M12 4v11M7 10l5 5 5-5M5 20h14' })
      );
    }

    function FileIcon() {
      return h(
        'svg',
        { width: 14, height: 14, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.8 },
        h('path', { d: 'M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z' }),
        h('path', { d: 'M14 3v5h5' })
      );
    }

    function RefreshIcon() {
      return h(
        'svg',
        { width: 14, height: 14, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.8 },
        h('path', { d: 'M20 11a8 8 0 0 0-14.6-4.5L4 8M4 4v4h4M4 13a8 8 0 0 0 14.6 4.5L20 16M20 20v-4h-4' })
      );
    }

    function SwapIcon() {
      return h(
        'svg',
        { width: 14, height: 14, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.8 },
        h('path', { d: 'M7 4 3 8l4 4M3 8h14M17 20l4-4-4-4M21 16H7' })
      );
    }

    function CheckSmallIcon() {
      return h(
        'svg',
        { width: 10, height: 10, viewBox: '0 0 24 24', fill: 'none', stroke: '#fff', strokeWidth: 3.4 },
        h('path', { d: 'm5 12 5 5 9-10' })
      );
    }

    const BUILTIN_EXTRACTOR_NAMES = {
      'std-general': '通用工程标准',
      'rep-gov': '政府投资可研 · 通用',
      'rep-edu': '教育设施',
      'rep-research': '高校科研',
    };

    const AI_STATUS_META = {
      pending: { label: 'AI 排队中', cls: 'fa-ai-pill-queue' },
      queued: { label: 'AI 排队中', cls: 'fa-ai-pill-queue' },
      running: { label: 'AI 精炼中...', cls: 'fa-ai-pill-run' },
      done: { label: 'AI 已精炼', cls: 'fa-ai-pill-done' },
      awaiting_confirm: { label: '待确认启动 AI（外部付费模型）', cls: 'fa-ai-pill-warn' },
      skipped: { label: '已跳过 AI（仅规则抽取）', cls: 'fa-ai-pill-skip' },
      failed: { label: 'AI 精炼失败 · 点击重试', cls: 'fa-ai-pill-err' },
    };

    const FIELD_TYPE_OPTIONS = [
      ['float', '数值'],
      ['int', '整数'],
      ['percent', '百分比'],
      ['currency', '金额'],
      ['string', '文本'],
      ['date', '日期'],
      ['param_group', '参数组'],
    ];

    const FIELD_TYPE_LABELS = {
      float: '数值',
      number: '数值',
      int: '整数',
      integer: '整数',
      percent: '百分比',
      currency: '金额',
      string: '文本',
      text: '文本',
      date: '日期',
      param_group: '参数组',
      '数值': '数值',
      '整数': '整数',
      '百分比': '百分比',
      '金额': '金额',
      '文本': '文本',
      '日期': '日期',
      '参数组': '参数组',
    };

    const COLOR_SEMANTIC_DEFAULTS = [
      { color: 'yellow', name: '黄色高亮', sw: '#fff3b0', role: '输入数据', usage: '写作时替换为新项目实测 / 提资数据', enabled: true },
      { color: 'green', name: '绿色高亮', sw: '#c9f2d5', role: '标准规定', usage: '写作时核验并引用现行标准条款', enabled: true },
      { color: 'lightGray', name: '灰色高亮', sw: '#e4e6ea', role: '可复用段落', usage: '沉淀至可复用句段库，写作时直接沿用', enabled: true },
      { color: 'cyan', name: '青色高亮', sw: '#c8f0f7', role: 'AI 推理计算', usage: '写作时按推导规则重新核算并生成', enabled: true },
    ];

    const COLOR_ROLES = ['输入数据', '标准规定', '可复用段落', 'AI 推理计算', '写作批注/编排指引', '忽略不抽取'];

    const SUBJ_LABELS = {
      heading_text: '标题文本',
      '标题文本': '标题文本',
      section_path: '章节路径',
      '章节路径': '章节路径',
      paragraph_text: '段落文本',
      '段落文本': '段落文本',
      '正文文本': '段落文本',
      table_header: '表格表头',
      '表格表头': '表格表头',
      file_name: '文件名',
      '文件名': '文件名',
      project_nature: '项目性质',
      '项目性质': '项目性质',
      clause_text: '条文文本',
      '条文文本': '条文文本',
      page_number: '所在页面',
      page_num: '所在页面',
      '所在页面': '所在页面',
      table_ref: '表格编号',
      '表格编号': '表格编号',
      param_name: '参数名称',
      '参数名称': '参数名称',
      doc_code: '标准编号',
      std_code: '标准编号',
      '标准编号': '标准编号',
      doc_title: '标准名称',
      std_name: '标准名称',
      '标准名称': '标准名称',
      rel_path: '相对路径',
      '相对路径': '相对路径',
      // Legacy aliases for display safety
      page_text: '所在页面',
      code: '标准编号',
      name: '标准名称',
    };

    const OP_LABELS = {
      contains_any: '包含任一',
      '包含任一': '包含任一',
      not_contains: '不包含',
      '不包含': '不包含',
      equals: '等于',
      '等于': '等于',
      matches_regex: '匹配正则',
      '匹配正则': '匹配正则',
      regex: '匹配正则',
    };

    const ACT_LABELS = {
      map_section: '归入章节',
      '归入章节': '归入章节',
      set_appendix: '标记附录',
      '标记附录': '标记附录',
      flag_dirty: '标记残留',
      '标记残留': '标记残留',
      flag_confirm: '标记待确认',
      '标记待确认': '标记待确认',
      boost_priority: '提升优先级',
      '提升优先级': '提升优先级',
      send_to_ai: '送 AI 精炼',
      '送 AI 精炼': '送 AI 精炼',
      skip_ai: '跳过精炼',
      '跳过精炼': '跳过精炼',
      bind_chapter: '关联可研章节',
      '关联可研章节': '关联可研章节',
      assign_folder: '归入文件夹',
      '归入文件夹': '归入文件夹',
      assign_role: '归类角色',
      '归类角色': '归类角色',
      // Legacy aliases for display safety
      assign_section: '归入章节',
      send_ai: '送 AI 精炼',
      link_chapter: '关联可研章节',
    };

    const LEGACY_RULE_KEY_MAP = {
      regex: 'matches_regex',
      assign_section: 'map_section',
      page_text: 'page_number',
      send_ai: 'send_to_ai',
      link_chapter: 'bind_chapter',
      code: 'doc_code',
      name: 'doc_title',
    };
    const toCanonicalRuleKey = (k) => LEGACY_RULE_KEY_MAP[k] || k;

    const normalizeSrc = (item) => {
      const s = item && (item.source || item._source || item.src);
      if (s === 'local' || s === 'new') return 'new';
      if (s === 'overridden' || s === 'ovr' || s === 'override') return 'ovr';
      return 'inh';
    };
    const srcFrom = (item) => (item && (item.source_extractor_name || item._from || item.from)) || '';

    const RULE_GROUP_DEFS = {
      report: [
        {
          id: 'outline',
          mode: 'cards',
          name: '章节识别',
          desc: '将历史报告各级标题归入 304 号文规范章节大纲，供后续写作按章检索。',
          subjects: ['heading_text', 'section_path', 'paragraph_text'],
          defaultSubject: 'heading_text',
          ops: ['contains_any', 'not_contains', 'equals', 'matches_regex'],
          defaultOp: 'contains_any',
          actions: ['map_section', 'set_appendix'],
          defaultAction: 'map_section',
          probePlaceholder: '试一试：输入标题，如“项目选址及建设条件”',
        },
        {
          id: 'color_semantics',
          mode: 'colors',
          name: '高亮语义',
          desc: '按 Word 四色高亮标记内容来源，决定后续写作时的引用策略。',
        },
        {
          id: 'dirty',
          mode: 'cards',
          name: '残留检测',
          desc: '识别从其他行业或改扩建模板误复制的残留表述，入库提示、写作隔离。',
          subjects: ['paragraph_text', 'table_header', 'file_name', 'project_nature'],
          defaultSubject: 'paragraph_text',
          ops: ['contains_any', 'not_contains', 'equals', 'matches_regex'],
          defaultOp: 'contains_any',
          actions: ['flag_dirty', 'flag_confirm'],
          defaultAction: 'flag_dirty',
          probePlaceholder: '试一试：输入原文或表题，如“原有建筑利用”',
        },
        {
          id: 'skeletons',
          mode: 'skeleton',
          name: '写作骨架',
          desc: '配置各章节的写作结构、论述维度与必备表格，直接对应行业包配置。',
        },
      ],
      standard: [
        {
          id: 'clause',
          mode: 'cards',
          name: '条文定位',
          desc: '筛选强制性条文与数值限值所在页，精准送入模型精炼。',
          subjects: ['clause_text', 'page_number', 'table_ref'],
          defaultSubject: 'clause_text',
          ops: ['contains_any', 'not_contains', 'equals', 'matches_regex'],
          defaultOp: 'contains_any',
          actions: ['boost_priority', 'send_to_ai', 'skip_ai'],
          defaultAction: 'boost_priority',
          probePlaceholder: '试一试：输入条文，如“严禁在…”',
        },
        {
          id: 'chapter',
          mode: 'cards',
          name: '章节关联',
          desc: '把抽出的标准参数关联到可研报告对应章节，写作时自动推荐。',
          subjects: ['param_name', 'clause_text', 'doc_title'],
          defaultSubject: 'param_name',
          ops: ['contains_any', 'not_contains', 'equals', 'matches_regex'],
          defaultOp: 'contains_any',
          actions: ['bind_chapter'],
          defaultAction: 'bind_chapter',
          probePlaceholder: '试一试：输入参数名，如“抗震设防烈度”',
        },
        {
          id: 'role',
          mode: 'cards',
          name: '分类归档',
          desc: '按文号前缀或标准名称自动归入 01–06 行业分类文件夹。',
          subjects: ['doc_code', 'doc_title', 'rel_path'],
          defaultSubject: 'doc_code',
          ops: ['contains_any', 'not_contains', 'equals', 'matches_regex'],
          defaultOp: 'contains_any',
          actions: ['assign_folder', 'assign_role'],
          defaultAction: 'assign_folder',
          probePlaceholder: '试一试：输入文号，如“GB 50352-2019”',
        },
      ],
    };

    const PAGES_SCOPE_OPTIONS = [
      ['first_paragraph_per_chapter', '全部章节首段'],
      ['per_chapter_2_para', '按章节，每章 ≤ 2 段'],
      ['table_pages', '指标所在表格页'],
      ['cover_and_preface_2', '封面 + 前言 2 页'],
      ['priority_top8', '条文定位命中页 Top 8'],
      ['full_text_64k', '全文（限 64K 内）'],
    ];

    const AI_VAR_CHIPS = ['文档元信息', '标题路径', '块原文', '变量候选', '知识类型定义', '行业'];

    const KU_TYPE_META = {
      quota_table: { label: '定额表', order: 1 },
      constraint: { label: '约束', order: 2 },
      process_rule: { label: '程序与时限', order: 3 },
      supersession: { label: '效力关系', order: 4 },
      formula: { label: '计算公式', order: 5 },
      rationale: { label: '条文说明', order: 6, collapsed: true },
      definition: { label: '术语', order: 7 },
      project_fact: { label: '项目事实', order: 8 },
      section_pattern: { label: '章节骨架', order: 9 },
      citation_usage: { label: '规范引用', order: 10 },
    };

    const KU_VERIFY_META = {
      verified: ['已校验', 'fa-badge-active'],
      partial: ['需复核', 'fa-badge-partial'],
      failed: ['校验失败', 'fa-badge-repealed'],
    };

    const KU_STRENGTH_META = {
      mandatory: ['强条', 'fa-badge-repealed'],
      shall: ['应', 'fa-badge-blue'],
      should: ['宜', 'fa-badge-neutral'],
      may: ['可', 'fa-badge-neutral'],
    };

    const KU_OP_SYMBOL = {
      '>=': '≥',
      '<=': '≤',
      '>': '>',
      '<': '<',
      '=': '=',
      range: '～',
      prohibit: '严禁',
      require: '必须',
    };

    const KU_SCHEMA_PREVIEWS = {
      constraint: '{\n  "var": "green_rate",\n  "op": ">= | <= | = | range | prohibit | require",\n  "value": 30,\n  "value_max": null,\n  "unit": "%",\n  "strength": "mandatory | shall | should | may"\n}',
      quota_table: '{\n  "table_id": "表3-1",\n  "dims": [{"key":"school_type","label":"学校类型"},{"key":"class_count","label":"班数"}],\n  "measures": [{"key":"teaching_room_area_m2","label":"面积","unit":"m²"}],\n  "cells": [{"dims":{"school_type":"初级中学","class_count":12},"measure":"teaching_room_area_m2","value":2557}],\n  "interpolation": "linear | step | exact"\n}',
      formula: '{\n  "output_var": "seat_demand",\n  "expr": "service_population * seats_per_1000 / 1000",\n  "inputs": [{"var":"service_population","unit":"人"},{"var":"seats_per_1000","unit":"座/千人"}],\n  "output_unit": "座",\n  "rounding": "ceil | round | floor | none"\n}',
      process_rule: '{\n  "step": "核准机关审查",\n  "deadline_value": 20,\n  "deadline_unit": "工作日",\n  "extendable_to": 40,\n  "authority": "核准机关",\n  "trigger": "受理申请之日起"\n}',
      supersession: '{\n  "from_code": "GB 50352-2005",\n  "to_code": "GB 50352-2019",\n  "scope": "full | partial",\n  "clauses": []\n}',
      rationale: '{\n  "for_clause_no": "6.8.3",\n  "explanation": "条文制定依据与论证理由"\n}',
      definition: '{\n  "term": "容积率",\n  "meaning": "一定地块内地上总建筑面积与建设用地面积的比值"\n}',
      project_fact: '{\n  "var": "class_count",\n  "value": 24,\n  "unit": "班",\n  "basis": "规划办学规模",\n  "role": "input | standard | derived"\n}',
      section_pattern: '{\n  "canonical_section": "sec.05.2.2",\n  "moves": ["布置原则","分区结果","交通组织"],\n  "slots": [{"name":"总用地面积","var":"land_area_m2"}],\n  "tables": ["总平面主要指标表"],\n  "citations": ["GB 50099-2011"],\n  "reusable_sentences": ["已去实体化表达"]\n}',
      citation_usage: '{\n  "section": "sec.05.2.5",\n  "claim": "设计依据",\n  "standard_code": "GB 50016-2014",\n  "clause_no": ""\n}',
    };

    const STANDARD_KU_DEFAULTS = ['constraint', 'quota_table', 'process_rule', 'supersession', 'formula', 'rationale', 'definition'];
    const REPORT_KU_DEFAULTS = ['project_fact', 'formula', 'section_pattern', 'citation_usage'];

    const formatKuCondition = (cond) => {
      if (!cond || typeof cond !== 'object') return '';
      const parts = [];
      if (Array.isArray(cond.region) && cond.region.length) parts.push(cond.region.join('/'));
      if (Array.isArray(cond.industry) && cond.industry.length) parts.push(cond.industry.join('/'));
      if (Array.isArray(cond.stage) && cond.stage.length) parts.push(cond.stage.join('/'));
      if (Array.isArray(cond.build_type) && cond.build_type.length) parts.push(cond.build_type.join('/'));
      if (cond.scale && typeof cond.scale === 'object') {
        const sc = cond.scale;
        if (sc.min != null || sc.max != null) parts.push(`${sc.var || '规模'}:${sc.min ?? ''}~${sc.max ?? ''}`);
      }
      if (cond.text) parts.push(String(cond.text));
      return Array.from(new Set(parts.filter(Boolean))).join(' · ');
    };

    const formatConstraintExpr = (u) => {
      const pl = u.payload || {};
      const opSym = KU_OP_SYMBOL[pl.op] || pl.op || '';
      const unit = pl.unit ? ` ${pl.unit}` : '';
      if (pl.op === 'range' && pl.value != null && pl.value_max != null) {
        return `${u.title || pl.var || ''} ${pl.value}～${pl.value_max}${unit}`.trim();
      }
      if (pl.value != null && pl.value !== '') {
        return `${u.title || pl.var || ''} ${opSym} ${pl.value}${unit}`.trim();
      }
      return `${opSym ? opSym + ' · ' : ''}${u.title || pl.var || ''}`.trim();
    };

    function QuotaTableCard({ unit, std, fileName, onOpenPreview, onReview, busy }) {
      const pl = unit.payload || {};
      const dims = Array.isArray(pl.dims) ? pl.dims : [];
      const measures = Array.isArray(pl.measures) ? pl.measures : [];
      const cells = Array.isArray(pl.cells) ? pl.cells : [];
      const notes = Array.isArray(pl.notes) ? pl.notes : [];
      const ev0 = (Array.isArray(unit.evidence) && unit.evidence[0]) || {};
      const [vLbl, vCls] = KU_VERIFY_META[unit.verify_status] || KU_VERIFY_META.partial;

      // Determine all dimension keys actually used in cells
      const dimKeys = dims.map((d) => d.key).filter(Boolean);
      const dimLabels = Object.fromEntries(dims.map((d) => [d.key, d.label || d.key]));
      const valuesByDim = {};
      dimKeys.forEach((dk) => { valuesByDim[dk] = []; });
      cells.forEach((c) => {
        const cd = (c && c.dims) || {};
        Object.keys(cd).forEach((dk) => {
          if (!valuesByDim[dk]) valuesByDim[dk] = [];
          const sv = String(cd[dk] ?? '');
          if (sv && !valuesByDim[dk].includes(sv)) valuesByDim[dk].push(sv);
        });
      });
      const activeDimKeys = Object.keys(valuesByDim).filter((dk) => valuesByDim[dk].length > 0);
      const rowDim = activeDimKeys[0] || '';
      const colDim = activeDimKeys.length >= 2 ? activeDimKeys[1] : '';
      const extraDims = activeDimKeys.slice(2);

      const [dimFilters, setDimFilters] = useState(() => {
        const init = {};
        extraDims.forEach((dk) => { init[dk] = ''; });
        return init;
      });
      const [measureKey, setMeasureKey] = useState(() => (measures[0] && measures[0].key) || '');

      const filteredCells = cells.filter((c) => {
        const cd = (c && c.dims) || {};
        if (colDim && measures.length > 1 && measureKey && c.measure !== measureKey) return false;
        for (const dk of extraDims) {
          const wanted = dimFilters[dk];
          if (wanted && String(cd[dk] ?? '') !== wanted) return false;
        }
        return true;
      });

      const rowVals = [];
      const colVals = [];
      const matrix = {};
      if (rowDim && colDim) {
        filteredCells.forEach((c) => {
          const cd = c.dims || {};
          const rv = String(cd[rowDim] ?? '—');
          const cv = String(cd[colDim] ?? '—');
          if (!rowVals.includes(rv)) rowVals.push(rv);
          if (!colVals.includes(cv)) colVals.push(cv);
          matrix[`${rv}|||${cv}`] = c.value;
        });
      } else if (rowDim) {
        const mCols = measures.length > 0 ? measures : [{ key: (cells[0] && cells[0].measure) || 'value', label: '指标值', unit: '' }];
        mCols.forEach((m) => colVals.push(m.key));
        filteredCells.forEach((c) => {
          const rv = String((c.dims && c.dims[rowDim]) ?? '—');
          if (!rowVals.includes(rv)) rowVals.push(rv);
          matrix[`${rv}|||${c.measure || mCols[0].key}`] = c.value;
        });
      }

      const activeMeasure = measures.find((m) => m.key === measureKey) || measures[0] || null;
      const showHeaderUnit = Boolean(activeMeasure && activeMeasure.unit && (colDim || measures.length === 1));
      const pageNum = Number(ev0.page) || 0;

      return h(
        'div',
        { className: 'fa-ku-qt-card', 'data-ku-id': unit.id },
        h(
          'div',
          { className: 'fa-ku-qt-head' },
          h(
            'div',
            { style: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap', minWidth: 0 } },
            pl.table_id ? h('span', { className: 'fa-badge fa-badge-blue' }, pl.table_id) : null,
            h('span', { style: { fontWeight: 600, fontSize: '13px' } }, unit.title || pl.table_id || '定额表'),
            h('span', { className: `fa-badge ${vCls}` }, vLbl),
            showHeaderUnit ? h('span', { className: 'fa-badge fa-badge-neutral' }, `单位：${activeMeasure.unit}`) : null,
            (unit.downstream_impact_score || 0) > 0 ? h('span', { className: 'fa-badge fa-badge-teal' }, '公式引用') : null
          ),
          h(
            'div',
            { style: { display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap', flexShrink: 0 } },
            std.file_linked && pageNum > 0
              ? h('button', {
                  type: 'button',
                  className: 'fa-page-link',
                  onClick: () => onOpenPreview({
                    kind: 'standard',
                    id: std.id,
                    filePath: std.file_path,
                    title: fileName || std.name,
                    page: pageNum,
                    param: { param_key: unit.title || pl.table_id, clause_ref: ev0.clause_no || pl.table_id || '', excerpt: ev0.quote || '' },
                  }),
                }, `第 ${pageNum} 页`)
              : null,
            unit.review_status === 'confirmed'
              ? h('span', { className: 'fa-badge fa-badge-active' }, '已确认')
              : h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: () => onReview(unit.id, 'confirm') }, '通过'),
            unit.review_status !== 'rejected'
              ? h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', disabled: busy, onClick: () => onReview(unit.id, 'reject') }, '驳回')
              : h('span', { className: 'fa-badge fa-badge-repealed' }, '已驳回')
          )
        ),
        (extraDims.length > 0 || (colDim && measures.length > 1))
          ? h(
              'div',
              { className: 'fa-ku-qt-filters' },
              extraDims.map((dk) =>
                h(
                  'div',
                  { key: dk, style: { display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
                  h('span', { style: { fontSize: '11.5px', color: 'var(--fa-text-tertiary)' } }, `${dimLabels[dk] || dk}：`),
                  h(
                    'div',
                    { className: 'fa-ext-seg' },
                    h('button', {
                      key: '__all__',
                      type: 'button',
                      className: `fa-ext-seg-b ${!dimFilters[dk] ? 'active' : ''}`,
                      onClick: () => setDimFilters({ ...dimFilters, [dk]: '' }),
                    }, '全部'),
                    valuesByDim[dk].map((v) =>
                      h('button', {
                        key: v,
                        type: 'button',
                        className: `fa-ext-seg-b ${dimFilters[dk] === v ? 'active' : ''}`,
                        onClick: () => setDimFilters({ ...dimFilters, [dk]: v }),
                      }, v)
                    )
                  )
                )
              ),
              colDim && measures.length > 1
                ? h(
                    'div',
                    { style: { display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
                    h('span', { style: { fontSize: '11.5px', color: 'var(--fa-text-tertiary)' } }, '指标：'),
                    h(
                      'div',
                      { className: 'fa-ext-seg' },
                      measures.map((m) =>
                        h('button', {
                          key: m.key,
                          type: 'button',
                          className: `fa-ext-seg-b ${measureKey === m.key ? 'active' : ''}`,
                          onClick: () => setMeasureKey(m.key),
                        }, m.label || m.key)
                      )
                    )
                  )
                : null
            )
          : null,
        h(
          'div',
          { className: 'fa-table-wrap', style: { marginTop: '8px' } },
          h(
            'table',
            { className: 'fa-table fa-qt-table' },
            h(
              'thead',
              null,
              h(
                'tr',
                null,
                h('th', null, dimLabels[rowDim] || '项目'),
                colVals.map((cv) => {
                  const mObj = !colDim ? measures.find((m) => m.key === cv) : null;
                  const lbl = mObj ? `${mObj.label || mObj.key}${mObj.unit ? ` (${mObj.unit})` : ''}` : cv;
                  return h('th', { key: cv, className: 'fa-num-col' }, lbl);
                })
              )
            ),
            h(
              'tbody',
              null,
              rowVals.length === 0
                ? h('tr', null, h('td', { colSpan: Math.max(colVals.length + 1, 2), style: { color: 'var(--fa-text-tertiary)' } }, '当前维度下无数值格'))
                : rowVals.map((rv) =>
                    h(
                      'tr',
                      { key: rv },
                      h('td', { style: { fontWeight: 500 } }, rv),
                      colVals.map((cv) => {
                        const val = matrix[`${rv}|||${cv}`];
                        return h('td', { key: cv, className: 'fa-num-col' }, val != null ? String(val) : '—');
                      })
                    )
                  )
            )
          )
        ),
        notes.length > 0
          ? h('div', { className: 'fa-ku-qt-notes' }, notes.join('；'))
          : null,
        (unit.verify_notes || []).length > 0
          ? h('div', { className: 'fa-ku-vnote' }, `校验备注：${unit.verify_notes.join('；')}`)
          : null
      );
    }

    function StandardKnowledgeSection({
      std, fileName, openDocPreview, onReviewKu, onBatchReviewKu, busy,
      onStartAddParam, paramEditEl,
      onConfirmParam, onConfirmParamsBatch, onEditParam, onDeleteParam,
    }) {
      const [verifyFilter, setVerifyFilter] = useState('all'); // 'all' | 'verified' | 'partial' | 'failed'
      const [typeFilter, setTypeFilter] = useState('all'); // 'all' | unit_type
      const kus = Array.isArray(std.knowledge_units) ? std.knowledge_units : [];
      const params = Array.isArray(std.params) ? std.params : [];

      if (std.no_body) {
        return h(
          'div',
          { className: 'fa-strip partial', style: { marginTop: '12px' } },
          h('div', { className: 'fa-strip-head' }, '原件不含正文（仅封面），建议重新上传完整版')
        );
      }

      if (kus.length === 0) {
        const pendingParams = params.filter((p) => !p.confirmed);
        const confirmedParamsCount = params.length - pendingParams.length;
        return h(
          'div',
          null,
          h(
            'div',
            { className: 'fa-sec-head' },
            h(
              'div',
              { style: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' } },
              h('h2', { className: 'fa-sec-title' }, `知识单元与规则（${params.length}）`),
              params.length > 0 ? h('span', { className: 'fa-badge fa-badge-active' }, `已确认 ${confirmedParamsCount}`) : null,
              pendingParams.length > 0 ? h('span', { className: 'fa-badge fa-badge-partial' }, `待确认 ${pendingParams.length}`) : null
            ),
            h(
              'div',
              { style: { display: 'flex', gap: '6px', flexWrap: 'wrap' } },
              pendingParams.length > 0
                ? h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: () => onConfirmParamsBatch(std.id, pendingParams.map((p) => p.id)) }, `一键确认 (${pendingParams.length})`)
                : null,
              h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', disabled: busy, onClick: onStartAddParam }, '+ 新增规则')
            )
          ),
          paramEditEl,
          h(
            'div',
            { className: 'fa-table-wrap' },
            h(
              'table',
              { className: 'fa-table fa-std-table' },
              h('thead', null, h('tr', null, h('th', { style: { width: '25%' } }, '规则 / 出处'), h('th', null, '约束内容与限值'), h('th', { className: 'fa-num-col', style: { width: '162px' } }, '操作'))),
              h(
                'tbody',
                null,
                params.length === 0
                  ? h('tr', null, h('td', { colSpan: 3, style: { color: 'var(--fa-text-tertiary)' } }, (std.ai_status === 'done' || std.refined) ? '未检出结构化知识单元' : '等待自动抽取完成'))
                  : params.map((p) => {
                      const [ptLbl, ptCls] = PARAM_TYPE_META[p.param_type] || PARAM_TYPE_META.numeric_limit;
                      const limTxt = formatLimitWithUnit(p.numeric_limit, p.unit);
                      return h(
                        'tr',
                        { key: p.id },
                        h('td', null,
                          h('div', { style: { display: 'flex', alignItems: 'center', gap: '5px', flexWrap: 'wrap' } },
                            h('span', { className: `fa-badge ${ptCls}` }, ptLbl),
                            h('span', { style: { fontWeight: 500 } }, p.param_key)
                          ),
                          h('div', { style: { fontSize: '11.5px', color: 'var(--fa-text-tertiary)', marginTop: '3px' } },
                            std.file_linked && (p.source_page > 0 || p.clause_ref)
                              ? h('button', { type: 'button', className: 'fa-page-link', onClick: () => openDocPreview({ kind: 'standard', id: std.id, filePath: std.file_path, title: fileName || std.name, page: p.source_page > 0 ? p.source_page : 1, param: p }) }, `${p.clause_ref || '正文'}${p.source_page > 0 ? ` · 第 ${p.source_page} 页` : ''}`)
                              : `${p.clause_ref || '—'}${p.source_page > 0 ? ` · P.${p.source_page}` : ''}`
                          )
                        ),
                        h('td', null, h('div', null, p.param_val), limTxt ? h('div', { style: { marginTop: '5px' } }, h('span', { className: 'fa-limit-chip' }, limTxt)) : null),
                        h('td', { className: 'fa-num-col' },
                          h('div', { style: { display: 'inline-flex', gap: '4px', alignItems: 'center' } },
                            p.confirmed
                              ? h('button', { className: 'fa-badge fa-badge-active', style: { border: 'none', cursor: 'pointer' }, onClick: () => onConfirmParam(p.id, false) }, '已生效')
                              : h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', onClick: () => onConfirmParam(p.id, true) }, '确认'),
                            h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => onEditParam(p) }, '编辑'),
                            h('button', { className: 'fa-btn fa-btn-danger fa-btn-sm', onClick: () => onDeleteParam(p.id) }, '删')
                          )
                        )
                      );
                    })
              )
            )
          )
        );
      }

      const cntVerified = kus.filter((u) => u.verify_status === 'verified').length;
      const cntPartial = kus.filter((u) => u.verify_status === 'partial').length;
      const cntFailed = kus.filter((u) => u.verify_status === 'failed').length;
      const pendingVerifiedCnt = kus.filter((u) => u.verify_status === 'verified' && u.review_status === 'pending').length;
      const visibleKus = verifyFilter === 'all' ? kus : kus.filter((u) => u.verify_status === verifyFilter);

      const groupKeys = ['quota_table', 'constraint', 'formula', 'process_rule', 'supersession', 'rationale', 'definition'];
      const byType = {};
      visibleKus.forEach((u) => {
        const k = u.unit_type || 'constraint';
        if (!byType[k]) byType[k] = [];
        byType[k].push(u);
      });
      const allOrderedTypes = [
        ...groupKeys.filter((k) => (byType[k] || []).length > 0),
        ...Object.keys(byType).filter((k) => !groupKeys.includes(k)),
      ];
      const activeTypeFilter = (typeFilter !== 'all' && !byType[typeFilter]) ? 'all' : typeFilter;
      const orderedTypes = activeTypeFilter === 'all' ? allOrderedTypes : allOrderedTypes.filter((k) => k === activeTypeFilter);

      const renderSourceBtn = (u, exprLabel) => {
        const ev0 = (Array.isArray(u.evidence) && u.evidence[0]) || {};
        const pg = Number(ev0.page) || 0;
        const cl = ev0.clause_no || ev0.table_id || '';
        const text = `${cl ? cl + (pg > 0 ? ' · ' : '') : ''}${pg > 0 ? `第 ${pg} 页` : (cl ? '' : '查看原文')}`;
        if (!std.file_linked || (!pg && !cl)) {
          return h('span', { style: { fontSize: '11.5px', color: 'var(--fa-text-tertiary)' } }, cl || '—');
        }
        return h('button', {
          type: 'button',
          className: 'fa-page-link',
          onClick: () => openDocPreview({
            kind: 'standard',
            id: std.id,
            filePath: std.file_path,
            title: fileName || std.name,
            page: pg > 0 ? pg : 1,
            param: { param_key: u.title || '', clause_ref: cl, excerpt: ev0.quote || '', numeric_limit: exprLabel || '' },
          }),
        }, text);
      };

      const renderKuRow = (u) => {
        const ut = u.unit_type;
        const pl = u.payload || {};
        const ev0 = (Array.isArray(u.evidence) && u.evidence[0]) || {};
        const [vLbl, vCls] = KU_VERIFY_META[u.verify_status] || KU_VERIFY_META.partial;
        const condTxt = formatKuCondition(u.condition);
        let mainEl = null;
        let exprSummary = '';

        if (ut === 'constraint') {
          exprSummary = formatConstraintExpr(u);
          const [sLbl, sCls] = KU_STRENGTH_META[pl.strength] || KU_STRENGTH_META.shall;
          mainEl = h(
            'div',
            { className: 'fa-ku-main' },
            h('div', { style: { display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
              h('span', { className: `fa-badge ${sCls}` }, sLbl),
              h('span', { className: 'fa-limit-chip' }, exprSummary),
              (u.downstream_impact_score || 0) > 0 ? h('span', { className: 'fa-badge fa-badge-teal' }, '公式引用') : null
            ),
            condTxt ? h('div', { className: 'fa-ku-cond' }, `适用条件：${condTxt}`) : null,
            ev0.quote ? h('div', { className: 'fa-ku-quote' }, ev0.quote) : null
          );
        } else if (ut === 'process_rule') {
          const dl = pl.deadline_value != null ? `${pl.deadline_value}${pl.deadline_unit || ''}` : '';
          const extDl = pl.extendable_to != null ? `（可延长至 ${pl.extendable_to}${pl.deadline_unit || ''}）` : '';
          exprSummary = dl + extDl;
          mainEl = h(
            'div',
            { className: 'fa-ku-main' },
            h('div', { style: { display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
              h('span', { style: { fontWeight: 500 } }, pl.step || u.title),
              exprSummary ? h('span', { className: 'fa-limit-chip' }, exprSummary) : null,
              pl.authority ? h('span', { className: 'fa-badge fa-badge-neutral' }, pl.authority) : null
            ),
            pl.trigger ? h('div', { className: 'fa-ku-cond' }, `起算/触发：${pl.trigger}`) : null,
            ev0.quote ? h('div', { className: 'fa-ku-quote' }, ev0.quote) : null
          );
        } else if (ut === 'supersession') {
          exprSummary = `${pl.from_code || ''} → ${pl.to_code || std.code || ''}`;
          mainEl = h(
            'div',
            { className: 'fa-ku-main' },
            h('div', { style: { display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
              h('span', { className: 'fa-limit-chip' }, exprSummary),
              pl.scope ? h('span', { className: 'fa-badge fa-badge-neutral' }, pl.scope === 'partial' ? '部分替代' : '全面替代') : null
            ),
            ev0.quote ? h('div', { className: 'fa-ku-quote' }, ev0.quote) : null
          );
        } else if (ut === 'formula') {
          exprSummary = `${pl.output_var || ''} = ${pl.expr || ''}`;
          mainEl = h(
            'div',
            { className: 'fa-ku-main' },
            h('div', { style: { fontFamily: 'ui-monospace, Menlo, monospace', fontSize: '12px', fontWeight: 500 } }, exprSummary),
            ev0.quote ? h('div', { className: 'fa-ku-quote' }, ev0.quote) : null
          );
        } else if (ut === 'rationale') {
          mainEl = h(
            'div',
            { className: 'fa-ku-main' },
            h('div', { style: { fontWeight: 500 } }, pl.for_clause_no ? `针对第 ${pl.for_clause_no} 条` : (u.title || '条文说明')),
            h('div', { className: 'fa-ku-quote' }, pl.explanation || ev0.quote || '')
          );
        } else {
          mainEl = h(
            'div',
            { className: 'fa-ku-main' },
            h('div', { style: { fontWeight: 500 } }, pl.term || u.title),
            h('div', { className: 'fa-ku-quote' }, pl.meaning || ev0.quote || '')
          );
        }

        return h(
          'tr',
          { key: u.id },
          h('td', null,
            h('div', { style: { fontWeight: 500, fontSize: '12.5px', wordBreak: 'break-word' } }, u.title || '—'),
            h('div', { style: { marginTop: '4px', display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
              h('span', { className: `fa-badge ${vCls}` }, vLbl),
              renderSourceBtn(u, exprSummary)
            )
          ),
          h('td', null,
            mainEl,
            (u.verify_notes || []).length > 0 ? h('div', { className: 'fa-ku-vnote' }, u.verify_notes.join('；')) : null
          ),
          h('td', { className: 'fa-num-col' },
            h('div', { style: { display: 'inline-flex', gap: '4px', alignItems: 'center', flexWrap: 'nowrap' } },
              u.review_status === 'confirmed'
                ? h('span', { className: 'fa-badge fa-badge-active' }, '已通过')
                : h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: () => onReviewKu(u.id, 'confirm') }, '通过'),
              u.review_status === 'rejected'
                ? h('span', { className: 'fa-badge fa-badge-repealed' }, '已驳回')
                : h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', disabled: busy, onClick: () => onReviewKu(u.id, 'reject') }, '驳回')
            )
          )
        );
      };

      return h(
        'div',
        { className: 'fa-ku-wrap' },
        h(
          'div',
          { className: 'fa-sec-head' },
          h(
            'div',
            { style: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' } },
            h('h2', { className: 'fa-sec-title' }, `知识单元（${kus.length}）`),
            h(
              'div',
              { className: 'fa-ext-seg' },
              [
                ['all', '全部', kus.length],
                ['verified', '已校验', cntVerified],
                ['partial', '需复核', cntPartial],
                ['failed', '校验失败', cntFailed],
              ].map(([k, lbl, cnt]) =>
                h('button', { key: k, type: 'button', className: `fa-ext-seg-b ${verifyFilter === k ? 'active' : ''}`, onClick: () => setVerifyFilter(k) }, lbl, h('span', { className: 'fa-ext-seg-c' }, cnt))
              )
            )
          ),
          h(
            'div',
            { style: { display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
            pendingVerifiedCnt > 0 && onBatchReviewKu
              ? h('button', {
                  className: 'fa-btn fa-btn-primary fa-btn-sm',
                  disabled: busy,
                  onClick: () => onBatchReviewKu('standard', std.id, 'confirm', true),
                }, `一键通过已校验 (${pendingVerifiedCnt})`)
              : null,
            h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', disabled: busy, onClick: onStartAddParam }, '+ 新增规则')
          )
        ),
        allOrderedTypes.length > 1
          ? h(
              'div',
              { className: 'fa-filter-row', style: { marginTop: '8px', marginBottom: '4px' } },
              h(
                'button',
                {
                  type: 'button',
                  className: `fa-filter-pill ${activeTypeFilter === 'all' ? 'active' : ''}`,
                  onClick: () => setTypeFilter('all'),
                },
                `全部类型 (${visibleKus.length})`
              ),
              allOrderedTypes.map((ut) => {
                const meta = KU_TYPE_META[ut] || { label: ut };
                return h(
                  'button',
                  {
                    key: ut,
                    type: 'button',
                    className: `fa-filter-pill ${activeTypeFilter === ut ? 'active' : ''}`,
                    onClick: () => setTypeFilter(ut),
                  },
                  `${meta.label} (${(byType[ut] || []).length})`
                );
              })
            )
          : null,
        paramEditEl,
        orderedTypes.length === 0
          ? h('div', { className: 'fa-empty-state', style: { padding: '24px' } }, '当前筛选状态下无知识单元')
          : orderedTypes.map((ut) => {
              const meta = KU_TYPE_META[ut] || { label: ut };
              const list = byType[ut] || [];
              if (ut === 'quota_table') {
                return h(
                  'div',
                  { key: ut, className: 'fa-ku-group' },
                  h('div', { className: 'fa-ku-group-title' }, `${meta.label}（${list.length}）`),
                  h('div', { style: { display: 'flex', flexDirection: 'column', gap: '12px' } },
                    list.map((u) => h(QuotaTableCard, { key: u.id, unit: u, std, fileName, onOpenPreview: openDocPreview, onReview: onReviewKu, busy }))
                  )
                );
              }
              const tableEl = h(
                'div',
                { className: 'fa-table-wrap' },
                h(
                  'table',
                  { className: 'fa-table fa-std-table' },
                  h('thead', null, h('tr', null, h('th', { style: { width: '26%' } }, '名称 / 状态 / 出处'), h('th', null, '结构化内容与适用条件'), h('th', { className: 'fa-num-col', style: { width: '132px' } }, '复核'))),
                  h('tbody', null, list.map(renderKuRow))
                )
              );
              if (meta.collapsed) {
                return h(
                  'details',
                  { key: ut, className: 'fa-ku-group fa-ku-fold' },
                  h('summary', { className: 'fa-ku-group-title', style: { cursor: 'pointer' } }, `${meta.label}（${list.length}）`),
                  tableEl
                );
              }
              return h(
                'div',
                { key: ut, className: 'fa-ku-group' },
                h('div', { className: 'fa-ku-group-title' }, `${meta.label}（${list.length}）`),
                tableEl
              );
            })
      );
    }

    function ReportKnowledgeSection({ report, onReviewKu, onBatchReviewKu, busy }) {
      const [verifyFilter, setVerifyFilter] = useState('all');
      const [typeFilter, setTypeFilter] = useState('all');
      const kus = Array.isArray(report.knowledge_units) ? report.knowledge_units : [];
      const cntVerified = kus.filter((u) => u.verify_status === 'verified').length;
      const cntPartial = kus.filter((u) => u.verify_status === 'partial').length;
      const cntFailed = kus.filter((u) => u.verify_status === 'failed').length;
      const pendingVerifiedCnt = kus.filter((u) => u.verify_status === 'verified' && u.review_status === 'pending').length;

      const ROLE_META = {
        input: ['输入', 'fa-badge-blue'],
        derived: ['推演', 'fa-badge-teal'],
        standard: ['标准', 'fa-badge-active'],
      };
      const REP_TYPE_META = {
        project_fact: { label: '项目核心事实' },
        formula: { label: '计算公式' },
        section_pattern: { label: '章节写作骨架' },
        citation_usage: { label: '规范条款引用' },
      };

      const visibleKus = verifyFilter === 'all' ? kus : kus.filter((u) => u.verify_status === verifyFilter);
      const groupKeys = ['project_fact', 'formula', 'section_pattern', 'citation_usage'];
      const byType = {};
      visibleKus.forEach((u) => {
        const k = u.unit_type || 'project_fact';
        if (!byType[k]) byType[k] = [];
        byType[k].push(u);
      });
      const allOrderedTypes = [
        ...groupKeys.filter((k) => (byType[k] || []).length > 0),
        ...Object.keys(byType).filter((k) => !groupKeys.includes(k)),
      ];
      const activeType = (typeFilter !== 'all' && !byType[typeFilter]) ? 'all' : typeFilter;
      const orderedTypes = activeType === 'all' ? allOrderedTypes : allOrderedTypes.filter((k) => k === activeType);

      if (kus.length === 0) {
        return h('div', { className: 'fa-empty-state', style: { padding: '28px' } }, '暂无结构化知识单元，等待 AI 抽取完成');
      }

      const renderRow = (u) => {
        const ut = u.unit_type;
        const pl = u.payload || {};
        const ev0 = (Array.isArray(u.evidence) && u.evidence[0]) || {};
        const [vLbl, vCls] = KU_VERIFY_META[u.verify_status] || KU_VERIFY_META.partial;
        let mainEl = null;

        if (ut === 'project_fact') {
          const [rLbl, rCls] = ROLE_META[pl.role] || ['事实', 'fa-badge-neutral'];
          const valStr = pl.value != null ? `${pl.value}${pl.unit ? ` ${pl.unit}` : ''}` : '—';
          mainEl = h(
            'div',
            { className: 'fa-ku-main' },
            h(
              'div',
              { style: { display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
              h('span', { className: `fa-badge ${rCls}` }, rLbl),
              h('span', { className: 'fa-limit-chip' }, valStr),
              pl.var ? h('span', { className: 'fa-ext-mono' }, pl.var) : null
            ),
            pl.basis ? h('div', { className: 'fa-ku-cond' }, `口径/来源：${pl.basis}`) : null,
            ev0.quote ? h('div', { className: 'fa-ku-quote' }, ev0.quote) : null
          );
        } else if (ut === 'formula') {
          const exprStr = `${pl.output_var || ''} = ${pl.expr || ''}`;
          const inVars = (pl.inputs || []).map((x) => x && x.var).filter(Boolean).join(', ');
          mainEl = h(
            'div',
            { className: 'fa-ku-main' },
            h('div', { style: { fontFamily: 'ui-monospace, Menlo, monospace', fontSize: '12px', fontWeight: 600 } }, exprStr),
            inVars ? h('div', { className: 'fa-ku-cond' }, `输入变量：${inVars}`) : null,
            ev0.quote ? h('div', { className: 'fa-ku-quote' }, ev0.quote) : null
          );
        } else if (ut === 'section_pattern') {
          const moves = Array.isArray(pl.moves) ? pl.moves : [];
          const slots = Array.isArray(pl.slots) ? pl.slots : [];
          const tbls = Array.isArray(pl.tables) ? pl.tables : [];
          const cits = Array.isArray(pl.citations) ? pl.citations : [];
          mainEl = h(
            'div',
            { className: 'fa-ku-main' },
            h(
              'div',
              { style: { display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap', marginBottom: '4px' } },
              pl.canonical_section ? h('span', { className: 'fa-badge fa-badge-blue' }, pl.canonical_section) : null,
              h('span', { className: 'fa-badge fa-badge-neutral' }, `${moves.length} 步写作骨架`),
              slots.length > 0 ? h('span', { className: 'fa-badge fa-badge-teal' }, `${slots.length} 变量槽位`) : null,
              tbls.length > 0 ? h('span', { className: 'fa-badge fa-badge-neutral' }, `${tbls.length} 表`) : null
            ),
            moves.length > 0 ? h('div', { style: { fontSize: '12px', color: 'var(--fa-text-primary)', lineHeight: 1.55 } }, moves.map((m, i) => `${i + 1}. ${m}`).join('  →  ')) : null,
            slots.length > 0 ? h('div', { className: 'fa-ku-cond' }, `绑定变量：${slots.map((s) => `${s.name || ''}${s.var ? `(${s.var})` : ''}`).join('、')}`) : null,
            cits.length > 0 ? h('div', { className: 'fa-ku-quote' }, `引用规范：${cits.slice(0, 8).join('、')}`) : null
          );
        } else {
          mainEl = h(
            'div',
            { className: 'fa-ku-main' },
            h(
              'div',
              { style: { display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
              pl.section ? h('span', { className: 'fa-badge fa-badge-neutral' }, pl.section) : null,
              pl.standard_code ? h('span', { className: 'fa-limit-chip' }, `${pl.standard_code}${pl.clause_no ? ` ${pl.clause_no}` : ''}`) : null
            ),
            pl.claim ? h('div', { className: 'fa-ku-cond' }, pl.claim) : null
          );
        }

        return h(
          'tr',
          { key: u.id },
          h(
            'td',
            null,
            h('div', { style: { fontWeight: 500, fontSize: '12.5px', wordBreak: 'break-word' } }, u.title || '—'),
            h(
              'div',
              { style: { marginTop: '4px', display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
              h('span', { className: `fa-badge ${vCls}` }, vLbl),
              ev0.anchor ? h('span', { className: 'fa-ext-mono', style: { fontSize: '11px' } }, ev0.anchor) : null
            )
          ),
          h(
            'td',
            null,
            mainEl,
            (u.verify_notes || []).length > 0 ? h('div', { className: 'fa-ku-vnote' }, u.verify_notes.join('；')) : null
          ),
          h(
            'td',
            { className: 'fa-num-col' },
            h(
              'div',
              { style: { display: 'inline-flex', gap: '4px', alignItems: 'center', flexWrap: 'nowrap' } },
              u.review_status === 'confirmed'
                ? h('span', { className: 'fa-badge fa-badge-active' }, '已通过')
                : h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: () => onReviewKu(u.id, 'confirm') }, '通过'),
              u.review_status === 'rejected'
                ? h('span', { className: 'fa-badge fa-badge-repealed' }, '已驳回')
                : h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', disabled: busy, onClick: () => onReviewKu(u.id, 'reject') }, '驳回')
            )
          )
        );
      };

      return h(
        'div',
        { className: 'fa-ku-wrap' },
        h(
          'div',
          { className: 'fa-sec-head' },
          h(
            'div',
            { style: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' } },
            h('h2', { className: 'fa-sec-title' }, `知识单元（${kus.length}）`),
            h(
              'div',
              { className: 'fa-ext-seg' },
              [
                ['all', '全部', kus.length],
                ['verified', '已校验', cntVerified],
                ['partial', '需复核', cntPartial],
                ['failed', '校验失败', cntFailed],
              ].map(([k, lbl, cnt]) =>
                h('button', { key: k, type: 'button', className: `fa-ext-seg-b ${verifyFilter === k ? 'active' : ''}`, onClick: () => setVerifyFilter(k) }, lbl, h('span', { className: 'fa-ext-seg-c' }, cnt))
              )
            )
          ),
          pendingVerifiedCnt > 0 && onBatchReviewKu
            ? h('button', {
                className: 'fa-btn fa-btn-primary fa-btn-sm',
                disabled: busy,
                onClick: () => onBatchReviewKu('report', report.id, 'confirm', true),
              }, `一键通过已校验 (${pendingVerifiedCnt})`)
            : null
        ),
        allOrderedTypes.length > 1
          ? h(
              'div',
              { className: 'fa-filter-row', style: { marginTop: '8px', marginBottom: '4px' } },
              h('button', { type: 'button', className: `fa-filter-pill ${activeType === 'all' ? 'active' : ''}`, onClick: () => setTypeFilter('all') }, `全部类型 (${visibleKus.length})`),
              allOrderedTypes.map((ut) => {
                const m = REP_TYPE_META[ut] || { label: ut };
                return h('button', { key: ut, type: 'button', className: `fa-filter-pill ${activeType === ut ? 'active' : ''}`, onClick: () => setTypeFilter(ut) }, `${m.label} (${(byType[ut] || []).length})`);
              })
            )
          : null,
        orderedTypes.map((ut) => {
          const m = REP_TYPE_META[ut] || { label: ut };
          const list = byType[ut] || [];
          return h(
            'div',
            { key: ut, className: 'fa-ku-group' },
            h('div', { className: 'fa-ku-group-title' }, `${m.label}（${list.length}）`),
            h(
              'div',
              { className: 'fa-table-wrap' },
              h(
                'table',
                { className: 'fa-table fa-std-table' },
                h('thead', null, h('tr', null, h('th', { style: { width: '24%' } }, '名称 / 状态 / 锚点'), h('th', null, '结构化内容'), h('th', { className: 'fa-num-col', style: { width: '132px' } }, '复核'))),
                h('tbody', null, list.map(renderRow))
              )
            )
          );
        })
      );
    }

    function VariablesDictView({ variables, onReload, rpc, showToast, busy, setBusy }) {
      const [statusFilter, setStatusFilter] = useState('all'); // 'all' | 'active' | 'proposed'
      const [query, setQuery] = useState('');
      const [editModal, setEditModal] = useState(null); // { isNew, id, name_zh, aliasesStr, unit, rangeStr, domainsStr, description, status }
      const [mergeModal, setMergeModal] = useState(null); // { srcVar, targetId }
      const [selectedIds, setSelectedIds] = useState([]);

      const activeList = variables.filter((v) => v.status === 'active');
      const proposedList = variables.filter((v) => v.status === 'proposed');
      const q = query.trim().toLowerCase();
      const filtered = variables.filter((v) => {
        if (statusFilter !== 'all' && v.status !== statusFilter) return false;
        if (q) {
          const hay = `${v.id} ${v.name_zh} ${(v.aliases || []).join(' ')} ${(v.domain_tags || []).join(' ')}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });
      const deletableFiltered = filtered.filter((v) => v.created_by !== 'system');
      const selectedSet = new Set(selectedIds);
      const allDeletableSelected = deletableFiltered.length > 0 && deletableFiltered.every((v) => selectedSet.has(v.id));

      const toggleOne = (vid) => {
        setSelectedIds((prev) => (prev.includes(vid) ? prev.filter((x) => x !== vid) : [...prev, vid]));
      };
      const toggleAllVisible = () => {
        if (allDeletableSelected) {
          const visSet = new Set(deletableFiltered.map((v) => v.id));
          setSelectedIds((prev) => prev.filter((x) => !visSet.has(x)));
        } else {
          setSelectedIds((prev) => Array.from(new Set([...prev, ...deletableFiltered.map((v) => v.id)])));
        }
      };
      const doBatchDelete = async () => {
        if (selectedIds.length === 0) return;
        if (!window.confirm(`确认批量删除已勾选的 ${selectedIds.length} 个非系统变量？`)) return;
        setBusy(true);
        try {
          const res = await rpc('variables.batchDelete', { ids: selectedIds });
          setSelectedIds([]);
          await onReload();
          showToast(`已批量删除 ${res.deleted || 0} 个变量`);
        } catch (e) {
          showToast('批量删除失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const openEdit = (v) => {
        setEditModal({
          isNew: !v,
          id: v ? v.id : '',
          name_zh: v ? v.name_zh : '',
          aliasesStr: v ? (v.aliases || []).join('，') : '',
          unit: v ? (v.unit || '') : '',
          rangeStr: v && Array.isArray(v.valid_range) ? `${v.valid_range[0]} - ${v.valid_range[1]}` : '',
          domainsStr: v ? (v.domain_tags || []).join('，') : '通用',
          description: v ? (v.description || '') : '',
          status: v ? (v.status || 'active') : 'active',
        });
      };

      const saveVar = async () => {
        if (!editModal || !editModal.id.trim() || !editModal.name_zh.trim()) {
          showToast('请填写变量 ID 与中文名');
          return;
        }
        const parsedRange = parseFieldRangeInput(editModal.rangeStr);
        if (parsedRange === undefined) {
          showToast('合理区间格式应为「最小值 - 最大值」（如 0 - 100），留空则不限制');
          return;
        }
        setBusy(true);
        try {
          await rpc('variables.save', {
            id: editModal.id.trim(),
            name_zh: editModal.name_zh.trim(),
            aliases: editModal.aliasesStr,
            unit: editModal.unit.trim(),
            valid_range: parsedRange,
            domain_tags: editModal.domainsStr,
            description: editModal.description.trim(),
            status: editModal.status,
          });
          setEditModal(null);
          await onReload();
          showToast('变量已保存');
        } catch (e) {
          showToast('保存变量失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const doMerge = async () => {
        if (!mergeModal || !mergeModal.targetId) return;
        setBusy(true);
        try {
          const res = await rpc('variables.merge', { proposed_id: mergeModal.srcVar.id, target_id: mergeModal.targetId });
          setMergeModal(null);
          await onReload();
          showToast(`已合并到 ${mergeModal.targetId}，同步更新 ${res.updated_units || 0} 个知识单元`);
        } catch (e) {
          showToast('合并失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const doDelete = async (v) => {
        if (!window.confirm(`确认删除自定义变量「${v.name_zh} (${v.id})」？`)) return;
        setBusy(true);
        try {
          await rpc('variables.delete', { id: v.id });
          await onReload();
          showToast('变量已删除');
        } catch (e) {
          showToast('删除失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      return h(
        React.Fragment,
        null,
        h(
          'div',
          { className: 'fa-ext-dir-bar' },
          h(
            'div',
            { className: 'fa-ext-seg' },
            [
              ['all', '全部', variables.length],
              ['active', '正式', activeList.length],
              ['proposed', '待合并', proposedList.length],
            ].map(([k, lbl, cnt]) =>
              h('button', { key: k, type: 'button', className: `fa-ext-seg-b ${statusFilter === k ? 'active' : ''}`, onClick: () => setStatusFilter(k) }, lbl, h('span', { className: 'fa-ext-seg-c' }, cnt))
            )
          ),
          h(
            'div',
            { style: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' } },
            selectedIds.length > 0
              ? h('button', { className: 'fa-btn fa-btn-danger fa-btn-sm', disabled: busy, onClick: doBatchDelete }, `批量删除 (${selectedIds.length})`)
              : null,
            h(
              'div',
              { className: 'fa-search-wrap', style: { width: '220px', flex: '0 1 220px' } },
              h(SearchIcon),
              h('input', {
                className: 'fa-search-input',
                value: query,
                placeholder: '搜索变量 ID / 中文名 / 别名…',
                onChange: (e) => setQuery(e.target.value),
              })
            ),
            h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: () => openEdit(null) }, '＋ 新增变量')
          )
        ),
        h(
          'div',
          { className: 'fa-table-card' },
          h(
            'table',
            { className: 'fa-ext-table' },
            h(
              'colgroup',
              null,
              h('col', { style: { width: '36px' } }),
              h('col', { style: { width: '20%' } }),
              h('col', { style: { width: '27%' } }),
              h('col', { style: { width: '9%' } }),
              h('col', { style: { width: '13%' } }),
              h('col', { style: { width: '9%' } }),
              h('col', { style: { width: '19%' } })
            ),
            h(
              'thead',
              null,
              h(
                'tr',
                null,
                h('th', { style: { textAlign: 'center', padding: '8px 6px' } },
                  deletableFiltered.length > 0
                    ? h('input', { type: 'checkbox', checked: allDeletableSelected, onChange: toggleAllVisible, title: '全选当前可删变量' })
                    : null
                ),
                ['变量 ID', '中文名与别名', '单位', '合理区间', '状态', '操作'].map((t) => h('th', { key: t }, t))
              )
            ),
            h(
              'tbody',
              null,
              filtered.length === 0
                ? h('tr', null, h('td', { colSpan: 7, style: { textAlign: 'center', color: 'var(--fa-text-tertiary)', padding: '24px' } }, '暂无匹配变量'))
                : filtered.map((v) =>
                    h(
                      'tr',
                      { key: v.id },
                      h('td', { style: { textAlign: 'center', padding: '8px 6px' } },
                        v.created_by !== 'system'
                          ? h('input', { type: 'checkbox', checked: selectedSet.has(v.id), onChange: () => toggleOne(v.id) })
                          : null
                      ),
                      h('td', { style: { fontFamily: 'ui-monospace, Menlo, monospace', fontSize: '12px', wordBreak: 'break-word' } }, v.id),
                      h('td', null,
                        h('div', { style: { fontWeight: 500 } }, v.name_zh),
                        (v.aliases || []).length > 0
                          ? h('div', { style: { fontSize: '11.5px', color: 'var(--fa-text-tertiary)', marginTop: '2px', wordBreak: 'break-word' } }, (v.aliases || []).join('、'))
                          : null,
                        v.status === 'proposed' && v.suggested_merge_id
                          ? h('div', { style: { marginTop: '4px' } },
                              h('button', {
                                type: 'button',
                                className: 'fa-page-link',
                                style: { fontSize: '11px' },
                                onClick: () => setMergeModal({ srcVar: v, targetId: v.suggested_merge_id }),
                              }, `→ 推荐合并至：${v.suggested_merge_name || v.suggested_merge_id}`)
                            )
                          : null
                      ),
                      h('td', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, v.unit || '—'),
                      h('td', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, normalizeFieldRange(v.valid_range)),
                      h('td', null, h('span', { className: `fa-badge ${v.status === 'proposed' ? 'fa-badge-partial' : 'fa-badge-active'}` }, v.status === 'proposed' ? '待合并' : '正式')),
                      h('td', null,
                        h('div', { style: { display: 'flex', gap: '8px', flexWrap: 'wrap' } },
                          h('button', { type: 'button', className: 'fa-btn-link', onClick: () => openEdit(v) }, '编辑'),
                          v.status === 'proposed'
                            ? h('button', {
                                type: 'button',
                                className: 'fa-btn-link',
                                onClick: () => setMergeModal({ srcVar: v, targetId: v.suggested_merge_id || (activeList[0] && activeList[0].id) || '' }),
                              }, '合并')
                            : null,
                          v.created_by !== 'system'
                            ? h('button', { type: 'button', className: 'fa-btn-link', style: { color: 'var(--fa-red)' }, onClick: () => doDelete(v) }, '删')
                            : null
                        )
                      )
                    )
                  )
            )
          )
        ),
        editModal
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setEditModal(null); } },
              h(
                'div',
                { className: 'fa-modal-card', style: { width: '500px' } },
                h('div', { className: 'fa-modal-head' }, h('span', null, editModal.isNew ? '新增全局变量' : `编辑变量 · ${editModal.id}`), h('button', { className: 'fa-icon-close', onClick: () => setEditModal(null) }, h(CloseIcon))),
                h(
                  'div',
                  { className: 'fa-modal-body' },
                  h('label', { className: 'fa-field' }, h('span', null, '变量 ID *'), h('input', { className: 'fa-input', disabled: !editModal.isNew, placeholder: '英文 snake_case，如 green_rate', value: editModal.id, onChange: (e) => setEditModal({ ...editModal, id: e.target.value }) })),
                  h('label', { className: 'fa-field' }, h('span', null, '中文名 *'), h('input', { className: 'fa-input', value: editModal.name_zh, onChange: (e) => setEditModal({ ...editModal, name_zh: e.target.value }) })),
                  h('label', { className: 'fa-field' }, h('span', null, '别名（逗号分隔）'), h('input', { className: 'fa-input', placeholder: '如：绿化率，绿地覆盖率', value: editModal.aliasesStr, onChange: (e) => setEditModal({ ...editModal, aliasesStr: e.target.value }) })),
                  h(
                    'div',
                    { style: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' } },
                    h('label', { className: 'fa-field' }, h('span', null, '标准单位'), h('input', { className: 'fa-input', placeholder: '如 m² / % / 班', value: editModal.unit, onChange: (e) => setEditModal({ ...editModal, unit: e.target.value }) })),
                    h('label', { className: 'fa-field' }, h('span', null, '合理区间'), h('input', { className: 'fa-input', placeholder: '如 0 - 80', value: editModal.rangeStr, onChange: (e) => setEditModal({ ...editModal, rangeStr: e.target.value }) }))
                  ),
                  h(
                    'div',
                    { style: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' } },
                    h('label', { className: 'fa-field' }, h('span', null, '领域标签'), h('input', { className: 'fa-input', value: editModal.domainsStr, onChange: (e) => setEditModal({ ...editModal, domainsStr: e.target.value }) })),
                    h('label', { className: 'fa-field' }, h('span', null, '状态'), h('select', { className: 'fa-input', value: editModal.status, onChange: (e) => setEditModal({ ...editModal, status: e.target.value }) }, h('option', { value: 'active' }, '正式'), h('option', { value: 'proposed' }, '待合并')))
                  ),
                  h('label', { className: 'fa-field' }, h('span', null, '说明'), h('input', { className: 'fa-input', value: editModal.description, onChange: (e) => setEditModal({ ...editModal, description: e.target.value }) }))
                ),
                h(
                  'div',
                  { className: 'fa-modal-foot' },
                  h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setEditModal(null) }, '取消'),
                  h('button', { className: 'fa-btn fa-btn-primary', disabled: busy, onClick: saveVar }, '保存')
                )
              )
            )
          : null,
        mergeModal
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setMergeModal(null); } },
              h(
                'div',
                { className: 'fa-modal-card', style: { width: '440px' } },
                h('div', { className: 'fa-modal-head' }, h('span', null, `合并变量 · ${mergeModal.srcVar.id}`), h('button', { className: 'fa-icon-close', onClick: () => setMergeModal(null) }, h(CloseIcon))),
                h(
                  'div',
                  { className: 'fa-modal-body' },
                  h('label', { className: 'fa-field' },
                    h('span', null, '并入目标正式变量（将自动转移别名并改写已抽取知识单元引用）'),
                    h('select', { className: 'fa-input', value: mergeModal.targetId, onChange: (e) => setMergeModal({ ...mergeModal, targetId: e.target.value }) },
                      activeList.map((av) => h('option', { key: av.id, value: av.id }, `${av.id} · ${av.name_zh}${av.unit ? ` (${av.unit})` : ''}`))
                    )
                  )
                ),
                h(
                  'div',
                  { className: 'fa-modal-foot' },
                  h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setMergeModal(null) }, '取消'),
                  h('button', { className: 'fa-btn fa-btn-primary', disabled: busy || !mergeModal.targetId, onClick: doMerge }, '确认合并')
                )
              )
            )
          : null
      );
    }

    const normalizeKind = (k) => (k === 'history_report' || k === 'report' ? 'report' : 'standard');

    const normalizeFieldRange = (r) => {
      if (Array.isArray(r)) return r.length === 2 ? `${r[0]} – ${r[1]}` : r.join(' – ');
      return r == null || r === '' ? '—' : String(r);
    };

    const parseFieldRangeInput = (str) => {
      const s = String(str || '').trim();
      if (!s || s === '—') return null;
      const m = /^(-?\d+(?:\.\d+)?)\s*[-–~～,，]\s*(-?\d+(?:\.\d+)?)$/.exec(s);
      if (m) return [Number(m[1]), Number(m[2])];
      return undefined;
    };

    const getRuleCond = (r) => {
      if (!r) return { subject: '', op: 'contains_any', values: [] };
      if (Array.isArray(r.when) && r.when.length > 0) return r.when[0];
      return {
        subject: r.subject || r.subj || '',
        op: r.op || 'contains_any',
        values: Array.isArray(r.values) ? r.values : (Array.isArray(r.vals) ? r.vals : []),
      };
    };

    const getRuleAndCond = (r) => {
      if (!r) return null;
      if (Array.isArray(r.when) && r.when.length > 1) return r.when[1];
      if (Array.isArray(r.and) && r.and.length > 0) return r.and[0];
      if (r.and && typeof r.and === 'object' && !Array.isArray(r.and)) return r.and;
      return null;
    };

    const getRuleThen = (r) => {
      if (!r) return { action: '', target: '' };
      if (r.then && typeof r.then === 'object') return r.then;
      return { action: r.action || r.act || '', target: r.target || '' };
    };

    const isRuleEnabled = (r) => {
      if (!r) return false;
      if (r.disabled === true) return false;
      if (typeof r.enabled === 'boolean') return r.enabled;
      if (typeof r.on === 'boolean') return r.on;
      return true;
    };

    const ruleMatchesLocal = (r, text) => {
      if (!text || !isRuleEnabled(r)) return false;
      const cond = getRuleCond(r);
      const vals = cond.values || [];
      const op = cond.op || 'contains_any';
      const evalOne = (c) => {
        const cVals = c.values || [];
        const cOp = c.op || 'contains_any';
        if (cOp === 'contains_any' || cOp === '包含任一') return cVals.some((v) => v && text.includes(String(v)));
        if (cOp === 'not_contains' || cOp === '不包含') return cVals.every((v) => !v || !text.includes(String(v)));
        if (cOp === 'equals' || cOp === '等于') return cVals.some((v) => text.trim() === String(v).trim());
        if (cOp === 'matches_regex' || cOp === 'regex' || cOp === '匹配正则') {
          return cVals.some((pat) => {
            if (!pat) return false;
            try { return new RegExp(String(pat)).test(text); } catch (_e) { return false; }
          });
        }
        return false;
      };
      if (!evalOne(cond)) return false;
      const andC = getRuleAndCond(r);
      if (andC && (andC.values || []).length > 0 && (andC.subject || andC.subj) !== 'file_name' && (andC.subject || andC.subj) !== 'project_nature') {
        return evalOne(andC);
      }
      return vals.length > 0;
    };

    function TagBox({ values, onChange, placeholder, gray, quickSelectOptions }) {
      const [inputVal, setInputVal] = useState('');
      const list = Array.isArray(values) ? values : [];

      const addValue = (raw) => {
        const v = String(raw || '').trim();
        if (!v) return;
        if (!list.includes(v)) onChange([...list, v]);
        setInputVal('');
      };

      const removeIdx = (idx) => {
        const next = list.slice();
        next.splice(idx, 1);
        onChange(next);
      };

      return h(
        'div',
        { className: 'fa-ext-tagbox-wrap' },
        h(
          'div',
          { className: 'fa-ext-tagbox' },
          list.map((v, idx) =>
            h(
              'span',
              { key: `${v}-${idx}`, className: `fa-ext-chip ${gray ? 'gray' : ''}` },
              v,
              h('button', { type: 'button', className: 'fa-ext-chip-x', onClick: () => removeIdx(idx), 'aria-label': '移除' }, '×')
            )
          ),
          h('input', {
            className: 'fa-ext-chip-in',
            value: inputVal,
            placeholder: placeholder || '输入后回车添加',
            onChange: (e) => setInputVal(e.target.value),
            onKeyDown: (e) => {
              if (e.key === 'Enter') {
                e.preventDefault();
                addValue(inputVal);
              }
            },
            onBlur: () => {
              if (inputVal.trim()) addValue(inputVal);
            },
          })
        ),
        quickSelectOptions && quickSelectOptions.length > 0
          ? h(
              'select',
              {
                className: 'fa-ext-sel fa-ext-quick-sel',
                value: '',
                onChange: (e) => {
                  if (e.target.value) addValue(e.target.value);
                },
              },
              h('option', { value: '' }, '+ 快速选择空间...'),
              quickSelectOptions.map(([val, lbl]) => h('option', { key: val, value: val }, lbl))
            )
          : null
      );
    }

    function AiStatusCapsule({ status, modelUsed, tokensUsed, durationMs, error, onConfirm, onSkip, onRetry, busy }) {
      const st = status || 'pending';
      const meta = AI_STATUS_META[st] || AI_STATUS_META.pending;
      const mu = String(modelUsed || '');
      const hasDS = /deepseek/i.test(mu);
      const hasQwen = /qwen/i.test(mu);
      const shortModel = hasDS && hasQwen
        ? 'DeepSeek-Flash + 视觉 Qwen3-VL'
        : hasDS
          ? (mu.split(',').find((x) => /deepseek/i.test(x)) || 'DeepSeek-Flash').trim()
          : hasQwen
            ? 'Qwen3-VL'
            : (mu ? mu.replace(/-Instruct.*$/, '') : 'Qwen3-VL');
      const secText = durationMs ? `用时 ${(Number(durationMs) / 1000).toFixed(1)} 秒` : '';
      const tokText = tokensUsed > 0 ? `${tokensUsed} tokens` : '0 外部费用';
      const tip = st === 'done'
        ? `由 ${modelUsed || shortModel} 自动精炼${secText ? `，${secText}` : ''}，${tokText}`
        : (st === 'failed' ? (error || '点击重新加入 AI 精炼队列') : meta.label);

      if (st === 'awaiting_confirm') {
        return h(
          'div',
          { style: { display: 'inline-flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
          h('span', { className: `fa-ai-pill ${meta.cls}`, title: tip }, meta.label),
          onConfirm ? h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: onConfirm }, '确认启动 AI 精炼') : null,
          onSkip ? h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', disabled: busy, onClick: onSkip }, '跳过') : null
        );
      }
      if (st === 'failed') {
        return h(
          'button',
          {
            type: 'button',
            className: `fa-ai-pill ${meta.cls}`,
            style: { border: 'none', cursor: busy ? 'not-allowed' : 'pointer' },
            disabled: busy,
            title: tip,
            onClick: onRetry,
          },
          meta.label
        );
      }
      return h(
        'span',
        { className: `fa-ai-pill ${meta.cls}`, title: tip },
        st === 'done' ? `✓ AI 已精炼 · ${shortModel}` : meta.label
      );
    }

    function PdfPreviewDrawer({ preview, onClose, onPageChange, onToggleTextMode, onConfirmParam, canConfirm, busy }) {
      const [pageInput, setPageInput] = useState(String(preview.page || 1));
      useEffect(() => {
        setPageInput(String(preview.page || 1));
      }, [preview.page, preview.docId]);

      if (!preview || !preview.open) return null;

      const fileUrl = preview.kind && preview.docId
        ? `/api/feasi/file?kind=${encodeURIComponent(preview.kind)}&id=${encodeURIComponent(preview.docId)}`
        : '';
      const iframeSrc = fileUrl ? `${fileUrl}#page=${Math.max(1, Number(preview.page) || 1)}&toolbar=1&navpanes=0` : '';
      const downloadUrl = fileUrl ? `${fileUrl}&download=1` : '';
      const p = preview.param;

      const jumpToPage = (targetPage) => {
        const next = Math.max(1, parseInt(targetPage, 10) || 1);
        setPageInput(String(next));
        onPageChange(next);
      };

      return h(
        React.Fragment,
        null,
        h('div', { className: 'fa-pdf-backdrop', onClick: onClose }),
        h(
          'aside',
          { className: 'fa-pdf-drawer' },
          h(
            'div',
            { className: 'fa-pdf-bar' },
            h('div', { className: 'fa-pdf-name', title: cleanFileTitle(preview.title) }, h(FileIcon), cleanFileTitle(preview.title) || '原文预览'),
            preview.mode === 'pdf'
              ? h(
                  'div',
                  { className: 'fa-pdf-ctl' },
                  h('button', { type: 'button', title: '上一页', onClick: () => jumpToPage((Number(preview.page) || 1) - 1) }, '‹'),
                  h(
                    'span',
                    { className: 'fa-pdf-pg' },
                    '第',
                    h('input', {
                      value: pageInput,
                      onChange: (e) => setPageInput(e.target.value),
                      onKeyDown: (e) => {
                        if (e.key === 'Enter') jumpToPage(pageInput);
                      },
                    }),
                    '页'
                  ),
                  h('button', { type: 'button', title: '下一页', onClick: () => jumpToPage((Number(preview.page) || 1) + 1) }, '›'),
                  h('button', { type: 'button', className: 'fa-pdf-jump', onClick: () => jumpToPage(pageInput) }, '跳转')
                )
              : null,
            preview.textAvailable
              ? h('button', { type: 'button', className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: onToggleTextMode }, preview.mode === 'pdf' ? '文本视图' : 'PDF视图')
              : null,
            downloadUrl
              ? h('a', { className: 'fa-btn fa-btn-secondary fa-btn-sm', href: downloadUrl, download: '', style: { textDecoration: 'none' } }, h(DownloadIcon), '下载原件')
              : null,
            h('button', { type: 'button', className: 'fa-icon-close', 'aria-label': '关闭预览', onClick: onClose }, h(CloseIcon))
          ),
          p
            ? h(
                'div',
                { className: 'fa-pdf-pin' },
                h(
                  'div',
                  { className: 'fa-pdf-pin-txt' },
                  h('strong', null, `正在核对 · ${p.clause_ref || '条文'}${p.source_page > 0 ? ` · P${p.source_page}` : ''}`),
                  `：${p.param_key || ''} — ${p.param_val || ''}`,
                  p.excerpt ? h('div', { className: 'fa-pdf-pin-excerpt' }, `原文摘录：${p.excerpt}`) : null
                ),
                p.confirmed
                  ? h('span', { className: 'fa-badge fa-badge-active' }, '已生效')
                  : (canConfirm
                      ? h('button', { type: 'button', className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: () => onConfirmParam(p) }, '确认生效')
                      : h('span', { className: 'fa-badge fa-badge-partial' }, '待确认'))
              )
            : null,
          h(
            'div',
            { className: 'fa-pdf-body' },
            preview.mode === 'loading'
              ? h(
                  'div',
                  { className: 'fa-pdf-loading' },
                  h('div', { style: { fontWeight: 600 } }, preview.kind === 'report' ? '正在加载原文 PDF（若为 Word 原件，首次打开正通过 LibreOffice 转换，约需数秒）...' : '正在加载原文 PDF...')
                )
              : preview.mode === 'pdf'
                ? h('iframe', {
                    key: `${preview.docId}-${preview.page}-${preview.iframeKey}`,
                    className: 'fa-pdf-frame',
                    src: iframeSrc,
                    title: preview.title || 'PDF 原文预览',
                  })
                : h(
                    'div',
                    { className: 'fa-pdf-text-wrap' },
                    preview.error ? h('div', { className: 'fa-strip info', style: { marginBottom: '10px' } }, preview.error) : null,
                    h(
                      'div',
                      { className: 'fa-doc-page' },
                      preview.highlight ? h('p', null, h('span', { className: 'fa-doc-hl' }, preview.highlight)) : null,
                      renderPreviewContent(preview.text || '暂无可预览文本内容')
                    )
                  )
          )
        )
      );
    }

    function PaidBatchConfirmModal({ info, onConfirm, onSkip, busy }) {
      if (!info) return null;
      const modelsTxt = (info.paidModels || []).map((m) => (typeof m === 'string' ? m : (m.display_name || m.model_id || m.id))).filter(Boolean).join('、') || '外部付费模型';
      return h(
        'div',
        { className: 'fa-modal-backdrop', style: { zIndex: 1050 } },
        h(
          'div',
          { className: 'fa-modal-card', style: { width: '480px' } },
          h('div', { className: 'fa-modal-head' }, h('span', null, '外部付费模型批量精炼确认'), h('button', { className: 'fa-icon-close', disabled: busy, onClick: onSkip }, h(CloseIcon))),
          h(
            'div',
            { className: 'fa-modal-body' },
            h(
              'div',
              { className: 'fa-strip partial' },
              h('div', { className: 'fa-strip-head' }, `本次共导入 ${info.docCount || (info.docIds || []).length} 份文档，已超过免费批量阈值（5 份）`),
              h('div', null, `目标抽取器包含外部按量计费模型：${modelsTxt}`),
              h('div', null, '0 Token 规则抽取已完成入库。是否立即启动付费 AI 精炼？取消将保留规则抽取结果，后续可在文档详情页按单份启动。')
            )
          ),
          h(
            'div',
            { className: 'fa-modal-foot' },
            h('button', { className: 'fa-btn fa-btn-secondary', disabled: busy, onClick: onSkip }, '暂不启动（跳过 AI）'),
            h('button', { className: 'fa-btn fa-btn-primary', disabled: busy, onClick: onConfirm }, '确认启动 AI 精炼')
          )
        )
      );
    }

    function ReassignExtractorModal({ info, extractors, onConfirm, onClose, busy }) {
      const [selectedExtId, setSelectedExtId] = useState((info && info.currentExtId) || '');
      const candidates = (extractors || []).filter((e) => normalizeKind(e.kind) === normalizeKind(info && info.kind) && e.status !== 'disabled');
      useEffect(() => {
        if (info) {
          setSelectedExtId(info.currentExtId || (candidates[0] && candidates[0].id) || '');
        }
      }, [info]);
      if (!info) return null;
      return h(
        'div',
        { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) onClose(); } },
        h(
          'div',
          { className: 'fa-modal-card', style: { width: '440px' } },
          h('div', { className: 'fa-modal-head' }, h('span', null, `改用其他抽取器 · ${info.name}`), h('button', { className: 'fa-icon-close', onClick: onClose }, h(CloseIcon))),
          h(
            'div',
            { className: 'fa-modal-body' },
            h(
              'label',
              { className: 'fa-field' },
              h('span', null, '选择目标抽取器（切换后将按新抽取器重新抽取并入队 AI 精炼）'),
              h(
                'select',
                { className: 'fa-input', value: selectedExtId, onChange: (e) => setSelectedExtId(e.target.value) },
                candidates.map((ext) => h('option', { key: ext.id, value: ext.id }, `${ext.name} (v${ext.published_version || 1})`))
              )
            )
          ),
          h(
            'div',
            { className: 'fa-modal-foot' },
            h('button', { className: 'fa-btn fa-btn-secondary', onClick: onClose }, '取消'),
            h('button', { className: 'fa-btn fa-btn-primary', disabled: busy || !selectedExtId, onClick: () => onConfirm(selectedExtId) }, '确认切换并重抽')
          )
        )
      );
    }

    function ModelsAdminView({ models, onReload, rpc, showToast, busy, setBusy }) {
      const [editModal, setEditModal] = useState(null);
      const [testingId, setTestingId] = useState('');

      const openCreate = () => {
        setEditModal({
          isNew: true,
          id: '',
          display_name: '',
          model_id: '',
          provider: 'openai_compat',
          base_url: 'http://',
          api_key: '',
          supports_vision: false,
          is_free_local: false,
          max_context: 65536,
          is_enabled: true,
          is_default: false,
        });
      };

      const openEdit = (m) => {
        setEditModal({
          isNew: false,
          id: m.id,
          display_name: m.display_name || '',
          model_id: m.model_id || '',
          provider: m.provider || 'openai_compat',
          base_url: m.base_url || '',
          api_key: '',
          api_key_masked: m.api_key_masked || '',
          api_key_ref: m.api_key_ref || '',
          supports_vision: Boolean(m.supports_vision),
          is_free_local: Boolean(m.is_free_local),
          max_context: Number(m.max_context) || 65536,
          is_enabled: Boolean(m.is_enabled),
          is_default: Boolean(m.is_default),
        });
      };

      const handleSaveModel = async () => {
        if (!editModal) return;
        if (!editModal.display_name.trim() || !editModal.model_id.trim() || !editModal.base_url.trim()) {
          showToast('请填写显示名称、模型 ID 和接口地址');
          return;
        }
        setBusy(true);
        try {
          const payload = {
            display_name: editModal.display_name.trim(),
            model_id: editModal.model_id.trim(),
            provider: editModal.provider || 'openai_compat',
            base_url: editModal.base_url.trim(),
            supports_vision: Boolean(editModal.supports_vision),
            is_free_local: Boolean(editModal.is_free_local),
            max_context: Number(editModal.max_context) || 65536,
            is_enabled: Boolean(editModal.is_enabled),
            is_default: Boolean(editModal.is_default),
          };
          if (!editModal.isNew) payload.id = editModal.id;
          else if (editModal.id && editModal.id.trim()) payload.id = editModal.id.trim();
          if (editModal.api_key && editModal.api_key.trim()) {
            payload.api_key = editModal.api_key.trim();
          }
          await rpc('models.save', payload);
          setEditModal(null);
          await onReload();
          showToast('模型配置已保存，并已同步至抽取器模型列表');
        } catch (e) {
          showToast('保存失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleToggle = async (m) => {
        setBusy(true);
        try {
          await rpc('models.toggle', { id: m.id, is_enabled: !m.is_enabled });
          await onReload();
          showToast(!m.is_enabled ? `已启用 ${m.display_name}` : `已停用 ${m.display_name}`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleSetDefault = async (m) => {
        setBusy(true);
        try {
          await rpc('models.setDefault', { id: m.id });
          await onReload();
          showToast(`已将「${m.display_name}」设为默认模型`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleTest = async (m) => {
        setTestingId(m.id);
        try {
          const res = await rpc('models.test', { id: m.id });
          await onReload();
          if (res.status === 'ok' || res.ok) {
            showToast(`连通测试成功（${res.latency_ms || 0} ms）`);
          } else {
            showToast(`连通失败：${res.message || '请检查接口与 Key'}`);
          }
        } catch (e) {
          showToast('测试请求异常：' + e.message);
        } finally {
          setTestingId('');
        }
      };

      const handleDelete = async (m) => {
        if (m.is_builtin) return;
        if (!window.confirm(`确认删除自定义模型「${m.display_name}」？`)) return;
        setBusy(true);
        try {
          await rpc('models.delete', { id: m.id });
          await onReload();
          showToast(`已删除模型「${m.display_name}」`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      return h(
        'div',
        { className: 'fa-ext-wrap' },
        h(
          'div',
          { className: 'fa-ext-hdr' },
          h(
            'div',
            { className: 'fa-ext-hdr-row' },
            h(
              'div',
              { style: { minWidth: 0 } },
              h('div', { className: 'fa-ext-title' }, '模型配置')
            ),
            h('div', { className: 'fa-actions' }, h('button', { className: 'fa-btn fa-btn-primary', disabled: busy, onClick: openCreate }, '＋ 新增模型'))
          )
        ),
        h(
          'div',
          { className: 'fa-ext-body' },
          h(ModelUsageCard, { rpc }),
          h(
            'div',
            { className: 'fa-table-card' },
            h(
              'table',
              { className: 'fa-ext-table' },
              h(
                'colgroup',
                null,
                h('col', { style: { width: '22%' } }),
                h('col', { style: { width: '24%' } }),
                h('col', { style: { width: '13%' } }),
                h('col', { style: { width: '17%' } }),
                h('col', { style: { width: '7%' } }),
                h('col', { style: { width: '17%' } })
              ),
              h('thead', null, h('tr', null, ['模型名称', 'Model ID / 接口地址', 'API Key', '最近连通状态', '启用', '操作'].map((t) => h('th', { key: t }, t)))),
              h(
                'tbody',
                null,
                models.map((m) =>
                  h(
                    'tr',
                    { key: m.id },
                    h(
                      'td',
                      null,
                      h('div', { style: { fontWeight: 600, display: 'flex', alignItems: 'center', gap: '5px', flexWrap: 'wrap' } },
                        m.display_name,
                        m.is_default ? h('span', { className: 'fa-badge fa-badge-active' }, '默认') : null,
                        m.is_builtin ? h('span', { className: 'fa-badge fa-badge-neutral' }, '内置') : null
                      ),
                      h(
                        'div',
                        { style: { display: 'flex', gap: '4px', flexWrap: 'wrap', marginTop: '4px' } },
                        m.is_free_local
                          ? h('span', { className: 'fa-badge fa-badge-teal' }, m.supports_vision ? '免费 · 支持识图' : '内网 · 免费')
                          : h('span', { className: 'fa-badge fa-badge-partial' }, m.supports_vision ? '外部 · 按量 · 识图' : '外部 · 按量'),
                        h('span', { className: 'fa-badge fa-badge-neutral' }, `${Math.round((Number(m.max_context) || 65536) / 1024)}K`)
                      )
                    ),
                    h(
                      'td',
                      null,
                      h('div', { className: 'fa-ext-mono', style: { wordBreak: 'break-all' } }, m.model_id),
                      h('div', { style: { fontSize: '11px', color: 'var(--fa-text-tertiary)', wordBreak: 'break-all' } }, `${m.provider || 'openai_compat'} · ${m.base_url}`)
                    ),
                    h(
                      'td',
                      null,
                      m.has_api_key
                        ? h('span', { className: 'fa-ext-mono' }, m.api_key_masked || '****')
                        : h('span', { style: { color: 'var(--fa-text-tertiary)', fontSize: '12px' } }, m.api_key_ref ? `引用 ${m.api_key_ref}` : '未配置')
                    ),
                    h(
                      'td',
                      null,
                      m.last_test_status === 'ok'
                        ? h('div', null, h('span', { className: 'fa-badge fa-badge-active' }, '连通正常'), h('div', { style: { fontSize: '11px', color: 'var(--fa-text-tertiary)', marginTop: '2px' } }, m.last_test_message || formatBeijingTime(m.last_tested_at)))
                        : m.last_test_status === 'error'
                          ? h('div', null, h('span', { className: 'fa-badge fa-badge-repealed' }, '连通失败'), h('div', { style: { fontSize: '11px', color: 'var(--fa-red)', marginTop: '2px', wordBreak: 'break-word' } }, m.last_test_message || '连接异常'))
                          : h('span', { style: { fontSize: '12px', color: 'var(--fa-text-tertiary)' } }, '未测试')
                    ),
                    h(
                      'td',
                      null,
                      h('button', {
                        type: 'button',
                        className: `fa-ext-switch ${m.is_enabled ? 'on' : ''}`,
                        disabled: busy,
                        title: m.is_enabled ? '点击停用' : '点击启用',
                        onClick: () => handleToggle(m),
                      })
                    ),
                    h(
                      'td',
                      null,
                      h(
                        'div',
                        { style: { display: 'flex', gap: '4px', flexWrap: 'wrap' } },
                        h('button', { className: 'fa-btn-link', disabled: testingId === m.id || busy, onClick: () => handleTest(m) }, testingId === m.id ? '测试中...' : '测试连通'),
                        !m.is_default && m.is_enabled ? h('button', { className: 'fa-btn-link', disabled: busy, onClick: () => handleSetDefault(m) }, '设为默认') : null,
                        h('button', { className: 'fa-btn-link', disabled: busy, onClick: () => openEdit(m) }, '编辑'),
                        !m.is_builtin ? h('button', { className: 'fa-btn-link', style: { color: 'var(--fa-red)' }, disabled: busy, onClick: () => handleDelete(m) }, '删除') : null
                      )
                    )
                  )
                )
              )
            )
          )
        ),
        editModal
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setEditModal(null); } },
              h(
                'div',
                { className: 'fa-modal-card', style: { width: '540px' } },
                h('div', { className: 'fa-modal-head' }, h('span', null, editModal.isNew ? '新增模型配置' : `编辑模型 · ${editModal.display_name}`), h('button', { className: 'fa-icon-close', onClick: () => setEditModal(null) }, h(CloseIcon))),
                h(
                  'div',
                  { className: 'fa-modal-body' },
                  h(
                    'div',
                    { className: 'fa-form-grid', style: { gridTemplateColumns: 'repeat(2, minmax(0, 1fr))' } },
                    h('label', { className: 'fa-field' }, h('span', null, '显示名称 *'), h('input', { className: 'fa-input', placeholder: '如：内网 Qwen3-VL-32B', value: editModal.display_name, onChange: (e) => setEditModal({ ...editModal, display_name: e.target.value }) })),
                    h('label', { className: 'fa-field' }, h('span', null, 'Model ID *'), h('input', { className: 'fa-input', placeholder: '如：Qwen3-VL-32B-Instruct-AWQ', value: editModal.model_id, onChange: (e) => setEditModal({ ...editModal, model_id: e.target.value }) })),
                    h(
                      'label',
                      { className: 'fa-field' },
                      h('span', null, '提供方'),
                      h(
                        'select',
                        { className: 'fa-input', value: editModal.provider, onChange: (e) => setEditModal({ ...editModal, provider: e.target.value }) },
                        h('option', { value: 'vllm' }, 'vllm (OpenAI 兼容)'),
                        h('option', { value: 'deepseek' }, 'deepseek'),
                        h('option', { value: 'openai_compat' }, 'openai_compat')
                      )
                    ),
                    h('label', { className: 'fa-field' }, h('span', null, '上下文上限 (tokens)'), h('input', { className: 'fa-input', type: 'number', value: editModal.max_context, onChange: (e) => setEditModal({ ...editModal, max_context: e.target.value }) })),
                    h('label', { className: 'fa-field fa-field-full' }, h('span', null, '接口地址 (Base URL) *'), h('input', { className: 'fa-input', placeholder: 'http://... 或 https://...', value: editModal.base_url, onChange: (e) => setEditModal({ ...editModal, base_url: e.target.value }) })),
                    h('label', { className: 'fa-field fa-field-full' }, h('span', null, editModal.isNew ? 'API Key' : `API Key（当前：${editModal.api_key_masked || '引用/空'}，留空保持不变）`), h('input', { className: 'fa-input', type: 'password', placeholder: editModal.isNew ? '输入 API Key' : '留空表示保持原 Key 不变', value: editModal.api_key, onChange: (e) => setEditModal({ ...editModal, api_key: e.target.value }) }))
                  ),
                  h(
                    'div',
                    { style: { display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '10px' } },
                    h('label', { className: 'fa-ext-chk' }, h('input', { type: 'checkbox', checked: editModal.supports_vision, onChange: (e) => setEditModal({ ...editModal, supports_vision: e.target.checked }) }), ' 支持多模态识图（Vision）'),
                    h('label', { className: 'fa-ext-chk' }, h('input', { type: 'checkbox', checked: editModal.is_free_local, onChange: (e) => setEditModal({ ...editModal, is_free_local: e.target.checked }) }), ' 内网免费模型（免批量拦截）'),
                    h('label', { className: 'fa-ext-chk' }, h('input', { type: 'checkbox', checked: editModal.is_enabled, onChange: (e) => setEditModal({ ...editModal, is_enabled: e.target.checked }) }), ' 启用该模型'),
                    h('label', { className: 'fa-ext-chk' }, h('input', { type: 'checkbox', checked: editModal.is_default, onChange: (e) => setEditModal({ ...editModal, is_default: e.target.checked }) }), ' 设为全局默认模型')
                  )
                ),
                h(
                  'div',
                  { className: 'fa-modal-foot' },
                  h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setEditModal(null) }, '取消'),
                  h('button', { className: 'fa-btn fa-btn-primary', disabled: busy, onClick: handleSaveModel }, '保存配置')
                )
              )
            )
          : null
      );
    }

    function ExtractorsAdminView({ extractors, models, me, rpc, showToast, busy, setBusy, onReloadExtractors, initialExtId, onClearInitialExt }) {
      const [topSeg, setTopSeg] = useState('extractors'); // 'extractors' | 'variables'
      const [variablesList, setVariablesList] = useState([]);
      const [subView, setSubView] = useState('list'); // 'list' | 'detail'
      const [dirFilter, setDirFilter] = useState('all'); // 'all' | 'standard' | 'report'
      const [dirQuery, setDirQuery] = useState('');
      const [extId, setExtId] = useState('');
      const [detailData, setDetailData] = useState(null); // { extractor, published_config, draft_config, effective_config, chain, versions, doc_count, sample_docs }
      const [tab, setTab] = useState('ku_types'); // 'ku_types' | 'focus_vars' | 'structure' | 'verify' | 'versions'
      const [selectedKuType, setSelectedKuType] = useState('');
      const [focusVarQuery, setFocusVarQuery] = useState('');
      const [focusVarFilter, setFocusVarFilter] = useState('all'); // 'all' | 'checked'
      const [openFocusVarId, setOpenFocusVarId] = useState('');
      const [focusVarDraft, setFocusVarDraft] = useState(null);
      const [ruleGroup, setRuleGroup] = useState('outline');
      const [openFieldKey, setOpenFieldKey] = useState('');
      const [fieldDraft, setFieldDraft] = useState(null);
      const [newFieldMode, setNewFieldMode] = useState(false);
      const [openRuleId, setOpenRuleId] = useState('');
      const [ruleDraft, setRuleDraft] = useState(null);
      const [probeText, setProbeText] = useState('');
      const [probeServerHits, setProbeServerHits] = useState(null);
      const [aiStepId, setAiStepId] = useState('');
      const [moreMenuOpen, setMoreMenuOpen] = useState(false);

      const loadVariables = useCallback(async () => {
        try {
          const res = await rpc('variables.list', {});
          setVariablesList(Array.isArray(res.items) ? res.items : []);
        } catch (_e) {
          setVariablesList([]);
        }
      }, [rpc]);

      useEffect(() => {
        loadVariables();
      }, [loadVariables]);

      // Modals & Drawers
      const [customizeModal, setCustomizeModal] = useState(null); // { parentExt, isBlank }
      const [yamlDrawer, setYamlDrawer] = useState(null); // { yaml, error, line, field }
      const [trialDrawer, setTrialDrawer] = useState(null); // { state: 'pick'|'running'|'done', pickedIds: [], result: null }
      const [publishModal, setPublishModal] = useState(null); // { note, strategy }
      const [diffModal, setDiffModal] = useState(null); // { versionObj, currentConfig }
      const yamlImportRef = useRef(null);
      const promptRef = useRef(null);
      const probeTimerRef = useRef(null);

      const loadExtDetail = useCallback(async (targetId, useDraft = true) => {
        if (!targetId) return;
        try {
          const data = await rpc('extractors.get', { id: targetId, use_draft: useDraft });
          setDetailData(data);
          const ext = data.extractor || {};
          const k = normalizeKind(ext.kind);
          const groups = RULE_GROUP_DEFS[k] || RULE_GROUP_DEFS.report;
          setRuleGroup((prev) => (groups.some((g) => g.id === prev) ? prev : groups[0].id));
          const cfg = data.effective_config || data.draft_config || data.published_config || {};
          const steps = (cfg.ai && Array.isArray(cfg.ai.steps) ? cfg.ai.steps : []);
          if (steps.length > 0) {
            setAiStepId((prev) => (steps.some((s) => s.id === prev) ? prev : steps[0].id));
          }
        } catch (e) {
          showToast('加载抽取器详情失败：' + e.message);
        }
      }, [rpc, showToast]);

      useEffect(() => {
        if (initialExtId) {
          setTopSeg('extractors');
          setExtId(initialExtId);
          setSubView('detail');
          setTab('ku_types');
          loadExtDetail(initialExtId, true);
          if (onClearInitialExt) onClearInitialExt();
        }
      }, [initialExtId, loadExtDetail, onClearInitialExt]);

      useEffect(() => () => {
        if (probeTimerRef.current) clearTimeout(probeTimerRef.current);
      }, []);

      const openExtractor = (id, targetTab = 'ku_types') => {
        setTopSeg('extractors');
        setExtId(id);
        setSubView('detail');
        setTab(targetTab);
        setSelectedKuType('');
        setOpenFocusVarId('');
        setFocusVarDraft(null);
        setOpenFieldKey('');
        setNewFieldMode(false);
        setFieldDraft(null);
        setOpenRuleId('');
        setRuleDraft(null);
        setProbeText('');
        setProbeServerHits(null);
        setMoreMenuOpen(false);
        loadExtDetail(id, true);
      };

      const modelMap = Object.fromEntries((models || []).map((m) => [m.id, m]));
      const enabledModels = (models || []).filter((m) => m.is_enabled);
      const defaultModel = enabledModels.find((m) => m.is_default) || enabledModels[0] || models[0] || null;

      const renderModelBadge = (mid) => {
        const m = modelMap[mid] || modelMap['local_qwen_vl'] || defaultModel;
        if (!m) return h('span', { className: 'fa-badge fa-badge-neutral' }, mid || '默认模型');
        const short = m.display_name || m.model_id;
        return m.is_free_local
          ? h('span', { className: 'fa-badge fa-badge-teal', title: `${m.model_id} · ${m.base_url}` }, `${short} · 免费`)
          : h('span', { className: 'fa-badge fa-badge-neutral', title: m.model_id }, short);
      };

      const saveConfigDraft = async (nextConfig, okMsg = '改动已保存到草稿') => {
        if (!detailData || !detailData.extractor) return;
        setBusy(true);
        try {
          const res = await rpc('extractors.saveDraft', { id: detailData.extractor.id, config: nextConfig });
          if (res && res.detail) {
            setDetailData(res.detail);
          } else {
            await loadExtDetail(detailData.extractor.id, true);
          }
          await onReloadExtractors();
          if (okMsg) showToast(okMsg);
        } catch (e) {
          showToast('保存草稿失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      // Build current editable config clone
      const getCurrentConfig = () => {
        if (!detailData) return {};
        const base = detailData.effective_config || detailData.draft_config || detailData.published_config || {};
        return JSON.parse(JSON.stringify(base));
      };

      // ---- Sub-view A: Overview Directory ----
      if (subView === 'list') {
        const ordered = [];
        const walk = (parentId, depth) => {
          extractors
            .filter((e) => (e.parent_id || null) === parentId)
            .forEach((e) => {
              ordered.push({ ext: e, depth });
              walk(e.id, depth + 1);
            });
        };
        walk(null, 0);
        // Include any orphan extractors whose parent wasn't visited
        const visited = new Set(ordered.map((x) => x.ext.id));
        extractors.forEach((e) => {
          if (!visited.has(e.id)) ordered.push({ ext: e, depth: 0 });
        });

        const q = dirQuery.trim().toLowerCase();
        const filtered = ordered.filter(({ ext }) => {
          const k = normalizeKind(ext.kind);
          if (dirFilter !== 'all' && k !== dirFilter) return false;
          if (q) {
            if (!String(ext.name || '').toLowerCase().includes(q) && !String(ext.id || '').toLowerCase().includes(q)) {
              return false;
            }
          }
          return true;
        });

        const cntStd = extractors.filter((e) => normalizeKind(e.kind) === 'standard').length;
        const cntRep = extractors.filter((e) => normalizeKind(e.kind) === 'report').length;

        return h(
          'div',
          { className: 'fa-ext-wrap' },
          h(
            'div',
            { className: 'fa-ext-hdr' },
            h(
              'div',
              { className: 'fa-ext-hdr-row' },
              h(
                'div',
                { style: { display: 'flex', alignItems: 'center', gap: '14px', flexWrap: 'wrap', minWidth: 0 } },
                h('div', { className: 'fa-ext-title' }, '抽取器配置'),
                h(
                  'div',
                  { className: 'fa-ext-seg', role: 'tablist' },
                  [
                    ['extractors', '抽取器', extractors.length],
                    ['variables', '变量字典', variablesList.length],
                    ['mandatory', '官方强条', ''],
                  ].map(([k, lbl, cnt]) =>
                    h('button', { key: k, type: 'button', role: 'tab', 'aria-selected': topSeg === k, className: `fa-ext-seg-b ${topSeg === k ? 'active' : ''}`, onClick: () => setTopSeg(k) }, lbl, cnt !== '' ? h('span', { className: 'fa-ext-seg-c' }, cnt) : null)
                  )
                )
              ),
              topSeg === 'extractors'
                ? h(
                    'div',
                    { className: 'fa-actions' },
                    h('button', {
                      className: 'fa-btn fa-btn-primary',
                      onClick: () => {
                        const baseRep = extractors.find((e) => e.id === 'rep-gov') || extractors[0] || null;
                        setCustomizeModal({
                          parentExt: baseRep,
                          name: '',
                          kind: 'report',
                          inheritMode: 'inherit',
                        });
                      },
                    }, '＋ 新建抽取器')
                  )
                : null
            )
          ),
          h(
            'div',
            { className: 'fa-ext-body' },
            topSeg === 'mandatory'
              ? h(MandatoryOfficialAdminView, {
                  rpc,
                  showToast,
                  busy,
                  setBusy,
                })
              : topSeg === 'variables'
              ? h(VariablesDictView, {
                  variables: variablesList,
                  onReload: loadVariables,
                  rpc,
                  showToast,
                  busy,
                  setBusy,
                })
              : h(
                  React.Fragment,
                  null,
                  h(
                    'div',
                    { className: 'fa-ext-dir-bar' },
                    h(
                      'div',
                      { className: 'fa-ext-seg' },
                      [
                        ['all', '全部', extractors.length],
                        ['standard', '标准规范', cntStd],
                        ['report', '历史报告', cntRep],
                      ].map(([k, lbl, cnt]) =>
                        h('button', { key: k, className: `fa-ext-seg-b ${dirFilter === k ? 'active' : ''}`, onClick: () => setDirFilter(k) }, lbl, h('span', { className: 'fa-ext-seg-c' }, cnt))
                      )
                    ),
                    h(
                      'div',
                      { className: 'fa-search-wrap', style: { width: '220px', flex: '0 1 220px' } },
                      h(SearchIcon),
                      h('input', {
                        className: 'fa-search-input',
                        value: dirQuery,
                        placeholder: '搜索抽取器…',
                        onChange: (e) => setDirQuery(e.target.value),
                      })
                    )
                  ),
                  h(
                    'div',
                    { className: 'fa-table-card' },
                    h(
                      'table',
                      { className: 'fa-ext-table' },
                      h(
                        'colgroup',
                        null,
                        h('col', { style: { width: '34%' } }),
                        h('col', { style: { width: '13%' } }),
                        h('col', { style: { width: '17%' } }),
                        h('col', { style: { width: '22%' } }),
                        h('col', { style: { width: '14%' } })
                      ),
                      h('thead', null, h('tr', null, ['抽取器', '文档类型', '版本状态', '默认模型', '操作'].map((t) => h('th', { key: t }, t)))),
                      h(
                        'tbody',
                        null,
                        filtered.length === 0
                          ? h('tr', null, h('td', { colSpan: 5, style: { textAlign: 'center', color: 'var(--fa-text-tertiary)', padding: '28px' } }, '暂无匹配的抽取器'))
                          : filtered.map(({ ext, depth }) => {
                              const k = normalizeKind(ext.kind);
                              const hasDraft = Boolean(ext.has_draft || (ext.draft_changes_count && ext.draft_changes_count > 0));
                              return h(
                                'tr',
                                { key: ext.id, className: 'row-click', onClick: () => openExtractor(ext.id) },
                                h(
                                  'td',
                                  null,
                                  h(
                                    'div',
                                    { className: 'fa-ext-inh-indent', style: { paddingLeft: `${depth * 18}px` } },
                                    depth > 0 ? h('span', { className: 'fa-ext-inh-branch' }, '└') : null,
                                    h('span', { style: { fontWeight: 500 } }, ext.name),
                                    ext.is_builtin ? h('span', { className: 'fa-badge fa-badge-neutral' }, '内置') : null,
                                    ext.status === 'disabled' ? h('span', { className: 'fa-badge fa-badge-repealed' }, '已停用') : null
                                  )
                                ),
                                h('td', { style: { color: 'var(--fa-text-secondary)', fontSize: '12px' } }, k === 'report' ? '历史报告' : '标准规范'),
                                h(
                                  'td',
                                  null,
                                  h(
                                    'div',
                                    { style: { display: 'flex', alignItems: 'center', gap: '5px', flexWrap: 'wrap' } },
                                    h('span', { className: 'fa-badge fa-badge-active' }, `v${ext.published_version || 1}`),
                                    hasDraft ? h('span', { className: 'fa-badge fa-badge-partial' }, `草稿 · ${ext.draft_changes_count || 1}`) : null
                                  )
                                ),
                                h(
                                  'td',
                                  null,
                                  h(
                                    'div',
                                    { style: { display: 'flex', alignItems: 'center', gap: '5px', flexWrap: 'wrap' } },
                                    renderModelBadge(ext.default_model_ref || 'local_qwen_vl'),
                                    ext.vision_model_ref && ext.vision_model_ref !== ext.default_model_ref
                                      ? h('span', { className: 'fa-badge fa-badge-neutral', title: '扫描页与复杂表格使用免费内网视觉模型转写' }, '视觉 Qwen3-VL')
                                      : null
                                  )
                                ),
                                h(
                                  'td',
                                  { onClick: (e) => e.stopPropagation() },
                                  h(
                                    'div',
                                    { style: { display: 'flex', gap: '6px' } },
                                    h('button', { className: 'fa-btn-link', onClick: () => openExtractor(ext.id) }, '配置'),
                                    h('button', {
                                      className: 'fa-btn-link',
                                      onClick: () => setCustomizeModal({
                                        parentExt: ext,
                                        name: '',
                                        kind: k,
                                        inheritMode: 'inherit',
                                      }),
                                    }, '定制')
                                  )
                                )
                              );
                            })
                      )
                    )
                  )
                )
          ),
          customizeModal
            ? renderCustomizeModal()
            : null
        );
      }

      function renderCustomizeModal() {
        const cm = customizeModal;
        const parentExt = cm.parentExt;
        return h(
          'div',
          { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setCustomizeModal(null); } },
          h(
            'div',
            { className: 'fa-modal-card', style: { width: '460px' } },
            h('div', { className: 'fa-modal-head' }, h('span', null, parentExt ? `基于「${parentExt.name}」定制` : '新建抽取器'), h('button', { className: 'fa-icon-close', onClick: () => setCustomizeModal(null) }, h(CloseIcon))),
            h(
              'div',
              { className: 'fa-modal-body' },
              h('label', { className: 'fa-field' }, h('span', null, '抽取器名称 *'), h('input', { className: 'fa-input', placeholder: '如：医疗卫生可研、电力行业标准', value: cm.name, onChange: (e) => setCustomizeModal({ ...cm, name: e.target.value }) })),
              !parentExt
                ? h(
                    'label',
                    { className: 'fa-field' },
                    h('span', null, '文档类型'),
                    h('select', { className: 'fa-input', value: cm.kind, onChange: (e) => setCustomizeModal({ ...cm, kind: e.target.value }) }, h('option', { value: 'report' }, '历史报告'), h('option', { value: 'standard' }, '标准规范'))
                  )
                : h(
                    'div',
                    { className: 'fa-field' },
                    h('span', null, '继承方式'),
                    h(
                      'div',
                      { style: { display: 'flex', flexDirection: 'column', gap: '8px', marginTop: '2px' } },
                      [
                        ['inherit', '继承（推荐）', '上级更新时，本级未覆盖的配置自动跟随'],
                        ['standalone', '独立复制', '完全拷贝后独立维护'],
                      ].map(([val, title, desc]) =>
                        h(
                          'div',
                          { key: val, className: `fa-ext-opt ${cm.inheritMode === val ? 'on' : ''}`, onClick: () => setCustomizeModal({ ...cm, inheritMode: val }) },
                          h('span', { className: 'fa-ext-radio' }),
                          h('div', null, h('div', { className: 'fa-ext-opt-t' }, title), h('div', { className: 'fa-ext-opt-d' }, desc))
                        )
                      )
                    )
                  )
            ),
            h(
              'div',
              { className: 'fa-modal-foot' },
              h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setCustomizeModal(null) }, '取消'),
              h(
                'button',
                {
                  className: 'fa-btn fa-btn-primary',
                  disabled: busy || !cm.name.trim(),
                  onClick: async () => {
                    setBusy(true);
                    try {
                      const res = await rpc('extractors.create', {
                        name: cm.name.trim(),
                        kind: parentExt ? normalizeKind(parentExt.kind) : cm.kind,
                        parent_id: parentExt ? parentExt.id : null,
                        inherit_mode: cm.inheritMode,
                        scope: {},
                      });
                      setCustomizeModal(null);
                      await onReloadExtractors();
                      const createdId = (res.extractor && res.extractor.id) || (res.detail && res.detail.extractor && res.detail.extractor.id);
                      if (createdId) openExtractor(createdId, 'fields');
                      showToast(cm.inheritMode === 'inherit' ? '已创建定制抽取器' : '已复制为独立抽取器');
                    } catch (e) {
                      showToast('创建失败：' + e.message);
                    } finally {
                      setBusy(false);
                    }
                  },
                },
                '创建'
              )
            )
          )
        );
      }

      // ---- Sub-view B: Extractor Detail Editor ----
      if (!detailData || !detailData.extractor) {
        return h('div', { className: 'fa-empty-state' }, '正在加载抽取器配置...');
      }

      const ext = detailData.extractor;
      const extKind = normalizeKind(ext.kind);
      const kindLabel = extKind === 'report' ? '历史报告' : '标准规范';
      const cfg = getCurrentConfig();
      const fieldsList = Array.isArray(cfg.fields) ? cfg.fields : [];
      const rulesObj = cfg.rules || {};
      const colorSemantics = Array.isArray(rulesObj.color_semantics) && rulesObj.color_semantics.length > 0
        ? rulesObj.color_semantics
        : (Array.isArray(cfg.color_semantics) && cfg.color_semantics.length > 0 ? cfg.color_semantics : COLOR_SEMANTIC_DEFAULTS);
      const skeletonsList = Array.isArray(rulesObj.skeletons)
        ? rulesObj.skeletons
        : (Array.isArray(cfg.skeletons) ? cfg.skeletons : []);
      const aiObj = cfg.ai || { auto_refine: true, paid_batch_confirm_over: 5, max_tokens_per_doc: 16000, steps: [] };
      const aiSteps = Array.isArray(aiObj.steps) ? aiObj.steps : [];
      const verifyObj = cfg.verify || {};
      const chain = Array.isArray(detailData.chain) ? detailData.chain : [ext];
      const versions = Array.isArray(detailData.versions) ? detailData.versions : [];
      const parentExt = ext.parent_id ? extractors.find((x) => x.id === ext.parent_id) : null;
      const hasDraft = Boolean(ext.has_draft || (ext.draft_changes_count && ext.draft_changes_count > 0) || detailData.draft_config);
      const docCount = detailData.doc_count ?? ext.doc_count ?? 0;
      const primaryStep = aiSteps.find((s) => s.id === 'rules' || s.id === 'derive') || aiSteps[0];
      const defaultStepModelRef = (primaryStep && primaryStep.model_ref) || ext.default_model_ref || 'local_qwen_vl';
      const activeStep = aiSteps.find((s) => s.id === aiStepId) || aiSteps[0] || null;
      const groups = RULE_GROUP_DEFS[extKind] || RULE_GROUP_DEFS.report;
      const curGroupDef = groups.find((g) => g.id === ruleGroup) || groups[0];

      const ruleTotalCount = groups.reduce((acc, g) => {
        if (g.mode === 'colors') return acc + colorSemantics.length;
        if (g.mode === 'skeleton') return acc + skeletonsList.length;
        return acc + ((rulesObj[g.id] || []).length);
      }, 0);

      const srcBadge = (src, fromName) => {
        if (src === 'new') return h('span', { className: 'fa-ext-src' }, h('i', { className: 'i-new' }), '本级新增');
        if (src === 'ovr' || src === 'override') return h('span', { className: 'fa-ext-src' }, h('i', { className: 'i-ovr' }), '已覆盖');
        return h('span', { className: 'fa-ext-src', title: fromName ? `继承自 ${fromName}` : '' }, h('i', { className: 'i-inh' }), '继承');
      };

      const defaultKuKeys = extKind === 'report' ? REPORT_KU_DEFAULTS : STANDARD_KU_DEFAULTS;
      const kuTypesList = Array.isArray(cfg.knowledge_types) && cfg.knowledge_types.length > 0
        ? cfg.knowledge_types
        : defaultKuKeys.map((kt) => ({ type: kt, enabled: true, prompt: '' }));
      const activeKuItem = kuTypesList.find((x) => x.type === selectedKuType) || kuTypesList[0] || null;
      const enabledKuCount = kuTypesList.filter((x) => x.enabled !== false).length;
      const focusVarsList = Array.isArray(cfg.focus_variables) ? cfg.focus_variables : [];
      const focusVarMap = Object.fromEntries(focusVarsList.map((fv) => [typeof fv === 'string' ? fv : fv.var_id, typeof fv === 'string' ? { var_id: fv } : fv]));

      // ---- New Tab 1: 知识类型 (Section 11.3) ----
      const renderKuTypesTab = () => {
        const updateKuType = (typeKey, patch, msg) => {
          const c = getCurrentConfig();
          const baseList = Array.isArray(c.knowledge_types) && c.knowledge_types.length > 0
            ? c.knowledge_types.slice()
            : defaultKuKeys.map((kt) => ({ type: kt, enabled: true, prompt: '' }));
          const idx = baseList.findIndex((x) => x.type === typeKey);
          if (idx >= 0) baseList[idx] = { ...baseList[idx], ...patch };
          else baseList.push({ type: typeKey, enabled: true, prompt: '', ...patch });
          c.knowledge_types = baseList;
          saveConfigDraft(c, msg);
        };

        const insertKuVar = (varName) => {
          if (!activeKuItem) return;
          const token = `{{${varName}}}`;
          const el = promptRef.current;
          const curVal = activeKuItem.prompt || '';
          let nextVal = curVal + token;
          if (el && typeof el.selectionStart === 'number') {
            const st = el.selectionStart;
            const en = el.selectionEnd;
            nextVal = curVal.slice(0, st) + token + curVal.slice(en);
            setTimeout(() => { el.focus(); el.setSelectionRange(st + token.length, st + token.length); }, 0);
          }
          const c = getCurrentConfig();
          const baseList = Array.isArray(c.knowledge_types) && c.knowledge_types.length > 0
            ? c.knowledge_types.slice()
            : defaultKuKeys.map((kt) => ({ type: kt, enabled: true, prompt: '' }));
          c.knowledge_types = baseList.map((x) => (x.type === activeKuItem.type ? { ...x, prompt: nextVal } : x));
          setDetailData((prev) => prev ? { ...prev, effective_config: c } : prev);
        };

        const curTextModelRef = defaultStepModelRef;
        const updateAllStepsModel = (mref) => {
          const c = getCurrentConfig();
          const steps = Array.isArray(c.ai && c.ai.steps) ? c.ai.steps.slice() : [];
          c.ai = {
            ...(c.ai || { auto_refine: true }),
            steps: steps.map((st) => ({ ...st, model_ref: mref })),
          };
          saveConfigDraft(c, '已更新抽取执行模型');
        };

        return h(
          React.Fragment,
          null,
          h(
            'div',
            { className: 'fa-ext-card', style: { marginBottom: '14px' } },
            h(
              'div',
              { className: 'fa-ext-card-b fa-ext-ai-top' },
              h(
                'div',
                { style: { display: 'flex', alignItems: 'center', gap: '10px' } },
                h('button', {
                  type: 'button',
                  className: `fa-ext-switch ${aiObj.auto_refine !== false ? 'on' : ''}`,
                  disabled: busy,
                  onClick: () => {
                    const c = getCurrentConfig();
                    c.ai = { ...(c.ai || {}), auto_refine: !(aiObj.auto_refine !== false) };
                    saveConfigDraft(c, '已更新自动抽取开关');
                  },
                }),
                h('span', { style: { fontWeight: 500, fontSize: '13px' } }, '上传后自动抽取')
              ),
              h(
                'div',
                { style: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' } },
                h('span', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, '文本抽取模型'),
                h(
                  'select',
                  {
                    className: 'fa-ext-sel',
                    value: curTextModelRef,
                    disabled: busy,
                    onChange: (e) => updateAllStepsModel(e.target.value),
                  },
                  enabledModels.map((mo) =>
                    h('option', { key: mo.id, value: mo.id }, `${mo.display_name}（${mo.is_free_local ? '内网免费' : '外部按量'}）`)
                  )
                )
              )
            )
          ),
          activeKuItem
            ? h(
                'div',
                { className: 'fa-ext-ai-grid' },
                h(
                  'div',
                  null,
                  kuTypesList.map((kt, idx) => {
                    const meta = KU_TYPE_META[kt.type] || { label: kt.type };
                    const isOn = kt.enabled !== false;
                    return h(
                      'div',
                      {
                        key: kt.type,
                        className: `fa-ext-ai-task ${kt.type === activeKuItem.type ? 'active' : ''}`,
                        onClick: () => setSelectedKuType(kt.type),
                      },
                      h('span', { className: 'fa-ext-ai-step' }, idx + 1),
                      h(
                        'div',
                        { style: { flex: 1, minWidth: 0 } },
                        h('div', { className: 'nm' }, meta.label),
                        h('div', { className: 'ds' }, kt.type)
                      ),
                      h('button', {
                        type: 'button',
                        className: `fa-ext-switch ${isOn ? 'on' : ''}`,
                        disabled: busy,
                        onClick: (e) => {
                          e.stopPropagation();
                          updateKuType(kt.type, { enabled: !isOn }, isOn ? `已关闭「${meta.label}」` : `已开启「${meta.label}」`);
                        },
                      })
                    );
                  })
                ),
                h(
                  'div',
                  { style: { minWidth: 0 } },
                  h(
                    'div',
                    { className: 'fa-ext-prompt' },
                    h(
                      'div',
                      { className: 'fa-ext-prompt-bar' },
                      h(
                        'div',
                        { className: 'fa-ext-vars' },
                        h('span', { className: 'fa-ext-muted', style: { marginRight: '2px' } }, '插入变量'),
                        AI_VAR_CHIPS.map((vn) =>
                          h('button', { key: vn, type: 'button', className: 'fa-ext-var', onClick: () => insertKuVar(vn) }, `{{${vn}}}`)
                        )
                      )
                    ),
                    h('textarea', {
                      ref: promptRef,
                      placeholder: '留空使用引擎内置默认提示词模板，或在此自定义该知识类型的抽取提示词…',
                      value: activeKuItem.prompt || '',
                      onChange: (e) => {
                        const val = e.target.value;
                        const c = getCurrentConfig();
                        const baseList = Array.isArray(c.knowledge_types) && c.knowledge_types.length > 0
                          ? c.knowledge_types.slice()
                          : defaultKuKeys.map((kt) => ({ type: kt, enabled: true, prompt: '' }));
                        c.knowledge_types = baseList.map((x) => (x.type === activeKuItem.type ? { ...x, prompt: val } : x));
                        setDetailData((prev) => prev ? { ...prev, effective_config: c } : prev);
                      },
                    })
                  ),
                  h(
                    'div',
                    { style: { display: 'flex', justifyContent: 'flex-end', marginTop: '8px' } },
                    h('button', {
                      type: 'button',
                      className: 'fa-btn fa-btn-primary fa-btn-sm',
                      disabled: busy,
                      onClick: () => updateKuType(activeKuItem.type, { prompt: activeKuItem.prompt || '' }, '提示词已保存到草稿'),
                    }, '保存提示词到草稿')
                  ),
                  h(
                    'details',
                    { className: 'fa-ext-schema', open: true },
                    h('summary', null, h('span', null, `输出结构 · ${activeKuItem.type}（只读）`), h('span', { className: 'fa-ext-muted' }, '展开 / 收起')),
                    h('pre', null, KU_SCHEMA_PREVIEWS[activeKuItem.type] || '{}')
                  )
                )
              )
            : null
        );
      };

      // ---- New Tab 2: 关注变量 (Section 11.3, from global variable dictionary) ----
      const renderFocusVarsTab = () => {
        const activeVars = variablesList.filter((v) => v.status === 'active');
        const q = focusVarQuery.trim().toLowerCase();
        const filteredVars = activeVars.filter((v) => {
          const isChecked = Boolean(focusVarMap[v.id]);
          if (focusVarFilter === 'checked' && !isChecked) return false;
          if (q) {
            const hay = `${v.id} ${v.name_zh} ${(v.aliases || []).join(' ')} ${(v.domain_tags || []).join(' ')}`.toLowerCase();
            if (!hay.includes(q)) return false;
          }
          return true;
        });

        const toggleFocusVar = (v) => {
          const c = getCurrentConfig();
          const list = Array.isArray(c.focus_variables) ? c.focus_variables.map((x) => (typeof x === 'string' ? { var_id: x } : { ...x })) : [];
          const exists = list.some((x) => x.var_id === v.id);
          c.focus_variables = exists ? list.filter((x) => x.var_id !== v.id) : [...list, { var_id: v.id }];
          saveConfigDraft(c, exists ? `已取消关注「${v.name_zh}」` : `已加入关注「${v.name_zh}」`);
        };

        const openOverride = (v) => {
          if (openFocusVarId === v.id) {
            setOpenFocusVarId('');
            setFocusVarDraft(null);
            return;
          }
          const cur = focusVarMap[v.id] || { var_id: v.id };
          setOpenFocusVarId(v.id);
          setFocusVarDraft({
            var_id: v.id,
            aliasesStr: Array.isArray(cur.aliases_override) ? cur.aliases_override.join('，') : (v.aliases || []).join('，'),
            rangeStr: Array.isArray(cur.valid_range_override) ? `${cur.valid_range_override[0]} - ${cur.valid_range_override[1]}` : (Array.isArray(v.valid_range) ? `${v.valid_range[0]} - ${v.valid_range[1]}` : ''),
          });
        };

        const saveOverride = () => {
          if (!focusVarDraft) return;
          const parsedRange = parseFieldRangeInput(focusVarDraft.rangeStr);
          if (parsedRange === undefined) {
            showToast('合理区间格式应为「最小值 - 最大值」（如 0 - 100）');
            return;
          }
          const alList = focusVarDraft.aliasesStr.split(/[,，、;]+/).map((s) => s.trim()).filter(Boolean);
          const c = getCurrentConfig();
          const list = Array.isArray(c.focus_variables) ? c.focus_variables.map((x) => (typeof x === 'string' ? { var_id: x } : { ...x })) : [];
          const entry = { var_id: focusVarDraft.var_id, aliases_override: alList, valid_range_override: parsedRange };
          const idx = list.findIndex((x) => x.var_id === focusVarDraft.var_id);
          if (idx >= 0) list[idx] = entry;
          else list.push(entry);
          c.focus_variables = list;
          setOpenFocusVarId('');
          setFocusVarDraft(null);
          saveConfigDraft(c, '已保存变量覆盖配置到草稿');
        };

        return h(
          React.Fragment,
          null,
          h(
            'div',
            { className: 'fa-ext-dir-bar' },
            h(
              'div',
              { className: 'fa-ext-seg' },
              [
                ['all', '全部字典变量', activeVars.length],
                ['checked', '已关注', focusVarsList.length],
              ].map(([k, lbl, cnt]) =>
                h('button', { key: k, type: 'button', className: `fa-ext-seg-b ${focusVarFilter === k ? 'active' : ''}`, onClick: () => setFocusVarFilter(k) }, lbl, h('span', { className: 'fa-ext-seg-c' }, cnt))
              )
            ),
            h(
              'div',
              { className: 'fa-search-wrap', style: { width: '220px', flex: '0 1 220px' } },
              h(SearchIcon),
              h('input', {
                className: 'fa-search-input',
                value: focusVarQuery,
                placeholder: '搜索全局变量…',
                onChange: (e) => setFocusVarQuery(e.target.value),
              })
            )
          ),
          h(
            'div',
            { className: 'fa-table-card' },
            h(
              'table',
              { className: 'fa-ext-table' },
              h(
                'colgroup',
                null,
                h('col', { style: { width: '8%' } }),
                h('col', { style: { width: '24%' } }),
                h('col', { style: { width: '28%' } }),
                h('col', { style: { width: '10%' } }),
                h('col', { style: { width: '16%' } }),
                h('col', { style: { width: '14%' } })
              ),
              h('thead', null, h('tr', null, ['关注', '变量', '别名', '单位', '合理区间', '操作'].map((t) => h('th', { key: t }, t)))),
              h(
                'tbody',
                null,
                filteredVars.length === 0
                  ? h('tr', null, h('td', { colSpan: 6, style: { textAlign: 'center', color: 'var(--fa-text-tertiary)', padding: '24px' } }, '暂无匹配变量'))
                  : filteredVars.map((v) => {
                      const entry = focusVarMap[v.id];
                      const checked = Boolean(entry);
                      const effAliases = (entry && Array.isArray(entry.aliases_override) && entry.aliases_override.length > 0) ? entry.aliases_override : (v.aliases || []);
                      const effRange = (entry && entry.valid_range_override !== undefined) ? entry.valid_range_override : v.valid_range;
                      const isOpen = openFocusVarId === v.id && focusVarDraft;
                      return h(
                        React.Fragment,
                        { key: v.id },
                        h(
                          'tr',
                          null,
                          h('td', null, h('button', { type: 'button', className: `fa-ext-switch ${checked ? 'on' : ''}`, disabled: busy, onClick: () => toggleFocusVar(v) })),
                          h('td', null, h('div', { style: { fontWeight: 500 } }, v.name_zh), h('div', { style: { fontSize: '11px', fontFamily: 'ui-monospace, Menlo, monospace', color: 'var(--fa-text-tertiary)' } }, v.id)),
                          h('td', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)', wordBreak: 'break-word' } }, effAliases.slice(0, 4).join('、') || '—'),
                          h('td', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, v.unit || '—'),
                          h('td', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, normalizeFieldRange(effRange)),
                          h('td', null, checked ? h('button', { type: 'button', className: 'fa-btn-link', onClick: () => openOverride(v) }, isOpen ? '收起' : '覆盖别名/区间') : h('span', { style: { fontSize: '11.5px', color: 'var(--fa-text-tertiary)' } }, '—'))
                        ),
                        isOpen
                          ? h(
                              'tr',
                              null,
                              h(
                                'td',
                                { colSpan: 6, className: 'fa-ext-field-edit-td' },
                                h(
                                  'div',
                                  { style: { display: 'grid', gridTemplateColumns: '1.5fr 1fr auto', gap: '10px', alignItems: 'end' } },
                                  h('label', { className: 'fa-field' }, h('span', null, '自定义别名覆盖（逗号分隔）'), h('input', { className: 'fa-input', value: focusVarDraft.aliasesStr, onChange: (e) => setFocusVarDraft({ ...focusVarDraft, aliasesStr: e.target.value }) })),
                                  h('label', { className: 'fa-field' }, h('span', null, '合理区间覆盖'), h('input', { className: 'fa-input', placeholder: 'min - max', value: focusVarDraft.rangeStr, onChange: (e) => setFocusVarDraft({ ...focusVarDraft, rangeStr: e.target.value }) })),
                                  h('div', { style: { display: 'flex', gap: '6px' } },
                                    h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => { setOpenFocusVarId(''); setFocusVarDraft(null); } }, '取消'),
                                    h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: saveOverride }, '保存')
                                  )
                                )
                              )
                            )
                          : null
                      );
                    })
              )
            )
          )
        );
      };

      // ---- Tab 1 (legacy helper preserved): 抽取字段 ----
      const renderFieldsTab = () => {
        const startEditField = (f) => {
          if (openFieldKey === f.key && !newFieldMode) {
            setOpenFieldKey('');
            setFieldDraft(null);
            return;
          }
          setNewFieldMode(false);
          setOpenFieldKey(f.key);
          setFieldDraft({
            key: f.key,
            name: f.name || '',
            type: f.type || 'float',
            unit: f.unit || '—',
            rangeStr: normalizeFieldRange(f.range),
            section: f.section || f.sec || '—',
            synonyms: Array.isArray(f.synonyms) ? f.synonyms.slice() : (Array.isArray(f.syn) ? f.syn.slice() : []),
            _origRange: f.range,
            _src: normalizeSrc(f),
          });
        };

        const startAddField = () => {
          setNewFieldMode(true);
          setOpenFieldKey('__new__');
          setFieldDraft({
            key: '',
            name: '',
            type: 'float',
            unit: '',
            rangeStr: '',
            section: 'sec.03',
            synonyms: [],
            _isNew: true,
          });
        };

        const saveFieldDraft = async () => {
          if (!fieldDraft || !fieldDraft.key.trim() || !fieldDraft.name.trim()) {
            showToast('请填写字段键 (key) 和显示名称');
            return;
          }
          const parsedRange = parseFieldRangeInput(fieldDraft.rangeStr);
          if (parsedRange === undefined) {
            showToast('合理区间格式应为「最小值 - 最大值」（如 0 - 100），留空则不限制');
            return;
          }
          const c = getCurrentConfig();
          const curFields = Array.isArray(c.fields) ? c.fields.slice() : [];
          const nextObj = {
            key: fieldDraft.key.trim(),
            name: fieldDraft.name.trim(),
            type: fieldDraft.type || 'float',
            unit: fieldDraft.unit.trim() || '—',
            range: parsedRange,
            section: fieldDraft.section.trim() || '—',
            synonyms: fieldDraft.synonyms || [],
          };
          const idx = curFields.findIndex((x) => x.key === nextObj.key);
          if (idx >= 0) {
            curFields[idx] = { ...curFields[idx], ...nextObj };
          } else {
            curFields.push(nextObj);
          }
          c.fields = curFields;
          setOpenFieldKey('');
          setNewFieldMode(false);
          setFieldDraft(null);
          await saveConfigDraft(c, '字段改动已保存到草稿');
        };

        const deleteField = async (key) => {
          const c = getCurrentConfig();
          c.fields = (c.fields || []).filter((x) => x.key !== key);
          setOpenFieldKey('');
          setFieldDraft(null);
          await saveConfigDraft(c, '已删除字段并保存到草稿');
        };

        return h(
          React.Fragment,
          null,
          h(
            'div',
            { className: 'fa-ext-sec-t', style: { marginTop: 0 } },
            h('span', null, '抽取字段'),
            h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', disabled: busy, onClick: startAddField }, '＋ 新增字段')
          ),
          newFieldMode && fieldDraft
            ? h(
                'div',
                { className: 'fa-edit-card', style: { marginBottom: '12px' } },
                h('div', { style: { fontWeight: 600, fontSize: '12.5px' } }, '新增抽取字段'),
                h(
                  'div',
                  { className: 'fa-ext-fe-grid' },
                  h('label', { className: 'fa-field' }, h('span', null, '字段键 (key) *'), h('input', { className: 'fa-input', placeholder: '如：playground_m2', value: fieldDraft.key, onChange: (e) => setFieldDraft({ ...fieldDraft, key: e.target.value }) })),
                  h('label', { className: 'fa-field' }, h('span', null, '显示名称 *'), h('input', { className: 'fa-input', placeholder: '如：运动场地面积', value: fieldDraft.name, onChange: (e) => setFieldDraft({ ...fieldDraft, name: e.target.value }) })),
                  h(
                    'label',
                    { className: 'fa-field' },
                    h('span', null, '类型'),
                    h('select', { className: 'fa-input', value: fieldDraft.type, onChange: (e) => setFieldDraft({ ...fieldDraft, type: e.target.value }) }, FIELD_TYPE_OPTIONS.map(([v, l]) => h('option', { key: v, value: v }, l)))
                  ),
                  h('label', { className: 'fa-field' }, h('span', null, '单位'), h('input', { className: 'fa-input', placeholder: '如：m²', value: fieldDraft.unit, onChange: (e) => setFieldDraft({ ...fieldDraft, unit: e.target.value }) })),
                  h('label', { className: 'fa-field' }, h('span', null, '合理区间'), h('input', { className: 'fa-input', placeholder: '如：6 – 72 或 > 0', value: fieldDraft.rangeStr, onChange: (e) => setFieldDraft({ ...fieldDraft, rangeStr: e.target.value }) })),
                  h('label', { className: 'fa-field' }, h('span', null, '对应写作章节'), h('input', { className: 'fa-input', placeholder: '如：sec.03', value: fieldDraft.section, onChange: (e) => setFieldDraft({ ...fieldDraft, section: e.target.value }) }))
                ),
                h('div', { className: 'fa-field' }, h('span', null, '原文同义词（表头或正文命中任一即抽取为本字段）'), h(TagBox, { values: fieldDraft.synonyms, placeholder: '输入同义词后回车', onChange: (next) => setFieldDraft({ ...fieldDraft, synonyms: next }) })),
                h('div', { className: 'fa-form-actions' }, h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => { setNewFieldMode(false); setFieldDraft(null); setOpenFieldKey(''); } }, '取消'), h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: saveFieldDraft }, '保存到草稿'))
              )
            : null,
          h(
            'div',
            { className: 'fa-table-card' },
            h(
              'table',
              { className: 'fa-ext-table' },
              h(
                'colgroup',
                null,
                h('col', { style: { width: '17%' } }),
                h('col', { style: { width: '9%' } }),
                h('col', { style: { width: '8%' } }),
                h('col', { style: { width: '28%' } }),
                h('col', { style: { width: '16%' } }),
                h('col', { style: { width: '13%' } }),
                h('col', { style: { width: '9%' } })
              ),
              h('thead', null, h('tr', null, ['字段', '类型', '单位', '原文同义词', '合理区间', '写作章节', '来源'].map((t) => h('th', { key: t }, t)))),
              h(
                'tbody',
                null,
                fieldsList.map((f) => {
                  const isOpen = openFieldKey === f.key && !newFieldMode && fieldDraft;
                  const syns = Array.isArray(f.synonyms) ? f.synonyms : (Array.isArray(f.syn) ? f.syn : []);
                  const srcVal = normalizeSrc(f);
                  return h(
                    React.Fragment,
                    { key: f.key },
                    h(
                      'tr',
                      { className: 'row-click', onClick: () => startEditField(f) },
                      h('td', null, h('div', { style: { fontWeight: 500 } }, f.name), h('div', { className: 'fa-ext-mono' }, f.key)),
                      h('td', null, FIELD_TYPE_LABELS[f.type] || f.type || '数值'),
                      h('td', null, f.unit || '—'),
                      h('td', null, h('div', { style: { display: 'flex', flexWrap: 'wrap', gap: '4px' } }, syns.map((s, si) => h('span', { key: si, className: 'fa-ext-chip gray' }, s)))),
                      h('td', { style: { fontSize: '12px' } }, normalizeFieldRange(f.range)),
                      h('td', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, formatChapter(f.section || f.sec)),
                      h('td', null, srcBadge(srcVal, srcFrom(f)))
                    ),
                    isOpen
                      ? h(
                          'tr',
                          null,
                          h(
                            'td',
                            { colSpan: 7, className: 'fa-ext-field-edit-td' },
                            h(
                              'div',
                              { className: 'fa-ext-fe-grid' },
                              h('label', { className: 'fa-field' }, h('span', null, '显示名称'), h('input', { className: 'fa-input', value: fieldDraft.name, onChange: (e) => setFieldDraft({ ...fieldDraft, name: e.target.value }) })),
                              h('label', { className: 'fa-field' }, h('span', null, '类型'), h('select', { className: 'fa-input', value: fieldDraft.type, onChange: (e) => setFieldDraft({ ...fieldDraft, type: e.target.value }) }, FIELD_TYPE_OPTIONS.map(([v, l]) => h('option', { key: v, value: v }, l)))),
                              h('label', { className: 'fa-field' }, h('span', null, '单位'), h('input', { className: 'fa-input', value: fieldDraft.unit, onChange: (e) => setFieldDraft({ ...fieldDraft, unit: e.target.value }) })),
                              h('label', { className: 'fa-field' }, h('span', null, '合理区间'), h('input', { className: 'fa-input', value: fieldDraft.rangeStr, onChange: (e) => setFieldDraft({ ...fieldDraft, rangeStr: e.target.value }) })),
                              h('label', { className: 'fa-field' }, h('span', null, '对应写作章节'), h('input', { className: 'fa-input', value: fieldDraft.section, onChange: (e) => setFieldDraft({ ...fieldDraft, section: e.target.value }) }))
                            ),
                            h('div', { className: 'fa-field', style: { marginTop: '10px' } }, h('span', null, '原文同义词（表头或正文命中任一即抽取为本字段）'), h(TagBox, { values: fieldDraft.synonyms, placeholder: '输入同义词后回车', onChange: (next) => setFieldDraft({ ...fieldDraft, synonyms: next }) })),
                            h(
                              'div',
                              { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '10px' } },
                              srcVal === 'new' || ext.inherit_mode === 'standalone' || !ext.parent_id
                                ? h('button', { className: 'fa-btn fa-btn-danger fa-btn-sm', disabled: busy, onClick: () => deleteField(f.key) }, '删除字段')
                                : h('span', { className: 'fa-ext-muted' }, '修改继承字段将在本级生成覆盖'),
                              h(
                                'div',
                                { style: { display: 'flex', gap: '6px' } },
                                h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => { setOpenFieldKey(''); setFieldDraft(null); } }, '取消'),
                                h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: saveFieldDraft }, '保存到草稿')
                              )
                            )
                          )
                        )
                      : null
                  );
                })
              )
            )
          )
        );
      };

      // ---- Tab 3: 识别规则（横向分组胶囊 + 试一试，绝无第3列竖栏） ----
      const handleProbeChange = (val) => {
        setProbeText(val);
        if (probeTimerRef.current) clearTimeout(probeTimerRef.current);
        if (!val.trim()) {
          setProbeServerHits(null);
          return;
        }
        probeTimerRef.current = setTimeout(async () => {
          try {
            const res = await rpc('extractors.probe', {
              id: ext.id,
              group: ruleGroup,
              text: val,
              use_draft: true,
            });
            setProbeServerHits(new Set(res.matched_rule_ids || (res.hits || []).map((x) => x.id)));
          } catch (_e) {
            setProbeServerHits(null);
          }
        }, 160);
      };

      const renderRulesTab = () => {
        const countOf = (gDef) => {
          if (gDef.mode === 'colors') return colorSemantics.length;
          if (gDef.mode === 'skeleton') return skeletonsList.length;
          return (rulesObj[gDef.id] || []).length;
        };

        const pillsEl = h(
          'div',
          { className: 'fa-ext-seg' },
          groups.map((gDef) =>
            h(
              'button',
              {
                key: gDef.id,
                className: `fa-ext-seg-b ${gDef.id === curGroupDef.id ? 'active' : ''}`,
                onClick: () => {
                  setRuleGroup(gDef.id);
                  setOpenRuleId('');
                  setRuleDraft(null);
                  setProbeText('');
                  setProbeServerHits(null);
                },
              },
              gDef.name,
              h('span', { className: 'fa-ext-seg-c' }, countOf(gDef))
            )
          )
        );

        // Mode 1: Fixed 4-Color Semantics Table
        if (curGroupDef.mode === 'colors') {
          const updateColor = (colorKey, patch) => {
            const c = getCurrentConfig();
            const rObj = c.rules && typeof c.rules === 'object' ? c.rules : {};
            const baseColors = Array.isArray(rObj.color_semantics) && rObj.color_semantics.length > 0
              ? rObj.color_semantics
              : (Array.isArray(c.color_semantics) && c.color_semantics.length > 0 ? c.color_semantics : COLOR_SEMANTIC_DEFAULTS);
            const curColors = baseColors.map((x) => ({ ...x }));
            const idx = curColors.findIndex((x) => x.color === colorKey || x.key === colorKey);
            if (idx >= 0) {
              curColors[idx] = { ...curColors[idx], ...patch, source: 'overridden' };
            }
            c.rules = { ...rObj, color_semantics: curColors };
            delete c.color_semantics;
            saveConfigDraft(c, '高亮语义已保存到草稿');
          };

          return h(
            React.Fragment,
            null,
            h('div', { className: 'fa-ext-re-bar' }, pillsEl),
            h(
              'div',
              { className: 'fa-table-card' },
              h(
                'table',
                { className: 'fa-ext-table' },
                h(
                  'colgroup',
                  null,
                  h('col', { style: { width: '18%' } }),
                  h('col', { style: { width: '24%' } }),
                  h('col', { style: { width: '36%' } }),
                  h('col', { style: { width: '12%' } }),
                  h('col', { style: { width: '10%' } })
                ),
                h('thead', null, h('tr', null, ['Word 高亮颜色', '归类来源角色', '写作时处理方式', '来源', '启用'].map((t) => h('th', { key: t }, t)))),
                h(
                  'tbody',
                  null,
                  colorSemantics.map((cs) => {
                    const cKey = cs.color || cs.key;
                    const def = COLOR_SEMANTIC_DEFAULTS.find((d) => d.color === cKey) || {};
                    const isOn = cs.enabled !== false && cs.on !== false;
                    return h(
                      'tr',
                      { key: cKey },
                      h('td', null, h('span', { className: 'fa-ext-hl-swatch' }, h('span', { className: 'fa-ext-hl-box', style: { background: cs.sw || def.sw || '#eee' } }), cs.name || def.name || cKey)),
                      h(
                        'td',
                        null,
                        h(
                          'select',
                          {
                            className: 'fa-ext-sel',
                            style: { width: '100%' },
                            value: cs.role || def.role || '输入数据',
                            disabled: busy,
                            onChange: (e) => updateColor(cKey, { role: e.target.value }),
                          },
                          COLOR_ROLES.map((r) => h('option', { key: r, value: r }, r))
                        )
                      ),
                      h('td', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, cs.usage || def.usage || ''),
                      h('td', null, srcBadge(normalizeSrc(cs), srcFrom(cs))),
                      h(
                        'td',
                        null,
                        h('button', {
                          type: 'button',
                          className: `fa-ext-switch ${isOn ? 'on' : ''}`,
                          disabled: busy,
                          onClick: () => updateColor(cKey, { enabled: !isOn }),
                        })
                      )
                    );
                  })
                )
              )
            )
          );
        }

        // Mode 2: Structured Writing Skeletons (3-col tag cards)
        if (curGroupDef.mode === 'skeleton') {
          const updateSkeleton = (idx, patch) => {
            const c = getCurrentConfig();
            const nextList = skeletonsList.map((s, si) => {
              if (si !== idx) return { ...s };
              const prevSrc = normalizeSrc(s);
              return { ...s, ...patch, source: prevSrc === 'inh' ? 'overridden' : (s.source || 'local') };
            });
            c.rules = { ...(c.rules || {}), skeletons: nextList };
            delete c.skeletons;
            saveConfigDraft(c, '写作骨架已保存到草稿');
          };

          const addSkeletonCard = () => {
            const c = getCurrentConfig();
            const nextList = skeletonsList.slice();
            nextList.unshift({
              id: `sk_${Date.now()}`,
              section: 'sec.05.2.2',
              structure: [],
              dimensions: [],
              tables: [],
              source: 'local',
            });
            c.rules = { ...(c.rules || {}), skeletons: nextList };
            delete c.skeletons;
            saveConfigDraft(c, '已新增章节骨架卡片');
          };

          const removeSkeletonCard = (idx) => {
            const c = getCurrentConfig();
            const nextList = skeletonsList.filter((_, si) => si !== idx);
            c.rules = { ...(c.rules || {}), skeletons: nextList };
            delete c.skeletons;
            saveConfigDraft(c, '已移除章节骨架卡片');
          };

          return h(
            React.Fragment,
            null,
            h(
              'div',
              { className: 'fa-ext-re-bar' },
              pillsEl,
              h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', disabled: busy, onClick: addSkeletonCard }, '＋ 添加章节骨架')
            ),
            h(
              'div',
              { className: 'fa-ext-rules' },
              skeletonsList.length === 0
                ? h('div', { className: 'fa-ext-card' }, h('div', { className: 'fa-ext-card-b', style: { textAlign: 'center', color: 'var(--fa-text-tertiary)', padding: '32px' } }, '当前层未配置专属写作骨架，点击右上角「＋ 添加章节骨架」'))
                : skeletonsList.map((sk, idx) =>
                    h(
                      'div',
                      { key: sk.id || `${sk.section}-${idx}`, className: 'fa-ext-skel-card' },
                      h(
                        'div',
                        { className: 'fa-ext-skel-head' },
                        h(
                          'select',
                          {
                            className: 'fa-ext-sel',
                            value: sk.section || sk.sec || 'sec.05.2.2',
                            onChange: (e) => updateSkeleton(idx, { section: e.target.value }),
                          },
                          CHAPTER_OPTIONS.map(([ck, lbl]) => h('option', { key: ck, value: ck }, lbl)),
                          !CHAPTER_LABELS[sk.section || sk.sec] && (sk.section || sk.sec)
                            ? h('option', { value: sk.section || sk.sec }, sk.section || sk.sec)
                            : null
                        ),
                        h(
                          'div',
                          { style: { display: 'flex', alignItems: 'center', gap: '8px' } },
                          srcBadge(normalizeSrc(sk), srcFrom(sk)),
                          h('button', { className: 'fa-btn fa-btn-danger fa-btn-sm', disabled: busy, onClick: () => removeSkeletonCard(idx) }, '删除')
                        )
                      ),
                      h(
                        'div',
                        { className: 'fa-ext-skel-grid' },
                        h('div', { className: 'fa-ext-skel-col' }, h('div', { className: 'fa-ext-skel-lbl' }, '写作结构（按顺序）'), h(TagBox, { gray: true, values: sk.structure || [], placeholder: '添加后回车', onChange: (next) => updateSkeleton(idx, { structure: next }) })),
                        h('div', { className: 'fa-ext-skel-col' }, h('div', { className: 'fa-ext-skel-lbl' }, '论述维度'), h(TagBox, { gray: true, values: sk.dimensions || [], placeholder: '添加后回车', onChange: (next) => updateSkeleton(idx, { dimensions: next }) })),
                        h('div', { className: 'fa-ext-skel-col' }, h('div', { className: 'fa-ext-skel-lbl' }, '必备表格'), h(TagBox, { gray: true, values: sk.tables || [], placeholder: '添加后回车', onChange: (next) => updateSkeleton(idx, { tables: next }) }))
                      )
                    )
                  )
            )
          );
        }

        // Mode 3: Constrained If/Then Rule Cards + Live Probe
        const list = Array.isArray(rulesObj[curGroupDef.id]) ? rulesObj[curGroupDef.id] : [];
        const matchedIds = new Set();
        if (probeText.trim()) {
          list.forEach((r) => {
            if (probeServerHits ? probeServerHits.has(r.id) : ruleMatchesLocal(r, probeText)) {
              matchedIds.add(r.id);
            }
          });
        }

        const buildEditorSelectOpts = (allowedKeys, labelMap, curVal) => {
          // Deduplicate by Chinese label unless current value is in the opposite format
          const seenLabels = new Set();
          const opts = [];
          const preferChinese = allowedKeys.some((k) => k === curVal && SUBJ_LABELS[k] === k || OP_LABELS[k] === k || ACT_LABELS[k] === k);
          const orderedKeys = preferChinese
            ? allowedKeys.slice().reverse()
            : allowedKeys;
          orderedKeys.forEach((k) => {
            const lbl = labelMap[k] || k;
            if (!seenLabels.has(lbl)) {
              seenLabels.add(lbl);
              opts.push([k, lbl]);
            }
          });
          if (curVal && !opts.some(([v]) => v === curVal)) {
            opts.unshift([curVal, labelMap[curVal] || curVal]);
          }
          return opts;
        };

        const openRuleEditor = (r) => {
          if (openRuleId === r.id) {
            setOpenRuleId('');
            setRuleDraft(null);
            return;
          }
          const c = getRuleCond(r);
          const a = getRuleAndCond(r);
          const t = getRuleThen(r);
          setOpenRuleId(r.id);
          setRuleDraft({
            id: r.id,
            subj: toCanonicalRuleKey(c.subject || c.subj || curGroupDef.defaultSubject),
            op: toCanonicalRuleKey(c.op || curGroupDef.defaultOp),
            vals: Array.isArray(c.values) ? c.values.slice() : [],
            and: a ? {
              subj: toCanonicalRuleKey(a.subject || a.subj || curGroupDef.defaultSubject),
              op: toCanonicalRuleKey(a.op || curGroupDef.defaultOp),
              vals: Array.isArray(a.values) ? a.values.slice() : [],
            } : null,
            act: toCanonicalRuleKey(t.action || t.act || curGroupDef.defaultAction),
            target: t.target || '',
            enabled: isRuleEnabled(r),
            _source: normalizeSrc(r),
          });
        };

        const saveRuleDraft = async () => {
          if (!ruleDraft) return;
          const c = getCurrentConfig();
          const curRules = { ...(c.rules || {}) };
          const curList = Array.isArray(curRules[curGroupDef.id]) ? curRules[curGroupDef.id].slice() : [];
          const whenArr = [{
            subject: toCanonicalRuleKey(ruleDraft.subj),
            op: toCanonicalRuleKey(ruleDraft.op),
            values: ruleDraft.vals || [],
          }];
          if (ruleDraft.and) {
            whenArr.push({
              subject: toCanonicalRuleKey(ruleDraft.and.subj),
              op: toCanonicalRuleKey(ruleDraft.and.op),
              values: ruleDraft.and.vals || [],
            });
          }
          const nextRule = {
            id: ruleDraft.id,
            when: whenArr,
            then: { action: toCanonicalRuleKey(ruleDraft.act), target: ruleDraft.target || '' },
            enabled: ruleDraft.enabled !== false,
          };
          const idx = curList.findIndex((x) => x.id === ruleDraft.id);
          if (idx >= 0) curList[idx] = { ...curList[idx], ...nextRule };
          else curList.push(nextRule);
          curRules[curGroupDef.id] = curList;
          c.rules = curRules;
          setOpenRuleId('');
          setRuleDraft(null);
          await saveConfigDraft(c, '规则改动已保存到草稿');
        };

        const toggleRuleSwitch = async (r, e) => {
          e.stopPropagation();
          const c = getCurrentConfig();
          const curRules = { ...(c.rules || {}) };
          const curList = (curRules[curGroupDef.id] || []).map((x) => {
            if (x.id !== r.id) return x;
            const nextOn = !isRuleEnabled(x);
            return { ...x, enabled: nextOn, disabled: !nextOn };
          });
          curRules[curGroupDef.id] = curList;
          c.rules = curRules;
          await saveConfigDraft(c, isRuleEnabled(r) ? '已停用该规则' : '已启用该规则');
        };

        const addNewRule = () => {
          const newId = `r_${Date.now()}`;
          const newRule = {
            id: newId,
            when: [{ subject: curGroupDef.defaultSubject, op: curGroupDef.defaultOp, values: [] }],
            then: { action: curGroupDef.defaultAction, target: '请填写目标' },
            enabled: true,
            source: 'local',
          };
          const c = getCurrentConfig();
          const curRules = { ...(c.rules || {}) };
          curRules[curGroupDef.id] = [...(curRules[curGroupDef.id] || []), newRule];
          c.rules = curRules;
          saveConfigDraft(c, '');
          setOpenRuleId(newId);
          setRuleDraft({
            id: newId,
            subj: curGroupDef.defaultSubject,
            op: curGroupDef.defaultOp,
            vals: [],
            and: null,
            act: curGroupDef.defaultAction,
            target: '请填写目标',
            enabled: true,
            _source: 'new',
          });
        };

        const deleteOwnRule = async (rid) => {
          const c = getCurrentConfig();
          const curRules = { ...(c.rules || {}) };
          curRules[curGroupDef.id] = (curRules[curGroupDef.id] || []).filter((x) => x.id !== rid);
          c.rules = curRules;
          setOpenRuleId('');
          setRuleDraft(null);
          await saveConfigDraft(c, '已删除规则并保存到草稿');
        };

        return h(
          React.Fragment,
          null,
          h(
            'div',
            { className: 'fa-ext-re-bar' },
            pillsEl,
            h(
              'label',
              { className: 'fa-ext-probe' },
              h(SearchIcon),
              h('input', {
                value: probeText,
                placeholder: curGroupDef.probePlaceholder || '试一试：输入一段原文测试命中',
                onChange: (e) => handleProbeChange(e.target.value),
              }),
              probeText.trim()
                ? h('span', { className: 'res' }, matchedIds.size > 0 ? `命中 ${matchedIds.size} 条` : '未命中')
                : null
            )
          ),
          h(
            'div',
            { className: 'fa-ext-rules' },
            list.map((r) => {
              const cond = getRuleCond(r);
              const andCond = getRuleAndCond(r);
              const thenObj = getRuleThen(r);
              const enabled = isRuleEnabled(r);
              const isHit = matchedIds.has(r.id);
              const isOpen = openRuleId === r.id && ruleDraft;
              const vals = cond.values || [];
              const shownVals = vals.slice(0, 4);
              const subjOpts = buildEditorSelectOpts(curGroupDef.subjects, SUBJ_LABELS, ruleDraft && ruleDraft.subj);
              const opOpts = buildEditorSelectOpts(curGroupDef.ops, OP_LABELS, ruleDraft && ruleDraft.op);
              const actOpts = buildEditorSelectOpts(curGroupDef.actions, ACT_LABELS, ruleDraft && ruleDraft.act);

              return h(
                'div',
                { key: r.id, className: `fa-ext-rule ${isHit ? 'hit' : ''} ${enabled ? '' : 'off'} ${isOpen ? 'open' : ''}` },
                h(
                  'div',
                  { className: 'fa-ext-rule-line', onClick: () => openRuleEditor(r) },
                  h(
                    'div',
                    { className: 'fa-ext-rule-sent' },
                    h('span', { className: 'fa-ext-kw' }, '如果'),
                    h('span', { className: 'fa-ext-fld' }, SUBJ_LABELS[cond.subject || cond.subj] || cond.subject || cond.subj),
                    h('span', { className: 'fa-ext-op' }, OP_LABELS[cond.op] || cond.op),
                    shownVals.map((v, vi) => h('span', { key: vi, className: 'fa-ext-chip' }, String(v))),
                    vals.length > 4 ? h('span', { className: 'fa-ext-muted' }, `等 ${vals.length} 个`) : null,
                    andCond
                      ? h(
                          React.Fragment,
                          null,
                          h('span', { className: 'fa-ext-kw' }, '且'),
                          h('span', { className: 'fa-ext-fld' }, SUBJ_LABELS[andCond.subject || andCond.subj] || andCond.subject || andCond.subj),
                          h('span', { className: 'fa-ext-op' }, OP_LABELS[andCond.op] || andCond.op),
                          (andCond.values || []).map((v, vi) => h('span', { key: vi, className: 'fa-ext-chip' }, String(v)))
                        )
                      : null,
                    h('span', { className: 'fa-ext-kw then' }, '那么'),
                    h('span', { className: 'fa-ext-fld' }, ACT_LABELS[thenObj.action || thenObj.act] || thenObj.action || thenObj.act),
                    h('span', { className: 'fa-ext-act' }, (thenObj.target && /^sec\./.test(String(thenObj.target))) ? formatChapter(thenObj.target) : (thenObj.target || '—'))
                  ),
                  h(
                    'div',
                    { className: 'fa-ext-rule-side' },
                    isHit ? h('span', { className: 'fa-badge fa-badge-blue' }, '命中') : null,
                    srcBadge(normalizeSrc(r), srcFrom(r)),
                    h('button', {
                      type: 'button',
                      className: `fa-ext-switch ${enabled ? 'on' : ''}`,
                      disabled: busy,
                      onClick: (e) => toggleRuleSwitch(r, e),
                    })
                  )
                ),
                isOpen
                  ? h(
                      'div',
                      { className: 'fa-ext-rule-edit' },
                      h(
                        'div',
                        { className: 'fa-ext-cond-row' },
                        h('div', { className: 'lead' }, '如果'),
                        h('select', { className: 'fa-ext-sel', value: ruleDraft.subj, onChange: (e) => setRuleDraft({ ...ruleDraft, subj: e.target.value }) }, subjOpts.map(([v, l]) => h('option', { key: v, value: v }, l))),
                        h('select', { className: 'fa-ext-sel', value: ruleDraft.op, onChange: (e) => setRuleDraft({ ...ruleDraft, op: e.target.value }) }, opOpts.map(([v, l]) => h('option', { key: v, value: v }, l))),
                        h(TagBox, { values: ruleDraft.vals, placeholder: '输入匹配值后回车', onChange: (next) => setRuleDraft({ ...ruleDraft, vals: next }) }),
                        h('span', { style: { width: '26px' } })
                      ),
                      ruleDraft.and
                        ? h(
                            'div',
                            { className: 'fa-ext-cond-row' },
                            h('div', { className: 'lead' }, '且'),
                            h('select', { className: 'fa-ext-sel', value: ruleDraft.and.subj, onChange: (e) => setRuleDraft({ ...ruleDraft, and: { ...ruleDraft.and, subj: e.target.value } }) }, buildEditorSelectOpts(curGroupDef.subjects, SUBJ_LABELS, ruleDraft.and.subj).map(([v, l]) => h('option', { key: v, value: v }, l))),
                            h('select', { className: 'fa-ext-sel', value: ruleDraft.and.op, onChange: (e) => setRuleDraft({ ...ruleDraft, and: { ...ruleDraft.and, op: e.target.value } }) }, buildEditorSelectOpts(curGroupDef.ops, OP_LABELS, ruleDraft.and.op).map(([v, l]) => h('option', { key: v, value: v }, l))),
                            h(TagBox, { values: ruleDraft.and.vals, placeholder: '输入条件值后回车', onChange: (next) => setRuleDraft({ ...ruleDraft, and: { ...ruleDraft.and, vals: next } }) }),
                            h('button', { type: 'button', className: 'fa-ext-rm', title: '移除且条件', onClick: () => setRuleDraft({ ...ruleDraft, and: null }) }, '×')
                          )
                        : null,
                      h(
                        'div',
                        { className: 'fa-ext-cond-row' },
                        h('div', { className: 'lead then' }, '那么'),
                        h('select', { className: 'fa-ext-sel', value: ruleDraft.act, onChange: (e) => setRuleDraft({ ...ruleDraft, act: e.target.value }) }, actOpts.map(([v, l]) => h('option', { key: v, value: v }, l))),
                        h('div', { style: { gridColumn: 'span 2' } }, h('input', { className: 'fa-input', value: ruleDraft.target, onChange: (e) => setRuleDraft({ ...ruleDraft, target: e.target.value }) })),
                        h('span', null)
                      ),
                      h(
                        'div',
                        { className: 'fa-ext-rule-foot' },
                        h(
                          'div',
                          { style: { display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' } },
                          !ruleDraft.and
                            ? h('button', { type: 'button', className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => setRuleDraft({ ...ruleDraft, and: { subj: curGroupDef.defaultSubject, op: curGroupDef.defaultOp, vals: [] } }) }, '＋ 且条件')
                            : null,
                          (ruleDraft._source === 'new' || !ext.parent_id || ext.inherit_mode === 'standalone')
                            ? h('button', { type: 'button', className: 'fa-btn fa-btn-danger fa-btn-sm', disabled: busy, onClick: () => deleteOwnRule(r.id) }, '删除规则')
                            : null,
                          h('span', { className: 'fa-ext-muted' }, ruleDraft._source === 'inh' ? '修改继承规则将在本级生成覆盖，不影响上级' : '下拉项已限定为可执行组合')
                        ),
                        h(
                          'div',
                          { style: { display: 'flex', gap: '6px' } },
                          h('button', { type: 'button', className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => { setOpenRuleId(''); setRuleDraft(null); } }, '取消'),
                          h('button', { type: 'button', className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: saveRuleDraft }, '保存到草稿')
                        )
                      )
                    )
                  : null
              );
            }),
            h('button', { type: 'button', className: 'fa-ext-add-rule', disabled: busy, onClick: addNewRule }, '＋ 新增规则')
          )
        );
      };

      // ---- Tab 4: AI 精炼 ----
      const renderAiTab = () => {
        const schemaPreview = '{\n' +
          fieldsList.slice(0, 8).map((f) => {
            const tLabel = (f.type === 'string' || f.type === 'date' || f.type === '文本' || f.type === '日期') ? '"string"' : 'number';
            return `  "${f.key}": { "value": ${tLabel}, "unit": "${f.unit || '—'}", "source_page": number, "confidence": "0-1" }`;
          }).join(',\n') +
          (fieldsList.length > 8 ? `,\n  // … 共 ${fieldsList.length} 个字段` : '') +
          '\n}';

        const updateAiRoot = (patch, msg) => {
          const c = getCurrentConfig();
          c.ai = { ...(c.ai || {}), ...patch };
          saveConfigDraft(c, msg);
        };

        const updateStep = (stepId, patch, msg) => {
          const c = getCurrentConfig();
          const curAi = c.ai || {};
          const steps = (curAi.steps || []).map((st) => (st.id === stepId ? { ...st, ...patch } : st));
          c.ai = { ...curAi, steps };
          saveConfigDraft(c, msg);
        };

        const stepModelObj = activeStep ? modelMap[activeStep.model_ref] : null;
        const stepModelDisabledOrMissing = activeStep && (!stepModelObj || !stepModelObj.is_enabled);
        const stepSupportsVision = Boolean(stepModelObj && stepModelObj.supports_vision);
        const stepIsFree = Boolean(stepModelObj && stepModelObj.is_free_local);

        const insertPromptVar = (varName) => {
          if (!activeStep) return;
          const ta = promptRef.current;
          const token = `{{${varName}}}`;
          let nextVal = (activeStep.prompt || '') + token;
          if (ta) {
            const start = ta.selectionStart || 0;
            const end = ta.selectionEnd || 0;
            nextVal = (activeStep.prompt || '').slice(0, start) + token + (activeStep.prompt || '').slice(end);
          }
          const c = getCurrentConfig();
          c.ai = {
            ...(c.ai || {}),
            steps: (c.ai?.steps || []).map((st) => (st.id === activeStep.id ? { ...st, prompt: nextVal } : st)),
          };
          // Update local optimistic state immediately before saving
          setDetailData((prev) => prev ? { ...prev, effective_config: c } : prev);
        };

        return h(
          React.Fragment,
          null,
          h(
            'div',
            { className: 'fa-ext-card', style: { marginBottom: '16px' } },
            h(
              'div',
              { className: 'fa-ext-card-b fa-ext-ai-top' },
              h(
                'div',
                { style: { display: 'flex', alignItems: 'center', gap: '12px', flex: '1 1 320px' } },
                h('button', {
                  type: 'button',
                  className: `fa-ext-switch ${aiObj.auto_refine !== false ? 'on' : ''}`,
                  disabled: busy,
                  onClick: () => updateAiRoot({ auto_refine: !(aiObj.auto_refine !== false) }, '已更新自动 AI 精炼开关'),
                }),
                h(
                  'div',
                  null,
                  h('div', { style: { fontWeight: 600 } }, '上传后自动 AI 精炼')
                )
              ),
              h(
                'div',
                { style: { display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' } },
                defaultModel
                  ? h('span', { className: `fa-badge ${defaultModel.last_test_status === 'error' ? 'fa-badge-repealed' : 'fa-badge-teal'}` },
                      `${defaultModel.display_name} · ${Math.round((Number(defaultModel.max_context) || 65536) / 1024)}K${defaultModel.last_test_status === 'ok' ? ' · 已连通' : ''}`)
                  : null,
                h(
                  'div',
                  { style: { display: 'flex', alignItems: 'center', gap: '6px', fontSize: '12px', color: 'var(--fa-text-secondary)' } },
                  '单份上限',
                  h('input', {
                    className: 'fa-input',
                    style: { width: '78px', textAlign: 'right' },
                    type: 'number',
                    value: aiObj.max_tokens_per_doc ?? 16000,
                    onChange: (e) => {
                      const c = getCurrentConfig();
                      c.ai = { ...(c.ai || {}), max_tokens_per_doc: Number(e.target.value) || 16000 };
                      setDetailData((prev) => prev ? { ...prev, effective_config: c } : prev);
                    },
                    onBlur: (e) => updateAiRoot({ max_tokens_per_doc: Number(e.target.value) || 16000 }, '已更新单份 Token 上限'),
                  }),
                  'tokens'
                )
              )
            )
          ),
          activeStep
            ? h(
                'div',
                { className: 'fa-ext-ai-grid' },
                h(
                  'div',
                  null,
                  h('div', { className: 'fa-ext-muted', style: { padding: '0 4px 8px' } }, '精炼步骤（按顺序执行）'),
                  aiSteps.map((st, idx) => {
                    const sm = modelMap[st.model_ref];
                    const smEnabled = sm && sm.is_enabled;
                    const stOn = st.enabled !== false;
                    return h(
                      'div',
                      {
                        key: st.id,
                        className: `fa-ext-ai-task ${st.id === activeStep.id ? 'active' : ''}`,
                        onClick: () => setAiStepId(st.id),
                      },
                      h('span', { className: 'fa-ext-ai-step' }, idx + 1),
                      h(
                        'div',
                        { style: { flex: 1, minWidth: 0 } },
                        h('div', { className: 'nm' }, st.name || st.id),
                        h('div', { className: 'ds' }, sm ? `${sm.display_name}${sm.is_free_local ? ' · 免费' : ''}${!smEnabled ? '（已停用）' : ''}` : `${st.model_ref || '未配置'}（已停用）`)
                      ),
                      h('button', {
                        type: 'button',
                        className: `fa-ext-switch ${stOn ? 'on' : ''}`,
                        disabled: busy,
                        onClick: (e) => {
                          e.stopPropagation();
                          updateStep(st.id, { enabled: !stOn }, stOn ? '已停用该精炼步骤' : '已启用该精炼步骤');
                        },
                      })
                    );
                  })
                ),
                h(
                  'div',
                  { style: { minWidth: 0 } },
                  h(
                    'div',
                    { className: 'fa-ext-form-row-3', style: { marginBottom: '12px' } },
                    h(
                      'label',
                      { className: 'fa-field' },
                      h('span', null, '执行模型'),
                      h(
                        'select',
                        {
                          className: 'fa-ext-sel',
                          value: activeStep.model_ref || '',
                          disabled: busy,
                          onChange: (e) => {
                            const chosen = modelMap[e.target.value];
                            const patch = { model_ref: e.target.value };
                            if (chosen && !chosen.supports_vision) patch.vision_mode = 'off';
                            updateStep(activeStep.id, patch, '已切换步骤执行模型');
                          },
                        },
                        stepModelDisabledOrMissing
                          ? h('option', { value: activeStep.model_ref || '' }, `${(stepModelObj && stepModelObj.display_name) || activeStep.model_ref}（已停用，请改选）`)
                          : null,
                        enabledModels.map((mo) =>
                          h('option', { key: mo.id, value: mo.id }, `${mo.display_name}（${mo.is_free_local ? '内网免费' : '外部按量'}${mo.supports_vision ? '·识图' : ''}）`)
                        )
                      )
                    ),
                    h(
                      'label',
                      { className: 'fa-field' },
                      h('span', null, '多模态识图（扫描件/复杂表）'),
                      h(
                        'select',
                        {
                          className: 'fa-ext-sel',
                          disabled: busy || !stepSupportsVision,
                          value: stepSupportsVision ? (activeStep.vision_mode || 'auto') : 'off',
                          onChange: (e) => updateStep(activeStep.id, { vision_mode: e.target.value }, '已更新识图策略'),
                        },
                        stepSupportsVision
                          ? [
                              h('option', { key: 'auto', value: 'auto' }, '扫描件自动识图（推荐）'),
                              h('option', { key: 'always', value: 'always' }, '强制逐页识图'),
                              h('option', { key: 'off', value: 'off' }, '仅纯文本'),
                            ]
                          : h('option', { value: 'off' }, '当前模型不支持识图')
                      )
                    ),
                    h(
                      'label',
                      { className: 'fa-field' },
                      h('span', null, '送入原文范围'),
                      h(
                        'select',
                        {
                          className: 'fa-ext-sel',
                          disabled: busy,
                          value: activeStep.pages || 'first_paragraph_per_chapter',
                          onChange: (e) => updateStep(activeStep.id, { pages: e.target.value }, '已更新送入原文范围'),
                        },
                        PAGES_SCOPE_OPTIONS.map(([v, l]) => h('option', { key: v, value: v }, l)),
                        !PAGES_SCOPE_OPTIONS.some(([v]) => v === activeStep.pages) && activeStep.pages
                          ? h('option', { value: activeStep.pages }, activeStep.pages)
                          : null
                      )
                    )
                  ),
                  h(
                    'div',
                    { className: 'fa-ext-prompt' },
                    h(
                      'div',
                      { className: 'fa-ext-prompt-bar' },
                      h(
                        'div',
                        { className: 'fa-ext-vars' },
                        h('span', { className: 'fa-ext-muted', style: { marginRight: '2px' } }, '插入变量'),
                        AI_VAR_CHIPS.map((vn) =>
                          h('button', { key: vn, type: 'button', className: 'fa-ext-var', onClick: () => insertPromptVar(vn) }, `{{${vn}}}`)
                        )
                      ),
                      h('span', { className: 'fa-ext-muted' }, stepIsFree ? h('span', { style: { color: 'var(--fa-teal)' } }, '内网零外部费用') : '按外部 API 计费')
                    ),
                    h('textarea', {
                      ref: promptRef,
                      value: activeStep.prompt || '',
                      onChange: (e) => {
                        const val = e.target.value;
                        const c = getCurrentConfig();
                        c.ai = {
                          ...(c.ai || {}),
                          steps: (c.ai?.steps || []).map((st) => (st.id === activeStep.id ? { ...st, prompt: val } : st)),
                        };
                        setDetailData((prev) => prev ? { ...prev, effective_config: c } : prev);
                      },
                    })
                  ),
                  h(
                    'div',
                    { style: { display: 'flex', justifyContent: 'flex-end', marginTop: '8px' } },
                    h('button', {
                      type: 'button',
                      className: 'fa-btn fa-btn-primary fa-btn-sm',
                      disabled: busy,
                      onClick: () => updateStep(activeStep.id, { prompt: activeStep.prompt || '' }, '提示词已保存到草稿'),
                    }, '保存提示词到草稿')
                  ),
                  h(
                    'details',
                    { className: 'fa-ext-schema' },
                    h('summary', null, h('span', null, '输出 JSON 结构 · 由「抽取字段」自动生成，无需在提示词中手写'), h('span', { className: 'fa-ext-muted' }, '展开 / 收起')),
                    h('pre', null, schemaPreview)
                  )
                )
              )
            : h('div', { className: 'fa-empty-state' }, '当前抽取器暂无 AI 精炼步骤')
        );
      };

      // ---- Tab 5: 校验与确认 ----
      const renderVerifyTab = () => {
        const autoConfirmLegacy = verifyObj.auto_confirm || {};
        const defaultAutoChecks = extKind === 'report'
          ? [
              ['rule_ai_match', '规则抽取与 AI 结果一致'],
              ['in_field_range', '数值落在字段合理区间内'],
              ['within_benchmark_30pct', '与同行业历史报告偏差 ≤ 30%'],
              ['gray_highlight_reusable', '来源段落为灰色高亮（可复用）'],
            ]
          : [
              ['valid_code_format', '标准编号格式可核验'],
              ['rule_ai_match', '规则抽取与 AI 结果一致'],
              ['has_clause_and_page', '参数带条文编号与所在页码'],
              ['supersedes_in_db', '被替代标准已在库中'],
            ];
        const autoConfirmRules = Array.isArray(verifyObj.auto_confirm_rules) && verifyObj.auto_confirm_rules.length > 0
          ? verifyObj.auto_confirm_rules
          : defaultAutoChecks.map(([k, lbl]) => ({
              key: k,
              label: lbl,
              enabled: autoConfirmLegacy[k] !== undefined
                ? Boolean(autoConfirmLegacy[k])
                : (k !== 'gray_highlight_reusable' && k !== 'supersedes_in_db'),
            }));

        const conflictStrategy = verifyObj.reextract_conflict_policy || verifyObj.conflict_strategy || 'keep_confirmed';
        const rawScanned = verifyObj.scanned_pdf_policy || 'vision_qwen_vl';
        const scannedPolicy = rawScanned === 'qwen_vl' ? 'vision_qwen_vl' : rawScanned;
        const retryCount = verifyObj.ai_retry_count ?? 2;
        const rawPaid = verifyObj.paid_batch_policy || 'confirm_over_5';
        const paidPolicy = rawPaid === 'auto_all' ? 'auto_run' : rawPaid;

        const updateVerify = (patch, msg) => {
          const c = getCurrentConfig();
          const nextVerify = { ...(c.verify || {}), ...patch };
          if ('reextract_conflict_policy' in patch) delete nextVerify.conflict_strategy;
          c.verify = nextVerify;
          saveConfigDraft(c, msg);
        };

        return h(
          React.Fragment,
          null,
          h('div', { className: 'fa-ext-sec-t', style: { marginTop: 0 } }, '硬性校验（不可关闭）'),
          h(
            'div',
            { className: 'fa-ext-card', style: { marginBottom: '14px' } },
            h(
              'div',
              { className: 'fa-ext-card-b', style: { display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '12px 24px' } },
              h(
                'div',
                { style: { display: 'flex', alignItems: 'center', gap: '10px' } },
                h('button', { type: 'button', className: 'fa-ext-switch on', disabled: true, 'aria-checked': true }),
                h('span', { style: { fontWeight: 500 } }, '引句必须命中'),
                h('span', { className: 'fa-badge fa-badge-active' }, '强制开启')
              ),
              h(
                'div',
                { style: { display: 'flex', alignItems: 'center', gap: '10px' } },
                h('button', { type: 'button', className: 'fa-ext-switch on', disabled: true, 'aria-checked': true }),
                h('span', { style: { fontWeight: 500 } }, '数字必须落地'),
                h('span', { className: 'fa-badge fa-badge-active' }, '强制开启')
              ),
              extKind === 'report'
                ? h(
                    'label',
                    { style: { display: 'flex', alignItems: 'center', gap: '10px', cursor: 'pointer' } },
                    h('button', {
                      type: 'button',
                      className: `fa-ext-switch ${verifyObj.legacy_regex_rules ? 'on' : ''}`,
                      disabled: busy,
                      onClick: () => updateVerify({ legacy_regex_rules: !verifyObj.legacy_regex_rules }, '已更新旧版正则规则开关'),
                    }),
                    h('span', null, '旧版正则推导规则（R01–R15 对照）')
                  )
                : null
            )
          ),
          h('div', { className: 'fa-ext-sec-t' }, '自动确认'),
          h(
            'div',
            { className: 'fa-ext-card' },
            h(
              'div',
              { className: 'fa-ext-card-b', style: { display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '12px 24px' } },
              autoConfirmRules.map((ruleItem, rIdx) => {
                const k = ruleItem.key || `rule_${rIdx}`;
                const lbl = ruleItem.label || k;
                const isOn = ruleItem.enabled !== false;
                return h(
                  'label',
                  { key: k, style: { display: 'flex', alignItems: 'center', gap: '10px', cursor: 'pointer' } },
                  h('button', {
                    type: 'button',
                    className: `fa-ext-switch ${isOn ? 'on' : ''}`,
                    disabled: busy,
                    onClick: () => {
                      const nextRules = autoConfirmRules.map((item, ii) => (ii === rIdx ? { ...item, enabled: !isOn } : { ...item }));
                      updateVerify({ auto_confirm_rules: nextRules }, '已更新自动确认策略');
                    },
                  }),
                  h('span', null, lbl)
                );
              })
            )
          ),
          h('div', { className: 'fa-ext-sec-t' }, '重新抽取时'),
          h(
            'div',
            { style: { display: 'flex', flexDirection: 'column', gap: '8px' } },
            [
              ['keep_confirmed', '保留人工确认过的结果（推荐）', '新结果不同则标记“新版本有差异”，由人审核后决定是否采用'],
              ['overwrite_all', '全部以新版本为准', '人工确认过的结果也会被覆盖，仅建议重大修正时使用'],
            ].map(([val, t, d]) =>
              h(
                'div',
                { key: val, className: `fa-ext-opt ${conflictStrategy === val ? 'on' : ''}`, onClick: () => updateVerify({ reextract_conflict_policy: val }, '已更新冲突处理策略') },
                h('span', { className: 'fa-ext-radio' }),
                h('div', null, h('div', { className: 'fa-ext-opt-t' }, t), h('div', { className: 'fa-ext-opt-d' }, d))
              )
            )
          ),
          h('div', { className: 'fa-ext-sec-t' }, '异常处理'),
          h(
            'div',
            { className: 'fa-table-card' },
            h(
              'table',
              { className: 'fa-ext-table' },
              h('colgroup', null, h('col', { style: { width: '32%' } }), h('col', { style: { width: '68%' } })),
              h(
                'tbody',
                null,
                h(
                  'tr',
                  null,
                  h('td', null, '扫描件 / 纯图片 PDF'),
                  h('td', null, h(
                    'select',
                    { className: 'fa-ext-sel', style: { width: '100%' }, value: scannedPolicy, onChange: (e) => updateVerify({ scanned_pdf_policy: e.target.value }, '已更新扫描件策略') },
                    h('option', { value: 'vision_qwen_vl' }, '自动调用内网 Qwen3-VL 原生识图精炼（推荐）'),
                    h('option', { value: 'skip_ai' }, '跳过 AI，标记“需人工补录”')
                  ))
                ),
                h(
                  'tr',
                  null,
                  h('td', null, 'AI 精炼失败'),
                  h('td', null, h(
                    'select',
                    { className: 'fa-ext-sel', style: { width: '100%' }, value: String(retryCount), onChange: (e) => updateVerify({ ai_retry_count: Number(e.target.value) }, '已更新重试策略') },
                    h('option', { value: '2' }, '自动重试 2 次，仍失败则保留规则结果'),
                    h('option', { value: '0' }, '不重试')
                  ))
                ),
                h(
                  'tr',
                  null,
                  h('td', null, '付费模型大批量上传'),
                  h('td', null, h(
                    'select',
                    { className: 'fa-ext-sel', style: { width: '100%' }, value: paidPolicy, onChange: (e) => updateVerify({ paid_batch_policy: e.target.value }, '已更新批量确认策略') },
                    h('option', { value: 'confirm_over_5' }, '单次超过 5 份时先 0 token 入库，再弹窗确认启动精炼'),
                    h('option', { value: 'auto_run' }, '直接全部执行')
                  ))
                )
              )
            )
          )
        );
      };

      // ---- Tab 6: 版本记录 ----
      const renderVersionsTab = () => {
        const curVer = ext.published_version || 1;
        return h(
          'div',
          { className: 'fa-ext-tl' },
          hasDraft
            ? h(
                'div',
                { className: 'fa-ext-tl-i draft' },
                h(
                  'div',
                  { className: 'fa-ext-tl-h' },
                  '未发布草稿',
                  h('span', { className: 'fa-badge fa-badge-partial' }, `待发布 v${curVer + 1}`),
                  h(
                    'div',
                    { className: 'fa-ext-tl-ops' },
                    h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: openTrialDrawer }, '试抽'),
                    h('button', {
                      className: 'fa-btn fa-btn-secondary fa-btn-sm',
                      disabled: busy,
                      onClick: async () => {
                        if (!window.confirm('确认放弃当前未发布的草稿改动吗？')) return;
                        setBusy(true);
                        try {
                          const res = await rpc('extractors.discardDraft', { id: ext.id });
                          if (res && res.detail) setDetailData(res.detail);
                          else await loadExtDetail(ext.id, true);
                          await onReloadExtractors();
                          showToast('已放弃草稿');
                        } catch (e) {
                          showToast('放弃草稿失败：' + e.message);
                        } finally {
                          setBusy(false);
                        }
                      },
                    }, '放弃草稿')
                  )
                ),
                h('div', { className: 'fa-ext-tl-m' }, `共 ${ext.draft_changes_count || 1} 处未发布改动，试抽无误后可点击右上角「发布 v${curVer + 1}」`)
              )
            : null,
          versions.map((v) => {
            const isCur = Number(v.version) === Number(curVer);
            const changes = Array.isArray(v.changes) ? v.changes : parseListField(v.changes_json, []);
            return h(
              'div',
              { key: v.id || v.version, className: `fa-ext-tl-i ${isCur ? 'cur' : ''}` },
              h(
                'div',
                { className: 'fa-ext-tl-h' },
                `v${v.version}`,
                isCur ? h('span', { className: 'fa-badge fa-badge-active' }, '线上使用中') : null,
                !isCur
                  ? h(
                      'div',
                      { className: 'fa-ext-tl-ops' },
                      h('button', {
                        className: 'fa-btn fa-btn-secondary fa-btn-sm',
                        onClick: () => setDiffModal({ versionObj: v, currentConfig: detailData.published_config || cfg }),
                      }, '对比'),
                      h('button', {
                        className: 'fa-btn fa-btn-secondary fa-btn-sm',
                        disabled: busy,
                        onClick: async () => {
                          if (!window.confirm(`确认回滚到 v${v.version}？将基于该版本生成新的正式版本号 v${curVer + 1}。`)) return;
                          setBusy(true);
                          try {
                            const res = await rpc('extractors.rollback', { id: ext.id, target_version: v.version, note: `回滚到 v${v.version}` });
                            if (res && res.detail) setDetailData(res.detail);
                            else await loadExtDetail(ext.id, true);
                            await onReloadExtractors();
                            showToast(`已回滚并发布新版本 v${res.version || curVer + 1}`);
                          } catch (e) {
                            showToast('回滚失败：' + e.message);
                          } finally {
                            setBusy(false);
                          }
                        },
                      }, '回滚到此版本')
                    )
                  : null
              ),
              h('div', { className: 'fa-ext-tl-m' }, `${v.created_by || 'system'} · ${formatBeijingTime(v.created_at)} · ${v.note || '版本快照'}`),
              changes.length > 0
                ? h('div', { className: 'fa-ext-tl-c' }, changes.map((ch, ci) => h('span', { key: ci, className: 'fa-ext-chip gray' }, typeof ch === 'string' ? ch : JSON.stringify(ch))))
                : null
            );
          })
        );
      };

      function openTrialDrawer() {
        const docs = Array.isArray(detailData.sample_docs) ? detailData.sample_docs : [];
        const picked = docs.slice(0, 2).map((d) => d.id);
        setTrialDrawer({ state: 'pick', docs, pickedIds: picked, result: null });
      }

      const openYamlEditor = async () => {
        setMoreMenuOpen(false);
        setBusy(true);
        try {
          const res = await rpc('extractors.exportYaml', { id: ext.id, use_draft: true });
          setYamlDrawer({ yaml: res.yaml || '', error: '', line: null, field: '' });
        } catch (e) {
          showToast('导出 YAML 失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const downloadYamlExport = async () => {
        setMoreMenuOpen(false);
        try {
          const res = await rpc('extractors.exportYaml', { id: ext.id, use_draft: true });
          const blob = new Blob([res.yaml || ''], { type: 'text/yaml;charset=utf-8' });
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = res.filename || `${ext.id}.yaml`;
          document.body.appendChild(a);
          a.click();
          a.remove();
          URL.revokeObjectURL(url);
          showToast(`已导出 ${res.filename || ext.name + '.yaml'}`);
        } catch (e) {
          showToast('导出失败：' + e.message);
        }
      };

      const handleImportYamlFile = async (file) => {
        if (!file) return;
        const text = await file.text();
        setYamlDrawer({ yaml: text, error: '', line: null, field: '' });
        try {
          const res = await rpc('extractors.importYaml', { id: ext.id, yaml: text, save_to_draft: true });
          if (res && res.detail) setDetailData(res.detail);
          else await loadExtDetail(ext.id, true);
          await onReloadExtractors();
          setYamlDrawer(null);
          showToast('YAML 导入校验通过，已保存到草稿');
        } catch (e) {
          const det = e.details || {};
          setYamlDrawer({
            yaml: text,
            error: det.error || e.message,
            line: det.line || null,
            field: det.field || '',
          });
        }
      };

      const tabsList = [
        ['ku_types', '知识类型', enabledKuCount],
        ['focus_vars', '关注变量', focusVarsList.length],
        ['structure', '结构与路由', ruleTotalCount],
        ['verify', '校验与确认', null],
        ['versions', '版本记录', versions.length],
      ];

      return h(
        'div',
        { className: 'fa-ext-wrap', onClick: () => { if (moreMenuOpen) setMoreMenuOpen(false); } },
        h(
          'div',
          { className: 'fa-ext-hdr' },
          h(
            'div',
            { className: 'fa-ext-crumb' },
            h('button', { type: 'button', onClick: () => setSubView('list') }, '‹ 抽取器配置'),
            h('span', null, '/'),
            h('span', null, kindLabel),
            h('span', null, '/'),
            h('b', null, ext.name)
          ),
          h(
            'div',
            { className: 'fa-ext-hdr-row' },
            h(
              'div',
              { style: { minWidth: 0 } },
              h(
                'div',
                { className: 'fa-ext-title' },
                ext.name,
                h('span', { className: 'fa-badge fa-badge-active' }, `v${ext.published_version || 1}`),
                hasDraft ? h('span', { className: 'fa-badge fa-badge-partial' }, `草稿 · ${ext.draft_changes_count || 1}`) : null,
                ext.status === 'disabled' ? h('span', { className: 'fa-badge fa-badge-repealed' }, '已停用') : null
              ),
              h(
                'div',
                { className: 'fa-ext-meta' },
                parentExt
                  ? h('span', null, '继承自 ', h('button', { type: 'button', className: 'fa-btn-link', onClick: () => openExtractor(parentExt.id) }, parentExt.name))
                  : h('span', null, ext.is_builtin ? '内置' : '独立'),
                h('span', { className: 'fa-ext-sep' }),
                renderModelBadge(defaultStepModelRef)
              )
            ),
            h(
              'div',
              { className: 'fa-actions', style: { position: 'relative' }, onClick: (e) => e.stopPropagation() },
              h('input', {
                ref: yamlImportRef,
                type: 'file',
                accept: '.yml,.yaml',
                style: { display: 'none' },
                onChange: (e) => {
                  const f = e.target.files && e.target.files[0];
                  e.target.value = '';
                  handleImportYamlFile(f);
                },
              }),
              h('button', { className: 'fa-btn fa-btn-secondary', disabled: busy, onClick: openTrialDrawer }, h(PlayIcon), '试抽'),
              h('button', {
                className: 'fa-btn fa-btn-primary',
                disabled: busy || !hasDraft,
                onClick: () => setPublishModal({ note: '', strategy: 'unconfirmed' }),
              }, `发布${hasDraft ? ` v${(ext.published_version || 1) + 1}` : ''}`),
              h('button', {
                className: 'fa-btn fa-btn-secondary',
                style: { width: '32px', padding: 0 },
                title: '更多操作',
                onClick: () => setMoreMenuOpen(!moreMenuOpen),
              }, h(DotsIcon)),
              moreMenuOpen
                ? h(
                    'div',
                    { className: 'fa-ext-menu' },
                    h('button', {
                      className: 'fa-ext-mi',
                      onClick: () => {
                        setMoreMenuOpen(false);
                        setCustomizeModal({
                          parentExt: ext,
                          name: '',
                          kind: extKind,
                          inheritMode: 'inherit',
                        });
                      },
                    }, h(BranchIcon), '基于此定制'),
                    h('button', { className: 'fa-ext-mi', onClick: openYamlEditor }, h(CodeIcon), '源码编辑（YAML）'),
                    h('div', { className: 'fa-ext-m-sep' }),
                    h('button', { className: 'fa-ext-mi', onClick: downloadYamlExport }, h(DownloadIcon), '导出配置'),
                    h('button', { className: 'fa-ext-mi', onClick: () => { setMoreMenuOpen(false); yamlImportRef.current && yamlImportRef.current.click(); } }, h(UploadIcon), '导入配置'),
                    hasDraft
                      ? h('button', {
                          className: 'fa-ext-mi',
                          onClick: async () => {
                            setMoreMenuOpen(false);
                            if (!window.confirm('确认放弃当前未发布的草稿吗？')) return;
                            setBusy(true);
                            try {
                              const res = await rpc('extractors.discardDraft', { id: ext.id });
                              if (res && res.detail) setDetailData(res.detail);
                              else await loadExtDetail(ext.id, true);
                              await onReloadExtractors();
                              showToast('已放弃草稿');
                            } catch (e) {
                              showToast(e.message);
                            } finally {
                              setBusy(false);
                            }
                          },
                        }, '放弃草稿')
                      : null,
                    !ext.is_builtin
                      ? h(
                          React.Fragment,
                          null,
                          h('div', { className: 'fa-ext-m-sep' }),
                          h('button', {
                            className: `fa-ext-mi ${ext.status !== 'disabled' ? 'danger' : ''}`,
                            onClick: async () => {
                              setMoreMenuOpen(false);
                              const nextSt = ext.status === 'disabled' ? 'active' : 'disabled';
                              setBusy(true);
                              try {
                                await rpc('extractors.toggleStatus', { id: ext.id, status: nextSt });
                                await loadExtDetail(ext.id, true);
                                await onReloadExtractors();
                                showToast(nextSt === 'disabled' ? '已停用，相关文档将回退到上级抽取器' : '已重新启用该抽取器');
                              } catch (e) {
                                showToast(e.message);
                              } finally {
                                setBusy(false);
                              }
                            },
                          }, ext.status === 'disabled' ? '启用抽取器' : '停用')
                        )
                      : null
                  )
                : null
            )
          ),
          h(
            'div',
            { className: 'fa-ext-tabs' },
            tabsList.map(([tk, tl, tc]) =>
              h(
                'button',
                { key: tk, className: `fa-ext-tab ${tab === tk ? 'active' : ''}`, onClick: () => setTab(tk) },
                tl,
                tc != null ? h('span', { className: 'c' }, tc) : null,
                hasDraft && (tk === 'ku_types' || tk === 'focus_vars' || tk === 'structure') ? h('span', { className: 'mod', title: '草稿有改动' }) : null
              )
            )
          )
        ),
        h(
          'div',
          { className: 'fa-ext-body' },
          tab === 'ku_types' ? renderKuTypesTab()
            : tab === 'focus_vars' ? renderFocusVarsTab()
              : tab === 'structure' ? renderRulesTab()
                : tab === 'verify' ? renderVerifyTab()
                  : renderVersionsTab()
        ),
        customizeModal ? renderCustomizeModal() : null,
        yamlDrawer
          ? h(
              React.Fragment,
              null,
              h('div', { className: 'fa-pdf-backdrop', onClick: () => setYamlDrawer(null) }),
              h(
                'aside',
                { className: 'fa-ext-drawer wide' },
                h(
                  'div',
                  { className: 'fa-ext-dw-h' },
                  h('div', null, h('div', { className: 'fa-ext-dw-t' }, `源码编辑（YAML）· ${ext.name}`), h('div', { className: 'fa-ext-muted' }, '保存前自动校验 Schema，与可视化字段/规则引擎双向同步')),
                  h('button', { className: 'fa-icon-close', onClick: () => setYamlDrawer(null) }, h(CloseIcon))
                ),
                h(
                  'div',
                  { className: 'fa-ext-dw-b', style: { display: 'flex', flexDirection: 'column', gap: '10px' } },
                  h('textarea', {
                    className: 'fa-ext-yaml',
                    spellCheck: false,
                    value: yamlDrawer.yaml,
                    onChange: (e) => setYamlDrawer({ ...yamlDrawer, yaml: e.target.value, error: '', line: null, field: '' }),
                  })
                ),
                h(
                  'div',
                  { className: 'fa-ext-dw-f' },
                  yamlDrawer.error
                    ? h('span', { style: { fontSize: '12px', color: 'var(--fa-red)', fontWeight: 500 } },
                        `✗ ${yamlDrawer.line ? `第 ${yamlDrawer.line} 行` : 'Schema 校验失败'}${yamlDrawer.field ? `（${yamlDrawer.field}）` : ''}：${yamlDrawer.error}`)
                    : h('span', { style: { fontSize: '12px', color: 'var(--fa-green)' } }, '✓ 英文标准键名存储 · 支持带行号校验'),
                  h(
                    'div',
                    { style: { display: 'flex', gap: '8px', flexShrink: 0 } },
                    h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setYamlDrawer(null) }, '取消'),
                    h('button', {
                      className: 'fa-btn fa-btn-primary',
                      disabled: busy,
                      onClick: async () => {
                        setBusy(true);
                        try {
                          const res = await rpc('extractors.importYaml', { id: ext.id, yaml: yamlDrawer.yaml, save_to_draft: true });
                          if (res && res.detail) setDetailData(res.detail);
                          else await loadExtDetail(ext.id, true);
                          await onReloadExtractors();
                          setYamlDrawer(null);
                          showToast('Schema 校验通过，已保存到草稿');
                        } catch (e) {
                          const det = e.details || {};
                          setYamlDrawer({
                            ...yamlDrawer,
                            error: det.error || e.message,
                            line: det.line || null,
                            field: det.field || '',
                          });
                        } finally {
                          setBusy(false);
                        }
                      },
                    }, '保存到草稿')
                  )
                )
              )
            )
          : null,
        trialDrawer
          ? h(
              React.Fragment,
              null,
              h('div', { className: 'fa-pdf-backdrop', onClick: () => setTrialDrawer(null) }),
              h(
                'aside',
                { className: 'fa-ext-drawer' },
                h(
                  'div',
                  { className: 'fa-ext-dw-h' },
                  h('div', { className: 'fa-ext-dw-t' }, `试抽对比 · ${ext.name} 草稿`),
                  h('button', { className: 'fa-icon-close', onClick: () => setTrialDrawer(null) }, h(CloseIcon))
                ),
                h(
                  'div',
                  { className: 'fa-ext-dw-b' },
                  trialDrawer.state === 'pick'
                    ? (trialDrawer.docs.length === 0
                        ? h('div', { className: 'fa-strip info' }, h('div', { className: 'fa-strip-head' }, '当前库暂无同类型归档文档'), h('div', null, '请先在左侧「标准规范」或「历史报告」上传至少 1 份同类型文档后，再来执行草稿试抽对比。'))
                        : h(
                            React.Fragment,
                            null,
                            h('div', { className: 'fa-ext-muted', style: { marginBottom: '10px' } }, `选 1–3 份已归档文档，用草稿跑一遍并与线上 v${ext.published_version || 1} 对比。试抽结果不会写入正式库。`),
                            trialDrawer.docs.map((d) => {
                              const picked = trialDrawer.pickedIds.includes(d.id);
                              return h(
                                'div',
                                {
                                  key: d.id,
                                  className: `fa-ext-doc-pick ${picked ? 'on' : ''}`,
                                  onClick: () => {
                                    const next = picked
                                      ? trialDrawer.pickedIds.filter((x) => x !== d.id)
                                      : (trialDrawer.pickedIds.length < 3 ? [...trialDrawer.pickedIds, d.id] : trialDrawer.pickedIds);
                                    setTrialDrawer({ ...trialDrawer, pickedIds: next });
                                  },
                                },
                                h('span', { className: 'fa-ext-cbx' }, picked ? h(CheckSmallIcon) : null),
                                h('div', { style: { flex: 1, minWidth: 0 } }, h('div', { style: { fontWeight: 500 } }, d.name), h('div', { className: 'fa-ext-muted' }, d.code || d.industry || d.region || d.id))
                              );
                            })
                          ))
                    : trialDrawer.state === 'running'
                      ? h('div', { style: { padding: '44px 0', textAlign: 'center' } }, h('div', { style: { fontWeight: 600 } }, `正在用草稿试抽 ${trialDrawer.pickedIds.length} 份文档…`), h('div', { className: 'fa-ext-muted', style: { marginTop: '6px' } }, '正在对比线上发布版与当前草稿的规则/字段产出差异'))
                      : (() => {
                          const res = trialDrawer.result || {};
                          const sum = res.summary || {};
                          const items = Array.isArray(res.items) ? res.items : [];
                          const added = sum.added ?? items.filter((x) => x.change_type === 'added' || x.change_type === '新增').length;
                          const changed = sum.changed ?? items.filter((x) => x.change_type === 'changed' || x.change_type === '变化').length;
                          const removed = sum.removed ?? sum.lost ?? items.filter((x) => x.change_type === 'removed' || x.change_type === '丢失').length;
                          const hasLoss = Boolean(sum.has_loss_warning || removed > 0);
                          const kuCounts = res.ku_counts || {};
                          const kuByType = kuCounts.by_type || {};
                          const goldM = res.gold_metrics || null;
                          return h(
                            React.Fragment,
                            null,
                            h('div', { style: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' } }, h('span', { className: 'fa-badge fa-badge-active' }, '试抽完成'), h('span', { className: 'fa-ext-muted' }, `${(res.docs || []).length || trialDrawer.pickedIds.length} 份文档对比结果`)),
                            h(
                              'div',
                              { className: 'fa-ext-diff-sum' },
                              h('div', { className: 's' }, h('div', { className: 'n', style: { color: 'var(--fa-ds-blue)' } }, added), h('div', { className: 'l' }, '新增')),
                              h('div', { className: 's' }, h('div', { className: 'n', style: { color: 'var(--fa-amber)' } }, changed), h('div', { className: 'l' }, '变化')),
                              h('div', { className: 's' }, h('div', { className: 'n', style: { color: 'var(--fa-red)' } }, removed), h('div', { className: 'l' }, '丢失'))
                            ),
                            Object.keys(kuByType).length > 0
                              ? h(
                                  'div',
                                  { style: { display: 'flex', gap: '6px', flexWrap: 'wrap', marginBottom: '10px' } },
                                  Object.entries(kuByType).map(([kt, cnt]) =>
                                    h('span', { key: kt, className: 'fa-badge fa-badge-neutral' }, `${(KU_TYPE_META[kt] && KU_TYPE_META[kt].label) || kt} ${cnt}`)
                                  )
                                )
                              : null,
                            goldM && (goldM.p0 || goldM.p1)
                              ? h(
                                  'div',
                                  { className: 'fa-strip info', style: { marginBottom: '10px', fontSize: '12px' } },
                                  h('div', { className: 'fa-strip-head' }, '最新金标准评测指标'),
                                  goldM.p0 ? h('div', null, `标准规范：约束召回 ${Math.round((goldM.p0.constraint_recall || 0) * 1000) / 10}% / 准确 ${Math.round((goldM.p0.constraint_precision || 0) * 1000) / 10}% · 定额表单元格 ${Math.round((goldM.p0.jb109_cell_acc || 0) * 1000) / 10}%`) : null,
                                  goldM.p1 ? h('div', null, `历史报告：事实召回 ${Math.round((goldM.p1.project_fact_recall || 0) * 1000) / 10}% / 准确 ${Math.round((goldM.p1.project_fact_precision || 0) * 1000) / 10}% · 变量对齐 ${Math.round((goldM.p1.var_alignment_rate || 0) * 1000) / 10}%`) : null
                                )
                              : null,
                            items.length === 0
                              ? h('div', { className: 'fa-strip info' }, '草稿与线上版本在所选文档上产出完全一致，无新增、变化或丢失项。')
                              : h(
                                  'div',
                                  { className: 'fa-table-card' },
                                  h(
                                    'table',
                                    { className: 'fa-ext-table' },
                                    h('colgroup', null, h('col', { style: { width: '13%' } }), h('col', { style: { width: '31%' } }), h('col', { style: { width: '25%' } }), h('col', { style: { width: '31%' } })),
                                    h('thead', null, h('tr', null, ['', '对象', `线上 v${ext.published_version || 1}`, '草稿'].map((t, ti) => h('th', { key: ti }, t)))),
                                    h(
                                      'tbody',
                                      null,
                                      items.map((it, ii) => {
                                        const ct = it.change_type || '';
                                        const isAdd = ct === 'added' || ct === '新增';
                                        const isRm = ct === 'removed' || ct === 'lost' || ct === '丢失';
                                        const lbl = isAdd ? '新增' : isRm ? '丢失' : '变化';
                                        const cls = isAdd ? 'fa-badge-blue' : isRm ? 'fa-badge-repealed' : 'fa-badge-partial';
                                        return h(
                                          'tr',
                                          { key: ii },
                                          h('td', null, h('span', { className: `fa-badge ${cls}` }, lbl)),
                                          h('td', { style: { fontWeight: 500, fontSize: '12px' } }, it.label || it.key || '—', it.doc_name ? h('div', { className: 'fa-ext-muted' }, it.doc_name) : null),
                                          h('td', { style: { fontSize: '12px', color: isRm ? 'var(--fa-text-primary)' : 'var(--fa-text-tertiary)' } }, it.before ?? '—'),
                                          h('td', { style: { fontSize: '12px' } }, it.after ?? '—')
                                        );
                                      })
                                    )
                                  )
                                ),
                            hasLoss
                              ? h('div', { className: 'fa-strip repealed', style: { marginTop: '12px' } }, h('div', { className: 'fa-strip-head' }, `发现 ${removed} 项结果丢失预警`), h('div', null, '草稿改动导致部分原有字段或规则不再命中，建议检查合理区间或规则条件后再发布。'))
                              : null
                          );
                        })()
                ),
                h(
                  'div',
                  { className: 'fa-ext-dw-f' },
                  h('span', { className: 'fa-ext-muted' }, trialDrawer.state === 'pick' ? '仅执行 L1 规则层安全对比，不修改正式数据' : ''),
                  h(
                    'div',
                    { style: { display: 'flex', gap: '8px' } },
                    trialDrawer.state === 'done'
                      ? h(
                          React.Fragment,
                          null,
                          h('button', { className: 'fa-btn fa-btn-secondary', onClick: openTrialDrawer }, '重新试抽'),
                          hasDraft ? h('button', { className: 'fa-btn fa-btn-primary', onClick: () => { setTrialDrawer(null); setPublishModal({ note: '', strategy: 'unconfirmed' }); } }, '去发布') : null
                        )
                      : h(
                          React.Fragment,
                          null,
                          h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setTrialDrawer(null) }, '取消'),
                          h('button', {
                            className: 'fa-btn fa-btn-primary',
                            disabled: busy || trialDrawer.pickedIds.length === 0 || trialDrawer.state === 'running',
                            onClick: async () => {
                              setTrialDrawer({ ...trialDrawer, state: 'running' });
                              try {
                                const res = await rpc('extractors.testRun', { id: ext.id, doc_ids: trialDrawer.pickedIds, run_ai: false });
                                setTrialDrawer((prev) => prev ? { ...prev, state: 'done', result: res } : null);
                              } catch (e) {
                                showToast('试抽失败：' + e.message);
                                setTrialDrawer((prev) => prev ? { ...prev, state: 'pick' } : null);
                              }
                            },
                          }, h(PlayIcon), '开始试抽')
                        )
                  )
                )
              )
            )
          : null,
        publishModal
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setPublishModal(null); } },
              h(
                'div',
                { className: 'fa-modal-card', style: { width: '500px' } },
                h('div', { className: 'fa-modal-head' }, h('span', null, `发布 ${ext.name} v${(ext.published_version || 1) + 1}`), h('button', { className: 'fa-icon-close', onClick: () => setPublishModal(null) }, h(CloseIcon))),
                h(
                  'div',
                  { className: 'fa-modal-body' },
                  h('div', { style: { fontSize: '12px', color: 'var(--fa-text-tertiary)', marginTop: '-6px' } }, `发布后立即生效${extractors.some((x) => x.parent_id === ext.id) ? '；基于它定制的子抽取器会自动继承未覆盖的改动' : ''}`),
                  h('label', { className: 'fa-field' }, h('span', null, '版本说明'), h('input', { className: 'fa-input', placeholder: '简述本次调整内容', value: publishModal.note, onChange: (e) => setPublishModal({ ...publishModal, note: e.target.value }) })),
                  h(
                    'div',
                    { className: 'fa-field' },
                    h('span', null, `已有 ${docCount} 份文档使用 v${ext.published_version || 1} 抽取`),
                    h(
                      'div',
                      { style: { display: 'flex', flexDirection: 'column', gap: '8px', marginTop: '4px' } },
                      [
                        ['unconfirmed', '只重抽未确认的结果', '人工确认过的保留；新结果不同的标记“新版本有差异”', true],
                        ['all', '全部重新抽取', `${docCount} 份文档全部按新版本重抽`, false],
                        ['none', '暂不重抽', '仅对之后上传的文件生效，旧文档可随时手动重抽', false],
                      ].map(([k, t, d, rec]) =>
                        h(
                          'div',
                          { key: k, className: `fa-ext-opt ${publishModal.strategy === k ? 'on' : ''}`, onClick: () => setPublishModal({ ...publishModal, strategy: k }) },
                          h('span', { className: 'fa-ext-radio' }),
                          h('div', { style: { flex: 1 } }, h('div', { className: 'fa-ext-opt-t' }, t, rec ? h('span', { className: 'fa-badge fa-badge-neutral', style: { marginLeft: '6px' } }, '推荐') : null), h('div', { className: 'fa-ext-opt-d' }, d))
                        )
                      )
                    )
                  )
                ),
                h(
                  'div',
                  { className: 'fa-modal-foot' },
                  h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setPublishModal(null) }, '取消'),
                  h('button', {
                    className: 'fa-btn fa-btn-primary',
                    disabled: busy,
                    onClick: async () => {
                      setBusy(true);
                      try {
                        const res = await rpc('extractors.publish', {
                          id: ext.id,
                          note: publishModal.note || `发布 v${(ext.published_version || 1) + 1}`,
                          reextract_strategy: publishModal.strategy,
                        });
                        setPublishModal(null);
                        if (res && res.detail) setDetailData(res.detail);
                        else await loadExtDetail(ext.id, true);
                        await onReloadExtractors();
                        showToast(publishModal.strategy === 'none' ? `已发布 v${res.version}` : `已发布 v${res.version}，已按策略处理历史文档`);
                      } catch (e) {
                        showToast('发布失败：' + e.message);
                      } finally {
                        setBusy(false);
                      }
                    },
                  }, '发布')
                )
              )
            )
          : null,
        diffModal
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setDiffModal(null); } },
              h(
                'div',
                { className: 'fa-modal-card', style: { width: '680px' } },
                h('div', { className: 'fa-modal-head' }, h('span', null, `版本配置对比 · v${diffModal.versionObj.version} vs 当前线上 v${ext.published_version || 1}`), h('button', { className: 'fa-icon-close', onClick: () => setDiffModal(null) }, h(CloseIcon))),
                h(
                  'div',
                  { className: 'fa-modal-body' },
                  h(
                    'div',
                    { className: 'fa-diff-grid' },
                    h('div', { className: 'fa-diff-box' }, h('div', { className: 'fa-diff-head' }, `历史版本 v${diffModal.versionObj.version}`), h('pre', { className: 'fa-diff-content', style: { margin: 0, fontSize: '11.5px' } }, JSON.stringify(diffModal.versionObj.config || parseObjField(diffModal.versionObj.config_json, {}), null, 2))),
                    h('div', { className: 'fa-diff-box' }, h('div', { className: 'fa-diff-head' }, `当前版本 v${ext.published_version || 1}`), h('pre', { className: 'fa-diff-content', style: { margin: 0, fontSize: '11.5px' } }, JSON.stringify(diffModal.currentConfig || {}, null, 2)))
                  )
                ),
                h('div', { className: 'fa-modal-foot' }, h('button', { className: 'fa-btn fa-btn-primary', onClick: () => setDiffModal(null) }, '关闭'))
              )
            )
          : null
      );
    }

    function ArchiveStudioPage(props) {
      const connection = props && props.connection;
      const [mode, setMode] = useState('standards');
      const [activeProjectId, setActiveProjectId] = useState('');
      const [view, setView] = useState('list');
      const [navOpen, setNavOpen] = useState({ archive: true, standards: true, reports: true, ind6: false });

      // Auth & RBAC context from DSH base plugin (/api/auth/me)
      const [me, setMe] = useState({ loaded: false, user: null, departments: [], projects: [], visibleUsers: [] });

      // Folder & 3-space navigation state
      const [stdFolders, setStdFolders] = useState([]);
      const [stdFolderPath, setStdFolderPath] = useState('');
      const [repSpace, setRepSpace] = useState('personal'); // 'personal' | 'department' | 'project'
      const [repSpaceId, setRepSpaceId] = useState('');
      const [repOwnerUser, setRepOwnerUser] = useState('');
      const [repFolderPath, setRepFolderPath] = useState('');
      const [repFolders, setRepFolders] = useState([]);
      const [spaceCounts, setSpaceCounts] = useState({ all: 0, personal: 0, department: 0, project: 0 });
      const [folderModal, setFolderModal] = useState({ open: false, name: '' });
      const [moveModal, setMoveModal] = useState(null); // { kind, id, name, folderPath, spaceType, spaceId }
      const [search, setSearch] = useState('');

      // Standards filters
      const [stdFilter, setStdFilter] = useState('all');
      const [stdRoleFilter, setStdRoleFilter] = useState('');
      const [stdStageFilter, setStdStageFilter] = useState('');
      const [stdDiscFilter, setStdDiscFilter] = useState('');
      const [stdConfirmFilter, setStdConfirmFilter] = useState('all');

      // Rules filters
      const [ruleSourceKind, setRuleSourceKind] = useState('all'); // 'all' | 'standard' | 'report'
      const [ruleReportFilter, setRuleReportFilter] = useState('all');
      const [ruleChapFilter, setRuleChapFilter] = useState('all');
      const [ruleStatusFilter, setRuleStatusFilter] = useState('all');

      // Cross-doc Standards KU review queue (P2-12)
      const [stdReviewQueue, setStdReviewQueue] = useState({ total: 0, items: [] });

      const [stdCounts, setStdCounts] = useState({ all: 0, active: 0, partial: 0, repealed: 0, unlinked: 0 });
      const [standards, setStandards] = useState([]);
      const [reports, setReports] = useState([]);
      const [rules, setRules] = useState([]);
      const [benchmarks, setBenchmarks] = useState([]);
      const [benchmarkGroups, setBenchmarkGroups] = useState([]);

      const [selectedId, setSelectedId] = useState('');
      const [stdDetail, setStdDetail] = useState(null);
      const [repDetail, setRepDetail] = useState(null);
      const [ruleDetail, setRuleDetail] = useState(null);

      // Reports tabs & sub-filters
      const [reportTab, setReportTab] = useState('lint');
      const [lintFilter, setLintFilter] = useState('all');
      const [lintMasterForm, setLintMasterForm] = useState({ issueId: '', mode: '', value: '', note: '' });
      const [citDiscFilter, setCitDiscFilter] = useState('all');
      const [citStatusFilter, setCitStatusFilter] = useState('all');
      const [citPage, setCitPage] = useState(1);
      const [factCatFilter, setFactCatFilter] = useState('all');
      const [factViewFilter, setFactViewFilter] = useState('all');
      const [tablesCollapsed, setTablesCollapsed] = useState(false);

      const [refChapter, setRefChapter] = useState('all');
      const [subKey, setSubKey] = useState('');
      const [refQuery, setRefQuery] = useState('');
      const [refMatchIdx, setRefMatchIdx] = useState(0);
      const [dragOver, setDragOver] = useState(false);

      // Benchmark candidate / inline edit state
      const [bmInspectId, setBmInspectId] = useState('');
      const [bmEditValues, setBmEditValues] = useState({});

      // Inline editing states
      const [editingStd, setEditingStd] = useState(false);
      const [stdForm, setStdForm] = useState({});
      const [paramForm, setParamForm] = useState(null);
      const [editingRep, setEditingRep] = useState(false);
      const [repForm, setRepForm] = useState({});
      const [editingChunk, setEditingChunk] = useState(false);
      const [chunkForm, setChunkForm] = useState({});
      const [editingBlockId, setEditingBlockId] = useState('');
      const [blockForm, setBlockForm] = useState({});
      const [editingRule, setEditingRule] = useState(false);
      const [ruleForm, setRuleForm] = useState({});
      const [ruleReviewer, setRuleReviewer] = useState('咨询专家');
      const [ruleComment, setRuleComment] = useState('');

      const [preview, setPreview] = useState({ open: false, kind: '', docId: '', filePath: '', title: '', page: 1, iframeKey: 1, mode: 'text', text: '', textAvailable: false, error: '', highlight: '', param: null });
      const [models, setModels] = useState([]);
      const [extractors, setExtractors] = useState([]);
      const [initialExtId, setInitialExtId] = useState('');
      const [paidBatchModal, setPaidBatchModal] = useState(null);
      const [reassignModal, setReassignModal] = useState(null);
      const [stdMoreOpen, setStdMoreOpen] = useState(false);
      const [repMoreOpen, setRepMoreOpen] = useState(false);
      const [importOpen, setImportOpen] = useState(false);
      const [blockConfirmModal, setBlockConfirmModal] = useState(null);
      const [extractModalOpen, setExtractModalOpen] = useState(false);
      const [extractTargetId, setExtractTargetId] = useState('');
      const [batchJob, setBatchJob] = useState(null);
      const [busy, setBusy] = useState(false);
      const [toast, setToast] = useState('');

      const fileInputRef = useRef(null);
      const folderInputRef = useRef(null);
      const toastTimerRef = useRef(null);
      const pollTimerRef = useRef(null);
      const rulesRef = useRef([]);
      rulesRef.current = rules;

      const showToast = useCallback((msg) => {
        setToast(msg);
        if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
        toastTimerRef.current = setTimeout(() => setToast(''), 2800);
      }, []);

      useEffect(() => {
        return () => {
          if (pollTimerRef.current) clearInterval(pollTimerRef.current);
          if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
        };
      }, []);

      const rpc = useCallback(async (method, payload) => {
        if (!connection || !connection.rpc) throw new Error('DSH 连接未就绪');
        const res = await connection.rpc.call(CHANNEL, method, payload || {});
        if (!res || !res.ok) {
          const err = new Error((res && res.error && res.error.message) || '请求失败');
          err.code = res && res.error && res.error.code;
          err.details = (res && res.error && res.error.details) || {};
          throw err;
        }
        return res.value;
      }, [connection]);


      const canPerm = useCallback((permKey) => {
        if (!me.user) return false;
        if (me.user.isAdmin) return true;
        return Boolean(me.user.permissions && me.user.permissions[permKey]);
      }, [me]);

      const canSpace = useCallback((st, sid, ownerU, action) => {
        if (!me.user) return false;
        if (me.user.isAdmin) return true;
        if (st === 'personal') {
          if (ownerU && ownerU !== me.user.username) return false;
          const k = action === 'confirm' ? 'reports.personal.upload' : `reports.personal.${action}`;
          return Boolean(me.user.permissions && me.user.permissions[k]);
        }
        if (st === 'department') {
          if (sid && !(me.user.departmentIds || []).includes(sid)) return false;
          return Boolean(me.user.permissions && me.user.permissions[`reports.department.${action}`]);
        }
        if (st === 'project') {
          if (sid && !(me.user.projectIds || []).includes(sid)) return false;
          return Boolean(me.user.permissions && me.user.permissions[`reports.project.${action}`]);
        }
        return false;
      }, [me]);

      const loadModels = useCallback(async () => {
        try {
          const data = await rpc('models.list', {});
          setModels(data.items || []);
        } catch (_e) {}
      }, [rpc]);

      const loadExtractors = useCallback(async () => {
        try {
          const data = await rpc('extractors.list', { include_disabled: true });
          setExtractors(data.items || []);
        } catch (_e) {}
      }, [rpc]);

      useEffect(() => {
        fetch('/api/auth/me', { credentials: 'same-origin' })
          .then((r) => (r.ok ? r.json() : null))
          .then((data) => {
            if (data && data.authenticated && data.user) {
              setMe({
                loaded: true,
                user: data.user,
                departments: data.departments || [],
                projects: data.projects || [],
                visibleUsers: data.visibleUsers || [],
              });
              if (!data.user.isAdmin) {
                setRepOwnerUser(data.user.username);
              }
            } else {
              setMe((prev) => ({ ...prev, loaded: true }));
            }
          })
          .catch(() => setMe((prev) => ({ ...prev, loaded: true })));
      }, []);

      useEffect(() => {
        if (me.loaded && me.user && me.user.isAdmin) {
          loadModels();
          loadExtractors();
        }
      }, [me.loaded, me.user, loadModels, loadExtractors]);

      const loadStdFolders = useCallback(async () => {
        try {
          const data = await rpc('folders.list', { kind: 'standard' });
          setStdFolders(data.items || []);
        } catch (_e) {}
      }, [rpc]);

      const loadRepFolders = useCallback(async (st, sid, ownerU) => {
        try {
          const data = await rpc('folders.list', {
            kind: 'report',
            space_type: st || 'personal',
            space_id: st === 'personal' ? '' : (sid || ''),
            owner_user: st === 'personal' ? (ownerU || '') : '',
          });
          setRepFolders(data.items || []);
        } catch (_e) {}
      }, [rpc]);

      const loadStandards = useCallback(async (qVal, stVal, keepSel, roleVal, stageVal, discVal, confirmVal, folderVal) => {
        try {
          const effFolder = folderVal !== undefined ? folderVal : stdFolderPath;
          const payload = { q: qVal, status: stVal };
          if (effFolder && !(qVal || '').trim()) payload.folder_path = effFolder;
          if (roleVal) payload.standard_role = roleVal;
          if (stageVal) payload.school_stage = stageVal;
          if (discVal) payload.discipline = discVal;
          if (confirmVal && confirmVal !== 'all') payload.confirm_status = confirmVal;
          const data = await rpc('standards.list', payload);
          loadStdFolders();
          setStdCounts(data.counts || { all: 0, active: 0, partial: 0, repealed: 0, unlinked: 0 });
          const list = data.items || [];
          setStandards(list);
          if (!keepSel) {
            if (list.length === 0) {
              setSelectedId('');
              setStdDetail(null);
            } else {
              const preferred = list.find((x) => x.status === 'repealed') || list[0];
              setSelectedId((prev) => (list.some((x) => x.id === prev) ? prev : preferred.id));
            }
          }
        } catch (e) {
          showToast(e.message);
        }
      }, [rpc, showToast, stdFolderPath, loadStdFolders]);

      const loadReports = useCallback(async (qVal, keepSel) => {
        try {
          const [repData, bmData] = await Promise.all([
            rpc('reports.list', { q: qVal }),
            rpc('benchmarks.list', { only_archived: false }),
          ]);
          const list = repData.items || [];
          setReports(list);
          if (repData.space_counts) setSpaceCounts(repData.space_counts);
          setBenchmarks(bmData.items || []);
          setBenchmarkGroups(bmData.groups || []);
          if (!keepSel) {
            if (list.length === 0) {
              setSelectedId('');
              setRepDetail(null);
            } else {
              setSelectedId((prev) => (list.some((x) => x.id === prev) ? prev : list[0].id));
            }
          }
        } catch (e) {
          showToast(e.message);
        }
      }, [rpc, showToast]);

      const loadStdReviewQueue = useCallback(async (qVal = '') => {
        try {
          const data = await rpc('knowledge.unitsList', {
            doc_kind: 'standard',
            verify_status: 'partial',
            review_status: 'pending',
            sort: 'impact',
            q: qVal || '',
            limit: 200,
          });
          setStdReviewQueue({ total: data.total || 0, items: data.items || [] });
        } catch (_e) {
          // ignore if user lacks standards.view permission
        }
      }, [rpc]);

      const loadRules = useCallback(async (qVal, chapVal, statusVal, keepSel, repVal, srcKindVal = 'all') => {
        try {
          const payload = { q: qVal || '' };
          if (chapVal && chapVal !== 'all') payload.chapter = chapVal;
          if (statusVal && statusVal !== 'all') payload.expert_status = statusVal;
          if (repVal && repVal !== 'all') payload.report_id = repVal;
          if (srcKindVal && srcKindVal !== 'all') payload.source_kind = srcKindVal;
          const data = await rpc('rules.list', payload);
          const list = data.items || [];
          setRules(list);
          if (!keepSel) {
            if (list.length === 0) {
              setSelectedId('');
              setRuleDetail(null);
            } else {
              setSelectedId((prev) => (list.some((x) => x.id === prev) ? prev : list[0].id));
            }
          }
        } catch (e) {
          showToast(e.message);
        }
      }, [rpc, showToast]);

      useEffect(() => {
        loadStandards('', 'all', false, '', '', '', 'all');
        loadReports('', true);
        loadRules('', 'all', 'all', true, 'all', 'all');
        loadStdReviewQueue('');
      }, [loadStandards, loadReports, loadRules, loadStdReviewQueue]);

      useEffect(() => {
        const timer = setTimeout(() => {
          if (mode === 'standards') {
            if (stdFilter === 'review_queue') {
              loadStdReviewQueue(search);
            } else {
              loadStandards(search, stdFilter, true, '', '', '', 'all', stdFolderPath);
              loadStdReviewQueue('');
            }
          } else if (mode === 'reports') {
            loadReports(search, true);
            loadRepFolders(repSpace, repSpaceId, repOwnerUser);
          } else if (mode === 'rules') {
            loadRules(search, ruleChapFilter, ruleStatusFilter, false, ruleReportFilter, ruleSourceKind);
          } else if (mode === 'models' && me.user && me.user.isAdmin) {
            loadModels();
          } else if (mode === 'extractors' && me.user && me.user.isAdmin) {
            loadExtractors();
          }
        }, 100);
        return () => clearTimeout(timer);
      }, [
        mode, search, stdFilter, stdFolderPath,
        repSpace, repSpaceId, repOwnerUser, repFolderPath,
        ruleSourceKind, ruleReportFilter, ruleChapFilter, ruleStatusFilter,
        me.user,
        loadStandards, loadReports, loadRules, loadStdReviewQueue, loadRepFolders, loadModels, loadExtractors,
      ]);

      // Auto-poll every 2.5s while viewing a standard/report whose AI refinement is queued or running
      useEffect(() => {
        if (view !== 'detail' || !selectedId) return;
        const activeStatus = mode === 'standards'
          ? (stdDetail && stdDetail.id === selectedId ? stdDetail.ai_status : '')
          : mode === 'reports'
            ? (repDetail && repDetail.id === selectedId ? repDetail.ai_status : '')
            : '';
        if (!['pending', 'queued', 'running'].includes(activeStatus)) return;
        let cancelled = false;
        const timer = setInterval(async () => {
          if (cancelled) return;
          try {
            if (mode === 'standards') {
              const d = await rpc('standards.detail', { id: selectedId });
              if (!cancelled && d) {
                setStdDetail(d);
                if (!['pending', 'queued', 'running'].includes(d.ai_status)) {
                  loadStandards(search, stdFilter, true, '', '', '', 'all', stdFolderPath);
                }
              }
            } else if (mode === 'reports') {
              const d = await rpc('reports.detail', { id: selectedId });
              if (!cancelled && d) {
                setRepDetail(d);
                if (!['pending', 'queued', 'running'].includes(d.ai_status)) {
                  loadReports(search, true);
                }
              }
            }
          } catch (_e) {}
        }, 2500);
        return () => {
          cancelled = true;
          clearInterval(timer);
        };
      }, [view, mode, selectedId, stdDetail && stdDetail.ai_status, repDetail && repDetail.ai_status, rpc]);

      useEffect(() => {
        if (!selectedId) return;
        let cancelled = false;
        setEditingStd(false);
        setParamForm(null);
        setEditingRep(false);
        setEditingChunk(false);
        setEditingBlockId('');
        setEditingRule(false);
        setLintMasterForm({ issueId: '', mode: '', value: '', note: '' });
        if (mode === 'standards') {
          rpc('standards.detail', { id: selectedId })
            .then((d) => { if (!cancelled) setStdDetail(d); })
            .catch(() => {});
        } else if (mode === 'reports') {
          rpc('reports.detail', { id: selectedId })
            .then((d) => {
              if (!cancelled) {
                setRepDetail(d);
                setLintFilter('all');
                setCitDiscFilter('all');
                setCitStatusFilter('all');
                setCitPage(1);
                setFactCatFilter('all');
                setFactViewFilter('all');
                if (d.reference_chunks && d.reference_chunks.length > 0) {
                  const first = d.reference_chunks[0];
                  setRefChapter(chapterKeyOf(first.canonical_section));
                  setSubKey(first.sub_key);
                } else {
                  setRefChapter('all');
                  setSubKey('');
                }
              }
            })
            .catch(() => {});
        } else if (mode === 'rules') {
          const matchedRule = (rulesRef.current || []).find((x) => x.id === selectedId);
          const detailPayload = { id: selectedId };
          if (matchedRule && matchedRule.source_report_id) {
            detailPayload.report_id = matchedRule.source_report_id;
          } else if (ruleReportFilter && ruleReportFilter !== 'all') {
            detailPayload.report_id = ruleReportFilter;
          }
          rpc('rules.detail', detailPayload)
            .then((d) => {
              if (!cancelled) {
                const rule = d && d.rule ? d.rule : d;
                setRuleDetail(rule);
                setRuleComment((rule && rule.review_comment) || '');
              }
            })
            .catch(() => {});
        }
        return () => { cancelled = true; };
      }, [mode, selectedId, rpc, ruleReportFilter]);

      const switchMode = (nextMode, targetExtId = '') => {
        setView('list');
        setMode(nextMode);
        setSearch('');
        setEditingStd(false);
        setParamForm(null);
        setEditingRep(false);
        setEditingChunk(false);
        setEditingBlockId('');
        setEditingRule(false);
        setStdMoreOpen(false);
        setRepMoreOpen(false);
        setPreview({ open: false, kind: '', docId: '', filePath: '', title: '', page: 1, iframeKey: 1, mode: 'text', text: '', textAvailable: false, error: '', highlight: '', param: null });
        if (nextMode === 'extractors' || nextMode === 'models') {
          setNavOpen((o) => ({ ...o, standards: false, reports: false, ind6: false }));
          if (nextMode === 'extractors') setInitialExtId(targetExtId || '');
          return;
        }
        if (nextMode === 'standards') {
          if (standards.length > 0) {
            const pref = standards.find((x) => x.status === 'repealed') || standards[0];
            setSelectedId(pref.id);
          } else {
            setSelectedId('');
            setStdDetail(null);
          }
        } else if (nextMode === 'reports') {
          if (reports.length > 0) {
            setSelectedId(reports[0].id);
          } else {
            setSelectedId('');
            setRepDetail(null);
          }
        } else {
          if (rules.length > 0) {
            setSelectedId(rules[0].id);
          } else {
            setSelectedId('');
            setRuleDetail(null);
            loadRules('', ruleChapFilter, ruleStatusFilter, false, ruleReportFilter);
          }
        }
      };

      const openDocPreview = async ({ kind, id, filePath, title, page = 1, param = null, highlight = '' }) => {
        if (!filePath && (!kind || !id)) {
          showToast('当前条目尚未关联实体文件');
          return;
        }
        const safePage = Math.max(1, Number(page) || 1);
        const displayTitle = title || (filePath ? filePath.split('/').pop() : '原文预览');
        if (!kind || !id) {
          setPreview({
            open: true, kind: '', docId: '', filePath: filePath || '', title: displayTitle, page: safePage, iframeKey: Date.now(),
            mode: 'loading', text: '', textAvailable: true, error: '', highlight: highlight || '', param,
          });
          try {
            const res = await rpc('preview', { file_path: filePath });
            setPreview((pv) => ({ ...pv, mode: 'text', title: res.title || displayTitle, text: res.text || '' }));
          } catch (e) {
            setPreview((pv) => ({ ...pv, mode: 'text', text: e.message }));
          }
          return;
        }

        setPreview({
          open: true, kind, docId: id, filePath: filePath || '', title: displayTitle, page: safePage, iframeKey: Date.now(),
          mode: 'loading', text: '', textAvailable: Boolean(filePath), error: '', highlight: highlight || '', param,
        });

        try {
          const resp = await fetch(`/api/feasi/file?kind=${encodeURIComponent(kind)}&id=${encodeURIComponent(id)}`, {
            method: 'GET',
            headers: { Range: 'bytes=0-0' },
            credentials: 'same-origin',
          });
          if (resp.ok || resp.status === 206 || resp.status === 416) {
            setPreview((pv) => (pv.open && pv.docId === id ? { ...pv, mode: 'pdf', iframeKey: pv.iframeKey + 1 } : pv));
            return;
          }
          const errJson = await resp.json().catch(() => ({}));
          let fallbackText = '';
          if (filePath) {
            try {
              const txtRes = await rpc('preview', { file_path: filePath });
              fallbackText = txtRes.text || '';
            } catch (_e2) {}
          }
          setPreview((pv) => (pv.open && pv.docId === id ? {
            ...pv,
            mode: 'text',
            text: fallbackText || errJson.error || '无法加载原生 PDF 预览',
            error: errJson.error || '当前格式暂不支持原生 PDF 预览，已切换为文本预览',
          } : pv));
        } catch (e) {
          let fallbackText = '';
          if (filePath) {
            try {
              const txtRes = await rpc('preview', { file_path: filePath });
              fallbackText = txtRes.text || '';
            } catch (_e2) {}
          }
          setPreview((pv) => (pv.open && pv.docId === id ? {
            ...pv,
            mode: 'text',
            text: fallbackText || e.message,
            error: e.message,
          } : pv));
        }
      };

      const openFilePreview = (filePath, title, highlight) => openDocPreview({
        kind: mode === 'standards' ? 'standard' : (mode === 'reports' ? 'report' : ''),
        id: selectedId,
        filePath,
        title,
        page: 1,
        highlight,
      });

      const handleTogglePreviewText = async () => {
        if (preview.mode === 'text') {
          setPreview((pv) => ({ ...pv, mode: 'pdf', iframeKey: pv.iframeKey + 1 }));
          return;
        }
        if (!preview.text && preview.filePath) {
          try {
            const res = await rpc('preview', { file_path: preview.filePath });
            setPreview((pv) => ({ ...pv, mode: 'text', text: res.text || '' }));
            return;
          } catch (e) {
            setPreview((pv) => ({ ...pv, mode: 'text', text: e.message }));
            return;
          }
        }
        setPreview((pv) => ({ ...pv, mode: 'text' }));
      };

      const handleAiQueueAction = async (action, kind, docIds) => {
        const ids = Array.isArray(docIds) ? docIds.filter(Boolean) : (docIds ? [docIds] : []);
        if (ids.length === 0) return;
        setBusy(true);
        try {
          await rpc(`aiQueue.${action}`, { kind, doc_ids: ids, doc_id: ids[0] });
          if (kind === 'standard') {
            if (stdDetail && ids.includes(stdDetail.id)) {
              const d = await rpc('standards.detail', { id: stdDetail.id });
              setStdDetail(d);
            }
            await loadStandards(search, stdFilter, true, stdRoleFilter, stdStageFilter, stdDiscFilter, stdConfirmFilter);
          } else {
            if (repDetail && ids.includes(repDetail.id)) {
              await refreshReportDetail(repDetail.id);
            }
            await loadReports(search, true);
          }
          showToast(action === 'confirm' ? '已加入后台 AI 精炼队列' : action === 'retry' ? '已重新加入 AI 精炼队列' : '已跳过 AI 精炼，保留规则抽取结果');
        } catch (e) {
          showToast('队列操作失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      // ---- Standard Handlers ----
      const startEditStd = () => {
        if (!stdDetail) return;
        setStdForm({
          id: stdDetail.id,
          name: stdDetail.name || '',
          code: stdDetail.code || '',
          status: stdDetail.status || 'active',
          standard_role: stdDetail.standard_role || 'tech_spec',
          school_stage: stdDetail.school_stage || '通用',
          discipline: stdDetail.discipline || '通用',
          region_level: stdDetail.region_level || 'national',
          version_group: stdDetail.version_group || '',
          issuer: stdDetail.issuer || '',
          publish_date: stdDetail.publish_date || '',
          effective_date: stdDetail.effective_date || '',
          region: stdDetail.region || '全国',
          industry: stdDetail.industry || '通用',
          investment_type: stdDetail.investment_type || '通用',
          category: stdDetail.category || '',
          supersedes: stdDetail.supersedes || '',
          superseded_by: stdDetail.superseded_by || '',
          applicable_chapters: Array.isArray(stdDetail.applicable_chapters) ? stdDetail.applicable_chapters : [],
          recommended_wording: stdDetail.recommended_wording || '',
          summary: stdDetail.summary || '',
        });
        setEditingStd(true);
      };

      const saveEditStd = async () => {
        setBusy(true);
        try {
          const res = await rpc('standards.update', stdForm);
          setStdDetail(res.standard);
          setEditingStd(false);
          await loadStandards(search, stdFilter, true, stdRoleFilter, stdStageFilter, stdDiscFilter, stdConfirmFilter);
          showToast('标准元信息已保存');
        } catch (e) {
          showToast('保存失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const startAddParam = () => {
        if (!stdDetail) return;
        setParamForm({
          standard_id: stdDetail.id,
          id: '',
          param_key: '',
          param_type: 'numeric_limit',
          param_val: '',
          numeric_limit: '',
          unit: '',
          clause_ref: '',
          applicable_chapters: Array.isArray(stdDetail.applicable_chapters) ? stdDetail.applicable_chapters : [],
          applicable_stage: '可研编制',
          effective_status: stdDetail.status === 'repealed' ? 'repealed' : 'active',
          source_page: 0,
          confirmed: true,
        });
      };

      const startEditParam = (p) => {
        setParamForm({
          standard_id: stdDetail.id,
          id: p.id,
          param_key: p.param_key || '',
          param_type: p.param_type || 'numeric_limit',
          param_val: p.param_val || '',
          numeric_limit: p.numeric_limit || '',
          unit: p.unit || '',
          clause_ref: p.clause_ref || '',
          applicable_chapters: Array.isArray(p.applicable_chapters) ? p.applicable_chapters : [],
          applicable_stage: p.applicable_stage || '',
          effective_status: p.effective_status || 'active',
          source_page: p.source_page || 0,
          confirmed: !!p.confirmed,
        });
      };

      const saveParamForm = async () => {
        if (!paramForm) return;
        setBusy(true);
        try {
          await rpc('standards.upsertParam', {
            ...paramForm,
            source_page: Number(paramForm.source_page) || 0,
          });
          const d = await rpc('standards.detail', { id: stdDetail.id });
          setStdDetail(d);
          setParamForm(null);
          await loadStandards(search, stdFilter, true, stdRoleFilter, stdStageFilter, stdDiscFilter, stdConfirmFilter);
          showToast('规则条目已保存');
        } catch (e) {
          showToast('保存失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleDeleteParam = async (paramId) => {
        if (!window.confirm('确认删除此条规则？')) return;
        setBusy(true);
        try {
          await rpc('standards.deleteParam', { param_id: paramId });
          const d = await rpc('standards.detail', { id: selectedId });
          setStdDetail(d);
          await loadStandards(search, stdFilter, true, stdRoleFilter, stdStageFilter, stdDiscFilter, stdConfirmFilter);
          showToast('已删除规则');
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleReviewKu = async (kuId, action) => {
        setBusy(true);
        try {
          await rpc('knowledge.unitsReview', { id: kuId, action });
          if (mode === 'standards' && view === 'detail' && selectedId) {
            const d = await rpc('standards.detail', { id: selectedId });
            setStdDetail(d);
          } else if (mode === 'reports' && view === 'detail' && selectedId) {
            const d = await rpc('reports.detail', { id: selectedId });
            setRepDetail(d);
          }
          if (mode === 'standards') {
            loadStdReviewQueue(stdFilter === 'review_queue' ? search : '');
          }
          showToast(action === 'confirm' ? '知识单元已通过复核' : '知识单元已驳回');
        } catch (e) {
          showToast('复核失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleBatchReviewKu = async (docKind, docId, action = 'confirm', onlyVerified = true) => {
        setBusy(true);
        try {
          const res = await rpc('knowledge.unitsBatchReview', {
            doc_kind: docKind,
            doc_id: docId,
            action,
            only_verified: onlyVerified,
          });
          if (docKind === 'standard') {
            const d = await rpc('standards.detail', { id: docId });
            setStdDetail(d);
            loadStdReviewQueue('');
          } else {
            const d = await rpc('reports.detail', { id: docId });
            setRepDetail(d);
          }
          showToast(`已批量通过 ${res.updated || 0} 条已校验知识单元`);
        } catch (e) {
          showToast('批量复核失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleConfirmParam = async (paramId, nextConfirmed = true) => {
        try {
          await rpc('standards.confirmParam', { param_id: paramId, confirmed: nextConfirmed });
          const d = await rpc('standards.detail', { id: selectedId });
          setStdDetail(d);
          await loadStandards(search, stdFilter, true, stdRoleFilter, stdStageFilter, stdDiscFilter, stdConfirmFilter);
          showToast(nextConfirmed ? '参数已确认生效' : '参数已撤回为待确认');
        } catch (e) {
          showToast(e.message);
        }
      };

      const handleConfirmParamsBatch = async (stdId, pendingIds) => {
        if (!pendingIds || pendingIds.length === 0) return;
        setBusy(true);
        try {
          await rpc('standards.confirmParamsBatch', {
            standard_id: stdId,
            param_ids: pendingIds,
            confirmed: true,
          });
          const d = await rpc('standards.detail', { id: stdId });
          setStdDetail(d);
          await loadStandards(search, stdFilter, true, stdRoleFilter, stdStageFilter, stdDiscFilter, stdConfirmFilter);
          showToast(`已批量确认 ${pendingIds.length} 条参数生效`);
        } catch (e) {
          showToast('批量确认失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleRefineStandard = async (stdId) => {
        setBusy(true);
        showToast('正在调用 DeepSeek 定向抽取结构化条文与限值...');
        try {
          await rpc('standards.refine', { id: stdId });
          const d = await rpc('standards.detail', { id: stdId });
          setStdDetail(d);
          await loadStandards(search, stdFilter, true, stdRoleFilter, stdStageFilter, stdDiscFilter, stdConfirmFilter);
          showToast('已生成候选参数草稿，请核对后确认生效');
        } catch (e) {
          showToast('精炼失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleDeleteStandard = async (std) => {
        if (!std || !std.id) return;
        if (!window.confirm(`确认删除标准「${std.name}」及其关联文件？`)) return;
        setBusy(true);
        try {
          await rpc('standards.delete', { id: std.id });
          setPreview({ open: false, title: '', text: '', loading: false, highlight: '' });
          await loadStandards(search, stdFilter, false, stdRoleFilter, stdStageFilter, stdDiscFilter, stdConfirmFilter);
          showToast('已删除标准记录');
        } catch (e) {
          showToast('删除失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      // ---- Report Handlers ----
      const refreshReportDetail = async (rid) => {
        const d = await rpc('reports.detail', { id: rid });
        setRepDetail(d);
        return d;
      };

      const startEditRep = () => {
        if (!repDetail) return;
        setRepForm({
          id: repDetail.id,
          name: repDetail.name || '',
          region: repDetail.region || '',
          industry: repDetail.industry || '',
          project_nature: repDetail.project_nature || '',
          outline_type: repDetail.outline_type || '',
        });
        setEditingRep(true);
      };

      const saveEditRep = async () => {
        setBusy(true);
        try {
          const res = await rpc('reports.update', repForm);
          setRepDetail(res.report);
          setEditingRep(false);
          await loadReports(search, true);
          showToast('报告元信息已保存');
        } catch (e) {
          showToast('保存失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleReingestReport = async (repId) => {
        setBusy(true);
        showToast('正在重新解析报告...');
        try {
          await rpc('reports.reingest', { id: repId });
          await Promise.all([
            refreshReportDetail(repId),
            loadReports(search, true),
            loadRules(search, ruleChapFilter, ruleStatusFilter, true, ruleReportFilter),
          ]);
          showToast('已完成重新解析、核对体检与脱敏');
        } catch (e) {
          showToast('重新解析失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleToggleArchiveReport = async (repId, nextArchived) => {
        try {
          await rpc('reports.confirm', { id: repId, archived: nextArchived });
          await Promise.all([
            refreshReportDetail(repId),
            loadReports(search, true),
          ]);
          showToast(nextArchived ? '已确认入库，并同步至 DSH 检索工具' : '已撤回至待审状态');
        } catch (e) {
          showToast(e.message);
        }
      };

      const handleDeleteReport = async (rep) => {
        if (!rep || !rep.id) return;
        if (!window.confirm(`确认删除历史报告「${rep.name}」及已生成的核对项、骨架与指标？`)) return;
        setBusy(true);
        try {
          await rpc('reports.delete', { id: rep.id });
          setPreview({ open: false, title: '', text: '', loading: false, highlight: '' });
          await Promise.all([
            loadReports(search, false),
            loadRules(search, ruleChapFilter, ruleStatusFilter, true, ruleReportFilter),
          ]);
          showToast('已删除历史报告');
        } catch (e) {
          showToast('删除失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleLintAction = async (repId, issueId, action, masterValue = '', note = '') => {
        setBusy(true);
        try {
          await rpc('reports.lintAction', {
            report_id: repId,
            issue_id: issueId,
            action,
            master_value: masterValue,
            note,
          });
          setLintMasterForm({ issueId: '', mode: '', value: '', note: '' });
          await Promise.all([
            refreshReportDetail(repId),
            loadReports(search, true),
          ]);
          const msgMap = {
            confirm_master: '已选定主值并解除隔离',
            resolve: '已标记为核实通过',
            mark_false_positive: '已标记为误报并解除隔离',
            restore: '已恢复为待核实状态',
          };
          showToast(msgMap[action] || '处置状态已更新');
        } catch (e) {
          showToast('操作失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleReconcileCitations = async (repId) => {
        setBusy(true);
        try {
          await rpc('reports.reconcileCitations', { report_id: repId });
          await refreshReportDetail(repId);
          showToast('已完成依据库内对账');
        } catch (e) {
          showToast('对账失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleUpdateFact = async (repId, factId, patch) => {
        try {
          await rpc('reports.updateFact', { id: factId, ...patch });
          await refreshReportDetail(repId);
          showToast('来源标注已更新');
        } catch (e) {
          showToast('更新失败：' + e.message);
        }
      };

      const handleRefineChunk = async (chunkId) => {
        setBusy(true);
        showToast('正在调用 DeepSeek 深度脱敏与维度提炼...');
        try {
          await rpc('reports.refineChunk', { chunk_id: chunkId });
          await refreshReportDetail(selectedId);
          showToast('深度脱敏草稿已更新');
        } catch (e) {
          showToast('脱敏失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleConfirmChunk = async (chunkId, nextConfirmed) => {
        try {
          await rpc('reports.confirmChunk', { chunk_id: chunkId, confirmed: nextConfirmed });
          await refreshReportDetail(selectedId);
          showToast(nextConfirmed ? '该章节骨架已确认生效' : '已撤回为待确认');
        } catch (e) {
          showToast('操作失败：' + e.message);
        }
      };

      const handleConfirmChunksBatch = async (repId, chunkIds) => {
        if (!chunkIds || chunkIds.length === 0) return;
        setBusy(true);
        try {
          await rpc('reports.confirmChunksBatch', {
            report_id: repId,
            chunk_ids: chunkIds,
            confirmed: true,
          });
          await refreshReportDetail(repId);
          showToast(`已批量确认 ${chunkIds.length} 条章节骨架`);
        } catch (e) {
          showToast('批量确认失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const startEditChunk = (cur) => {
        setChunkForm({
          id: cur.id,
          title: cur.title || '',
          sanitized_text: cur.sanitized_text || '',
          structure: (cur.structure || []).join('\n'),
          dimensions: (cur.dimensions || []).join('\n'),
          tables: (cur.tables || []).join('\n'),
          confirmed: !!cur.confirmed,
        });
        setEditingChunk(true);
      };

      const saveEditChunk = async () => {
        setBusy(true);
        try {
          await rpc('reports.updateChunk', chunkForm);
          await refreshReportDetail(selectedId);
          setEditingChunk(false);
          showToast('参考切片已保存');
        } catch (e) {
          showToast('保存失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleConfirmBlock = async (blockId, nextConfirmed) => {
        try {
          await rpc('reports.confirmBlock', { block_id: blockId, confirmed: nextConfirmed });
          await refreshReportDetail(selectedId);
          showToast(nextConfirmed ? '可复用段落已确认生效' : '已撤回为待确认');
        } catch (e) {
          showToast('操作失败：' + e.message);
        }
      };

      const startEditBlock = (blk) => {
        setBlockForm({
          id: blk.id,
          title: blk.title || '',
          template_text: blk.template_text || '',
          slots: (blk.slots || []).join(', '),
          confirmed: !!blk.confirmed,
        });
        setEditingBlockId(blk.id);
      };

      const saveEditBlock = async () => {
        setBusy(true);
        try {
          await rpc('reports.updateBlock', blockForm);
          await refreshReportDetail(selectedId);
          setEditingBlockId('');
          showToast('可复用段落已保存');
        } catch (e) {
          showToast('保存失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      // ---- Benchmark Candidate & Inline Edit Handlers ----
      const openBmInspector = (b) => {
        if (bmInspectId === b.id) {
          setBmInspectId('');
          setBmEditValues({});
          return;
        }
        setBmInspectId(b.id);
        const keys = ['classes', 'students', 'land_m2', 'gfa_m2', 'above_m2', 'below_m2', 'far', 'density', 'green_rate', 'investment_wan', 'unit_cost_yuan_m2', 'demolition_m2', 'research_m2', 'power_kw'];
        const init = {};
        keys.forEach((k) => {
          if (b[k] !== undefined && b[k] !== null && b[k] !== '') init[k] = String(b[k]);
        });
        Object.keys(b.candidates || {}).forEach((k) => {
          if (init[k] === undefined && b[k] !== undefined && b[k] !== null) init[k] = String(b[k]);
        });
        setBmEditValues(init);
      };

      const saveBmValues = async (b) => {
        setBusy(true);
        try {
          const nextBm = {};
          const keys = Array.from(new Set([...Object.keys(bmEditValues), ...Object.keys(b.candidates || {})]));
          keys.forEach((k) => {
            const raw = bmEditValues[k];
            if (raw !== undefined && raw !== null && String(raw).trim() !== '') {
              const num = Number(String(raw).replace(/,/g, ''));
              nextBm[k] = Number.isFinite(num) ? num : String(raw).trim();
            }
          });
          await rpc('reports.update', { id: b.id, benchmarks: nextBm });
          await loadReports(search, true);
          if (selectedId === b.id) await refreshReportDetail(b.id);
          showToast('对标指标主值已保存');
        } catch (e) {
          showToast('保存失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      // ---- Rules Handlers ----
      const handleReviewRule = async (rule, action) => {
        setBusy(true);
        try {
          const repId = (rule && rule.source_report_id) || '';
          const res = await rpc('rules.review', {
            id: rule.id,
            report_id: repId,
            action,
            reviewer: ruleReviewer || '咨询专家',
            review_comment: ruleComment || '',
          });
          const updated = res && res.rule ? res.rule : null;
          if (updated) {
            setRuleDetail(updated);
          } else {
            const d = await rpc('rules.detail', { id: rule.id, report_id: repId });
            setRuleDetail(d && d.rule ? d.rule : d);
          }
          await loadRules(search, ruleChapFilter, ruleStatusFilter, true, ruleReportFilter);
          const msg = action === 'approve' ? '规则已核对通过，立项推演可使用' : action === 'reject' ? '已驳回，待修订' : '已撤回至待核对';
          showToast(msg);
        } catch (e) {
          showToast('核对操作失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const startEditRule = () => {
        if (!ruleDetail) return;
        const inputsArr = parseListField(ruleDetail.inputs, ruleDetail.inputs_json);
        setRuleForm({
          id: ruleDetail.id,
          source_report_id: ruleDetail.source_report_id || '',
          formula_expr: ruleDetail.formula_expr || '',
          condition_expr: ruleDetail.condition_expr || '',
          inputs: inputsArr.join(', '),
          basis_clause: ruleDetail.basis_clause || '',
        });
        setEditingRule(true);
      };

      const saveEditRule = async () => {
        setBusy(true);
        try {
          const inputsArr = String(ruleForm.inputs || '')
            .split(/[,，、\n]+/)
            .map((x) => x.trim())
            .filter(Boolean);
          const repId = ruleForm.source_report_id || (ruleDetail && ruleDetail.source_report_id) || '';
          const res = await rpc('rules.update', {
            id: ruleForm.id,
            report_id: repId,
            formula_expr: ruleForm.formula_expr,
            condition_expr: ruleForm.condition_expr,
            inputs: inputsArr,
            basis_clause: ruleForm.basis_clause,
          });
          const updated = res && res.rule ? res.rule : null;
          if (updated) {
            setRuleDetail(updated);
          } else {
            const d = await rpc('rules.detail', { id: ruleForm.id, report_id: repId });
            setRuleDetail(d && d.rule ? d.rule : d);
          }
          setEditingRule(false);
          await loadRules(search, ruleChapFilter, ruleStatusFilter, true, ruleReportFilter);
          showToast('推导规则已保存');
        } catch (e) {
          showToast('保存失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleExtractRulesFromReport = async (repId) => {
        if (!repId) return;
        setBusy(true);
        try {
          await rpc('rules.extract', { report_id: repId });
          await loadRules(search, ruleChapFilter, ruleStatusFilter, false, ruleReportFilter);
          showToast('已从报告抽取推导规则');
        } catch (e) {
          showToast('抽取失败：' + e.message);
        } finally {
          setBusy(false);
        }
      };

      // ---- Batch Upload + Async Job Polling ----
      const handleFilesUpload = async (fileList) => {
        const rawFiles = Array.from(fileList || []).filter(Boolean);
        const allowedExt = mode === 'standards' ? ['.pdf', '.ofd', '.doc', '.docx', '.xlsx'] : ['.docx'];
        const files = rawFiles.filter((f) => {
          const nm = (f.name || '').toLowerCase();
          if (nm.startsWith('.') || nm.startsWith('~$')) return false;
          return allowedExt.some((ext) => nm.endsWith(ext));
        });
        if (files.length === 0) {
          showToast('未检测到支持格式的文件');
          return;
        }
        setDragOver(false);
        setBusy(true);
        if (pollTimerRef.current) {
          clearInterval(pollTimerRef.current);
          pollTimerRef.current = null;
        }

        const kind = mode === 'standards' ? 'standard' : 'report';
        const initialItems = files.map((f) => ({
          file_name: f.name,
          rel_path: f.webkitRelativePath || f.name,
          file_path: '',
          status: 'queued',
          stage_label: '排队等待上传',
          progress: 0,
          ocr_used: false,
          error: '',
        }));
        setBatchJob({
          running: true,
          status: 'uploading',
          jobId: '',
          total: files.length,
          done: 0,
          files: initialItems,
        });

        const uploadedPaths = [];
        let xlsxPath = '';
        const uploadState = initialItems.map((x) => ({ ...x }));

        const updateUploadRow = (idx, patch) => {
          Object.assign(uploadState[idx], patch);
          setBatchJob((prev) => prev ? { ...prev, files: uploadState.map((x) => ({ ...x })) } : prev);
        };

        try {
          let cursor = 0;
          const worker = async () => {
            while (cursor < files.length) {
              const idx = cursor++;
              const f = files[idx];
              updateUploadRow(idx, { status: 'uploading', stage_label: '正在流式上传至工作区', progress: 12 });
              try {
                const headers = { 'x-filename': encodeURIComponent(f.name) };
                if (f.webkitRelativePath) {
                  headers['x-relpath'] = encodeURIComponent(f.webkitRelativePath);
                }
                const upQs = new URLSearchParams({ kind, defer: '1' });
                if (kind === 'standard' && stdFolderPath) upQs.set('folder_path', stdFolderPath);
                if (kind === 'report') {
                  upQs.set('space_type', repSpace || 'personal');
                  if (repSpace !== 'personal' && repSpaceId) upQs.set('space_id', repSpaceId);
                  if (repFolderPath) upQs.set('folder_path', repFolderPath);
                }
                const resp = await fetch(`/api/feasi/upload?${upQs.toString()}`, {
                  method: 'POST',
                  credentials: 'same-origin',
                  headers,
                  body: f,
                });
                const data = await resp.json().catch(() => ({}));
                if (!resp.ok || !data.ok) {
                  throw new Error(data.error || `HTTP ${resp.status}`);
                }
                if (f.name.toLowerCase().endsWith('.xlsx')) {
                  xlsxPath = data.savedPath;
                }
                uploadedPaths.push(data.savedPath);
                updateUploadRow(idx, {
                  file_path: data.savedPath,
                  status: 'queued',
                  stage_label: '已上传，等待后台解析',
                  progress: 20,
                });
              } catch (err) {
                updateUploadRow(idx, {
                  status: 'error',
                  stage_label: `上传失败: ${err.message}`,
                  progress: 100,
                  error: err.message,
                });
              }
            }
          };

          await Promise.all([worker(), worker()]);

          if (uploadedPaths.length === 0) {
            setBatchJob((prev) => prev ? { ...prev, running: false, status: 'failed' } : prev);
            setBusy(false);
            return;
          }

          const startResp = kind === 'standard'
            ? await rpc('standards.ingestFiles', {
                file_paths: uploadedPaths,
                xlsx_path: xlsxPath || undefined,
                folder_path: stdFolderPath || '',
                async: true,
              })
            : await rpc('reports.ingestFiles', {
                file_paths: uploadedPaths,
                space_type: repSpace || 'personal',
                space_id: repSpace === 'personal' ? '' : (repSpaceId || ''),
                owner_user: repSpace === 'personal' ? (repOwnerUser || (me.user && me.user.username) || '') : '',
                folder_path: repFolderPath || '',
                async: true,
              });

          const jobId = startResp.job_id;
          setBatchJob((prev) => prev ? { ...prev, jobId, status: 'running' } : prev);

          const maybeShowPaidGate = (respObj, mergedFiles) => {
            if (!respObj || !respObj.requires_paid_ai_confirm) return false;
            const awaitingIds = Array.isArray(respObj.awaiting_doc_ids) && respObj.awaiting_doc_ids.length > 0
              ? respObj.awaiting_doc_ids
              : (mergedFiles || []).map((x) => (kind === 'standard' ? x.standard_id : x.report_id)).filter(Boolean);
            setPaidBatchModal({
              docKind: kind,
              docIds: awaitingIds,
              paidModels: respObj.paid_models || [],
              docCount: respObj.doc_count || awaitingIds.length || uploadedPaths.length,
            });
            return true;
          };

          maybeShowPaidGate(startResp, []);

          const pollOnce = async () => {
            try {
              const st = await rpc('jobs.status', { job_id: jobId });
              const jobFiles = st.files || [];
              const merged = uploadState.map((u) => {
                if (u.status === 'error') return u;
                const found = jobFiles.find((jf) => jf.file_path === u.file_path);
                return found ? { ...u, ...found } : u;
              });
              const finished = ['completed', 'partial_error', 'failed'].includes(st.status);
              setBatchJob({
                running: !finished,
                status: st.status || 'running',
                jobId,
                total: merged.length,
                done: merged.filter((x) => x.status === 'done' || x.status === 'error').length,
                files: merged,
              });
              if (finished) {
                if (pollTimerRef.current) {
                  clearInterval(pollTimerRef.current);
                  pollTimerRef.current = null;
                }
                setBusy(false);
                if (kind === 'standard') {
                  await loadStandards(search, stdFilter, false, '', '', '', 'all', stdFolderPath);
                  await loadStdFolders();
                  const firstStd = merged.find((x) => x.standard_id);
                  if (firstStd && firstStd.standard_id) setSelectedId(firstStd.standard_id);
                  showToast(`批量处理完成（${merged.filter((x) => x.status === 'done').length}/${merged.length} 份规范已入库）`);
                } else {
                  await Promise.all([
                    loadReports(search, false),
                    loadRepFolders(repSpace, repSpaceId, repOwnerUser),
                    loadRules(search, ruleChapFilter, ruleStatusFilter, true, ruleReportFilter),
                  ]);
                  const firstRep = merged.find((x) => x.report_id);
                  if (firstRep && firstRep.report_id) setSelectedId(firstRep.report_id);
                  showToast(`批量处理完成（${merged.filter((x) => x.status === 'done').length}/${merged.length} 份报告已入库）`);
                }
                maybeShowPaidGate(st, merged);
              }
              return finished;
            } catch (e) {
              if (pollTimerRef.current) {
                clearInterval(pollTimerRef.current);
                pollTimerRef.current = null;
              }
              setBusy(false);
              showToast('状态轮询异常：' + e.message);
              return true;
            }
          };

          const alreadyFinished = await pollOnce();
          if (!alreadyFinished) {
            pollTimerRef.current = setInterval(pollOnce, 800);
          }
        } catch (e) {
          setBusy(false);
          setBatchJob((prev) => prev ? { ...prev, running: false, status: 'failed' } : prev);
          showToast('批量导入失败：' + e.message);
        } finally {
          if (fileInputRef.current) fileInputRef.current.value = '';
          if (folderInputRef.current) folderInputRef.current.value = '';
        }
      };

      const getRefMatches = (qStr, list) => {
        const q = (qStr || '').trim().toLowerCase();
        if (!q || !list) return [];
        return list.filter(
          (c) =>
            (c.title || '').toLowerCase().includes(q) ||
            (c.sub_key || '').toLowerCase().includes(q) ||
            (c.dimensions || []).some((d) => String(d).toLowerCase().includes(q)) ||
            (c.structure || []).some((s) => String(s).toLowerCase().includes(q)) ||
            (c.sanitized_text || '').toLowerCase().includes(q) ||
            (c.raw_excerpt || '').toLowerCase().includes(q)
        );
      };

      const jumpRefMatch = (matches, nextIdx) => {
        if (!matches || matches.length === 0) return;
        const safeIdx = ((nextIdx % matches.length) + matches.length) % matches.length;
        setRefMatchIdx(safeIdx);
        const m = matches[safeIdx];
        setRefChapter(chapterKeyOf(m.canonical_section));
        setSubKey(m.sub_key);
        setEditingChunk(false);
      };

      const handleRefSearchChange = (val) => {
        setRefQuery(val);
        setRefMatchIdx(0);
        if (!val.trim() || !repDetail || !repDetail.reference_chunks) return;
        const matches = getRefMatches(val, repDetail.reference_chunks);
        if (matches.length > 0) jumpRefMatch(matches, 0);
      };

      // ---- Render Left List ----
      const leftList = mode === 'standards'
        ? standards.map((s) => {
            const stKey = !s.file_linked && stdFilter === 'unlinked' ? 'unlinked' : s.status;
            const [lbl, cls] = STATUS_META[stKey] || STATUS_META.active;
            const roleLbl = STANDARD_ROLE_LABELS[s.standard_role] || '';
            return h(
              'div',
              {
                key: s.id,
                className: `fa-item-card ${selectedId === s.id ? 'selected' : ''}`,
                onClick: () => setSelectedId(s.id),
              },
              h('div', { className: 'fa-item-title' }, s.name),
              h(
                'div',
                { className: 'fa-item-meta' },
                h('span', { className: 'fa-item-code' }, `${s.code || '—'}${roleLbl ? ` · ${roleLbl}` : ''}`),
                h(
                  'div',
                  { style: { display: 'inline-flex', gap: '4px', alignItems: 'center', flexShrink: 0 } },
                  s.pending_param_count > 0
                    ? h('span', { className: 'fa-badge fa-badge-partial' }, `待核${s.pending_param_count}`)
                    : null,
                  h('span', { className: `fa-badge ${cls}` }, lbl)
                )
              )
            );
          })
        : mode === 'reports'
          ? reports.map((r) =>
              h(
                'div',
                {
                  key: r.id,
                  className: `fa-item-card ${selectedId === r.id ? 'selected' : ''}`,
                  onClick: () => setSelectedId(r.id),
                },
                h('div', { className: 'fa-item-title' }, r.name),
                h(
                  'div',
                  { className: 'fa-item-meta' },
                  h('span', { className: 'fa-item-code' }, `${r.region || '—'} · ${r.industry || '—'}`),
                  h(
                    'span',
                    { className: `fa-badge ${r.archived ? 'fa-badge-active' : 'fa-badge-partial'}` },
                    r.archived ? '已入库' : `${r.issue_count} 处待核`
                  )
                )
              )
            )
          : rules.map((ru) => {
              const [rLbl, rCls] = RULE_STATUS_META[ru.expert_status] || RULE_STATUS_META.pending;
              const repObj = reports.find((rp) => rp.id === ru.source_report_id);
              const repBadgeText = (repObj && repObj.name) || ru.source_report_id || '';
              return h(
                'div',
                {
                  key: ru.id,
                  className: `fa-item-card ${selectedId === ru.id ? 'selected' : ''}`,
                  onClick: () => setSelectedId(ru.id),
                },
                h('div', { className: 'fa-item-title' }, ru.name),
                h(
                  'div',
                  { className: 'fa-item-meta' },
                  h('span', { className: 'fa-item-code' }, `${ru.rule_code} · ${ru.chapter || '—'} · ${ru.discipline || '综合'}`),
                  h('span', { className: `fa-badge ${rCls}` }, rLbl)
                ),
                repBadgeText
                  ? h(
                      'div',
                      { className: 'fa-item-meta', style: { justifyContent: 'flex-start' } },
                      h('span', {
                        className: 'fa-badge fa-badge-neutral',
                        title: `${repBadgeText}${ru.source_report_id ? ` (${ru.source_report_id})` : ''}`,
                        style: { maxWidth: '100%', overflow: 'hidden', textOverflow: 'ellipsis' },
                      }, repBadgeText)
                    )
                  : null
              );
            });


      // ---- Folder & 3-Space Helpers ----
      const FolderIcon = (props) => h(
        'svg',
        {
          width: (props && props.size) || 17,
          height: (props && props.size) || 17,
          viewBox: '0 0 24 24',
          fill: 'none',
          stroke: 'currentColor',
          strokeWidth: 1.8,
          strokeLinecap: 'round',
          strokeLinejoin: 'round',
          style: { flexShrink: 0 },
        },
        h('path', { d: 'M3 7a2 2 0 0 1 2-2h4.2a2 2 0 0 1 1.4.6L12 7h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z' })
      );

      const ChevronIcon = (open) => h(
        'svg',
        {
          className: `fa-nav-chev ${open ? 'open' : ''}`,
          width: 12,
          height: 12,
          viewBox: '0 0 24 24',
          fill: 'none',
          stroke: 'currentColor',
          strokeWidth: 2.2,
          strokeLinecap: 'round',
          strokeLinejoin: 'round',
        },
        h('path', { d: 'm9 6 6 6-6 6' })
      );

      const openStdFolder = (fp) => {
        setMode('standards');
        setView('list');
        setStdFolderPath(fp || '');
        setSearch('');
        setPreview((pv) => ({ ...pv, open: false }));
      };

      const openRepSpace = (st, sid = '', own = '', fp = '') => {
        setMode('reports');
        setView('list');
        setRepSpace(st);
        setRepSpaceId(st === 'personal' ? '' : sid);
        const effOwner = st === 'personal'
          ? (own || (me.user && !me.user.isAdmin ? me.user.username : ''))
          : '';
        setRepOwnerUser(effOwner);
        setRepFolderPath(fp || '');
        setSearch('');
        setPreview((pv) => ({ ...pv, open: false }));
      };

      const handleCreateFolder = async () => {
        const name = (folderModal.name || '').trim();
        if (!name) { showToast('请输入文件夹名称'); return; }
        setBusy(true);
        try {
          if (mode === 'standards') {
            await rpc('folders.create', { kind: 'standard', parent_path: stdFolderPath || '', name });
            await loadStdFolders();
          } else {
            await rpc('folders.create', {
              kind: 'report',
              space_type: repSpace,
              space_id: repSpace === 'personal' ? '' : repSpaceId,
              owner_user: repSpace === 'personal' ? (repOwnerUser || (me.user && me.user.username) || '') : '',
              parent_path: repFolderPath || '',
              name,
            });
            await loadRepFolders(repSpace, repSpaceId, repOwnerUser);
          }
          setFolderModal({ open: false, name: '' });
          showToast(`已创建文件夹「${name}」`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleDeleteFolder = async (fld, e) => {
        if (e) e.stopPropagation();
        if (fld.is_system) { showToast('系统预置目录不支持删除'); return; }
        if (!window.confirm(`确定删除文件夹「${fld.name}」吗？文件夹内已有文档将移回上级目录。`)) return;
        setBusy(true);
        try {
          await rpc('folders.delete', {
            id: fld.id,
            kind: mode === 'standards' ? 'standard' : 'report',
            space_type: mode === 'standards' ? 'standard' : repSpace,
            space_id: mode === 'standards' ? '' : repSpaceId,
          });
          if (mode === 'standards') {
            await loadStdFolders();
            await loadStandards(search, stdFilter, true, '', '', '', 'all', stdFolderPath);
          } else {
            await loadRepFolders(repSpace, repSpaceId, repOwnerUser);
            await loadReports(search, true);
          }
          showToast(`已删除文件夹「${fld.name}」`);
        } catch (err) {
          showToast(err.message);
        } finally {
          setBusy(false);
        }
      };

      const handleMoveSubmit = async () => {
        if (!moveModal) return;
        setBusy(true);
        try {
          if (moveModal.kind === 'standard') {
            await rpc('standards.move', { id: moveModal.id, folder_path: moveModal.folderPath });
            await loadStdFolders();
            await loadStandards(search, stdFilter, true, '', '', '', 'all', stdFolderPath);
          } else {
            await rpc('reports.move', {
              id: moveModal.id,
              space_type: moveModal.spaceType,
              space_id: moveModal.spaceType === 'personal' ? '' : moveModal.spaceId,
              folder_path: moveModal.folderPath || '',
            });
            await loadRepFolders(repSpace, repSpaceId, repOwnerUser);
            await loadReports(search, true);
          }
          showToast('已移动至目标目录');
          setMoveModal(null);
        } catch (err) {
          showToast(err.message);
        } finally {
          setBusy(false);
        }
      };

      const deptNameMap = Object.fromEntries((me.departments || []).map((d) => [d.id, d.name]));
      const projNameMap = Object.fromEntries((me.projects || []).map((p) => [p.id, p.name]));
      const userNameMap = Object.fromEntries((me.visibleUsers || []).map((u) => [u.username, u.displayName || u.username]));

      // Compute visible standards in current folder (or global search results)
      const isSearching = Boolean((search || '').trim());
      const stdDirectSubfolders = isSearching
        ? []
        : stdFolders.filter((f) => (f.parent_path || '') === (stdFolderPath || ''));
      const visibleStandards = isSearching
        ? standards
        : stdFolderPath
          ? standards.filter((s) => (s.folder_path || '') === stdFolderPath)
          : [];

      // Compute visible report spaces / subfolders / reports
      const inConcreteRepBucket =
        (repSpace === 'personal' && Boolean(repOwnerUser || (me.user && !me.user.isAdmin))) ||
        (repSpace === 'department' && Boolean(repSpaceId)) ||
        (repSpace === 'project' && Boolean(repSpaceId));

      const spaceMatchedReports = reports.filter((r) => {
        if ((r.space_type || 'personal') !== repSpace) return false;
        if (repSpace === 'personal') {
          const effOwn = repOwnerUser || (me.user && !me.user.isAdmin ? me.user.username : '');
          if (effOwn && (r.owner_user || '') !== effOwn) return false;
        } else if (repSpaceId && (r.space_id || '') !== repSpaceId) {
          return false;
        }
        return true;
      });

      const repDirectSubfolders = (!isSearching && inConcreteRepBucket)
        ? repFolders.filter((f) => (f.parent_path || '') === (repFolderPath || ''))
        : [];
      const visibleReports = isSearching
        ? spaceMatchedReports
        : inConcreteRepBucket
          ? spaceMatchedReports.filter((r) => (r.folder_path || '') === (repFolderPath || ''))
          : [];

      const MODE_LABEL = mode === 'standards'
        ? '标准规范'
        : mode === 'reports'
          ? (repSpace === 'personal' ? '个人空间' : repSpace === 'department' ? '部门空间' : '项目空间')
          : '推导规则';

      const currentList = mode === 'standards'
        ? (visibleStandards.length > 0 || isSearching ? visibleStandards : standards)
        : mode === 'reports'
          ? (visibleReports.length > 0 || isSearching ? visibleReports : spaceMatchedReports)
          : rules;
      const curIdx = currentList.findIndex((x) => x.id === selectedId);
      const openDetail = (id) => {
        if (id !== selectedId) {
          if (mode === 'standards') setStdDetail(null);
          else if (mode === 'reports') setRepDetail(null);
          else setRuleDetail(null);
          setSelectedId(id);
        }
        setPreview((pv) => ({ ...pv, open: false }));
        setView('detail');
      };
      const stepDetail = (delta) => {
        if (curIdx < 0) return;
        const next = currentList[curIdx + delta];
        if (next) openDetail(next.id);
      };
      const currentItem = curIdx >= 0 ? currentList[curIdx] : null;
      const currentName = currentItem ? (currentItem.name || currentItem.rule_code || '') : '';

      const canUploadHere = mode === 'standards'
        ? canPerm('standards.upload')
        : mode === 'reports'
          ? (inConcreteRepBucket && canSpace(repSpace, repSpaceId, repOwnerUser || (me.user && me.user.username), 'upload'))
          : canPerm('rules.edit');

      const uploadTargetLabel = mode === 'standards'
        ? `标准规范${stdFolderPath ? ` / ${stdFolderPath}` : '（自动按文件目录或台账归类）'}`
        : `${repSpace === 'personal' ? '个人空间' : repSpace === 'department' ? `部门空间 / ${deptNameMap[repSpaceId] || repSpaceId}` : `项目空间 / ${projNameMap[repSpaceId] || repSpaceId}`}${repFolderPath ? ` / ${repFolderPath}` : ''}`;

      // ---- Build Multi-Level Left Nav ----
      const topStdFolders = stdFolders.filter((f) => !(f.parent_path || ''));
      const ind6Children = stdFolders.filter((f) => f.parent_path === '06行业工艺专项建筑标准');

      const navEl = h(
        'aside',
        { className: 'fa-nav' },
        h('div', { className: 'fa-nav-title' }, '推演写作'),
        h(
          'div',
          { className: 'fa-nav-group' },
          h(
            'button',
            { className: 'fa-nav-head', onClick: () => setNavOpen((o) => ({ ...o, archive: !o.archive })) },
            ChevronIcon(navOpen.archive),
            h('span', { className: 'fa-nav-head-label' }, '资产归档')
          ),
          navOpen.archive
            ? h(
                'div',
                { className: 'fa-nav-items' },
                // 1) 标准规范 tree
                canPerm('standards.view') || !me.loaded
                  ? h(
                      React.Fragment,
                      null,
                      h(
                        'div',
                        { className: `fa-nav-row ${mode === 'standards' && !stdFolderPath ? 'active' : ''}` },
                        h('button', {
                          className: 'fa-nav-exp',
                          'aria-label': '展开标准目录',
                          onClick: (e) => { e.stopPropagation(); setNavOpen((o) => ({ ...o, standards: !o.standards })); },
                        }, ChevronIcon(navOpen.standards)),
                        h('button', { className: 'fa-nav-btn', onClick: () => openStdFolder('') }, h('span', null, '标准规范'), h('span', { className: 'fa-nav-count' }, stdCounts.all))
                      ),
                      navOpen.standards
                        ? h(
                            'div',
                            { className: 'fa-nav-sub' },
                            topStdFolders.map((tf) => {
                              const isInd6 = tf.folder_path === '06行业工艺专项建筑标准';
                              const activeSelf = mode === 'standards' && stdFolderPath === tf.folder_path;
                              return h(
                                React.Fragment,
                                { key: tf.id },
                                h(
                                  'div',
                                  { className: `fa-nav-row fa-nav-l3 ${activeSelf ? 'active' : ''}` },
                                  isInd6
                                    ? h('button', {
                                        className: 'fa-nav-exp',
                                        onClick: (e) => { e.stopPropagation(); setNavOpen((o) => ({ ...o, ind6: !o.ind6 })); },
                                      }, ChevronIcon(navOpen.ind6))
                                    : h('span', { className: 'fa-nav-dot' }),
                                  h('button', {
                                    className: 'fa-nav-btn',
                                    title: tf.name,
                                    onClick: () => {
                                      if (isInd6) setNavOpen((o) => ({ ...o, ind6: true }));
                                      openStdFolder(tf.folder_path);
                                    },
                                  }, h('span', { className: 'fa-nav-trunc' }, tf.name), h('span', { className: 'fa-nav-count' }, tf.recursive_count || 0))
                                ),
                                isInd6 && navOpen.ind6
                                  ? h(
                                      'div',
                                      { className: 'fa-nav-sub' },
                                      ind6Children.map((cf) =>
                                        h(
                                          'div',
                                          { key: cf.id, className: `fa-nav-row fa-nav-l4 ${mode === 'standards' && stdFolderPath === cf.folder_path ? 'active' : ''}` },
                                          h('button', {
                                            className: 'fa-nav-btn',
                                            title: cf.name,
                                            onClick: () => openStdFolder(cf.folder_path),
                                          }, h('span', { className: 'fa-nav-trunc' }, cf.name), h('span', { className: 'fa-nav-count' }, cf.recursive_count || 0))
                                        )
                                      )
                                    )
                                  : null
                              );
                            })
                          )
                        : null
                    )
                  : null,

                // 2) 历史报告 (3 spaces)
                h(
                  React.Fragment,
                  null,
                  h(
                    'div',
                    { className: 'fa-nav-row' },
                    h('button', {
                      className: 'fa-nav-exp',
                      onClick: (e) => { e.stopPropagation(); setNavOpen((o) => ({ ...o, reports: !o.reports })); },
                    }, ChevronIcon(navOpen.reports)),
                    h('button', { className: 'fa-nav-btn', onClick: () => openRepSpace(repSpace) }, h('span', null, '历史报告'), h('span', { className: 'fa-nav-count' }, spaceCounts.all))
                  ),
                  navOpen.reports
                    ? h(
                        'div',
                        { className: 'fa-nav-sub' },
                        [
                          ['personal', '个人空间', spaceCounts.personal, 'reports.personal.view'],
                          ['department', '部门空间', spaceCounts.department, 'reports.department.view'],
                          ['project', '项目空间', spaceCounts.project, 'reports.project.view'],
                        ]
                          .filter(([, , , perm]) => canPerm(perm) || !me.loaded)
                          .map(([sk, slbl, scnt]) =>
                            h(
                              'div',
                              { key: sk, className: `fa-nav-row fa-nav-l3 ${mode === 'reports' && repSpace === sk ? 'active' : ''}` },
                              h('span', { className: 'fa-nav-dot' }),
                              h('button', {
                                className: 'fa-nav-btn',
                                onClick: () => openRepSpace(sk, '', '', ''),
                              }, h('span', null, slbl), h('span', { className: 'fa-nav-count' }, scnt))
                            )
                          )
                      )
                    : null
                ),

                // 3) 推导规则
                canPerm('rules.view') || !me.loaded
                  ? h(
                      'div',
                      { className: `fa-nav-row ${mode === 'rules' ? 'active' : ''}` },
                      h('span', { className: 'fa-nav-dot' }),
                      h('button', { className: 'fa-nav-btn', onClick: () => switchMode('rules') }, h('span', null, '推导规则'), h('span', { className: 'fa-nav-count' }, rules.length))
                    )
                  : null
              )
            : null
        ),
        canPerm('module.deduct') || !me.loaded
          ? h(
              'div',
              { className: 'fa-nav-group' },
              h(
                'div',
                { className: `fa-nav-row ${mode === 'deduct' ? 'active' : ''}` },
                h('span', { className: 'fa-nav-dot' }),
                h('button', { className: 'fa-nav-btn', onClick: () => switchMode('deduct') }, h('span', { className: 'fa-nav-head-label' }, '立项推演'))
              )
            )
          : null,
        canPerm('module.write') || !me.loaded
          ? h(
              'div',
              { className: 'fa-nav-group' },
              h(
                'div',
                { className: `fa-nav-row ${mode === 'writing' ? 'active' : ''}` },
                h('span', { className: 'fa-nav-dot' }),
                h('button', { className: 'fa-nav-btn', onClick: () => switchMode('writing') }, h('span', { className: 'fa-nav-head-label' }, '报告写作'))
              )
            )
          : null,
        me.user && me.user.isAdmin
          ? h(
              React.Fragment,
              null,
              h('div', { className: 'fa-nav-div' }),
              h(
                'div',
                { className: `fa-nav-row fa-nav-admin-leaf ${mode === 'extractors' ? 'active' : ''}` },
                h(
                  'button',
                  { className: 'fa-nav-btn', onClick: () => switchMode('extractors') },
                  h(
                    'span',
                    { className: 'fa-nav-leaf-lbl' },
                    h(SlidersIcon, { size: 13 }),
                    h('span', { className: 'fa-nav-trunc' }, '抽取器配置')
                  ),
                  h(
                    'span',
                    { style: { display: 'inline-flex', alignItems: 'center', gap: '4px', flexShrink: 0 } },
                    extractors.some((e) => e.has_draft || (e.draft_changes_count && e.draft_changes_count > 0))
                      ? h('span', { className: 'fa-nav-draft-dot', title: '有未发布草稿' })
                      : null,
                    h('span', { className: 'fa-nav-lock', title: '仅管理员可见' }, h(LockIcon, { size: 11 })),
                    h('span', { className: 'fa-nav-count' }, extractors.length)
                  )
                )
              ),
              h(
                'div',
                { className: `fa-nav-row fa-nav-admin-leaf ${mode === 'models' ? 'active' : ''}` },
                h(
                  'button',
                  { className: 'fa-nav-btn', onClick: () => switchMode('models') },
                  h(
                    'span',
                    { className: 'fa-nav-leaf-lbl' },
                    h(CpuIcon, { size: 13 }),
                    h('span', { className: 'fa-nav-trunc' }, '模型配置')
                  ),
                  h(
                    'span',
                    { style: { display: 'inline-flex', alignItems: 'center', gap: '4px', flexShrink: 0 } },
                    h('span', { className: 'fa-nav-lock', title: '仅管理员可见' }, h(LockIcon, { size: 11 })),
                    h('span', { className: 'fa-nav-count' }, models.filter((m) => m.is_enabled).length)
                  )
                )
              )
            )
          : null
      );

      // ---- Build Folder-First List View ----
      const tableCols = (widths) => h('colgroup', null, widths.map((w, i) => h('col', { key: i, style: w ? { width: w } : null })));

      const renderBreadcrumb = () => {
        if (mode === 'standards') {
          const segs = stdFolderPath ? stdFolderPath.split('/') : [];
          return h(
            'div',
            { className: 'fa-bc' },
            h('button', { className: `fa-bc-seg ${segs.length === 0 ? 'cur' : ''}`, onClick: () => openStdFolder('') }, '标准规范'),
            segs.map((seg, idx) => {
              const target = segs.slice(0, idx + 1).join('/');
              return h(
                React.Fragment,
                { key: target },
                h('span', { className: 'fa-bc-sep' }, '/'),
                h('button', { className: `fa-bc-seg ${idx === segs.length - 1 ? 'cur' : ''}`, onClick: () => openStdFolder(target) }, seg)
              );
            })
          );
        }
        if (mode === 'reports') {
          const spaceTitle = repSpace === 'personal' ? '个人空间' : repSpace === 'department' ? '部门空间' : '项目空间';
          const bucketName = repSpace === 'personal'
            ? (repOwnerUser ? `${userNameMap[repOwnerUser] || repOwnerUser}${me.user && repOwnerUser === me.user.username ? '（我的）' : ''}` : '')
            : repSpace === 'department'
              ? (deptNameMap[repSpaceId] || repSpaceId)
              : (projNameMap[repSpaceId] || repSpaceId);
          const segs = repFolderPath ? repFolderPath.split('/') : [];
          return h(
            'div',
            { className: 'fa-bc' },
            h('button', { className: `fa-bc-seg ${!bucketName ? 'cur' : ''}`, onClick: () => openRepSpace(repSpace, '', '', '') }, spaceTitle),
            bucketName
              ? h(
                  React.Fragment,
                  null,
                  h('span', { className: 'fa-bc-sep' }, '/'),
                  h('button', {
                    className: `fa-bc-seg ${segs.length === 0 ? 'cur' : ''}`,
                    onClick: () => openRepSpace(repSpace, repSpaceId, repOwnerUser, ''),
                  }, bucketName)
                )
              : null,
            segs.map((seg, idx) => {
              const target = segs.slice(0, idx + 1).join('/');
              return h(
                React.Fragment,
                { key: target },
                h('span', { className: 'fa-bc-sep' }, '/'),
                h('button', {
                  className: `fa-bc-seg ${idx === segs.length - 1 ? 'cur' : ''}`,
                  onClick: () => openRepSpace(repSpace, repSpaceId, repOwnerUser, target),
                }, seg)
              );
            })
          );
        }
        return h('div', { className: 'fa-bc' }, h('span', { className: 'fa-bc-seg cur' }, '推导规则'));
      };

      const renderFolderGrid = (items, onEnter, canDel) => {
        if (!items || items.length === 0) return null;
        return h(
          'div',
          { className: 'fa-folder-grid' },
          items.map((f) =>
            h(
              'div',
              { key: f.id || f.key, className: 'fa-folder-card', onClick: () => onEnter(f) },
              h('div', { className: `fa-folder-ico ${f.accent || ''}` }, h(FolderIcon, { size: 20 })),
              h(
                'div',
                { className: 'fa-folder-info' },
                h('div', { className: 'fa-folder-name', title: f.name }, f.name),
                h('div', { className: 'fa-folder-meta' }, `${f.count !== undefined ? f.count : (f.recursive_count || 0)} 份文档${f.sub ? ` · ${f.sub}` : ''}`)
              ),
              canDel && !f.is_system && f.id
                ? h('button', {
                    className: 'fa-folder-del',
                    title: '删除文件夹',
                    onClick: (e) => handleDeleteFolder(f, e),
                  }, '×')
                : null
            )
          )
        );
      };

      const renderWorkspaceMain = () => {
        if (mode === 'standards') {
          if (me.loaded && !canPerm('standards.view')) {
            return h('div', { className: 'fa-empty-state' }, '当前账号无标准规范查看权限，请联系管理员分配');
          }
          if (stdFilter === 'review_queue') {
            const qItems = stdReviewQueue.items || [];
            return h(
              'div',
              { className: 'fa-page-body' },
              qItems.length === 0
                ? h('div', { className: 'fa-empty-state' }, h('div', { className: 'fa-empty-title' }, '当前暂无待复核的标准知识单元'))
                : h(
                    'div',
                    { className: 'fa-table-card' },
                    h(
                      'table',
                      { className: 'fa-table fa-std-table' },
                      h('thead', null, h('tr', null, h('th', { style: { width: '24%' } }, '所属标准 / 类型'), h('th', null, '待复核内容与备注'), h('th', { className: 'fa-num-col', style: { width: '132px' } }, '操作'))),
                      h(
                        'tbody',
                        null,
                        qItems.map((u) => {
                          const meta = KU_TYPE_META[u.unit_type] || { label: u.unit_type };
                          const ev0 = (Array.isArray(u.evidence) && u.evidence[0]) || {};
                          return h(
                            'tr',
                            { key: u.id },
                            h(
                              'td',
                              null,
                              h('button', {
                                type: 'button',
                                className: 'fa-btn-link',
                                style: { textAlign: 'left', fontWeight: 500, fontSize: '12.5px', whiteSpace: 'normal', wordBreak: 'break-word', lineHeight: '1.4', display: 'inline-block', maxWidth: '100%' },
                                onClick: () => { setStdFilter('all'); openDetail(u.doc_id); },
                              }, u.doc_name || u.doc_id),
                              h(
                                'div',
                                { style: { marginTop: '4px', display: 'flex', gap: '5px', flexWrap: 'wrap', alignItems: 'center' } },
                                h('span', { className: 'fa-badge fa-badge-neutral' }, meta.label),
                                (u.downstream_impact_score || 0) >= 100 ? h('span', { className: 'fa-badge fa-badge-teal' }, '公式引用') : null,
                                ev0.page ? h('span', { style: { fontSize: '11px', color: 'var(--fa-text-tertiary)' } }, `第 ${ev0.page} 页`) : null
                              )
                            ),
                            h(
                              'td',
                              null,
                              h('div', { style: { fontWeight: 500, fontSize: '12.5px' } }, u.title || '—'),
                              u.unit_type === 'constraint' ? h('div', { style: { marginTop: '4px' } }, h('span', { className: 'fa-limit-chip' }, formatConstraintExpr(u))) : null,
                              (u.verify_notes || []).length > 0 ? h('div', { className: 'fa-ku-vnote' }, u.verify_notes.join('；')) : null,
                              ev0.quote ? h('div', { className: 'fa-ku-quote' }, ev0.quote) : null
                            ),
                            h(
                              'td',
                              { className: 'fa-num-col' },
                              h(
                                'div',
                                { style: { display: 'inline-flex', gap: '4px', alignItems: 'center' } },
                                h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: () => handleReviewKu(u.id, 'confirm') }, '通过'),
                                h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', disabled: busy, onClick: () => handleReviewKu(u.id, 'reject') }, '驳回')
                              )
                            )
                          );
                        })
                      )
                    )
                  )
            );
          }
          return h(
            'div',
            { className: 'fa-page-body' },
            renderFolderGrid(
              stdDirectSubfolders,
              (f) => openStdFolder(f.folder_path),
              canPerm('standards.delete')
            ),
            visibleStandards.length > 0
              ? h(
                  'div',
                  { className: 'fa-table-card' },
                  h(
                    'table',
                    { className: 'fa-list-table' },
                    tableCols(['40%', '22%', '16%', '12%', '10%']),
                    h('thead', null, h('tr', null, ['标准名称', '标准号 / 文号', isSearching ? '所在目录' : '专业', '状态', '操作'].map((t) => h('th', { key: t }, t)))),
                    h(
                      'tbody',
                      null,
                      visibleStandards.map((s) => {
                        const [lbl, cls] = STATUS_META[s.status] || STATUS_META.active;
                        return h(
                          'tr',
                          { key: s.id, onClick: () => openDetail(s.id) },
                          h('td', { className: 'fa-lt-name' }, s.name),
                          h('td', { className: 'fa-lt-sub' }, s.code || '—'),
                          h('td', { className: 'fa-lt-sub', title: s.folder_path || '' }, isSearching ? (s.folder_path || '—') : (s.discipline || '—')),
                          h(
                            'td',
                            null,
                            h(
                              'div',
                              { className: 'fa-lt-badges' },
                              h('span', { className: `fa-badge ${cls}` }, lbl),
                              !s.file_linked ? h('span', { className: 'fa-badge fa-badge-neutral' }, '无原件') : null
                            )
                          ),
                          h(
                            'td',
                            { onClick: (e) => e.stopPropagation() },
                            canPerm('standards.upload')
                              ? h('button', {
                                  className: 'fa-btn-link',
                                  onClick: () => setMoveModal({ kind: 'standard', id: s.id, name: s.name, folderPath: s.folder_path || '01编制通用基础' }),
                                }, '移目录')
                              : h('span', { className: 'fa-lt-sub' }, '—')
                          )
                        );
                      })
                    )
                  )
                )
              : (stdDirectSubfolders.length === 0
                  ? h(
                      'div',
                      { className: 'fa-empty-state' },
                      h('div', { className: 'fa-empty-title' }, isSearching ? '未检索到匹配标准' : '当前文件夹暂无标准文档'),
                      !isSearching && canPerm('standards.upload')
                        ? h('button', { className: 'fa-btn fa-btn-primary', onClick: () => { setBatchJob(null); setImportOpen(true); } }, h(UploadIcon), '上传标准到此目录')
                        : null
                    )
                  : null)
          );
        }

        if (mode === 'reports') {
          if (me.loaded && !canPerm(`reports.${repSpace}.view`)) {
            return h('div', { className: 'fa-empty-state' }, `当前账号无「${MODE_LABEL}」查看权限，请联系管理员分配`);
          }
          // Space root view (Admin personal-space users / Departments / Projects)
          if (!inConcreteRepBucket && !isSearching) {
            let bucketCards = [];
            if (repSpace === 'personal') {
              bucketCards = (me.visibleUsers || []).map((u) => {
                const cnt = reports.filter((r) => (r.space_type || 'personal') === 'personal' && (r.owner_user || '') === u.username).length;
                return {
                  key: u.username,
                  name: `${u.displayName || u.username}${me.user && u.username === me.user.username ? '（我的个人空间）' : ' 的个人空间'}`,
                  count: cnt,
                  sub: u.isAdmin ? '管理员' : '成员',
                  accent: 'blue',
                  is_system: true,
                  _owner: u.username,
                };
              });
            } else if (repSpace === 'department') {
              bucketCards = (me.departments || []).map((d) => {
                const cnt = reports.filter((r) => r.space_type === 'department' && r.space_id === d.id).length;
                return { key: d.id, name: d.name, count: cnt, sub: d.description || '部门共享空间', accent: 'amber', is_system: true, _sid: d.id };
              });
            } else {
              bucketCards = (me.projects || []).map((p) => {
                const cnt = reports.filter((r) => r.space_type === 'project' && r.space_id === p.id).length;
                return { key: p.id, name: p.name, count: cnt, sub: deptNameMap[p.departmentId] || '项目共享空间', accent: 'green', is_system: true, _sid: p.id };
              });
            }
            return h(
              'div',
              { className: 'fa-page-body' },
              bucketCards.length > 0
                ? renderFolderGrid(
                    bucketCards,
                    (card) => {
                      if (repSpace === 'personal') openRepSpace('personal', '', card._owner, '');
                      else openRepSpace(repSpace, card._sid, '', '');
                    },
                    false
                  )
                : h('div', { className: 'fa-empty-state' }, h('div', { className: 'fa-empty-title' }, `暂无可访问的${MODE_LABEL}，请联系管理员分配`))
            );
          }

          return h(
            'div',
            { className: 'fa-page-body' },
            renderFolderGrid(
              repDirectSubfolders,
              (f) => openRepSpace(repSpace, repSpaceId, repOwnerUser, f.folder_path),
              canSpace(repSpace, repSpaceId, repOwnerUser, 'delete')
            ),
            visibleReports.length > 0
              ? h(
                  'div',
                  { className: 'fa-table-card' },
                  h(
                    'table',
                    { className: 'fa-list-table' },
                    tableCols(['38%', '15%', '14%', '13%', '12%', '8%']),
                    h('thead', null, h('tr', null, ['报告名称', '地区 · 业态', '大纲', '上传者 / 目录', '状态', '操作'].map((t) => h('th', { key: t }, t)))),
                    h(
                      'tbody',
                      null,
                      visibleReports.map((r) =>
                        h(
                          'tr',
                          { key: r.id, onClick: () => openDetail(r.id) },
                          h('td', { className: 'fa-lt-name' }, r.name),
                          h('td', { className: 'fa-lt-sub' }, `${r.region || '—'} · ${r.industry || '—'}`),
                          h('td', { className: 'fa-lt-sub' }, formatOutlineType(r.outline_type)),
                          h('td', { className: 'fa-lt-sub', title: r.folder_path || '' }, `${userNameMap[r.owner_user] || r.owner_user || '—'}${r.folder_path ? ` · ${r.folder_path}` : ''}`),
                          h(
                            'td',
                            null,
                            h('span', { className: `fa-badge ${r.archived ? 'fa-badge-active' : 'fa-badge-partial'}` }, r.archived ? '已入库' : `${r.issue_count || 0} 处待核`)
                          ),
                          h(
                            'td',
                            { onClick: (e) => e.stopPropagation() },
                            canSpace(r.space_type || 'personal', r.space_id || '', r.owner_user || '', 'upload')
                              ? h('button', {
                                  className: 'fa-btn-link',
                                  onClick: () => setMoveModal({
                                    kind: 'report',
                                    id: r.id,
                                    name: r.name,
                                    spaceType: r.space_type || 'personal',
                                    spaceId: r.space_id || (me.departments[0] && me.departments[0].id) || '',
                                    folderPath: r.folder_path || '',
                                  }),
                                }, '移动')
                              : h('span', { className: 'fa-lt-sub' }, '—')
                          )
                        )
                      )
                    )
                  )
                )
              : (repDirectSubfolders.length === 0
                  ? h(
                      'div',
                      { className: 'fa-empty-state' },
                      h('div', { className: 'fa-empty-title' }, isSearching ? '未检索到匹配的历史报告' : '当前目录暂无历史报告'),
                      !isSearching && canUploadHere
                        ? h('button', { className: 'fa-btn fa-btn-primary', onClick: () => { setBatchJob(null); setImportOpen(true); } }, h(UploadIcon), '上传历史报告到此目录')
                        : null
                    )
                  : null)
          );
        }

        // Rules view
        if (me.loaded && !canPerm('rules.view')) {
          return h('div', { className: 'fa-empty-state' }, '当前账号无推导规则查看权限，请联系管理员分配');
        }
        return h(
          'div',
          { className: 'fa-page-body' },
          rules.length > 0
            ? h(
                'div',
                { className: 'fa-table-card' },
                h(
                  'table',
                  { className: 'fa-list-table' },
                  tableCols(['16%', '19%', '30%', '24%', '11%']),
                  h('thead', null, h('tr', null, ['编号', '规则名称', '公式表达式', '来源文档', '状态'].map((t) => h('th', { key: t }, t)))),
                  h(
                    'tbody',
                    null,
                    rules.map((ru) => {
                      const [rLbl, rCls] = RULE_STATUS_META[ru.expert_status] || RULE_STATUS_META.pending;
                      const isStd = ru.source_kind === 'standard' || String(ru.source_report_id || '').startsWith('std:');
                      const repObj = !isStd ? reports.find((rp) => rp.id === ru.source_report_id) : null;
                      const srcName = ru.source_doc_name || (repObj ? repObj.name : (ru.source_report_id || '—'));
                      return h(
                        'tr',
                        { key: ru.id, onClick: () => openDetail(ru.id) },
                        h('td', { className: 'fa-lt-sub', style: { fontFamily: 'ui-monospace, Menlo, monospace', fontSize: '11.5px' }, title: ru.rule_code }, ru.rule_code),
                        h('td', { className: 'fa-lt-name', title: ru.name }, ru.name),
                        h('td', { className: 'fa-lt-sub', style: { fontFamily: 'ui-monospace, Menlo, monospace', fontSize: '11.5px', color: 'var(--fa-text-primary)' }, title: ru.formula_expr || '' }, ru.formula_expr || '—'),
                        h(
                          'td',
                          { className: 'fa-lt-sub', title: srcName },
                          h(
                            'div',
                            { style: { display: 'flex', alignItems: 'center', gap: '5px', minWidth: 0 } },
                            h('span', { className: `fa-badge ${isStd ? 'fa-badge-blue' : 'fa-badge-neutral'}`, style: { flexShrink: 0 } }, isStd ? '标准' : '报告'),
                            h('span', { style: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } }, srcName)
                          )
                        ),
                        h('td', null, h('span', { className: `fa-badge ${rCls}` }, rLbl))
                      );
                    })
                  )
                )
              )
            : h('div', { className: 'fa-empty-state' }, h('div', { className: 'fa-empty-title' }, '暂无推导规则'))
        );
      };

      // ---- Render Right Detail ----
      let headerEl = null;
      let tabsEl = null;
      let bodyEl = null;

      if (mode === 'standards' && stdDetail) {
        const s = stdDetail;
        const [lbl, cls] = STATUS_META[s.status] || STATUS_META.active;
        const fileName = s.file_path ? s.file_path.split('/').pop() : '';
        const roleLbl = STANDARD_ROLE_LABELS[s.standard_role] || '专业技术规范';
        const regLevelLbl = REGION_LEVEL_LABELS[s.region_level] || '国家级';

        const sExtId = s.extractor_id || 'std-general';
        const sExtName = s.extractor_name || BUILTIN_EXTRACTOR_NAMES[sExtId] || sExtId;
        const sExtVer = s.extractor_version || 1;

        headerEl = h(
          'div',
          { className: 'fa-detail-header', onClick: () => { if (stdMoreOpen) setStdMoreOpen(false); } },
          h(
            'div',
            { className: 'fa-title-group' },
            h('h1', { className: 'fa-detail-title' }, s.name),
            h(
              'div',
              { className: 'fa-subrow' },
              h('span', null, s.code || '—'),
              h('span', { className: `fa-badge ${cls}` }, lbl),
              h('span', { className: 'fa-badge fa-badge-blue' }, roleLbl),
              s.school_stage && s.school_stage !== '通用' ? h('span', { className: 'fa-badge fa-badge-neutral' }, s.school_stage) : null,
              s.discipline && s.discipline !== '通用' ? h('span', { className: 'fa-badge fa-badge-neutral' }, s.discipline) : null,
              h('span', { className: 'fa-badge fa-badge-neutral' }, `${s.region || '全国'}（${regLevelLbl}） · ${s.industry || '通用'}`),
              s.version_group ? h('span', { className: 'fa-badge fa-badge-neutral' }, `版本组: ${s.version_group}`) : null,
              s.ocr_used ? h('span', { className: 'fa-badge fa-badge-blue' }, 'OCR 识别') : null,
              h(
                'span',
                null,
                '由 ',
                me.user && me.user.isAdmin
                  ? h('button', { type: 'button', className: 'fa-btn-link', onClick: () => switchMode('extractors', sExtId) }, `${sExtName} v${sExtVer}`)
                  : `${sExtName} v${sExtVer}`,
                ' 抽取'
              )
            )
          ),
          h(
            'div',
            { className: 'fa-actions', style: { position: 'relative' }, onClick: (e) => e.stopPropagation() },
            h(AiStatusCapsule, {
              status: s.ai_status || (s.refined ? 'done' : 'pending'),
              modelUsed: s.ai_model_used,
              tokensUsed: s.ai_tokens_used,
              durationMs: s.ai_duration_ms,
              error: s.ai_error,
              busy,
              onConfirm: () => handleAiQueueAction('confirm', 'standard', [s.id]),
              onSkip: () => handleAiQueueAction('skip', 'standard', [s.id]),
              onRetry: () => handleAiQueueAction('retry', 'standard', [s.id]),
            }),
            h(
              'button',
              {
                className: 'fa-btn fa-btn-secondary',
                disabled: !s.file_linked,
                onClick: () => openDocPreview({ kind: 'standard', id: s.id, filePath: s.file_path, title: fileName || s.name, page: 1 }),
              },
              '原文预览'
            ),
            h(
              'button',
              {
                className: 'fa-btn fa-btn-secondary',
                disabled: busy,
                onClick: () => (editingStd ? setEditingStd(false) : startEditStd()),
              },
              editingStd ? '取消编辑' : '编辑'
            ),
            h(
              'button',
              {
                className: 'fa-btn fa-btn-secondary',
                style: { width: '32px', padding: 0 },
                title: '更多操作',
                onClick: () => setStdMoreOpen(!stdMoreOpen),
              },
              h(DotsIcon)
            ),
            stdMoreOpen
              ? h(
                  'div',
                  { className: 'fa-ext-menu' },
                  h(
                    'button',
                    {
                      className: 'fa-ext-mi',
                      disabled: busy,
                      onClick: async () => {
                        setStdMoreOpen(false);
                        if (me.user && me.user.isAdmin) {
                          setBusy(true);
                          try {
                            await rpc('extractors.reextract', { id: sExtId, strategy: 'unconfirmed', doc_ids: [s.id], run_ai: true });
                            const d = await rpc('standards.detail', { id: s.id });
                            setStdDetail(d);
                            showToast('已加入后台重新抽取队列');
                          } catch (e) {
                            showToast('重新抽取失败：' + e.message);
                          } finally {
                            setBusy(false);
                          }
                        } else {
                          await handleAiQueueAction('retry', 'standard', [s.id]);
                        }
                      },
                    },
                    h(RefreshIcon),
                    '重新抽取'
                  ),
                  me.user && me.user.isAdmin
                    ? h(
                        'button',
                        {
                          className: 'fa-ext-mi',
                          onClick: () => {
                            setStdMoreOpen(false);
                            setReassignModal({ kind: 'standard', docId: s.id, name: s.name, currentExtId: sExtId });
                          },
                        },
                        h(SwapIcon),
                        '改用其他抽取器'
                      )
                    : null,
                  s.file_linked
                    ? h('a', {
                        className: 'fa-ext-mi',
                        style: { textDecoration: 'none', color: 'inherit' },
                        href: `/api/feasi/file?kind=standard&id=${encodeURIComponent(s.id)}&download=1`,
                        download: '',
                        onClick: () => setStdMoreOpen(false),
                      }, h(DownloadIcon), '下载原件')
                    : null,
                  canPerm('standards.delete')
                    ? h(
                        React.Fragment,
                        null,
                        h('div', { className: 'fa-ext-m-sep' }),
                        h('button', {
                          className: 'fa-ext-mi danger',
                          disabled: busy,
                          onClick: () => { setStdMoreOpen(false); handleDeleteStandard(s); },
                        }, '删除')
                      )
                    : null
                )
              : null
          )
        );

        const stripEl = (s.status === 'repealed' || s.status === 'partial')
          ? h(
              'div',
              { className: `fa-strip ${s.status}` },
              h('div', { className: 'fa-strip-head' }, s.status === 'repealed' ? '已废止 · 禁止在正文引为计费/执行依据' : '部分条文已废止 · 须与上位强制规范并列引用'),
              s.superseded_by ? h('div', null, h('strong', null, '替代新版：'), s.superseded_by) : null,
              s.recommended_wording ? h('div', null, h('strong', null, '合规替代话术：'), s.recommended_wording) : null
            )
          : (s.supersedes
              ? h(
                  'div',
                  { className: 'fa-strip info' },
                  h('div', null, h('strong', null, '废止旧版：'), `本标准实施后废止或替代旧版 ${s.supersedes}`)
                )
              : null);

        const editStdEl = editingStd
          ? h(
              'div',
              { className: 'fa-edit-card' },
              h(
                'div',
                { className: 'fa-form-grid' },
                h('label', { className: 'fa-field' }, h('span', null, '标准名称'), h('input', { className: 'fa-input', value: stdForm.name, onChange: (e) => setStdForm({ ...stdForm, name: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '标准文号'), h('input', { className: 'fa-input', value: stdForm.code, onChange: (e) => setStdForm({ ...stdForm, code: e.target.value }) })),
                h(
                  'label',
                  { className: 'fa-field' },
                  h('span', null, '效力状态'),
                  h(
                    'select',
                    { className: 'fa-input', value: stdForm.status, onChange: (e) => setStdForm({ ...stdForm, status: e.target.value }) },
                    h('option', { value: 'active' }, '现行有效'),
                    h('option', { value: 'partial' }, '部分现行'),
                    h('option', { value: 'repealed' }, '已废止')
                  )
                ),
                h(
                  'label',
                  { className: 'fa-field' },
                  h('span', null, '标准角色'),
                  h(
                    'select',
                    { className: 'fa-input', value: stdForm.standard_role, onChange: (e) => setStdForm({ ...stdForm, standard_role: e.target.value }) },
                    STANDARD_ROLE_OPTIONS.map(([v, l]) => h('option', { key: v, value: v }, l))
                  )
                ),
                h(
                  'label',
                  { className: 'fa-field' },
                  h('span', null, '适用学段'),
                  h(
                    'select',
                    { className: 'fa-input', value: stdForm.school_stage, onChange: (e) => setStdForm({ ...stdForm, school_stage: e.target.value }) },
                    SCHOOL_STAGE_OPTIONS.map((v) => h('option', { key: v, value: v }, v))
                  )
                ),
                h(
                  'label',
                  { className: 'fa-field' },
                  h('span', null, '所属专业'),
                  h(
                    'select',
                    { className: 'fa-input', value: stdForm.discipline, onChange: (e) => setStdForm({ ...stdForm, discipline: e.target.value }) },
                    DISCIPLINE_OPTIONS.map((v) => h('option', { key: v, value: v }, v))
                  )
                ),
                h(
                  'label',
                  { className: 'fa-field' },
                  h('span', null, '适用层级'),
                  h(
                    'select',
                    { className: 'fa-input', value: stdForm.region_level, onChange: (e) => setStdForm({ ...stdForm, region_level: e.target.value }) },
                    REGION_LEVEL_OPTIONS.map(([v, l]) => h('option', { key: v, value: v }, l))
                  )
                ),
                h('label', { className: 'fa-field' }, h('span', null, '版本分组'), h('input', { className: 'fa-input', placeholder: '同文号版本组名', value: stdForm.version_group, onChange: (e) => setStdForm({ ...stdForm, version_group: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '发布单位'), h('input', { className: 'fa-input', value: stdForm.issuer, onChange: (e) => setStdForm({ ...stdForm, issuer: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '发布日期'), h('input', { className: 'fa-input', placeholder: 'YYYY-MM-DD', value: stdForm.publish_date, onChange: (e) => setStdForm({ ...stdForm, publish_date: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '实施日期'), h('input', { className: 'fa-input', placeholder: 'YYYY-MM-DD', value: stdForm.effective_date, onChange: (e) => setStdForm({ ...stdForm, effective_date: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '适用地域'), h('input', { className: 'fa-input', value: stdForm.region, onChange: (e) => setStdForm({ ...stdForm, region: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '适用业态'), h('input', { className: 'fa-input', value: stdForm.industry, onChange: (e) => setStdForm({ ...stdForm, industry: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '标准分类'), h('input', { className: 'fa-input', value: stdForm.category, onChange: (e) => setStdForm({ ...stdForm, category: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '废止旧版'), h('input', { className: 'fa-input', value: stdForm.supersedes, onChange: (e) => setStdForm({ ...stdForm, supersedes: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '替代新版'), h('input', { className: 'fa-input', value: stdForm.superseded_by, onChange: (e) => setStdForm({ ...stdForm, superseded_by: e.target.value }) })),
                h(
                  'label',
                  { className: 'fa-field' },
                  h('span', null, '适用投资类型'),
                  h(
                    'select',
                    { className: 'fa-input', value: stdForm.investment_type || '通用', onChange: (e) => setStdForm({ ...stdForm, investment_type: e.target.value }) },
                    h('option', { value: '通用' }, '通用'),
                    h('option', { value: '政府投资' }, '政府投资'),
                    h('option', { value: '企业投资' }, '企业投资'),
                    h('option', { value: '境外投资' }, '境外投资')
                  )
                ),
                h(
                  'div',
                  { className: 'fa-field fa-field-full' },
                  h('span', null, '适用章节（点击多选）'),
                  h(ChapterMultiSelect, {
                    value: stdForm.applicable_chapters,
                    onChange: (next) => setStdForm({ ...stdForm, applicable_chapters: next }),
                  })
                ),
                h('label', { className: 'fa-field fa-field-full' }, h('span', null, '核心适用边界摘要'), h('textarea', { className: 'fa-textarea', rows: 3, value: stdForm.summary, onChange: (e) => setStdForm({ ...stdForm, summary: e.target.value }) })),
                h('label', { className: 'fa-field fa-field-full' }, h('span', null, '合规替代话术'), h('textarea', { className: 'fa-textarea', rows: 2, value: stdForm.recommended_wording, onChange: (e) => setStdForm({ ...stdForm, recommended_wording: e.target.value }) }))
              ),
              h(
                'div',
                { className: 'fa-form-actions' },
                h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => setEditingStd(false) }, '取消'),
                h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: saveEditStd }, '保存元信息')
              )
            )
          : null;

        const paramEditEl = paramForm
          ? h(
              'div',
              { className: 'fa-edit-card' },
              h(
                'div',
                { className: 'fa-form-grid' },
                h('label', { className: 'fa-field' }, h('span', null, '规则/参数名称'), h('input', { className: 'fa-input', value: paramForm.param_key, onChange: (e) => setParamForm({ ...paramForm, param_key: e.target.value }) })),
                h(
                  'label',
                  { className: 'fa-field' },
                  h('span', null, '规则类型'),
                  h(
                    'select',
                    { className: 'fa-input', value: paramForm.param_type, onChange: (e) => setParamForm({ ...paramForm, param_type: e.target.value }) },
                    h('option', { value: 'mandatory_clause' }, '强制性条文'),
                    h('option', { value: 'numeric_limit' }, '数值限值'),
                    h('option', { value: 'process_rule' }, '程序/时限规则'),
                    h('option', { value: 'repeal_notice' }, '废止/替代规则'),
                    h('option', { value: 'scope_boundary' }, '适用范围约束')
                  )
                ),
                h('label', { className: 'fa-field' }, h('span', null, '结构化限值'), h('input', { className: 'fa-input', placeholder: '如 ≤ 0.45', value: paramForm.numeric_limit, onChange: (e) => setParamForm({ ...paramForm, numeric_limit: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '计量单位'), h('input', { className: 'fa-input', placeholder: '如 W/(m²·K)', value: paramForm.unit, onChange: (e) => setParamForm({ ...paramForm, unit: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '条款出处'), h('input', { className: 'fa-input', placeholder: '如 第3.3.1条', value: paramForm.clause_ref, onChange: (e) => setParamForm({ ...paramForm, clause_ref: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '原文页码'), h('input', { className: 'fa-input', type: 'number', value: paramForm.source_page, onChange: (e) => setParamForm({ ...paramForm, source_page: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '适用工程阶段'), h('input', { className: 'fa-input', value: paramForm.applicable_stage, onChange: (e) => setParamForm({ ...paramForm, applicable_stage: e.target.value }) })),
                h(
                  'label',
                  { className: 'fa-field' },
                  h('span', null, '条款效力'),
                  h(
                    'select',
                    { className: 'fa-input', value: paramForm.effective_status, onChange: (e) => setParamForm({ ...paramForm, effective_status: e.target.value }) },
                    h('option', { value: 'active' }, '现行有效'),
                    h('option', { value: 'partial' }, '部分现行'),
                    h('option', { value: 'repealed' }, '已废止')
                  )
                ),
                h(
                  'div',
                  { className: 'fa-field fa-field-full' },
                  h('span', null, '适用章节（点击多选）'),
                  h(ChapterMultiSelect, {
                    value: paramForm.applicable_chapters,
                    onChange: (next) => setParamForm({ ...paramForm, applicable_chapters: next }),
                  })
                ),
                h('label', { className: 'fa-field fa-field-full' }, h('span', null, '完整条文/约束内容'), h('textarea', { className: 'fa-textarea', rows: 2, value: paramForm.param_val, onChange: (e) => setParamForm({ ...paramForm, param_val: e.target.value }) }))
              ),
              h(
                'div',
                { className: 'fa-form-actions' },
                h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => setParamForm(null) }, '取消'),
                h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: saveParamForm }, '保存规则')
              )
            )
          : null;

        const params = s.params || [];
        const pendingParams = params.filter((p) => !p.confirmed);
        const confirmedParamsCount = params.length - pendingParams.length;
        bodyEl = h(
          React.Fragment,
          null,
          stripEl,
          editStdEl,
          h(
            'div',
            { className: 'fa-meta-grid' },
            h('div', { className: 'fa-meta-cell' }, h('span', { className: 'fa-meta-label' }, '发布单位'), h('span', { className: 'fa-meta-val fa-meta-wrap', title: s.issuer }, s.issuer || '—')),
            h('div', { className: 'fa-meta-cell' }, h('span', { className: 'fa-meta-label' }, '发布日期'), h('span', { className: 'fa-meta-val' }, s.publish_date || '—')),
            h('div', { className: 'fa-meta-cell' }, h('span', { className: 'fa-meta-label' }, '实施日期'), h('span', { className: 'fa-meta-val' }, s.effective_date || '—')),
            h('div', { className: 'fa-meta-cell' }, h('span', { className: 'fa-meta-label' }, '角色 / 学段 / 专业'), h('span', { className: 'fa-meta-val fa-meta-wrap' }, `${roleLbl} · ${s.school_stage || '通用'} · ${s.discipline || '通用'}`)),
            h('div', { className: 'fa-meta-cell' }, h('span', { className: 'fa-meta-label' }, '标准分类'), h('span', { className: 'fa-meta-val' }, s.category || '—')),
            h('div', { className: 'fa-meta-cell' }, h('span', { className: 'fa-meta-label' }, '适用投资类型'), h('span', { className: 'fa-meta-val' }, s.investment_type || '通用')),
            h('div', { className: 'fa-meta-cell' }, h('span', { className: 'fa-meta-label' }, '废止旧版'), h('span', { className: 'fa-meta-val', title: s.supersedes }, s.supersedes || '—')),
            h('div', { className: 'fa-meta-cell' }, h('span', { className: 'fa-meta-label' }, '替代新版'), h('span', { className: 'fa-meta-val', title: s.superseded_by }, s.superseded_by || '—')),
            h(
              'div',
              { className: 'fa-meta-cell' },
              h('span', { className: 'fa-meta-label' }, '关联实体文件'),
              s.file_linked
                ? h('button', { className: 'fa-link-btn', title: s.file_path, onClick: () => openFilePreview(s.file_path, fileName) }, fileName)
                : h('span', { className: 'fa-meta-val fa-warn-text' }, '未关联文件')
            ),
            h('div', { className: 'fa-meta-cell fa-meta-full' }, h('span', { className: 'fa-meta-label' }, '适用章节'), h('span', { className: 'fa-meta-val fa-meta-wrap', title: formatChapterList(s.applicable_chapters) }, formatChapterList(s.applicable_chapters)))
          ),
          s.summary
            ? h('div', { className: 'fa-summary-box' }, h('span', { className: 'fa-meta-label' }, '核心适用边界'), h('div', { style: { marginTop: '2px' } }, s.summary))
            : null,
          h(StandardKnowledgeSection, {
            std: s,
            fileName,
            openDocPreview,
            onReviewKu: handleReviewKu,
            onBatchReviewKu: handleBatchReviewKu,
            busy,
            onStartAddParam: startAddParam,
            paramEditEl,
            onConfirmParam: handleConfirmParam,
            onConfirmParamsBatch: handleConfirmParamsBatch,
            onEditParam: startEditParam,
            onDeleteParam: handleDeleteParam,
          })
        );
      } else if (mode === 'reports' && repDetail) {
        const r = repDetail;
        const issues = r.lint_issues || [];
        const citations = r.citations || [];
        const facts = r.facts || [];
        const comments = r.comments || facts.filter((f) => f.fact_kind === 'comment');
        const reportTables = r.report_tables || [];
        const chunks = r.reference_chunks || [];
        const grays = r.reusable_blocks || [];

        const rExtId = r.extractor_id || 'rep-gov';
        const rExtName = r.extractor_name || BUILTIN_EXTRACTOR_NAMES[rExtId] || rExtId;
        const rExtVer = r.extractor_version || 1;

        headerEl = h(
          'div',
          { className: 'fa-detail-header', onClick: () => { if (repMoreOpen) setRepMoreOpen(false); } },
          h(
            'div',
            { className: 'fa-title-group' },
            h('h1', { className: 'fa-detail-title' }, r.name),
            h(
              'div',
              { className: 'fa-subrow' },
              h('span', { className: 'fa-badge fa-badge-neutral' }, formatOutlineType(r.outline_type)),
              h('span', { className: 'fa-badge fa-badge-blue' }, `${r.region || '全国'} · ${r.industry || '通用房建'}`),
              h('span', null, r.report_date || '—'),
              h('span', null, `${(r.total_chars / 10000).toFixed(1)}万字 · ${r.table_count}表`),
              r.quarantined_count > 0 ? h('span', { className: 'fa-badge fa-badge-partial' }, `已隔离 ${r.quarantined_count} 处`) : null,
              h(
                'span',
                null,
                '由 ',
                me.user && me.user.isAdmin
                  ? h('button', { type: 'button', className: 'fa-btn-link', onClick: () => switchMode('extractors', rExtId) }, `${rExtName} v${rExtVer}`)
                  : `${rExtName} v${rExtVer}`,
                ' 抽取'
              )
            )
          ),
          h(
            'div',
            { className: 'fa-actions', style: { position: 'relative' }, onClick: (e) => e.stopPropagation() },
            h(AiStatusCapsule, {
              status: r.ai_status || 'pending',
              modelUsed: r.ai_model_used,
              tokensUsed: r.ai_tokens_used,
              durationMs: r.ai_duration_ms,
              error: r.ai_error,
              busy,
              onConfirm: () => handleAiQueueAction('confirm', 'report', [r.id]),
              onSkip: () => handleAiQueueAction('skip', 'report', [r.id]),
              onRetry: () => handleAiQueueAction('retry', 'report', [r.id]),
            }),
            h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => openDocPreview({ kind: 'report', id: r.id, filePath: r.file_path, title: r.name, page: 1 }) }, '原文预览'),
            h('button', { className: 'fa-btn fa-btn-secondary', disabled: busy, onClick: () => (editingRep ? setEditingRep(false) : startEditRep()) }, editingRep ? '取消编辑' : '编辑'),
            h(
              'button',
              {
                className: `fa-btn ${r.archived ? 'fa-btn-secondary' : 'fa-btn-primary'}`,
                onClick: () => handleToggleArchiveReport(r.id, !r.archived),
              },
              r.archived ? '已发布入库' : '确认入库'
            ),
            h('button', {
              className: 'fa-btn fa-btn-secondary',
              style: { width: '32px', padding: 0 },
              title: '更多操作',
              onClick: () => setRepMoreOpen(!repMoreOpen),
            }, h(DotsIcon)),
            repMoreOpen
              ? h(
                  'div',
                  { className: 'fa-ext-menu' },
                  h('button', {
                    className: 'fa-ext-mi',
                    disabled: busy,
                    onClick: () => { setRepMoreOpen(false); handleReingestReport(r.id); },
                  }, h(RefreshIcon), '重新解析'),
                  h('button', {
                    className: 'fa-ext-mi',
                    disabled: busy,
                    onClick: async () => {
                      setRepMoreOpen(false);
                      if (me.user && me.user.isAdmin) {
                        setBusy(true);
                        try {
                          await rpc('extractors.reextract', { id: rExtId, strategy: 'unconfirmed', doc_ids: [r.id], run_ai: true });
                          await refreshReportDetail(r.id);
                          showToast('已加入后台重新抽取队列');
                        } catch (e) {
                          showToast('重新抽取失败：' + e.message);
                        } finally {
                          setBusy(false);
                        }
                      } else {
                        await handleAiQueueAction('retry', 'report', [r.id]);
                      }
                    },
                  }, h(RefreshIcon), '重新 AI 抽取'),
                  me.user && me.user.isAdmin
                    ? h('button', {
                        className: 'fa-ext-mi',
                        onClick: () => {
                          setRepMoreOpen(false);
                          setReassignModal({ kind: 'report', docId: r.id, name: r.name, currentExtId: rExtId });
                        },
                      }, h(SwapIcon), '改用其他抽取器')
                    : null,
                  r.file_path
                    ? h('a', {
                        className: 'fa-ext-mi',
                        style: { textDecoration: 'none', color: 'inherit' },
                        href: `/api/feasi/file?kind=report&id=${encodeURIComponent(r.id)}&download=1`,
                        download: '',
                        onClick: () => setRepMoreOpen(false),
                      }, h(DownloadIcon), '下载原件')
                    : null,
                  canSpace(r.space_type || 'personal', r.space_id || '', r.owner_user || '', 'delete')
                    ? h(
                        React.Fragment,
                        null,
                        h('div', { className: 'fa-ext-m-sep' }),
                        h('button', {
                          className: 'fa-ext-mi danger',
                          disabled: busy,
                          onClick: () => { setRepMoreOpen(false); handleDeleteReport(r); },
                        }, '删除')
                      )
                    : null
                )
              : null
          )
        );

        const repKus = Array.isArray(r.knowledge_units) ? r.knowledge_units : [];
        const repFactKus = repKus.filter((u) => u.unit_type === 'project_fact' && u.verify_status !== 'failed');
        const tabDefs = [
          ['ku', '知识单元', repKus.length],
          ['lint', '核对体检', issues.length],
          ['citations', '依据对账', citations.length],
          ['facts', '分色来源与批注', facts.length],
          ['ref52', '全章脱敏骨架', chunks.length],
          ['benchmarks', '对标指标', Math.max(benchmarks.length, repFactKus.length)],
          ['gray', '可复用段落', grays.length],
        ];
        tabsEl = h(
          'div',
          { className: 'fa-tabs-bar' },
          tabDefs.map(([k, lbl, cnt]) =>
            h(
              'button',
              { key: k, className: `fa-tab-btn ${reportTab === k ? 'active' : ''}`, onClick: () => setReportTab(k) },
              lbl,
              h('span', { className: 'fa-tab-num' }, cnt)
            )
          )
        );

        const repEditEl = editingRep
          ? h(
              'div',
              { className: 'fa-edit-card' },
              h(
                'div',
                { className: 'fa-form-grid' },
                h('label', { className: 'fa-field' }, h('span', null, '项目名称'), h('input', { className: 'fa-input', value: repForm.name, onChange: (e) => setRepForm({ ...repForm, name: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '所属地域'), h('input', { className: 'fa-input', value: repForm.region, onChange: (e) => setRepForm({ ...repForm, region: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '业态分类'), h('input', { className: 'fa-input', value: repForm.industry, onChange: (e) => setRepForm({ ...repForm, industry: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '建设性质'), h('input', { className: 'fa-input', value: repForm.project_nature, onChange: (e) => setRepForm({ ...repForm, project_nature: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '大纲体例'), h('input', { className: 'fa-input', value: repForm.outline_type, onChange: (e) => setRepForm({ ...repForm, outline_type: e.target.value }) }))
              ),
              h(
                'div',
                { className: 'fa-form-actions' },
                h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => setEditingRep(false) }, '取消'),
                h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: saveEditRep }, '保存信息')
              )
            )
          : null;

        if (reportTab === 'lint') {
          const catCounts = { all: issues.length };
          CHECK_CATEGORIES.forEach((c) => {
            catCounts[c] = issues.filter((i) => getIssueCategory(i) === c).length;
          });
          const filtered = lintFilter === 'all' ? issues : issues.filter((i) => getIssueCategory(i) === lintFilter);

          bodyEl = h(
            React.Fragment,
            null,
            repEditEl,
            h(
              'div',
              { className: 'fa-filter-row' },
              [['all', `全部 (${catCounts.all})`], ...CHECK_CATEGORIES.map((c) => [c, `${c} (${catCounts[c]})`])].map(([k, lbl]) =>
                h('button', { key: k, className: `fa-filter-pill ${lintFilter === k ? 'active' : ''}`, onClick: () => setLintFilter(k) }, lbl)
              )
            ),
            filtered.length === 0
              ? h('div', { style: { color: 'var(--fa-text-tertiary)', padding: '12px 0' } }, '未检出核对问题')
              : h(
                  'div',
                  { className: 'fa-card-list' },
                  filtered.map((i) => {
                    const cat = getIssueCategory(i);
                    const dispStatus = i.disposition_status || 'open';
                    const [dLbl, dCls] = (dispStatus === 'confirmed_master' && cat !== '同一结果两处')
                      ? ['已核实', 'fa-badge-active']
                      : (DISPOSITION_META[dispStatus] || DISPOSITION_META.open);
                    const hasComparison = Boolean(i.left_label || i.left_value || i.right_label || i.right_value);
                    const isEditingLint = lintMasterForm.issueId === i.id;
                    const isOpen = dispStatus === 'open';
                    const hitCount = Number(i.hit_count || 1);
                    const hitLocations = parseListField(i.hit_locations, i.hit_locations_json);
                    const resolvedValueLabel = cat === '依据'
                      ? '替代依据：'
                      : (cat === '章节因果与约束' || cat === '口径与归属')
                        ? '确认口径：'
                        : '选定主值：';
                    const NON_CONCRETE_RIGHT_BASIS = new Set([
                      '', '—', '-', '核对原文修正', '请核对原文', '核对原件修正', '请核对原件', '待核对', '待核实', '待修正', '确认原文修正',
                    ]);
                    const concreteRightBasis = String(i.right_value || '').trim();
                    const hasConcreteRightBasis = Boolean(
                      concreteRightBasis &&
                      !NON_CONCRETE_RIGHT_BASIS.has(concreteRightBasis) &&
                      !/^(?:请)?核对原文/.test(concreteRightBasis) &&
                      !/^待(?:核对|核实|修正)/.test(concreteRightBasis)
                    );

                    return h(
                      'div',
                      { key: i.id, className: `fa-check-card ${!isOpen ? 'resolved' : ''}` },
                      h(
                        'div',
                        { className: 'fa-check-head' },
                        h(
                          'div',
                          { className: 'fa-check-title' },
                          h('span', { className: `fa-badge ${i.severity === 'blocker' ? 'fa-badge-repealed' : 'fa-badge-partial'}` }, cat),
                          i.issue_type && i.issue_type !== cat
                            ? h('span', { className: 'fa-badge fa-badge-neutral' }, i.issue_type)
                            : null,
                          hitCount > 1
                            ? h('span', { className: 'fa-badge fa-badge-repealed' }, `命中 ${hitCount} 处`)
                            : null,
                          h('span', { style: { fontWeight: 600 } }, i.location || '—')
                        ),
                        h(
                          'div',
                          { style: { display: 'inline-flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap' } },
                          i.quarantined ? h('span', { className: 'fa-badge fa-badge-neutral' }, '已隔离') : null,
                          h('span', { className: `fa-badge ${dCls}` }, dLbl)
                        )
                      ),
                      hasComparison
                        ? h(
                            'div',
                            { className: 'fa-vs-grid' },
                            h(
                              'div',
                              { className: 'fa-vs-box' },
                              h('div', { className: 'fa-vs-k' }, i.left_label || '左侧口径'),
                              h('div', { className: 'fa-vs-v' }, i.left_value || '—')
                            ),
                            h('span', { className: 'fa-vs-arrow' }, '↔'),
                            h(
                              'div',
                              { className: 'fa-vs-box' },
                              h('div', { className: 'fa-vs-k' }, i.right_label || '右侧口径'),
                              h('div', { className: 'fa-vs-v' }, i.right_value || '—')
                            )
                          )
                        : null,
                      hitCount > 1 && hitLocations.length > 0
                        ? h('div', { className: 'fa-check-snippet' }, `命中位置摘要：${hitLocations.join('、')}`)
                        : null,
                      i.snippet
                        ? h('div', { className: 'fa-check-snippet' }, `检出原文：${i.snippet}`)
                        : null,
                      i.fix_advice
                        ? h('div', { className: 'fa-check-advice' }, i.fix_advice)
                        : null,
                      !isOpen && (i.master_value || i.disposition_note)
                        ? h(
                            'div',
                            { className: 'fa-strip info', style: { padding: '7px 10px' } },
                            i.master_value ? h('div', null, h('strong', null, resolvedValueLabel), i.master_value) : null,
                            i.disposition_note ? h('div', null, h('strong', null, '处置说明：'), i.disposition_note) : null
                          )
                        : null,
                      isEditingLint && lintMasterForm.mode === 'master'
                        ? h(
                            'div',
                            { className: 'fa-edit-card', style: { marginBottom: 0, padding: '10px' } },
                            h(
                              'div',
                              { style: { display: 'flex', gap: '6px', flexWrap: 'wrap', alignItems: 'center' } },
                              i.left_value
                                ? h(
                                    'button',
                                    {
                                      className: 'fa-btn fa-btn-secondary fa-btn-sm',
                                      onClick: () => setLintMasterForm({
                                        ...lintMasterForm,
                                        value: i.left_value,
                                        note: `以${i.left_label || '左侧'}为准`,
                                      }),
                                    },
                                    `以${i.left_label || '左侧'}为准: ${i.left_value}`
                                  )
                                : null,
                              i.right_value
                                ? h(
                                    'button',
                                    {
                                      className: 'fa-btn fa-btn-secondary fa-btn-sm',
                                      onClick: () => setLintMasterForm({
                                        ...lintMasterForm,
                                        value: i.right_value,
                                        note: `以${i.right_label || '右侧'}为准`,
                                      }),
                                    },
                                    `以${i.right_label || '右侧'}为准: ${i.right_value}`
                                  )
                                : null
                            ),
                            h(
                              'div',
                              { className: 'fa-form-grid', style: { gridTemplateColumns: 'repeat(2, minmax(0, 1fr))' } },
                              h('label', { className: 'fa-field' }, h('span', null, '主口径值'), h('input', { className: 'fa-input', placeholder: '输入确认主值', value: lintMasterForm.value, onChange: (e) => setLintMasterForm({ ...lintMasterForm, value: e.target.value }) })),
                              h('label', { className: 'fa-field' }, h('span', null, '处置说明（可选）'), h('input', { className: 'fa-input', placeholder: '如 以表5-4复算为准', value: lintMasterForm.note, onChange: (e) => setLintMasterForm({ ...lintMasterForm, note: e.target.value }) }))
                            ),
                            h(
                              'div',
                              { className: 'fa-form-actions' },
                              h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => setLintMasterForm({ issueId: '', mode: '', value: '', note: '' }) }, '取消'),
                              h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: () => handleLintAction(r.id, i.id, 'confirm_master', lintMasterForm.value, lintMasterForm.note) }, '确认主值')
                            )
                          )
                        : null,
                      isEditingLint && lintMasterForm.mode === 'retain_note'
                        ? h(
                            'div',
                            { className: 'fa-edit-card', style: { marginBottom: 0, padding: '10px' } },
                            h(
                              'label',
                              { className: 'fa-field' },
                              h('span', null, '保留原值说明'),
                              h('input', { className: 'fa-input', placeholder: '输入保留原值的口径说明...', value: lintMasterForm.note, onChange: (e) => setLintMasterForm({ ...lintMasterForm, note: e.target.value }) })
                            ),
                            h(
                              'div',
                              { className: 'fa-form-actions' },
                              h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => setLintMasterForm({ issueId: '', mode: '', value: '', note: '' }) }, '取消'),
                              h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: () => handleLintAction(r.id, i.id, 'resolve', '', lintMasterForm.note || '保留原值并加说明') }, '确认保留')
                            )
                          )
                        : null,
                      isEditingLint && lintMasterForm.mode === 'replace_basis'
                        ? h(
                            'div',
                            { className: 'fa-edit-card', style: { marginBottom: 0, padding: '10px' } },
                            h(
                              'div',
                              { className: 'fa-form-grid', style: { gridTemplateColumns: 'repeat(2, minmax(0, 1fr))' } },
                              h('label', { className: 'fa-field' }, h('span', null, '替代现行依据'), h('input', { className: 'fa-input', placeholder: '输入现行替代文号/条文', value: lintMasterForm.value, onChange: (e) => setLintMasterForm({ ...lintMasterForm, value: e.target.value }) })),
                              h('label', { className: 'fa-field' }, h('span', null, '替换说明（可选）'), h('input', { className: 'fa-input', placeholder: '替换为现行依据说明', value: lintMasterForm.note, onChange: (e) => setLintMasterForm({ ...lintMasterForm, note: e.target.value }) }))
                            ),
                            h(
                              'div',
                              { className: 'fa-form-actions' },
                              h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => setLintMasterForm({ issueId: '', mode: '', value: '', note: '' }) }, '取消'),
                              h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy || !String(lintMasterForm.value || '').trim(), onClick: () => handleLintAction(r.id, i.id, 'resolve', lintMasterForm.value, lintMasterForm.note || (`替换为现行依据：${lintMasterForm.value}`)) }, '确认替换')
                            )
                          )
                        : null,
                      h(
                        'div',
                        { className: 'fa-check-actions' },
                        isOpen
                          ? (cat === '同一结果两处'
                              ? h(
                                  React.Fragment,
                                  null,
                                  h(
                                    'button',
                                    {
                                      className: 'fa-btn fa-btn-primary fa-btn-sm',
                                      disabled: busy,
                                      onClick: () => setLintMasterForm({ issueId: i.id, mode: 'master', value: i.left_value || i.right_value || '', note: '' }),
                                    },
                                    '选定主值'
                                  ),
                                  h(
                                    'button',
                                    {
                                      className: 'fa-btn fa-btn-secondary fa-btn-sm',
                                      disabled: busy,
                                      onClick: () => handleLintAction(r.id, i.id, 'resolve', '', '待回原表复核'),
                                    },
                                    '待回原表复核'
                                  ),
                                  h(
                                    'button',
                                    {
                                      className: 'fa-btn fa-btn-secondary fa-btn-sm',
                                      disabled: busy,
                                      onClick: () => handleLintAction(r.id, i.id, 'mark_false_positive', '', '误报忽略'),
                                    },
                                    '误报'
                                  )
                                )
                              : cat === '口径与归属'
                                ? h(
                                    React.Fragment,
                                    null,
                                    h(
                                      'button',
                                      {
                                        className: 'fa-btn fa-btn-primary fa-btn-sm',
                                        disabled: busy,
                                        onClick: () => handleLintAction(r.id, i.id, 'resolve', '', '已分别标明口径'),
                                      },
                                      '分别标明口径'
                                    ),
                                    h(
                                      'button',
                                      {
                                        className: 'fa-btn fa-btn-secondary fa-btn-sm',
                                        disabled: busy,
                                        onClick: () => handleLintAction(r.id, i.id, 'resolve', '', '确认异项残留，须按本项目口径重算'),
                                      },
                                      '确认异项残留需重算'
                                    ),
                                    h(
                                      'button',
                                      {
                                        className: 'fa-btn fa-btn-secondary fa-btn-sm',
                                        disabled: busy,
                                        onClick: () => handleLintAction(r.id, i.id, 'mark_false_positive', '', '误报忽略'),
                                      },
                                      '误报'
                                    )
                                  )
                                : cat === '章节因果与约束'
                                  ? h(
                                      React.Fragment,
                                      null,
                                      h(
                                        'button',
                                        {
                                          className: 'fa-btn fa-btn-primary fa-btn-sm',
                                          disabled: busy,
                                          onClick: () => handleLintAction(r.id, i.id, 'confirm_master', i.left_value || '', '确认按复算值'),
                                        },
                                        '确认按复算值'
                                      ),
                                      h(
                                        'button',
                                        {
                                          className: 'fa-btn fa-btn-secondary fa-btn-sm',
                                          disabled: busy,
                                          onClick: () => setLintMasterForm({ issueId: i.id, mode: 'retain_note', value: '', note: '保留原值并加说明' }),
                                        },
                                        '保留原值并加说明'
                                      ),
                                      h(
                                        'button',
                                        {
                                          className: 'fa-btn fa-btn-secondary fa-btn-sm',
                                          disabled: busy,
                                          onClick: () => handleLintAction(r.id, i.id, 'mark_false_positive', '', '误报忽略'),
                                        },
                                        '误报'
                                      )
                                    )
                                  : h(
                                      React.Fragment,
                                      null,
                                      (i.issue_type === '错号乱码' && !hasConcreteRightBasis)
                                        ? h(
                                            'button',
                                            {
                                              className: 'fa-btn fa-btn-primary fa-btn-sm',
                                              disabled: busy,
                                              onClick: () => handleLintAction(r.id, i.id, 'resolve', '', `确认原文修正：${i.right_value || i.left_value || i.location || ''}`),
                                            },
                                            '确认原文修正'
                                          )
                                        : h(
                                            'button',
                                            {
                                              className: 'fa-btn fa-btn-primary fa-btn-sm',
                                              disabled: busy,
                                              onClick: () => setLintMasterForm({
                                                issueId: i.id,
                                                mode: 'replace_basis',
                                                value: hasConcreteRightBasis ? concreteRightBasis : '',
                                                note: hasConcreteRightBasis ? `替换为现行依据：${concreteRightBasis}` : '',
                                              }),
                                            },
                                            '替换为现行依据'
                                          ),
                                      h(
                                        'button',
                                        {
                                          className: 'fa-btn fa-btn-secondary fa-btn-sm',
                                          disabled: busy,
                                          onClick: () => handleLintAction(r.id, i.id, 'mark_false_positive', '', '误报忽略'),
                                        },
                                        '误报'
                                      )
                                    ))
                          : h(
                              'button',
                              {
                                className: 'fa-btn fa-btn-secondary fa-btn-sm',
                                disabled: busy,
                                onClick: () => handleLintAction(r.id, i.id, 'restore'),
                              },
                              '恢复'
                            ),
                        h(
                          'button',
                          {
                            className: 'fa-btn fa-btn-secondary fa-btn-sm',
                            onClick: () => setPreview({
                              open: true,
                              title: `${r.name} · ${i.location}`,
                              text: `${i.fix_advice || ''}\n\n检出片段：\n${i.snippet || ''}`,
                              loading: false,
                              highlight: i.snippet || '',
                            }),
                          },
                          '详情预览'
                        )
                      )
                    );
                  })
                )
          );
        } else if (reportTab === 'citations') {
          const citDisciplines = ['all', ...Array.from(new Set(citations.map((c) => c.discipline).filter(Boolean)))];
          const citStatuses = [
            ['all', '全部'],
            ['repealed', '已废止'],
            ['code_error', '文号有误'],
            ['missing_file', '缺原件'],
            ['partial', '部分现行'],
            ['missing_in_registry', '未入库'],
            ['active', '现行'],
          ];
          const filteredCits = citations
            .filter((c) => {
              if (citDiscFilter !== 'all' && c.discipline !== citDiscFilter) return false;
              if (citStatusFilter !== 'all' && c.match_status !== citStatusFilter) return false;
              return true;
            })
            .slice()
            .sort((a, b) => (CITATION_SORT_ORDER[a.match_status] ?? 99) - (CITATION_SORT_ORDER[b.match_status] ?? 99));
          const pageSize = 30;
          const totalCitPages = Math.max(1, Math.ceil(filteredCits.length / pageSize));
          const safeCitPage = Math.min(Math.max(1, citPage), totalCitPages);
          const pagedCits = filteredCits.slice((safeCitPage - 1) * pageSize, safeCitPage * pageSize);
          const repealedCits = citations.filter((c) => c.match_status === 'repealed' || c.match_status === 'code_error');

          bodyEl = h(
            React.Fragment,
            null,
            repEditEl,
            repealedCits.length > 0
              ? h(
                  'div',
                  { className: 'fa-strip repealed' },
                  h('div', { className: 'fa-strip-head' }, `依据对账拦截：发现 ${repealedCits.length} 处已废止或文号有误依据`),
                  repealedCits.map((rc) => {
                    const cleanNote = stripOuterParens(rc.note);
                    return h(
                      'div',
                      { key: rc.id },
                      h('strong', null, `${rc.raw_code || rc.raw_title || '未命名依据'}`),
                      rc.superseded_by ? ` → 现行替代：${rc.superseded_by}` : '',
                      cleanNote ? `（${cleanNote}）` : ''
                    );
                  })
                )
              : null,
            h(
              'div',
              { className: 'fa-chapter-bar' },
              h(
                'div',
                { style: { display: 'flex', flexDirection: 'column', gap: '6px', flex: '1 1 auto', minWidth: 0 } },
                h(
                  'div',
                  { className: 'fa-filter-row' },
                  citStatuses.map(([st, lbl]) => {
                    const cnt = st === 'all' ? citations.length : citations.filter((c) => c.match_status === st).length;
                    return h(
                      'button',
                      {
                        key: st,
                        className: `fa-filter-pill ${citStatusFilter === st ? 'active' : ''}`,
                        onClick: () => { setCitStatusFilter(st); setCitPage(1); },
                      },
                      `${lbl} (${cnt})`
                    );
                  })
                ),
                citDisciplines.length > 1
                  ? h(
                      'div',
                      { className: 'fa-filter-row' },
                      citDisciplines.map((d) =>
                        h(
                          'button',
                          {
                            key: d,
                            className: `fa-filter-pill ${citDiscFilter === d ? 'active' : ''}`,
                            onClick: () => { setCitDiscFilter(d); setCitPage(1); },
                          },
                          d === 'all' ? '全部专业' : d
                        )
                      )
                    )
                  : null
              ),
              h(
                'button',
                {
                  className: 'fa-btn fa-btn-secondary fa-btn-sm',
                  disabled: busy,
                  onClick: () => handleReconcileCitations(r.id),
                },
                '重新对账'
              )
            ),
            h(
              'div',
              { className: 'fa-table-wrap' },
              h(
                'table',
                { className: 'fa-table fa-std-table' },
                h(
                  'thead',
                  null,
                  h(
                    'tr',
                    null,
                    h('th', { style: { width: '28%' } }, '依据名称与文号'),
                    h('th', { style: { width: '18%' } }, '专业 / 原稿章节'),
                    h('th', { style: { width: '13%' } }, '对账状态'),
                    h('th', null, '替代文号与对账说明')
                  )
                ),
                h(
                  'tbody',
                  null,
                  pagedCits.length === 0
                    ? h('tr', null, h('td', { colSpan: 4, style: { color: 'var(--fa-text-tertiary)' } }, '暂无符合条件的依据记录'))
                    : pagedCits.map((c) => {
                        const [mLbl, mCls] = CITATION_STATUS_META[c.match_status] || CITATION_STATUS_META.missing_in_registry;
                        const is1283 = String(c.raw_code || c.code_norm || c.raw_text || '').includes('1283');
                        return h(
                          'tr',
                          {
                            key: c.id,
                            className: (c.match_status === 'repealed' || c.match_status === 'code_error' || is1283) ? 'fa-row-alert' : '',
                          },
                          h(
                            'td',
                            null,
                            h('div', { style: { fontWeight: 500, wordBreak: 'break-word' } }, c.raw_title || c.raw_text || '—'),
                            c.raw_code ? h('div', { style: { fontSize: '11.5px', color: is1283 ? 'var(--fa-red)' : 'var(--fa-text-secondary)', fontWeight: is1283 ? 600 : 400 } }, c.raw_code) : null
                          ),
                          h(
                            'td',
                            null,
                            h('div', { style: { display: 'flex', flexDirection: 'column', gap: '3px' } },
                              h('span', { className: 'fa-badge fa-badge-neutral', style: { width: 'fit-content' } }, c.discipline || '综合'),
                              h('span', { style: { fontSize: '11.5px', color: 'var(--fa-text-tertiary)', wordBreak: 'break-word' } }, c.section_heading || formatChapter(c.canonical_section))
                            )
                          ),
                          h('td', null, h('span', { className: `fa-badge ${mCls}` }, mLbl)),
                          h(
                            'td',
                            null,
                            c.superseded_by
                              ? h('div', { style: { marginBottom: '3px' } }, h('span', { className: 'fa-badge fa-badge-blue' }, `替代: ${c.superseded_by}`))
                              : null,
                            h('div', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)', wordBreak: 'break-word' } }, c.note || c.raw_text || '—')
                          )
                        );
                      })
                )
              )
            ),
            filteredCits.length > 0
              ? h(
                  'div',
                  { className: 'fa-pagination' },
                  h(
                    'button',
                    {
                      className: 'fa-btn fa-btn-secondary fa-btn-sm',
                      disabled: safeCitPage <= 1,
                      onClick: () => setCitPage(Math.max(1, safeCitPage - 1)),
                    },
                    '上一页'
                  ),
                  h(
                    'span',
                    { className: 'fa-page-info' },
                    `第 ${safeCitPage} / ${totalCitPages} 页 · 共 ${filteredCits.length} 条`
                  ),
                  h(
                    'button',
                    {
                      className: 'fa-btn fa-btn-secondary fa-btn-sm',
                      disabled: safeCitPage >= totalCitPages,
                      onClick: () => setCitPage(Math.min(totalCitPages, safeCitPage + 1)),
                    },
                    '下一页'
                  )
                )
              : null
          );
        } else if (reportTab === 'facts') {
          const catCounts = { all: facts.length };
          SOURCE_CATEGORIES.forEach((cat) => {
            catCounts[cat] = facts.filter((f) => f.source_category === cat).length;
          });
          const dataSourceCount = facts.filter((f) => getFactRole(f) === 'data_source').length;
          const writingGuideCount = facts.filter((f) => getFactRole(f) === 'writing_guide').length;
          const filteredFacts = facts.filter((f) => {
            if (factCatFilter !== 'all' && f.source_category !== factCatFilter) return false;
            if (factViewFilter === 'data_source' && getFactRole(f) !== 'data_source') return false;
            if (factViewFilter === 'writing_guide' && getFactRole(f) !== 'writing_guide') return false;
            return true;
          });

          bodyEl = h(
            React.Fragment,
            null,
            repEditEl,
            h(
              'div',
              { className: 'fa-chapter-bar' },
              h(
                'div',
                { style: { display: 'flex', flexDirection: 'column', gap: '6px', flex: '1 1 auto', minWidth: 0 } },
                h(
                  'div',
                  { className: 'fa-filter-row' },
                  [['all', `全部 (${catCounts.all})`], ...SOURCE_CATEGORIES.map((c) => [c, `${c} (${catCounts[c]})`])].map(([k, lbl]) =>
                    h('button', { key: k, className: `fa-filter-pill ${factCatFilter === k ? 'active' : ''}`, onClick: () => setFactCatFilter(k) }, lbl)
                  )
                ),
                h(
                  'div',
                  { className: 'fa-filter-row' },
                  [
                    ['all', `全部条目 (${facts.length})`],
                    ['data_source', `数据来源标注 (${dataSourceCount})`],
                    ['writing_guide', `写作批注/编排指引 (${writingGuideCount})`],
                    ['tables', `原文表格 (${reportTables.length})`],
                  ].map(([k, lbl]) =>
                    h('button', { key: k, className: `fa-filter-pill ${factViewFilter === k ? 'active' : ''}`, onClick: () => setFactViewFilter(k) }, lbl)
                  )
                )
              )
            ),
            factViewFilter !== 'tables'
              ? h(
                  'div',
                  { className: 'fa-card-list' },
                  filteredFacts.length === 0
                    ? h('div', { style: { color: 'var(--fa-text-tertiary)' } }, '暂无符合条件的分色来源或批注')
                    : filteredFacts.map((f) => {
                        const hlMeta = HIGHLIGHT_META[f.highlight_color] || null;
                        const isComment = f.fact_kind === 'comment';
                        const fRole = getFactRole(f);
                        const factCatVal = f.source_category || '可复用段落';
                        const catOptions = SOURCE_CATEGORIES.includes(factCatVal) ? SOURCE_CATEGORIES : [...SOURCE_CATEGORIES, factCatVal];
                        return h(
                          'div',
                          { key: f.id, className: 'fa-fact-card' },
                          h(
                            'div',
                            { className: 'fa-check-head' },
                            h(
                              'div',
                              { className: 'fa-check-title' },
                              hlMeta ? h('span', { className: `fa-src-pill ${hlMeta[1]}` }, hlMeta[0]) : null,
                              isComment ? h('span', { className: 'fa-badge fa-badge-blue' }, `批注${f.comment_author ? ` · ${f.comment_author}` : ''}`) : null,
                              fRole === 'writing_guide' ? h('span', { className: 'fa-badge fa-badge-neutral' }, '写作批注/编排指引') : null,
                              h('span', { style: { fontWeight: 500 } }, f.section_heading || formatChapter(f.canonical_section) || f.location || '—')
                            ),
                            h(
                              'div',
                              { style: { display: 'inline-flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap' } },
                              h(
                                'select',
                                {
                                  className: 'fa-mini-select',
                                  value: factCatVal,
                                  onChange: (e) => handleUpdateFact(r.id, f.id, { source_category: e.target.value }),
                                },
                                catOptions.map((sc) => h('option', { key: sc, value: sc }, sc))
                              ),
                              h(
                                'button',
                                {
                                  className: `fa-btn fa-btn-sm ${f.confirmed ? 'fa-btn-secondary' : 'fa-btn-primary'}`,
                                  onClick: () => handleUpdateFact(r.id, f.id, { confirmed: !f.confirmed }),
                                },
                                f.confirmed ? '已确认' : '确认'
                              )
                            )
                          ),
                          f.span_text
                            ? h('div', { style: { fontSize: '12.5px', lineHeight: 1.6, wordBreak: 'break-word' } }, f.span_text)
                            : null,
                          (f.fact_key || f.fact_value)
                            ? h('div', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, `${f.fact_key || '指标'}: ${f.fact_value || '—'} ${f.unit || ''}`)
                            : null,
                          f.comment_text
                            ? h('div', { className: 'fa-comment-box' }, `批注内容：${f.comment_text}`)
                            : null
                        );
                      })
                )
              : null,
            (factViewFilter === 'tables' || factViewFilter === 'all') && reportTables.length > 0
              ? h(
                  'div',
                  { style: { display: 'flex', flexDirection: 'column', gap: '10px' } },
                  h(
                    'div',
                    { className: 'fa-sec-head', style: { marginBottom: 0 } },
                    h('h2', { className: 'fa-sec-title' }, `原文表格台账（${reportTables.length}）`),
                    factViewFilter === 'all'
                      ? h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => setTablesCollapsed(!tablesCollapsed) }, tablesCollapsed ? '展开表格' : '收起表格')
                      : null
                  ),
                  (!tablesCollapsed || factViewFilter === 'tables')
                    ? reportTables.map((tbl) => {
                        const headers = tbl.headers || [];
                        const rows = tbl.rows || [];
                        return h(
                          'div',
                          { key: tbl.id, className: 'fa-block-card' },
                          h(
                            'div',
                            { className: 'fa-block-head' },
                            h('span', null, `${tbl.caption || `表 ${tbl.table_index}`} · ${tbl.section_heading || formatChapter(tbl.canonical_section)}`),
                            h('span', { className: 'fa-badge fa-badge-neutral' }, `${tbl.row_count || rows.length} 行`)
                          ),
                          h(
                            'div',
                            { className: 'fa-table-wrap', style: { border: 'none', borderRadius: 0 } },
                            h(
                              'table',
                              { className: 'fa-table fa-preview-tbl' },
                              headers.length > 0
                                ? h('thead', null, h('tr', null, headers.map((hd, hi) => h('th', { key: hi }, hd))))
                                : null,
                              h(
                                'tbody',
                                null,
                                rows.slice(0, 60).map((rw, ri) =>
                                  h('tr', { key: ri }, (Array.isArray(rw) ? rw : [rw]).map((cell, ci) => h('td', { key: ci }, cell)))
                                )
                              )
                            )
                          )
                        );
                      })
                    : null
                )
              : (factViewFilter === 'tables' ? h('div', { style: { color: 'var(--fa-text-tertiary)' } }, '本报告暂未入库原文表格') : null)
          );
        } else if (reportTab === 'ref52') {
          const availChapters = Array.from(new Set(chunks.map((c) => chapterKeyOf(c.canonical_section)))).sort();
          const activeCh = refChapter !== 'all' && availChapters.includes(refChapter) ? refChapter : (availChapters[0] || 'all');
          const visibleChunks = refChapter === 'all' ? chunks : chunks.filter((c) => chapterKeyOf(c.canonical_section) === activeCh);
          const cur = visibleChunks.find((c) => c.sub_key === subKey) || visibleChunks[0] || chunks[0];
          const unconfirmedVisibleIds = visibleChunks.filter((c) => !c.confirmed).map((c) => c.id);
          bodyEl = cur
            ? h(
                React.Fragment,
                null,
                repEditEl,
                h(
                  'div',
                  { className: 'fa-chapter-bar' },
                  h(
                    'div',
                    { className: 'fa-filter-row' },
                    availChapters.map((ck) =>
                      h(
                        'button',
                        {
                          key: ck,
                          className: `fa-filter-pill ${refChapter !== 'all' && activeCh === ck ? 'active' : ''}`,
                          onClick: () => {
                            setRefChapter(ck);
                            setEditingChunk(false);
                            const firstInCh = chunks.find((x) => chapterKeyOf(x.canonical_section) === ck);
                            if (firstInCh) setSubKey(firstInCh.sub_key);
                          },
                        },
                        formatChapter(ck)
                      )
                    ),
                    h(
                      'button',
                      {
                        key: 'all',
                        className: `fa-filter-pill ${refChapter === 'all' ? 'active' : ''}`,
                        onClick: () => { setRefChapter('all'); setEditingChunk(false); },
                      },
                      `全部 ${chunks.length}`
                    )
                  ),
                  h(
                    'div',
                    { className: 'fa-subsec-right' },
                    h(
                      'div',
                      { className: 'fa-search-wrap' },
                      h(SearchIcon),
                      h('input', {
                        className: 'fa-search-input',
                        style: { height: '28px' },
                        value: refQuery,
                        placeholder: '全章试搜（总平面/投资）',
                        onChange: (e) => handleRefSearchChange(e.target.value),
                      })
                    ),
                    refQuery.trim()
                      ? (() => {
                          const ms = getRefMatches(refQuery, chunks);
                          return h(
                            'div',
                            { style: { display: 'inline-flex', alignItems: 'center', gap: '4px', fontSize: '11.5px', color: 'var(--fa-text-secondary)' } },
                            h('span', { style: { fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' } }, ms.length ? `${(refMatchIdx % ms.length) + 1}/${ms.length}` : '0 命中'),
                            ms.length > 1 ? h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', style: { padding: '0 6px' }, onClick: () => jumpRefMatch(ms, refMatchIdx - 1), title: '上一处' }, '‹') : null,
                            ms.length > 1 ? h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', style: { padding: '0 6px' }, onClick: () => jumpRefMatch(ms, refMatchIdx + 1), title: '下一处' }, '›') : null
                          );
                        })()
                      : null,
                    unconfirmedVisibleIds.length > 0
                      ? h(
                          'button',
                          {
                            className: 'fa-btn fa-btn-primary fa-btn-sm',
                            disabled: busy,
                            onClick: () => handleConfirmChunksBatch(r.id, unconfirmedVisibleIds),
                          },
                          `批量确认 (${unconfirmedVisibleIds.length})`
                        )
                      : null,
                    h(
                      'button',
                      {
                        className: `fa-btn fa-btn-sm ${cur.confirmed ? 'fa-btn-secondary' : 'fa-btn-primary'}`,
                        disabled: busy,
                        onClick: () => handleConfirmChunk(cur.id, !cur.confirmed),
                      },
                      cur.confirmed ? '已确认（撤回）' : '确认本节'
                    ),
                    h(
                      'button',
                      {
                        className: 'fa-btn fa-btn-secondary fa-btn-sm',
                        disabled: busy,
                        onClick: () => (editingChunk ? setEditingChunk(false) : startEditChunk(cur)),
                      },
                      editingChunk ? '取消编辑' : '编辑'
                    ),
                    h(
                      'button',
                      {
                        className: 'fa-btn fa-btn-secondary fa-btn-sm',
                        disabled: busy,
                        onClick: () => handleRefineChunk(cur.id),
                      },
                      cur.refined ? '重新 AI 脱敏' : 'AI 深度脱敏'
                    )
                  )
                ),
                h(
                  'div',
                  { className: 'fa-subsec-pills' },
                  visibleChunks.map((c) =>
                    h(
                      'button',
                      {
                        key: c.id,
                        className: `fa-subsec-pill ${cur.sub_key === c.sub_key ? 'active' : ''}`,
                        onClick: () => { setSubKey(c.sub_key); setEditingChunk(false); },
                      },
                      c.title,
                      c.confirmed ? ' ✓' : ''
                    )
                  )
                ),
                (cur.quarantined_notes && cur.quarantined_notes.length > 0)
                  ? h(
                      'div',
                      { className: 'fa-strip partial' },
                      h('div', null, h('strong', null, `已自动隔离 ${cur.quarantined_notes.length} 处待核数据：`), cur.quarantined_notes.map((n) => String(n).replace(/^已隔离\((.*)\)$/, '$1')).join('；'))
                    )
                  : null,
                editingChunk
                  ? h(
                      'div',
                      { className: 'fa-edit-card' },
                      h(
                        'div',
                        { className: 'fa-form-grid' },
                        h('label', { className: 'fa-field fa-field-full' }, h('span', null, '切片标题'), h('input', { className: 'fa-input', value: chunkForm.title, onChange: (e) => setChunkForm({ ...chunkForm, title: e.target.value }) })),
                        h('label', { className: 'fa-field fa-field-full' }, h('span', null, '去实体化脱敏骨架正文'), h('textarea', { className: 'fa-textarea', rows: 8, value: chunkForm.sanitized_text, onChange: (e) => setChunkForm({ ...chunkForm, sanitized_text: e.target.value }) })),
                        h('label', { className: 'fa-field' }, h('span', null, '论证结构（每行一条）'), h('textarea', { className: 'fa-textarea', rows: 4, value: chunkForm.structure, onChange: (e) => setChunkForm({ ...chunkForm, structure: e.target.value }) })),
                        h('label', { className: 'fa-field' }, h('span', null, '专业覆盖维度（每行一条）'), h('textarea', { className: 'fa-textarea', rows: 4, value: chunkForm.dimensions, onChange: (e) => setChunkForm({ ...chunkForm, dimensions: e.target.value }) })),
                        h('label', { className: 'fa-field fa-field-full' }, h('span', null, '常用表格（每行一条）'), h('textarea', { className: 'fa-textarea', rows: 2, value: chunkForm.tables, onChange: (e) => setChunkForm({ ...chunkForm, tables: e.target.value }) }))
                      ),
                      h(
                        'div',
                        { className: 'fa-form-actions' },
                        h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => setEditingChunk(false) }, '取消'),
                        h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: saveEditChunk }, '保存切片')
                      )
                    )
                  : null,
                h(
                  'div',
                  { className: 'fa-diff-grid' },
                  h(
                    'div',
                    { className: 'fa-diff-box' },
                    h('div', { className: 'fa-diff-head' }, h('span', null, '原始片段'), h('span', { className: 'fa-badge fa-badge-repealed' }, '只读源稿')),
                    h('div', { className: 'fa-diff-content' }, cur.raw_excerpt)
                  ),
                  h(
                    'div',
                    { className: 'fa-diff-box' },
                    h(
                      'div',
                      { className: 'fa-diff-head' },
                      h('span', null, '去实体化脱敏骨架'),
                      h(
                        'div',
                        { style: { display: 'inline-flex', gap: '5px' } },
                        cur.diff_flag ? h('span', { className: 'fa-badge fa-badge-partial', title: cur.pending_diff_json || '新版本抽取结果有差异' }, '新版本有差异') : null,
                        h('span', { className: `fa-badge ${cur.confirmed ? 'fa-badge-active' : 'fa-badge-partial'}` }, cur.confirmed ? '已确认' : '待确认'),
                        h('span', { className: 'fa-badge fa-badge-blue' }, cur.refined ? 'AI 深度脱敏' : '规则脱敏')
                      )
                    ),
                    h('div', { className: 'fa-diff-content' }, renderSlotHighlight(cur.sanitized_text, refQuery))
                  )
                ),
                h(
                  'div',
                  { className: 'fa-dim-grid' },
                  h('div', { className: 'fa-dim-card' }, h('span', { className: 'fa-dim-title' }, '论证结构'), h('div', { className: 'fa-dim-tags' }, (cur.structure || []).map((x, idx) => h('span', { key: idx, className: 'fa-dim-tag' }, x)))),
                  h('div', { className: 'fa-dim-card' }, h('span', { className: 'fa-dim-title' }, '专业覆盖维度'), h('div', { className: 'fa-dim-tags' }, (cur.dimensions || []).map((x, idx) => h('span', { key: idx, className: 'fa-dim-tag' }, x)))),
                  (cur.tables && cur.tables.length > 0)
                    ? h('div', { className: 'fa-dim-card' }, h('span', { className: 'fa-dim-title' }, '常用表格'), h('div', { className: 'fa-dim-tags' }, cur.tables.map((x, idx) => h('span', { key: idx, className: 'fa-dim-tag' }, x))))
                    : null
                ),
                (cur.wording_patterns && cur.wording_patterns.length > 0)
                  ? h('div', { className: 'fa-dim-card' }, h('span', { className: 'fa-dim-title' }, '常用表达'), h('div', { className: 'fa-dim-tags' }, cur.wording_patterns.map((x, idx) => h('span', { key: idx, className: 'fa-dim-tag' }, x))))
                  : null
              )
            : h('div', { style: { color: 'var(--fa-text-tertiary)' } }, '本报告暂未提取到参考切片');
        } else if (reportTab === 'benchmarks') {
          const BM_KEY_LABELS = {
            classes: '班级数',
            students: '学生数',
            land_m2: '用地(m²)',
            gfa_m2: '总建面(m²)',
            above_m2: '地上(m²)',
            below_m2: '地下(m²)',
            far: '容积率',
            density: '建筑密度',
            green_rate: '绿地率',
            investment_wan: '总投资(万)',
            unit_cost_yuan_m2: '单方(元/m²)',
            demolition_m2: '拆除(m²)',
            research_m2: '科研用房(m²)',
            power_kw: '用电负荷(kW)',
          };
          const groupsToRender = benchmarkGroups.length > 0
            ? benchmarkGroups
            : (benchmarks.length > 0
                ? [{
                    industry: '全部项目',
                    columns: [
                      { key: 'name', label: '历史项目', type: 'text' },
                      { key: 'region', label: '地域', type: 'text' },
                      { key: 'land_m2', label: '用地(m²)', type: 'number' },
                      { key: 'gfa_m2', label: '总建面(m²)', type: 'number' },
                      { key: 'above_m2', label: '地上(m²)', type: 'number' },
                      { key: 'below_m2', label: '地下(m²)', type: 'number' },
                      { key: 'far', label: '容积率', type: 'number' },
                      { key: 'investment_wan', label: '总投资(万)', type: 'number' },
                      { key: 'unit_cost_yuan_m2', label: '单方(元/m²)', type: 'number' },
                    ],
                    items: benchmarks,
                  }]
                : []);
          const inspectedBm = benchmarks.find((x) => x.id === bmInspectId) || null;

          bodyEl = h(
            React.Fragment,
            null,
            repEditEl,
            repFactKus.length > 0
              ? h(
                  'div',
                  { style: { display: 'flex', flexDirection: 'column', gap: '8px', marginBottom: '16px' } },
                  h(
                    'div',
                    { className: 'fa-sec-head', style: { marginBottom: '2px' } },
                    h('h2', { className: 'fa-sec-title' }, `本报告结构化核心指标（${repFactKus.length}）`),
                    h('button', { type: 'button', className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => setReportTab('ku') }, '查看全部知识单元 →')
                  ),
                  h(
                    'div',
                    { className: 'fa-table-wrap' },
                    h(
                      'table',
                      { className: 'fa-table fa-std-table' },
                      h('thead', null, h('tr', null, h('th', { style: { width: '24%' } }, '指标名称 / 变量 ID'), h('th', { style: { width: '16%' } }, '数值与单位'), h('th', { style: { width: '10%' } }, '角色'), h('th', null, '口径与原文依据'), h('th', { className: 'fa-num-col', style: { width: '126px' } }, '复核'))),
                      h(
                        'tbody',
                        null,
                        repFactKus.map((u) => {
                          const pl = u.payload || {};
                          const ev0 = (Array.isArray(u.evidence) && u.evidence[0]) || {};
                          const [vLbl, vCls] = KU_VERIFY_META[u.verify_status] || KU_VERIFY_META.partial;
                          const rMap = { input: ['输入', 'fa-badge-blue'], derived: ['推演', 'fa-badge-teal'], standard: ['标准', 'fa-badge-active'] };
                          const [rLbl, rCls] = rMap[pl.role] || ['事实', 'fa-badge-neutral'];
                          return h(
                            'tr',
                            { key: u.id },
                            h('td', null,
                              h('div', { style: { fontWeight: 500, fontSize: '12.5px' } }, u.title || pl.var || '—'),
                              h('div', { style: { display: 'flex', gap: '5px', alignItems: 'center', marginTop: '3px', flexWrap: 'wrap' } },
                                pl.var ? h('span', { className: 'fa-ext-mono' }, pl.var) : null,
                                h('span', { className: `fa-badge ${vCls}` }, vLbl)
                              )
                            ),
                            h('td', null, h('span', { className: 'fa-limit-chip' }, pl.value != null ? `${pl.value}${pl.unit ? ` ${pl.unit}` : ''}` : '—')),
                            h('td', null, h('span', { className: `fa-badge ${rCls}` }, rLbl)),
                            h('td', null,
                              pl.basis ? h('div', { style: { fontSize: '12px', fontWeight: 500 } }, pl.basis) : null,
                              ev0.quote ? h('div', { className: 'fa-ku-quote' }, ev0.quote) : null
                            ),
                            h('td', { className: 'fa-num-col' },
                              h('div', { style: { display: 'inline-flex', gap: '4px' } },
                                u.review_status === 'confirmed'
                                  ? h('span', { className: 'fa-badge fa-badge-active' }, '已通过')
                                  : h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: () => handleReviewKu(u.id, 'confirm') }, '通过'),
                                u.review_status === 'rejected'
                                  ? h('span', { className: 'fa-badge fa-badge-repealed' }, '已驳回')
                                  : h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', disabled: busy, onClick: () => handleReviewKu(u.id, 'reject') }, '驳回')
                              )
                            )
                          );
                        })
                      )
                    )
                  )
                )
              : null,
            groupsToRender.length === 0 && repFactKus.length === 0
              ? h('div', { style: { color: 'var(--fa-text-tertiary)' } }, '暂无对标指标')
              : groupsToRender.map((grp) =>
                  h(
                    'div',
                    { key: grp.industry, style: { display: 'flex', flexDirection: 'column', gap: '8px' } },
                    h('div', { className: 'fa-sec-head', style: { marginBottom: '2px' } },
                      h('h2', { className: 'fa-sec-title' }, `${grp.industry}（${(grp.items || []).length}）`)
                    ),
                    h(
                      'div',
                      { className: 'fa-table-wrap fa-bm-scroll' },
                      h(
                        'table',
                        { className: 'fa-table fa-bm-table' },
                        (() => {
                          const cols = grp.columns || [];
                          const metricCols = cols.filter((c) => c.key !== 'name' && c.key !== 'region');
                          const remaining = 100 - 15.5 - 5.5 - 9.5;
                          const metricPct = metricCols.length > 0 ? `${(remaining / metricCols.length).toFixed(2)}%` : '8%';
                          return h(
                            'colgroup',
                            null,
                            cols.map((col) =>
                              h('col', {
                                key: col.key,
                                style: { width: col.key === 'name' ? '15.5%' : (col.key === 'region' ? '5.5%' : metricPct) },
                              })
                            ),
                            h('col', { style: { width: '9.5%' } })
                          );
                        })(),
                        h(
                          'thead',
                          null,
                          h(
                            'tr',
                            null,
                            (grp.columns || []).map((col) =>
                              h('th', { key: col.key, className: col.key === 'name' ? 'fa-bm-sticky' : (col.type === 'number' ? 'fa-num-col' : '') }, col.label)
                            ),
                            h('th', { className: 'fa-num-col' }, '候选与校对')
                          )
                        ),
                        h(
                          'tbody',
                          null,
                          (grp.items || []).map((b) => {
                            const conflicts = b.conflicts || {};
                            const conflictCount = Object.keys(conflicts).length;
                            const hasConflict = Boolean(b.has_conflicts || conflictCount > 0);
                            const isInspecting = bmInspectId === b.id;
                            return h(
                              'tr',
                              { key: b.id },
                              (grp.columns || []).map((col) => {
                                const val = b[col.key];
                                if (col.key === 'name') {
                                  return h(
                                    'td',
                                    { key: col.key, className: 'fa-bm-sticky', style: { fontWeight: 500 } },
                                    h('div', { style: { display: 'flex', flexDirection: 'column', gap: '3px' } },
                                      h('span', null, `${val}${b.project_nature ? `（${stripOuterParens(b.project_nature)}）` : ''}`),
                                      h('div', { style: { display: 'flex', gap: '4px', flexWrap: 'wrap' } },
                                        b.archived
                                          ? h('span', { className: 'fa-badge fa-badge-active' }, '已归档')
                                          : h('span', { className: 'fa-badge fa-badge-neutral' }, '待归档'),
                                        hasConflict
                                          ? h('span', { className: 'fa-badge fa-badge-partial' }, `${conflictCount || 1} 项冲突`)
                                          : null
                                      )
                                    )
                                  );
                                }
                                if (col.type === 'number') {
                                  const cellConflict = conflicts[col.key];
                                  return h(
                                    'td',
                                    {
                                      key: col.key,
                                      className: 'fa-num-col',
                                      style: { color: cellConflict ? 'var(--fa-amber)' : undefined, fontWeight: cellConflict ? 600 : undefined },
                                      title: cellConflict ? '存在多个候选口径，点击右侧「校对」选择主值' : '',
                                    },
                                    col.key === 'far' ? (val ?? '—') : fmtNum(val)
                                  );
                                }
                                return h('td', { key: col.key }, val || '—');
                              }),
                              h(
                                'td',
                                { className: 'fa-num-col' },
                                h(
                                  'button',
                                  {
                                    className: `fa-btn fa-btn-sm fa-bm-act-btn ${isInspecting ? 'fa-btn-primary' : 'fa-btn-secondary'}`,
                                    onClick: () => openBmInspector(b),
                                  },
                                  isInspecting ? '收起校对' : (hasConflict ? '校对冲突' : '编辑指标')
                                )
                              )
                            );
                          })
                        )
                      )
                    )
                  )
                ),
            inspectedBm
              ? h(
                  'div',
                  { className: 'fa-edit-card' },
                  h(
                    'div',
                    { className: 'fa-sec-head', style: { marginBottom: 0 } },
                    h('h3', { className: 'fa-sec-title' }, `${inspectedBm.name} · 候选口径明细与手动选值`),
                    h(
                      'div',
                      { style: { display: 'flex', gap: '6px' } },
                      h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => setBmInspectId('') }, '关闭'),
                      h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: () => saveBmValues(inspectedBm) }, '保存选定主值')
                    )
                  ),
                  h(
                    'div',
                    { className: 'fa-form-grid' },
                    Object.entries(BM_KEY_LABELS).map(([k, lbl]) => {
                      const cands = (inspectedBm.candidates && inspectedBm.candidates[k]) || [];
                      const conf = (inspectedBm.conflicts && inspectedBm.conflicts[k]) || null;
                      return h(
                        'div',
                        { key: k, className: 'fa-field' },
                        h(
                          'div',
                          { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '4px' } },
                          h('span', null, lbl),
                          conf ? h('span', { className: 'fa-badge fa-badge-partial' }, '冲突') : null
                        ),
                        h('input', {
                          className: 'fa-input',
                          value: bmEditValues[k] ?? '',
                          placeholder: '未提取',
                          onChange: (e) => setBmEditValues({ ...bmEditValues, [k]: e.target.value }),
                        }),
                        cands.length > 0
                          ? h(
                              'div',
                              { style: { display: 'flex', flexDirection: 'column', gap: '3px', marginTop: '4px' } },
                              cands.slice(0, 5).map((cd, ci) =>
                                h(
                                  'button',
                                  {
                                    key: ci,
                                    type: 'button',
                                    className: `fa-cand-btn ${String(bmEditValues[k]) === String(cd.value) ? 'active' : ''}`,
                                    title: cd.snippet || '',
                                    onClick: () => setBmEditValues({ ...bmEditValues, [k]: String(cd.value) }),
                                  },
                                  `${fmtNum(cd.value)} · ${cd.location || cd.source_type || '候选'}`
                                )
                              )
                            )
                          : null
                      );
                    })
                  )
                )
              : null
          );
        } else if (reportTab === 'ku') {
          bodyEl = h(
            React.Fragment,
            null,
            repEditEl,
            h(ReportKnowledgeSection, {
              report: r,
              onReviewKu: handleReviewKu,
              onBatchReviewKu: handleBatchReviewKu,
              busy,
            })
          );
        } else {
          bodyEl = h(
            'div',
            { className: 'fa-block-list' },
            repEditEl,
            grays.length === 0
              ? h('div', { style: { color: 'var(--fa-text-tertiary)' } }, '本报告暂未提取到可复用段落')
              : grays.map((b) => {
                  const abolishedRefs = Array.isArray(b.abolished_refs) ? b.abolished_refs : [];
                  const blockerRisks = Array.isArray(b.blocker_risks) ? b.blocker_risks : [];
                  const hasRiskWarning = Boolean(
                    b.has_abolished_warning || b.has_blocker_warning || b.has_risk_warning || abolishedRefs.length > 0 || blockerRisks.length > 0
                  );
                  return editingBlockId === b.id
                    ? h(
                        'div',
                        { key: b.id, className: 'fa-edit-card' },
                        h(
                          'div',
                          { className: 'fa-form-grid' },
                          h('label', { className: 'fa-field fa-field-full' }, h('span', null, '段落标题'), h('input', { className: 'fa-input', value: blockForm.title, onChange: (e) => setBlockForm({ ...blockForm, title: e.target.value }) })),
                          h('label', { className: 'fa-field fa-field-full' }, h('span', null, '模板正文'), h('textarea', { className: 'fa-textarea', rows: 5, value: blockForm.template_text, onChange: (e) => setBlockForm({ ...blockForm, template_text: e.target.value }) })),
                          h('label', { className: 'fa-field fa-field-full' }, h('span', null, '参数槽位（逗号分隔）'), h('input', { className: 'fa-input', value: blockForm.slots, onChange: (e) => setBlockForm({ ...blockForm, slots: e.target.value }) }))
                        ),
                        h(
                          'div',
                          { className: 'fa-form-actions' },
                          h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => setEditingBlockId('') }, '取消'),
                          h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: saveEditBlock }, '保存段落')
                        )
                      )
                    : h(
                        'div',
                        { key: b.id, className: 'fa-block-card' },
                        h(
                          'div',
                          { className: 'fa-block-head' },
                          h('span', null, `${formatChapter(b.canonical_section)} · ${b.title}`),
                          h(
                            'div',
                            { style: { display: 'flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap' } },
                            b.diff_flag ? h('span', { className: 'fa-badge fa-badge-partial', title: b.pending_diff_json || '新版本抽取结果有差异' }, '新版本有差异') : null,
                            hasRiskWarning ? h('span', { className: 'fa-badge fa-badge-repealed' }, '含已废止依据/阻断风险') : null,
                            h('span', { className: `fa-badge ${b.confirmed ? 'fa-badge-active' : 'fa-badge-partial'}` }, b.confirmed ? '已确认' : '待确认'),
                            h(
                              'button',
                              {
                                className: `fa-btn fa-btn-sm ${b.confirmed ? 'fa-btn-secondary' : 'fa-btn-primary'}`,
                                disabled: busy,
                                onClick: () => {
                                  if (!b.confirmed && hasRiskWarning) {
                                    setBlockConfirmModal(b);
                                  } else {
                                    handleConfirmBlock(b.id, !b.confirmed);
                                  }
                                },
                              },
                              b.confirmed ? '撤回确认' : '确认生效'
                            ),
                            h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => startEditBlock(b) }, '编辑')
                          )
                        ),
                        hasRiskWarning
                          ? h(
                              'div',
                              { className: 'fa-strip repealed', style: { margin: '8px 10px 0' } },
                              h('div', { className: 'fa-strip-head' }, '含已废止依据/阻断风险，建议替换后再确认'),
                              abolishedRefs.map((ref, ri) =>
                                h(
                                  'div',
                                  { key: `ar-${ri}` },
                                  h('strong', null, `废止依据：${ref.code || ''}${ref.name ? `（${ref.name}）` : ''}`),
                                  ref.superseded_by ? ` → 建议替代：${ref.superseded_by}` : ''
                                )
                              ),
                              blockerRisks.map((rk, bi) =>
                                h(
                                  'div',
                                  { key: `br-${bi}` },
                                  h('strong', null, `${(rk && rk.kind) || '阻断风险'}：`),
                                  (rk && rk.detail) || (typeof rk === 'string' ? rk : '')
                                )
                              )
                            )
                          : null,
                        h('div', { className: 'fa-block-body' }, renderSlotHighlight(b.template_text))
                      );
                })
          );
        }
      } else if (mode === 'rules' && ruleDetail) {
        const ru = ruleDetail;
        const [rLbl, rCls] = RULE_STATUS_META[ru.expert_status] || RULE_STATUS_META.pending;
        const rtLbl = RULE_TYPE_LABELS[ru.rule_type] || ru.rule_type || '计算公式';
        const srcReport = reports.find((x) => x.id === ru.source_report_id);
        const inputsArr = parseListField(ru.inputs, ru.inputs_json);
        const extractedParams = parseObjField(ru.extracted_params, ru.extracted_params_json);
        const extractedEntries = Object.entries(extractedParams);

        headerEl = h(
          'div',
          { className: 'fa-detail-header' },
          h(
            'div',
            { className: 'fa-title-group' },
            h('h1', { className: 'fa-detail-title' }, ru.name),
            h(
              'div',
              { className: 'fa-subrow' },
              h('span', { className: 'fa-rule-code' }, ru.rule_code),
              ru.diff_flag ? h('span', { className: 'fa-badge fa-badge-partial', title: ru.pending_diff_json || '新版本抽取结果有差异' }, '新版本有差异') : null,
              h('span', { className: `fa-badge ${rCls}` }, rLbl),
              h('span', { className: 'fa-badge fa-badge-blue' }, `${ru.chapter || '第3章'} · ${ru.discipline || '综合'}`),
              h('span', { className: 'fa-badge fa-badge-neutral' }, rtLbl),
              (srcReport || ru.source_report_id)
                ? h('span', { className: 'fa-badge fa-badge-neutral', title: ru.source_report_id || '' }, `来源报告：${srcReport ? srcReport.name : ru.source_report_id}`)
                : null,
              ru.source_location ? h('span', null, `出处：${ru.source_location}`) : null
            )
          ),
          h(
            'div',
            { className: 'fa-actions' },
            h(
              'button',
              {
                className: 'fa-btn fa-btn-secondary',
                disabled: busy,
                onClick: () => (editingRule ? setEditingRule(false) : startEditRule()),
              },
              editingRule ? '取消编辑' : '编辑公式/条件'
            ),
            ru.expert_status === 'approved'
              ? h(
                  'button',
                  {
                    className: 'fa-btn fa-btn-secondary',
                    disabled: busy,
                    onClick: () => handleReviewRule(ru, 'withdraw'),
                  },
                  '撤回核对'
                )
              : h(
                  React.Fragment,
                  null,
                  h(
                    'button',
                    {
                      className: 'fa-btn fa-btn-danger',
                      disabled: busy,
                      onClick: () => handleReviewRule(ru, 'reject'),
                    },
                    '驳回'
                  ),
                  h(
                    'button',
                    {
                      className: 'fa-btn fa-btn-primary',
                      disabled: busy,
                      onClick: () => handleReviewRule(ru, 'approve'),
                    },
                    '核对通过'
                  )
                )
          )
        );

        const editRuleEl = editingRule
          ? h(
              'div',
              { className: 'fa-edit-card' },
              h(
                'div',
                { className: 'fa-form-grid' },
                h('label', { className: 'fa-field fa-field-full' }, h('span', null, '公式 / 判断表达式'), h('textarea', { className: 'fa-textarea', rows: 2, value: ruleForm.formula_expr, onChange: (e) => setRuleForm({ ...ruleForm, formula_expr: e.target.value }) })),
                h('label', { className: 'fa-field fa-field-full' }, h('span', null, '适用条件'), h('textarea', { className: 'fa-textarea', rows: 2, value: ruleForm.condition_expr, onChange: (e) => setRuleForm({ ...ruleForm, condition_expr: e.target.value }) })),
                h('label', { className: 'fa-field' }, h('span', null, '输入参数（逗号分隔）'), h('input', { className: 'fa-input', value: ruleForm.inputs, onChange: (e) => setRuleForm({ ...ruleForm, inputs: e.target.value }) })),
                h('label', { className: 'fa-field fa-field-full' }, h('span', null, '标准依据条款'), h('input', { className: 'fa-input', value: ruleForm.basis_clause, onChange: (e) => setRuleForm({ ...ruleForm, basis_clause: e.target.value }) }))
              ),
              h(
                'div',
                { className: 'fa-form-actions' },
                h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', onClick: () => setEditingRule(false) }, '取消'),
                h('button', { className: 'fa-btn fa-btn-primary fa-btn-sm', disabled: busy, onClick: saveEditRule }, '保存规则')
              )
            )
          : null;

        bodyEl = h(
          React.Fragment,
          null,
          editRuleEl,
          h(
            'div',
            { className: 'fa-edit-card', style: { marginBottom: 0, gap: '8px' } },
            h(
              'div',
              { className: 'fa-form-grid', style: { gridTemplateColumns: '180px minmax(0, 1fr)' } },
              h('label', { className: 'fa-field' }, h('span', null, '核对专家'), h('input', { className: 'fa-input', value: ruleReviewer, onChange: (e) => setRuleReviewer(e.target.value) })),
              h('label', { className: 'fa-field' }, h('span', null, '核对意见（驳回或通过时附带记录）'), h('input', { className: 'fa-input', placeholder: '输入适用范围或修订意见...', value: ruleComment, onChange: (e) => setRuleComment(e.target.value) }))
            ),
            ru.reviewed_at
              ? h('div', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, `最近核对：${ru.reviewer || '专家'} · ${formatBeijingTime(ru.reviewed_at)}${ru.review_comment ? ` · ${ru.review_comment}` : ''}`)
              : null
          ),
          h(
            'div',
            { className: 'fa-rule-card' },
            h('div', { className: 'fa-rule-label' }, '公式 / 判断'),
            h('div', { className: 'fa-mono-box' }, ru.formula_expr || '—')
          ),
          extractedEntries.length > 0
            ? h(
                'div',
                { className: 'fa-rule-card' },
                h('div', { className: 'fa-rule-label' }, '本报告抽取到的参数'),
                h(
                  'div',
                  { className: 'fa-kv-grid' },
                  extractedEntries.map(([pk, pv]) => {
                    const valStr = pv === null || pv === undefined || String(pv).trim() === '' ? '待提取' : String(pv);
                    const isMissing = valStr === '待提取';
                    return h(
                      'div',
                      { key: pk, className: `fa-kv-chip ${isMissing ? 'pending' : ''}` },
                      h('span', { className: 'fa-kv-k' }, pk),
                      h('span', { className: 'fa-kv-v' }, valStr)
                    );
                  })
                )
              )
            : null,
          h(
            'div',
            { className: 'fa-rule-card' },
            h('div', { className: 'fa-rule-label' }, '输入参数'),
            inputsArr.length > 0
              ? h('div', { className: 'fa-dim-tags' }, inputsArr.map((inp, idx) => h('span', { key: idx, className: 'fa-dim-tag' }, inp)))
              : h('div', { style: { color: 'var(--fa-text-tertiary)' } }, '无显式参数列表')
          ),
          h(
            'div',
            { className: 'fa-rule-card' },
            h('div', { className: 'fa-rule-label' }, '适用条件'),
            h('div', null, ru.condition_expr || '—')
          ),
          h(
            'div',
            { className: 'fa-rule-card' },
            h('div', { className: 'fa-rule-label' }, '标准依据条款'),
            h('div', null, ru.basis_clause || '—'),
            ru.basis_standard_id
              ? h('div', { style: { fontSize: '11.5px', color: 'var(--fa-text-tertiary)' } }, `关联标准库 ID：${ru.basis_standard_id}`)
              : null
          ),
          h(
            'div',
            { className: 'fa-rule-card' },
            h('div', { className: 'fa-rule-label' }, '原稿定位与摘录'),
            h('div', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, `${(ru.source_doc_name || (srcReport ? srcReport.name : '')) ? `${ru.source_doc_name || srcReport.name} · ` : ''}${ru.source_location || '—'}`),
            ru.source_excerpt
              ? h('div', { className: 'fa-diff-content', style: { maxHeight: '180px', padding: '8px 10px', background: 'var(--fa-bg-sidebar)', borderRadius: '7px' } }, ru.source_excerpt)
              : null
          )
        );
      }

      const filters = [
        ['all', '全部'],
        ['active', '现行'],
        ['partial', '部分'],
        ['repealed', '废止'],
        ['unlinked', '待关联'],
        ['review_queue', stdReviewQueue.total > 0 ? `需复核队列 (${stdReviewQueue.total})` : '需复核队列'],
      ];

      const ruleChapters = ['all', ...Array.from(new Set(['第3章', '第5章', ...rules.map((x) => x.chapter).filter(Boolean)]))];

      const toolbarEl = h(
        'div',
        { className: 'fa-left-top fa-page-toolbar' },
        h(
          'div',
          { className: 'fa-toolbar-line' },
          h(
            'div',
            { className: 'fa-search-wrap' },
            h(SearchIcon),
            h('input', {
              className: 'fa-search-input',
              value: search,
              placeholder: mode === 'standards' ? '搜索标准名称、文号...' : mode === 'reports' ? '搜索历史报告名称...' : '搜索规则名称、编号...',
              onChange: (e) => setSearch(e.target.value),
            })
          ),
          mode === 'standards'
            ? h(
                'div',
                { className: 'fa-filter-row' },
                filters.map(([k, lbl]) =>
                  h('button', { key: k, className: `fa-filter-pill ${stdFilter === k ? 'active' : ''}`, onClick: () => setStdFilter(k) }, lbl)
                )
              )
            : mode === 'rules'
              ? h(
                  'div',
                  { className: 'fa-filter-row' },
                  [
                    ['all', '全部'],
                    ['pending', '待核对'],
                    ['approved', '已核对'],
                    ['rejected', '已驳回'],
                  ].map(([k, lbl]) =>
                    h('button', { key: k, className: `fa-filter-pill ${ruleStatusFilter === k ? 'active' : ''}`, onClick: () => setRuleStatusFilter(k) }, lbl)
                  )
                )
              : null
        ),
        mode === 'rules'
          ? h(
              'div',
              { className: 'fa-filter-row' },
              [
                ['all', '全部来源'],
                ['standard', '标准规范'],
                ['report', '历史报告'],
              ].map(([k, lbl]) =>
                h('button', {
                  key: k,
                  className: `fa-filter-pill ${ruleSourceKind === k ? 'active' : ''}`,
                  onClick: () => { setRuleSourceKind(k); setRuleReportFilter('all'); },
                }, lbl)
              ),
              h(
                'select',
                {
                  className: 'fa-mini-select',
                  style: { width: '240px' },
                  value: ruleReportFilter,
                  onChange: (e) => setRuleReportFilter(e.target.value),
                },
                h('option', { value: 'all' }, '全部来源文档'),
                ruleSourceKind !== 'standard'
                  ? reports.map((rp) => h('option', { key: rp.id, value: rp.id }, `[报告] ${rp.name}`))
                  : null,
                ruleSourceKind !== 'report'
                  ? standards.map((st) => h('option', { key: `std:${st.id}`, value: `std:${st.id}` }, `[标准] ${st.name}`))
                  : null
              ),
              ruleChapters.map((ch) =>
                h('button', { key: ch, className: `fa-filter-pill ${ruleChapFilter === ch ? 'active' : ''}`, onClick: () => setRuleChapFilter(ch) }, ch === 'all' ? '全部章节' : ch)
              )
            )
          : null
      );

      return h(
        'div',
        { className: 'fa-root' },
        navEl,
        h(
          'section',
          { className: 'fa-right' },
          mode === 'deduct'
            ? (!canPerm('module.deduct') && me.loaded
                ? h('div', { className: 'fa-empty-state' }, h(LockIcon, { size: 24 }), h('div', { className: 'fa-empty-title' }, '无立项推演（module.deduct）权限'))
                : h(DeductWorkbenchView, {
                    rpc,
                    showToast,
                    busy,
                    setBusy,
                    reports,
                    activeProjectId,
                    setActiveProjectId,
                    onEnterWriting: (pid) => {
                      if (pid) setActiveProjectId(pid);
                      switchMode('writing');
                    },
                  }))
            : mode === 'writing'
            ? (!canPerm('module.write') && me.loaded
                ? h('div', { className: 'fa-empty-state' }, h(LockIcon, { size: 24 }), h('div', { className: 'fa-empty-title' }, '无报告写作（module.write）权限'))
                : h(WritingWorkbenchView, {
                    rpc,
                    showToast,
                    busy,
                    setBusy,
                    activeProjectId,
                    setActiveProjectId,
                  }))
            : (mode === 'extractors' || mode === 'models')
            ? (!(me.user && me.user.isAdmin)
                ? h('div', { className: 'fa-empty-state' }, h(LockIcon, { size: 24 }), h('div', { className: 'fa-empty-title' }, '仅管理员可访问'))
                : mode === 'models'
                  ? h(ModelsAdminView, {
                      models,
                      onReload: loadModels,
                      rpc,
                      showToast,
                      busy,
                      setBusy,
                    })
                  : h(ExtractorsAdminView, {
                      extractors,
                      models,
                      me,
                      rpc,
                      showToast,
                      busy,
                      setBusy,
                      onReloadExtractors: loadExtractors,
                      initialExtId,
                      onClearInitialExt: () => setInitialExtId(''),
                    }))
            : view === 'list'
            ? h(
                React.Fragment,
                null,
                h(
                  'div',
                  { className: 'fa-page-head' },
                  renderBreadcrumb(),
                  h(
                    'div',
                    { className: 'fa-actions' },
                    mode !== 'rules' && canUploadHere
                      ? h('button', {
                          className: 'fa-btn fa-btn-secondary',
                          onClick: () => setFolderModal({ open: true, name: '' }),
                        }, '＋ 新建文件夹')
                      : null,
                    mode !== 'rules' && canUploadHere
                      ? h('button', {
                          className: 'fa-btn fa-btn-primary',
                          onClick: () => { setBatchJob(null); setImportOpen(true); },
                        }, h(UploadIcon), mode === 'standards' ? '上传标准' : '上传报告')
                      : null,
                    mode === 'rules' && canPerm('rules.edit')
                      ? h('button', {
                          className: 'fa-btn fa-btn-secondary',
                          disabled: busy || reports.length === 0,
                          onClick: () => {
                            if (reports.length === 0) return;
                            const targetRep = ruleReportFilter !== 'all'
                              ? reports.find((x) => x.id === ruleReportFilter)
                              : (reports.length === 1 ? reports[0] : null);
                            if (targetRep) handleExtractRulesFromReport(targetRep.id);
                            else { setExtractTargetId((ruleDetail && ruleDetail.source_report_id) || reports[0].id); setExtractModalOpen(true); }
                          },
                        }, '重新抽取规则')
                      : null
                  )
                ),
                toolbarEl,
                renderWorkspaceMain()
              )
            : h(
                'div',
                { className: 'fa-crumb' },
                h('button', { className: 'fa-crumb-back', onClick: () => setView('list') }, '‹ 返回目录'),
                h('span', { className: 'fa-crumb-path' }, h('span', { className: 'fa-crumb-link', onClick: () => setView('list') }, MODE_LABEL), h('span', { className: 'fa-crumb-sep' }, '/'), h('span', { className: 'fa-crumb-cur', title: currentName }, currentName)),
                currentList.length > 1 && curIdx >= 0
                  ? h('div', { className: 'fa-crumb-nav' },
                      h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', disabled: curIdx <= 0, onClick: () => stepDetail(-1) }, '上一条'),
                      h('span', { className: 'fa-crumb-idx' }, `${curIdx + 1} / ${currentList.length}`),
                      h('button', { className: 'fa-btn fa-btn-secondary fa-btn-sm', disabled: curIdx >= currentList.length - 1, onClick: () => stepDetail(1) }, '下一条'))
                  : null
              ),
          (mode !== 'extractors' && mode !== 'models' && view === 'detail') ? headerEl : null,
          (mode !== 'extractors' && mode !== 'models' && view === 'detail') ? tabsEl : null,
          (mode !== 'extractors' && mode !== 'models' && view === 'detail') ? h(
            'div',
            { className: 'fa-body-wrap' },
            h(
              'div',
              { className: 'fa-detail-scroll' },
              bodyEl || h(
                'div',
                { className: 'fa-empty-state' },
                h('div', { className: 'fa-empty-title' }, mode === 'standards' ? '暂未导入标准规范' : mode === 'reports' ? '暂未导入历史报告' : '暂无推导规则'),
                mode !== 'rules'
                  ? h(
                      'button',
                      { className: 'fa-btn fa-btn-primary', onClick: () => { setBatchJob(null); setImportOpen(true); } },
                      h(UploadIcon),
                      mode === 'standards' ? '批量导入标准规范' : '导入历史可研报告'
                    )
                  : (reports.length > 0
                      ? h('button', {
                          className: 'fa-btn fa-btn-primary',
                          disabled: busy,
                          onClick: () => {
                            if (ruleReportFilter !== 'all') {
                              handleExtractRulesFromReport(ruleReportFilter);
                            } else if (reports.length === 1) {
                              handleExtractRulesFromReport(reports[0].id);
                            } else {
                              setExtractTargetId(reports[0].id);
                              setExtractModalOpen(true);
                            }
                          },
                        }, '从历史报告抽取推导规则')
                      : null)
              )
            )
          ) : null
        ),

        h(PdfPreviewDrawer, {
          preview,
          onClose: () => setPreview((p) => ({ ...p, open: false })),
          onPageChange: (nextPg) => setPreview((p) => ({ ...p, page: nextPg, iframeKey: p.iframeKey + 1 })),
          onToggleTextMode: handleTogglePreviewText,
          canConfirm: canPerm('standards.confirm'),
          busy,
          onConfirmParam: async (paramObj) => {
            if (!paramObj || !paramObj.id) return;
            await handleConfirmParam(paramObj.id, true);
            setPreview((p) => (p.param && p.param.id === paramObj.id ? { ...p, param: { ...p.param, confirmed: true } } : p));
          },
        }),

        h(ReassignExtractorModal, {
          info: reassignModal,
          extractors,
          busy,
          onClose: () => setReassignModal(null),
          onConfirm: async (nextExtId) => {
            const info = reassignModal;
            if (!info) return;
            setBusy(true);
            try {
              await rpc('extractors.reassignDoc', {
                kind: info.kind,
                doc_id: info.docId,
                extractor_id: nextExtId,
                run_ai: true,
              });
              setReassignModal(null);
              if (info.kind === 'standard') {
                const d = await rpc('standards.detail', { id: info.docId });
                setStdDetail(d);
                await loadStandards(search, stdFilter, true, stdRoleFilter, stdStageFilter, stdDiscFilter, stdConfirmFilter);
              } else {
                await refreshReportDetail(info.docId);
                await loadReports(search, true);
              }
              showToast('已切换抽取器并重新加入抽取队列');
            } catch (e) {
              showToast('切换抽取器失败：' + e.message);
            } finally {
              setBusy(false);
            }
          },
        }),

        // New Folder Modal
        folderModal.open
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setFolderModal({ open: false, name: '' }); } },
              h(
                'div',
                { className: 'fa-modal-card', style: { width: '400px' } },
                h('div', { className: 'fa-modal-head' }, h('span', null, '新建文件夹'), h('button', { className: 'fa-icon-close', onClick: () => setFolderModal({ open: false, name: '' }) }, h(CloseIcon))),
                h(
                  'div',
                  { className: 'fa-modal-body' },
                  h('div', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, `上级目录：${uploadTargetLabel}`),
                  h('input', {
                    className: 'fa-input',
                    placeholder: '输入文件夹名称，如：地方标准 / 2025年样稿',
                    value: folderModal.name,
                    onChange: (e) => setFolderModal({ ...folderModal, name: e.target.value }),
                    onKeyDown: (e) => { if (e.key === 'Enter') handleCreateFolder(); },
                  })
                ),
                h(
                  'div',
                  { className: 'fa-modal-foot' },
                  h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setFolderModal({ open: false, name: '' }) }, '取消'),
                  h('button', { className: 'fa-btn fa-btn-primary', disabled: busy, onClick: handleCreateFolder }, '创建')
                )
              )
            )
          : null,

        // Move Standard / Report Modal
        moveModal
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setMoveModal(null); } },
              h(
                'div',
                { className: 'fa-modal-card', style: { width: '440px' } },
                h('div', { className: 'fa-modal-head' }, h('span', null, `移动文档 · ${moveModal.name}`), h('button', { className: 'fa-icon-close', onClick: () => setMoveModal(null) }, h(CloseIcon))),
                h(
                  'div',
                  { className: 'fa-modal-body' },
                  moveModal.kind === 'standard'
                    ? h(
                        'label',
                        { className: 'fa-field' },
                        h('span', null, '目标目录'),
                        h(
                          'select',
                          { className: 'fa-input', value: moveModal.folderPath, onChange: (e) => setMoveModal({ ...moveModal, folderPath: e.target.value }) },
                          stdFolders.map((f) => h('option', { key: f.id, value: f.folder_path }, f.folder_path))
                        )
                      )
                    : h(
                        React.Fragment,
                        null,
                        h(
                          'label',
                          { className: 'fa-field' },
                          h('span', null, '目标空间'),
                          h(
                            'select',
                            {
                              className: 'fa-input',
                              value: moveModal.spaceType,
                              onChange: (e) => {
                                const st = e.target.value;
                                const defId = st === 'department' ? ((me.departments[0] && me.departments[0].id) || '') : st === 'project' ? ((me.projects[0] && me.projects[0].id) || '') : '';
                                setMoveModal({ ...moveModal, spaceType: st, spaceId: defId, folderPath: '' });
                              },
                            },
                            h('option', { value: 'personal' }, '个人空间'),
                            h('option', { value: 'department' }, '部门空间'),
                            h('option', { value: 'project' }, '项目空间')
                          )
                        ),
                        moveModal.spaceType === 'department'
                          ? h('label', { className: 'fa-field' }, h('span', null, '目标部门'), h('select', { className: 'fa-input', value: moveModal.spaceId, onChange: (e) => setMoveModal({ ...moveModal, spaceId: e.target.value }) }, (me.departments || []).map((d) => h('option', { key: d.id, value: d.id }, d.name))))
                          : moveModal.spaceType === 'project'
                            ? h('label', { className: 'fa-field' }, h('span', null, '目标项目空间'), h('select', { className: 'fa-input', value: moveModal.spaceId, onChange: (e) => setMoveModal({ ...moveModal, spaceId: e.target.value }) }, (me.projects || []).map((p) => h('option', { key: p.id, value: p.id }, p.name))))
                            : null,
                        h('label', { className: 'fa-field' }, h('span', null, '目标子文件夹（留空表示根目录）'), h('input', { className: 'fa-input', placeholder: '可选，如：2025年样稿', value: moveModal.folderPath, onChange: (e) => setMoveModal({ ...moveModal, folderPath: e.target.value }) }))
                      )
                ),
                h(
                  'div',
                  { className: 'fa-modal-foot' },
                  h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setMoveModal(null) }, '取消'),
                  h('button', { className: 'fa-btn fa-btn-primary', disabled: busy, onClick: handleMoveSubmit }, '确认移动')
                )
              )
            )
          : null,

        // Batch & Folder Import Modal
        importOpen
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget && !(batchJob && batchJob.running)) setImportOpen(false); } },
              h(
                'div',
                { className: 'fa-modal-card' },
                h(
                  'div',
                  { className: 'fa-modal-head' },
                  h('span', null, mode === 'standards' ? `上传标准 · ${uploadTargetLabel}` : `上传报告 · ${uploadTargetLabel}`),
                  h('button', { className: 'fa-icon-close', disabled: !!(batchJob && batchJob.running), onClick: () => setImportOpen(false) }, h(CloseIcon))
                ),
                h(
                  'div',
                  { className: 'fa-modal-body' },
                  h('input', {
                    ref: fileInputRef,
                    type: 'file',
                    multiple: true,
                    style: { display: 'none' },
                    accept: mode === 'standards' ? '.pdf,.ofd,.doc,.docx,.xlsx' : '.docx',
                    onChange: (e) => handleFilesUpload(e.target.files),
                  }),
                  h('input', {
                    ref: folderInputRef,
                    type: 'file',
                    multiple: true,
                    webkitdirectory: '',
                    directory: '',
                    style: { display: 'none' },
                    onChange: (e) => handleFilesUpload(e.target.files),
                  }),
                  h(
                    'div',
                    {
                      className: `fa-drop-area ${dragOver ? 'drag-over' : ''}`,
                      onClick: () => !busy && fileInputRef.current && fileInputRef.current.click(),
                      onDragOver: (e) => { e.preventDefault(); setDragOver(true); },
                      onDragLeave: () => setDragOver(false),
                      onDrop: (e) => {
                        e.preventDefault();
                        setDragOver(false);
                        if (!busy) handleFilesUpload(e.dataTransfer && e.dataTransfer.files);
                      },
                    },
                    h(UploadIcon),
                    h('div', { className: 'fa-drop-main' }, '拖拽文件到此处，或点击下方选择文件 / 文件夹'),
                    h('div', { className: 'fa-drop-sub' }, mode === 'standards' ? '支持直接批量上传 .pdf / .ofd / .doc / .docx（可选附带 .xlsx 台账；严禁在此上传可研报告）' : '支持批量上传 .docx（兼容 100MB+ 历史可研报告）')
                  ),
                  batchJob
                    ? h(
                        'div',
                        { className: 'fa-job-panel' },
                        h(
                          'div',
                          { className: 'fa-job-summary' },
                          h('span', null, batchJob.running ? `正在处理 (${batchJob.done}/${batchJob.total})...` : `处理结束 (${batchJob.done}/${batchJob.total})`),
                          h('span', { className: 'fa-tab-num' }, `${Math.round(((batchJob.done || 0) / Math.max(batchJob.total || 1, 1)) * 100)}%`)
                        ),
                        h(
                          'div',
                          { className: 'fa-job-list' },
                          (batchJob.files || []).map((f, idx) => {
                            const [stLbl, stCls] = JOB_STATUS_META[f.status] || JOB_STATUS_META.queued;
                            return h(
                              'div',
                              { key: idx, className: 'fa-job-row' },
                              h('div', { className: 'fa-job-row-top' },
                                h('span', { className: 'fa-job-fname', title: f.rel_path || f.file_name }, f.file_name),
                                h('div', { style: { display: 'flex', gap: '4px', alignItems: 'center' } },
                                  f.ocr_used ? h('span', { className: 'fa-badge fa-badge-blue' }, 'OCR') : null,
                                  h('span', { className: `fa-badge ${stCls}` }, stLbl)
                                )
                              ),
                              h('div', { className: 'fa-job-stage' }, f.error || f.stage_label || ''),
                              h('div', { className: 'fa-progress-track' }, h('div', { className: 'fa-progress-bar', style: { width: `${f.progress || 0}%` } }))
                            );
                          })
                        )
                      )
                    : null
                ),
                h(
                  'div',
                  { className: 'fa-modal-foot' },
                  h('button', { className: 'fa-btn fa-btn-secondary', disabled: !!(batchJob && batchJob.running), onClick: () => setImportOpen(false) }, batchJob && !batchJob.running ? '完成' : '取消'),
                  h('button', { className: 'fa-btn fa-btn-secondary', disabled: busy, onClick: () => folderInputRef.current && folderInputRef.current.click() }, '选择文件夹'),
                  h('button', { className: 'fa-btn fa-btn-primary', disabled: busy, onClick: () => fileInputRef.current && fileInputRef.current.click() }, '选择文件')
                )
              )
            )
          : null,

        // Reusable block risk confirmation modal
        blockConfirmModal
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setBlockConfirmModal(null); } },
              h(
                'div',
                { className: 'fa-modal-card' },
                h(
                  'div',
                  { className: 'fa-modal-head' },
                  h('span', null, '确认生效风险提示'),
                  h('button', { className: 'fa-icon-close', onClick: () => setBlockConfirmModal(null) }, h(CloseIcon))
                ),
                h(
                  'div',
                  { className: 'fa-modal-body' },
                  h(
                    'div',
                    { className: 'fa-strip repealed' },
                    h('div', { className: 'fa-strip-head' }, '含已废止依据/阻断风险，建议替换后再确认'),
                    (Array.isArray(blockConfirmModal.abolished_refs) ? blockConfirmModal.abolished_refs : []).map((ref, ri) =>
                      h(
                        'div',
                        { key: `m-ar-${ri}` },
                        h('strong', null, `废止依据：${ref.code || ''}${ref.name ? `（${ref.name}）` : ''}`),
                        ref.superseded_by ? ` → 建议替代：${ref.superseded_by}` : ''
                      )
                    ),
                    (Array.isArray(blockConfirmModal.blocker_risks) ? blockConfirmModal.blocker_risks : []).map((rk, bi) =>
                      h(
                        'div',
                        { key: `m-br-${bi}` },
                        h('strong', null, `${(rk && rk.kind) || '阻断风险'}：`),
                        (rk && rk.detail) || (typeof rk === 'string' ? rk : '')
                      )
                    )
                  ),
                  h('div', { style: { fontSize: '13px', color: 'var(--fa-text-primary)' } }, `段落「${blockConfirmModal.title || ''}」存在上述风险，确认仍要生效吗？`)
                ),
                h(
                  'div',
                  { className: 'fa-modal-foot' },
                  h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setBlockConfirmModal(null) }, '取消'),
                  h(
                    'button',
                    {
                      className: 'fa-btn fa-btn-primary',
                      disabled: busy,
                      onClick: async () => {
                        const target = blockConfirmModal;
                        setBlockConfirmModal(null);
                        await handleConfirmBlock(target.id, true);
                      },
                    },
                    '确认仍要生效'
                  )
                )
              )
            )
          : null,

        // Extract rules target report picker modal
        extractModalOpen
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setExtractModalOpen(false); } },
              h(
                'div',
                { className: 'fa-modal-card' },
                h(
                  'div',
                  { className: 'fa-modal-head' },
                  h('span', null, '选择抽取推导规则的历史报告'),
                  h('button', { className: 'fa-icon-close', onClick: () => setExtractModalOpen(false) }, h(CloseIcon))
                ),
                h(
                  'div',
                  { className: 'fa-modal-body' },
                  h(
                    'label',
                    { className: 'fa-field' },
                    h('span', null, '目标历史报告'),
                    h(
                      'select',
                      {
                        className: 'fa-input',
                        value: extractTargetId || (reports[0] && reports[0].id) || '',
                        onChange: (e) => setExtractTargetId(e.target.value),
                      },
                      reports.map((rp) => h('option', { key: rp.id, value: rp.id }, rp.name))
                    )
                  )
                ),
                h(
                  'div',
                  { className: 'fa-modal-foot' },
                  h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setExtractModalOpen(false) }, '取消'),
                  h(
                    'button',
                    {
                      className: 'fa-btn fa-btn-primary',
                      disabled: busy || !(extractTargetId || (reports[0] && reports[0].id)),
                      onClick: async () => {
                        const rid = extractTargetId || (reports[0] && reports[0].id);
                        setExtractModalOpen(false);
                        if (rid) await handleExtractRulesFromReport(rid);
                      },
                    },
                    '开始抽取'
                  )
                )
              )
            )
          : null,

        h(PaidBatchConfirmModal, {
          info: paidBatchModal,
          busy,
          onConfirm: async () => {
            const info = paidBatchModal;
            setPaidBatchModal(null);
            if (info) await handleAiQueueAction('confirm', info.docKind, info.docIds);
          },
          onSkip: async () => {
            const info = paidBatchModal;
            setPaidBatchModal(null);
            if (info) await handleAiQueueAction('skip', info.docKind, info.docIds);
          },
        }),

        toast ? h('div', { className: 'fa-toast show' }, toast) : null
      );
    }

    /* __P3_COMPONENTS_START__ */
    // ---- P3 Admin Extensions: Official Mandatory Clauses + LLM Token Usage Summary ----
    function MandatoryOfficialAdminView({ rpc, showToast, busy, setBusy }) {
      const [items, setItems] = useState([]);
      const [q, setQ] = useState('');
      const [loading, setLoading] = useState(true);
      const [modal, setModal] = useState(null);

      const rpcRef = useRef(rpc);
      rpcRef.current = rpc;
      const toastRef = useRef(showToast);
      toastRef.current = showToast;

      const load = useCallback(async (searchText) => {
        setLoading(true);
        try {
          const res = await rpcRef.current('knowledge.mandatoryList', { q: String(searchText !== undefined ? searchText : q).trim() });
          setItems(res.items || []);
        } catch (e) {
          toastRef.current(e.message);
        } finally {
          setLoading(false);
        }
      }, [q]);

      useEffect(() => { load(q); }, [q, load]);

      const handleRebuildFts = async () => {
        setBusy(true);
        try {
          const res = await rpc('knowledge.ftsRebuild', {});
          showToast(`FTS5 索引重建完成：${res.clauses_indexed || 0} 条条款（${res.docs_processed || 0} 份标准）`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleSave = async () => {
        if (!modal || !modal.standard_code.trim() || !modal.clause_no.trim()) {
          showToast('请填写标准编号与条款号');
          return;
        }
        setBusy(true);
        try {
          await rpc('knowledge.mandatorySave', modal);
          setModal(null);
          await load();
          showToast('官方强条已保存并同步至检索权重');
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleDelete = async (row) => {
        if (!window.confirm(`确认删除官方强条「${row.standard_code}#${row.clause_no}」？`)) return;
        setBusy(true);
        try {
          await rpc('knowledge.mandatoryDelete', { id: row.id });
          await load();
          showToast('已删除');
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const statusBadge = (st) => {
        if (st === 'mandatory') return h('span', { className: 'fa-badge fa-badge-repealed' }, '现行强条');
        if (st === 'superseded') return h('span', { className: 'fa-badge fa-badge-partial' }, '已被替代');
        if (st === 'amended') return h('span', { className: 'fa-badge fa-badge-blue' }, '已修订');
        return h('span', { className: 'fa-badge fa-badge-neutral' }, '非强条');
      };

      return h(
        'div',
        { className: 'pw-stack' },
        h(
          'div',
          { className: 'pw-toolbar' },
          h('input', {
            className: 'fa-input',
            style: { width: '260px' },
            placeholder: '搜索标准编号、条号或专业...',
            value: q,
            onChange: (e) => setQ(e.target.value),
          }),
          h(
            'div',
            { className: 'fa-actions' },
            h('button', { className: 'fa-btn fa-btn-secondary', disabled: busy, onClick: handleRebuildFts }, '重建 FTS5 索引'),
            h('button', {
              className: 'fa-btn fa-btn-primary',
              disabled: busy,
              onClick: () => setModal({
                standard_code: 'GB 50099-2011',
                clause_no: '',
                status: 'mandatory',
                superseded_by: '',
                specialty: '建筑',
                industry: '教育设施',
                note: '',
              }),
            }, '＋ 新增官方强条')
          )
        ),
        loading
          ? h('div', { className: 'fa-empty-state' }, '加载官方强条清单...')
          : h(
              'div',
              { className: 'fa-table-card' },
              h(
                'table',
                { className: 'fa-ext-table' },
                h('thead', null, h('tr', null, ['标准编号', '条号', '效力状态', '替代条款', '专业 / 行业', '备注', '操作'].map((t) => h('th', { key: t }, t)))),
                h(
                  'tbody',
                  null,
                  items.map((it) =>
                    h(
                      'tr',
                      { key: it.id },
                      h('td', { style: { fontWeight: 600, fontFamily: 'monospace' } }, it.standard_code),
                      h('td', { style: { fontFamily: 'monospace' } }, it.clause_no),
                      h('td', null, statusBadge(it.status)),
                      h('td', { style: { fontFamily: 'monospace', fontSize: '12px', color: 'var(--fa-text-secondary)' } }, it.superseded_by || '—'),
                      h('td', null, `${it.specialty || '通用'} · ${it.industry || '通用'}`),
                      h('td', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)', maxWidth: '240px' } }, it.note || '—'),
                      h(
                        'td',
                        null,
                        h('div', { className: 'fa-actions' },
                          h('button', { className: 'fa-btn-link', onClick: () => setModal({ ...it }) }, '编辑'),
                          h('button', { className: 'fa-btn-link danger', onClick: () => handleDelete(it) }, '删除')
                        )
                      )
                    )
                  )
                )
              )
            ),
        modal
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setModal(null); } },
              h(
                'div',
                { className: 'fa-modal-card' },
                h('div', { className: 'fa-modal-head' }, h('span', null, modal.id ? '编辑官方强条' : '新增官方强条'), h('button', { className: 'fa-icon-close', onClick: () => setModal(null) }, h(CloseIcon))),
                h(
                  'div',
                  { className: 'fa-modal-body' },
                  h('div', { className: 'pw-grid-2' },
                    h('label', { className: 'fa-field' }, h('span', null, '标准编号'), h('input', { className: 'fa-input', value: modal.standard_code, onChange: (e) => setModal({ ...modal, standard_code: e.target.value }) })),
                    h('label', { className: 'fa-field' }, h('span', null, '条款号'), h('input', { className: 'fa-input', value: modal.clause_no, onChange: (e) => setModal({ ...modal, clause_no: e.target.value }) }))
                  ),
                  h('div', { className: 'pw-grid-2' },
                    h('label', { className: 'fa-field' }, h('span', null, '状态'),
                      h('select', { className: 'fa-input', value: modal.status, onChange: (e) => setModal({ ...modal, status: e.target.value }) },
                        h('option', { value: 'mandatory' }, '现行强条 (mandatory)'),
                        h('option', { value: 'superseded' }, '已被替代 (superseded)'),
                        h('option', { value: 'amended' }, '已修订 (amended)'),
                        h('option', { value: 'not_mandatory' }, '非强条 (not_mandatory)')
                      )
                    ),
                    h('label', { className: 'fa-field' }, h('span', null, '替代条款（如 GB 55037-2022#7.1.2）'), h('input', { className: 'fa-input', value: modal.superseded_by || '', onChange: (e) => setModal({ ...modal, superseded_by: e.target.value }) }))
                  ),
                  h('div', { className: 'pw-grid-2' },
                    h('label', { className: 'fa-field' }, h('span', null, '专业'), h('input', { className: 'fa-input', value: modal.specialty || '', onChange: (e) => setModal({ ...modal, specialty: e.target.value }) })),
                    h('label', { className: 'fa-field' }, h('span', null, '行业'), h('input', { className: 'fa-input', value: modal.industry || '', onChange: (e) => setModal({ ...modal, industry: e.target.value }) }))
                  ),
                  h('label', { className: 'fa-field' }, h('span', null, '说明'), h('input', { className: 'fa-input', value: modal.note || '', onChange: (e) => setModal({ ...modal, note: e.target.value }) }))
                ),
                h('div', { className: 'fa-modal-foot' },
                  h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setModal(null) }, '取消'),
                  h('button', { className: 'fa-btn fa-btn-primary', disabled: busy, onClick: handleSave }, '保存')
                )
              )
            )
          : null
      );
    }

    function ModelUsageCard({ rpc }) {
      const [usage, setUsage] = useState(null);
      const rpcRef = useRef(rpc);
      rpcRef.current = rpc;
      useEffect(() => {
        rpcRef.current('models.usage', {}).then(setUsage).catch(() => {});
      }, []);
      if (!usage) return null;
      const extPct = Math.min(100, Math.round(((usage.external_deepseek_tokens || 0) / 4000000) * 100));
      const proPct = Math.min(100, Math.round(((usage.deepseek_v4_pro_tokens || 0) / 400000) * 100));
      return h(
        'div',
        { className: 'pw-usage-card' },
        h(
          'div',
          { className: 'pw-usage-grid' },
          h('div', { className: 'pw-kpi' },
            h('div', { className: 'pw-kpi-lbl' }, '外部 DeepSeek 累计 Token'),
            h('div', { className: 'pw-kpi-val' }, `${(usage.external_deepseek_tokens || 0).toLocaleString()} / 4,000,000 (${extPct}%)`)
          ),
          h('div', { className: 'pw-kpi' },
            h('div', { className: 'pw-kpi-lbl' }, 'DeepSeek-V4-Pro 高风险配额'),
            h('div', { className: 'pw-kpi-val' }, `${(usage.deepseek_v4_pro_tokens || 0).toLocaleString()} / 400,000 (${proPct}%)`)
          ),
          h('div', { className: 'pw-kpi' },
            h('div', { className: 'pw-kpi-lbl' }, '分模型调用分布'),
            h('div', { className: 'pw-kpi-sub' },
              (usage.by_model || []).length
                ? usage.by_model.map((m) => `${m.model_id}: ${m.calls}次 / ${(m.total_tokens || 0).toLocaleString()} tok`).join(' ｜ ')
                : '暂无外部模型调用记录'
            )
          )
        )
      );
    }


    // ---- P3 Module 2: Deduction Workbench (`DeductWorkbenchView`) ----
    function DeductWorkbenchView({ rpc, showToast, busy, setBusy, reports, activeProjectId, setActiveProjectId, onEnterWriting }) {
      const [projects, setProjects] = useState([]);
      const [detail, setDetail] = useState(null);
      const [subTab, setSubTab] = useState('facts'); // facts | basis | deduce
      const [factsView, setFactsView] = useState('form'); // form | matrix
      const [matrixData, setMatrixData] = useState(null);
      const [editingFacts, setEditingFacts] = useState({});
      const [selectedNodeKey, setSelectedNodeKey] = useState('');
      const [nodeTrace, setNodeTrace] = useState(null);
      const [createModal, setCreateModal] = useState(null);
      const [dataReqModal, setDataReqModal] = useState(false);
      const [ledgerModal, setLedgerModal] = useState(null);
      const [resolveNotes, setResolveNotes] = useState({});
      const intakeInputRef = useRef(null);

      const rpcRef = useRef(rpc);
      rpcRef.current = rpc;
      const toastRef = useRef(showToast);
      toastRef.current = showToast;
      const detailReqSeq = useRef(0);

      const loadProjects = useCallback(async (pickId) => {
        try {
          const res = await rpcRef.current('projects.list', {});
          const list = res.items || [];
          setProjects(list);
          if (pickId) {
            setActiveProjectId(pickId);
            return pickId;
          }
          setActiveProjectId((cur) => cur || (list[0] && list[0].id) || '');
          return (list[0] && list[0].id) || '';
        } catch (e) {
          toastRef.current(e.message);
          return '';
        }
      }, [setActiveProjectId]);

      const loadDetail = useCallback(async (pid) => {
        if (!pid) { setDetail(null); return; }
        const seq = ++detailReqSeq.current;
        try {
          const res = await rpcRef.current('projects.get', { project_id: pid });
          if (seq !== detailReqSeq.current) return;
          setDetail(res);
          const draft = {};
          (res.facts || []).forEach((f) => {
            draft[f.fact_key] = f.value === null || f.value === undefined ? '' : String(f.value);
          });
          setEditingFacts(draft);
        } catch (e) {
          if (seq === detailReqSeq.current) toastRef.current(e.message);
        }
      }, []);

      const loadMatrix = useCallback(async (pid) => {
        if (!pid) return;
        try {
          const res = await rpcRef.current('projects.factsMatrix', { project_id: pid });
          setMatrixData(res);
        } catch (e) {
          toastRef.current(e.message);
        }
      }, []);

      useEffect(() => {
        loadProjects();
      }, []); // eslint-disable-line

      useEffect(() => {
        if (activeProjectId) {
          loadDetail(activeProjectId);
          setNodeTrace(null);
          setSelectedNodeKey('');
        }
      }, [activeProjectId, loadDetail]);

      useEffect(() => {
        if (activeProjectId && subTab === 'facts' && factsView === 'matrix') {
          loadMatrix(activeProjectId);
        }
      }, [activeProjectId, subTab, factsView, loadMatrix]);

      const handleCreateProject = async () => {
        if (!createModal || !createModal.name.trim()) { showToast('请输入项目名称'); return; }
        setBusy(true);
        try {
          const res = await rpc('projects.create', {
            name: createModal.name.trim(),
            region: createModal.region || '北京',
            industry: createModal.industry || '教育设施',
            sub_industry: createModal.sub_industry || '完全中学',
            build_type: createModal.build_type || '新建',
            pack_id: createModal.pack_id || 'pack-edu',
            mode: createModal.mode || 'new',
            replay_report_id: createModal.mode === 'replay' ? (createModal.replay_report_id || '') : '',
          });
          const newId = res.project && res.project.id;
          setCreateModal(null);
          await loadProjects(newId);
          if (newId) await loadDetail(newId);
          showToast(createModal.mode === 'replay' ? '已创建历史报告回放验真项目' : '已创建推演项目');
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleSaveFact = async (f, overrideVal) => {
        if (!activeProjectId) return;
        const raw = overrideVal !== undefined ? overrideVal : editingFacts[f.fact_key];
        let parsed = raw;
        if (raw === '' || raw === null || raw === undefined) {
          parsed = null;
        } else if (f.value_kind === 'number') {
          const n = Number(raw);
          if (!Number.isFinite(n)) { showToast(`${f.label} 需填写有效数值`); return; }
          parsed = n;
        }
        setBusy(true);
        try {
          await rpc('projects.factsUpsert', {
            project_id: activeProjectId,
            facts: [{ fact_key: f.fact_key, value: parsed, status: parsed === null ? 'MISSING' : 'USER_OVERRIDE' }],
            reason: `工作台更新 ${f.label}`,
          });
          await loadDetail(activeProjectId);
          if (factsView === 'matrix') await loadMatrix(activeProjectId);
          showToast(`已保存并重算：${f.label}`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleToggleLock = async (f) => {
        setBusy(true);
        try {
          await rpc('projects.factsToggleLock', {
            project_id: activeProjectId,
            fact_key: f.fact_key,
            locked: f.owner !== 'human',
          });
          await loadDetail(activeProjectId);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleFreezeAll = async () => {
        setBusy(true);
        try {
          const res = await rpc('projects.factsFreezeAll', { project_id: activeProjectId });
          await loadDetail(activeProjectId);
          showToast(`已冻结 ${res.frozen_count || 0} 项已确认事实`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleUploadIntake = async (files) => {
        if (!files || !files.length || !activeProjectId) return;
        setBusy(true);
        try {
          const file = files[0];
          const url = `/api/feasi/upload?kind=project_intake&project_id=${encodeURIComponent(activeProjectId)}`;
          const resp = await fetch(url, {
            method: 'POST',
            headers: { 'x-filename': encodeURIComponent(file.name) },
            body: file,
          });
          const data = await resp.json();
          if (!resp.ok || !data.ok) throw new Error(data.error || '上传失败');
          await loadDetail(activeProjectId);
          if (factsView === 'matrix') await loadMatrix(activeProjectId);
          showToast(`已抽取提资文件「${file.name}」，检出 ${(data.intake && data.intake.candidates && data.intake.candidates.length) || 0} 项候选值`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
          if (intakeInputRef.current) intakeInputRef.current.value = '';
        }
      };

      const handleToggleBasis = async (b) => {
        if (!detail) return;
        const updates = [];
        if (b.kind === 'main_template') {
          (detail.basis || []).filter((x) => x.kind === 'main_template').forEach((x) => {
            updates.push({ id: x.id, selected: x.id === b.id });
          });
        } else {
          updates.push({ id: b.id, selected: !b.selected });
        }
        setBusy(true);
        try {
          await rpc('projects.basisConfirm', { project_id: activeProjectId, items: updates });
          await loadDetail(activeProjectId);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleDeduceRun = async () => {
        setBusy(true);
        try {
          await rpc('projects.deduceRun', { project_id: activeProjectId });
          await loadDetail(activeProjectId);
          showToast('确定性算子与三类核对已重算');
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleSelectNode = async (nk) => {
        setSelectedNodeKey(nk);
        try {
          const res = await rpc('projects.deduceTrace', { project_id: activeProjectId, node_key: nk });
          setNodeTrace(res);
        } catch (e) {
          showToast(e.message);
        }
      };

      const handleResolveCheck = async (ck, status) => {
        const note = (resolveNotes[ck.id] || '').trim();
        if (ck.check_type === 'caliber' && status === 'resolved' && !note) {
          showToast('口径与归属差异须先填写口径说明后再标记已核实');
          return;
        }
        setBusy(true);
        try {
          await rpc('projects.checksResolve', { id: ck.id, status, resolution: note || (status === 'deferred_to_writing' ? '延后至报告写作转批注处理' : '已核定主值') });
          await loadDetail(activeProjectId);
          showToast('已更新核对项状态');
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handlePublishLedger = async () => {
        setBusy(true);
        try {
          const res = await rpc('projects.ledgersPublish', { project_id: activeProjectId, note: '工作台发布不可变底账快照' });
          await loadDetail(activeProjectId);
          await loadProjects(activeProjectId);
          showToast(`已发布不可变底账 v${res.ledger.version}（SHA256: ${String(res.ledger.ledger_sha256 || '').slice(0, 12)}）`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const openLedgerHistory = async () => {
        try {
          const [lRes, dRes] = await Promise.all([
            rpc('projects.ledgersList', { project_id: activeProjectId }),
            rpc('projects.decisionsList', { project_id: activeProjectId }),
          ]);
          let diffRes = null;
          const lds = lRes.items || [];
          if (lds.length >= 2) {
            diffRes = await rpc('projects.ledgersDiff', { project_id: activeProjectId, from_version: lds[lds.length - 2].version, to_version: lds[lds.length - 1].version }).catch(() => null);
          }
          setLedgerModal({ ledgers: lds, decisions: dRes.items || [], diff: diffRes, replay: null });
        } catch (e) {
          showToast(e.message);
        }
      };

      const handleReplayDecision = async (dcode) => {
        try {
          const rep = await rpc('projects.decisionsReplay', { project_id: activeProjectId, to_decision_code: dcode });
          setLedgerModal((prev) => prev ? { ...prev, replay: { code: dcode, data: rep } } : prev);
        } catch (e) {
          showToast(e.message);
        }
      };

      const srcDotClass = (st) => {
        if (st === 'client_input' || st === 'field_survey') return 'pw-src-dot pw-src-yellow';
        if (st === 'standard_rule') return 'pw-src-dot pw-src-green';
        if (st === 'derived') return 'pw-src-dot pw-src-blue';
        return 'pw-src-dot pw-src-gray';
      };

      const proj = detail && detail.project;
      const facts = (detail && detail.facts) || [];
      const numericFacts = facts.filter((f) => !f.fact_key.startsWith('tech.'));
      const techFacts = facts.filter((f) => f.fact_key.startsWith('tech.'));
      const basis = (detail && detail.basis) || [];
      const nodes = (detail && detail.nodes) || [];
      const checks = (detail && detail.checks) || [];
      const sens = (detail && detail.sensitivity) || [];
      const dataReq = (detail && detail.data_request) || [];
      const openChecksCount = checks.filter((c) => c.status !== 'resolved').length;

      // Group nodes by chapter
      const nodesByChap = {};
      nodes.forEach((n) => {
        const ch = n.chapter || 'sec.03';
        if (!nodesByChap[ch]) nodesByChap[ch] = [];
        nodesByChap[ch].push(n);
      });

      return h(
        'div',
        { className: 'pw-wrap' },
        // Top Project Bar
        h(
          'div',
          { className: 'pw-topbar' },
          h(
            'div',
            { className: 'pw-topbar-left' },
            h(
              'select',
              {
                className: 'pw-proj-sel',
                'aria-label': '切换推演项目',
                value: activeProjectId || '',
                onChange: (e) => setActiveProjectId(e.target.value),
              },
              projects.length === 0
                ? h('option', { value: '' }, '暂无项目，请新建')
                : projects.map((p) => h('option', { key: p.id, value: p.id }, `${p.name} (v${p.current_ledger_version || 0})`))
            ),
            h('button', {
              className: 'fa-btn fa-btn-secondary',
              onClick: () => setCreateModal({ name: '', region: '北京', industry: '教育设施', sub_industry: '完全中学', build_type: '新建', pack_id: 'pack-edu', mode: 'new', replay_report_id: (reports[0] && reports[0].id) || '' }),
            }, '＋ 新建 / 回放'),
            h(
              'div',
              { className: 'pw-tabs', role: 'tablist' },
              [
                ['facts', `项目条件 (${facts.length})`],
                ['basis', `依据 (${basis.filter((b) => b.selected).length})`],
                ['deduce', `推演与核对 (${openChecksCount})`],
              ].map(([k, lbl]) =>
                h('button', { key: k, type: 'button', role: 'tab', 'aria-selected': subTab === k, className: `pw-tab ${subTab === k ? 'active' : ''}`, onClick: () => setSubTab(k) }, lbl)
              )
            )
          ),
          proj
            ? h(
                'div',
                { className: 'pw-topbar-right' },
                h('span', { className: `fa-badge ${proj.current_ledger_version > 0 ? 'fa-badge-active' : 'fa-badge-partial'}` }, proj.current_ledger_version > 0 ? `底账 v${proj.current_ledger_version}` : '未发布底账'),
                h('button', { className: 'fa-btn fa-btn-secondary', disabled: busy, onClick: handlePublishLedger }, `发布底账 v${(proj.current_ledger_version || 0) + 1}`),
                h('button', {
                  className: 'fa-btn fa-btn-primary',
                  disabled: !proj.current_ledger_version,
                  title: proj.current_ledger_version ? '使用冻结底账进入报告写作' : '请先发布底账快照',
                  onClick: () => onEnterWriting(proj.id),
                }, '进入报告写作 →')
              )
            : null
        ),

        // Main Body
        !detail
          ? h('div', { className: 'fa-empty-state' }, '请选择或新建推演项目')
          : h(
              'div',
              { className: 'pw-body' },
              // ---- TAB 1: 项目条件 (表单视图 | 文件×槽位矩阵 Tabular Review) ----
              subTab === 'facts'
                ? h(
                    'div',
                    { className: 'pw-stack' },
                    h(
                      'div',
                      { className: 'pw-toolbar' },
                      h(
                        'div',
                        { className: 'pw-tabs' },
                        h('button', { className: `pw-tab ${factsView === 'form' ? 'active' : ''}`, onClick: () => setFactsView('form') }, '表单视图'),
                        h('button', { className: `pw-tab ${factsView === 'matrix' ? 'active' : ''}`, onClick: () => setFactsView('matrix') }, '文件×槽位矩阵')
                      ),
                      h(
                        'div',
                        { className: 'fa-actions' },
                        h('input', { ref: intakeInputRef, type: 'file', accept: '.pdf,.docx,.txt', style: { display: 'none' }, onChange: (e) => handleUploadIntake(e.target.files) }),
                        h('button', { className: 'fa-btn fa-btn-secondary', disabled: busy, onClick: () => intakeInputRef.current && intakeInputRef.current.click() }, '上传提资文件'),
                        h('button', { className: 'fa-btn fa-btn-primary', disabled: busy, onClick: handleFreezeAll }, '一键冻结已确认事实')
                      )
                    ),
                    factsView === 'matrix'
                      ? h(
                          'div',
                          { className: 'pw-card' },
                          h('div', { className: 'pw-card-head' }, h('span', { className: 'pw-card-title' }, '文件 × 槽位交叉核验矩阵（Tabular Review）')),
                          matrixData
                            ? h(
                                'div',
                                { className: 'pw-matrix-wrap' },
                                h(
                                  'table',
                                  { className: 'pw-matrix-table' },
                                  h('thead', null, h('tr', null,
                                    h('th', null, '来源文件 / 渠道'),
                                    h('th', null, '层级'),
                                    (matrixData.columns || []).map((col) =>
                                      h('th', { key: col.fact_key }, col.label, col.unit ? h('span', { style: { fontWeight: 400, color: 'var(--fa-text-tertiary)', marginLeft: '3px' } }, `(${col.unit})`) : null)
                                    )
                                  )),
                                  h(
                                    'tbody',
                                    null,
                                    (matrixData.rows || []).map((row, rIdx) =>
                                      h(
                                        'tr',
                                        { key: `${row.source_file}-${rIdx}` },
                                        h('td', { style: { fontWeight: 600, minWidth: '160px' } }, row.source_file || '未标注来源'),
                                        h('td', null, h('span', { className: 'fa-badge fa-badge-neutral' }, row.tier || 'TIER_1')),
                                        (matrixData.columns || []).map((col) => {
                                          const cell = row.cells && row.cells[col.fact_key];
                                          if (!cell) return h('td', { key: col.fact_key, style: { color: 'var(--fa-text-tertiary)' } }, '—');
                                          return h(
                                            'td',
                                            { key: col.fact_key, style: { minWidth: '110px' } },
                                            h('div', { style: { display: 'flex', alignItems: 'center', gap: '4px', fontWeight: 600 } },
                                              h('span', { className: srcDotClass(cell.source_type) }),
                                              cell.value === null || cell.value === undefined ? '待补' : String(cell.value),
                                              cell.locked ? h('span', { title: '人工锁' }, '🔒') : null
                                            ),
                                            cell.quote
                                              ? h('div', { style: { fontSize: '11px', color: 'var(--fa-text-tertiary)', marginTop: '2px' } }, String(cell.quote).slice(0, 32))
                                              : null
                                          );
                                        })
                                      )
                                    )
                                  )
                                )
                              )
                            : h('div', { className: 'fa-empty-state' }, '正在加载矩阵...')
                        )
                      : h(
                          'div',
                          { className: 'pw-stack' },
                          // Numeric & Input Facts Table
                          h(
                            'div',
                            { className: 'fa-table-card' },
                            h(
                              'table',
                              { className: 'fa-ext-table' },
                              h('thead', null, h('tr', null, ['项目事实槽位', '当前取值', '单位', '来源与依据', '状态', '操作'].map((t) => h('th', { key: t }, t)))),
                              h(
                                'tbody',
                                null,
                                numericFacts.map((f) =>
                                  h(
                                    'tr',
                                    { key: f.fact_key },
                                    h('td', null,
                                      h('div', { style: { display: 'flex', alignItems: 'center', gap: '6px', fontWeight: 500 } },
                                        h('span', { className: srcDotClass(f.source_type) }),
                                        f.label,
                                        f.category === 'must_input' ? h('span', { className: 'fa-badge fa-badge-repealed' }, '必填') : null
                                      )
                                    ),
                                    h('td', null,
                                      h('input', {
                                        className: 'fa-input',
                                        style: { width: '120px', height: '28px', padding: '2px 8px' },
                                        value: editingFacts[f.fact_key] !== undefined ? editingFacts[f.fact_key] : '',
                                        placeholder: '待补充',
                                        onChange: (e) => setEditingFacts((prev) => ({ ...prev, [f.fact_key]: e.target.value })),
                                        onKeyDown: (e) => { if (e.key === 'Enter') handleSaveFact(f); },
                                      })
                                    ),
                                    h('td', { style: { color: 'var(--fa-text-secondary)', fontSize: '12px' } }, f.unit || '—'),
                                    h('td', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, (f.source_ref && (f.source_ref.file || f.source_ref.quote)) || f.source_type),
                                    h('td', null,
                                      h('span', { className: `fa-badge ${f.status === 'MISSING' ? 'fa-badge-partial' : f.status === 'CONFLICT' ? 'fa-badge-repealed' : 'fa-badge-active'}` }, f.status)
                                    ),
                                    h('td', null,
                                      h('div', { className: 'fa-actions' },
                                        h('button', { className: 'fa-btn-link', disabled: busy, onClick: () => handleSaveFact(f) }, '保存'),
                                        h('button', { className: 'fa-btn-link', disabled: busy, onClick: () => handleToggleLock(f) }, f.owner === 'human' ? '🔒 已锁' : '🔓 锁定')
                                      )
                                    )
                                  )
                                )
                              )
                            )
                          ),
                          // Controlled Non-Numeric Technical Selections (tech.*)
                          h(
                            'div',
                            { className: 'pw-card' },
                            h('div', { className: 'pw-card-head' }, h('span', { className: 'pw-card-title' }, '受控技术选型契约（非数值选型定案）')),
                            h(
                              'div',
                              { className: 'pw-grid-2' },
                              techFacts.map((tf) =>
                                h(
                                  'div',
                                  { key: tf.fact_key, style: { display: 'flex', flexDirection: 'column', gap: '4px' } },
                                  h('span', { style: { fontSize: '12px', fontWeight: 500, color: 'var(--fa-text-secondary)' } }, tf.label),
                                  h(
                                    'select',
                                    {
                                      className: 'fa-input',
                                      value: tf.value || '',
                                      disabled: busy,
                                      onChange: (e) => handleSaveFact(tf, e.target.value),
                                    },
                                    (tf.allowed_values || []).map((opt) => h('option', { key: opt, value: opt }, opt))
                                  )
                                )
                              )
                            )
                          )
                        )
                  )
                : // ---- TAB 2: 依据 ----
                subTab === 'basis'
                ? h(
                    'div',
                    { className: 'pw-stack' },
                    [
                      ['scale_std', '规模类建设标准'],
                      ['tech_std', '专业技术规范（突出废止/替代例外）'],
                      ['cost_basis', '取费依据（废止拦截）'],
                      ['main_template', '主范本历史可研（单选）'],
                      ['benchmark', '对标历史样本（多选，n<3 不给均值结论）'],
                    ].map(([kind, title]) => {
                      const rows = basis.filter((b) => b.kind === kind);
                      return h(
                        'div',
                        { key: kind, className: 'pw-card' },
                        h('div', { className: 'pw-card-head' },
                          h('span', { className: 'pw-card-title' }, `${title} (${rows.filter((x) => x.selected).length}/${rows.length})`),
                          kind === 'benchmark' && rows.filter((x) => x.selected).length < 3
                            ? h('span', { className: 'fa-badge fa-badge-partial' }, '样本 n<3，仅展示个案不给均值')
                            : null
                        ),
                        rows.length === 0
                          ? h('div', { style: { fontSize: '12px', color: 'var(--fa-text-tertiary)' } }, '当前类别暂无推荐记录')
                          : h(
                              'div',
                              { className: 'pw-stack', style: { gap: '6px' } },
                              rows.map((b) =>
                                h(
                                  'div',
                                  { key: b.id, style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '10px', padding: '6px 8px', borderRadius: '6px', background: b.selected ? 'var(--fa-bg-sidebar)' : 'transparent' } },
                                  h(
                                    'label',
                                    { style: { display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', minWidth: 0 } },
                                    h('input', { type: kind === 'main_template' ? 'radio' : 'checkbox', checked: Boolean(b.selected), onChange: () => handleToggleBasis(b) }),
                                    h('span', { style: { fontWeight: 500, fontSize: '13px' } }, b.ref_name || b.ref_code),
                                    b.ref_code ? h('span', { style: { fontFamily: 'monospace', fontSize: '11.5px', color: 'var(--fa-text-tertiary)' } }, b.ref_code) : null
                                  ),
                                  h(
                                    'div',
                                    { style: { display: 'flex', alignItems: 'center', gap: '6px', flexShrink: 0 } },
                                    b.status === 'repealed' ? h('span', { className: 'fa-badge fa-badge-repealed' }, `已废止${b.superseded_by ? ` → ${b.superseded_by}` : ''}`)
                                      : b.status === 'missing_file' ? h('span', { className: 'fa-badge fa-badge-partial' }, '缺原件')
                                      : b.status === 'partial' ? h('span', { className: 'fa-badge fa-badge-partial' }, '部分现行')
                                      : h('span', { className: 'fa-badge fa-badge-active' }, '现行')
                                  )
                                )
                              )
                            )
                      );
                    })
                  )
                : // ---- TAB 3: 推演与核对 ----
                h(
                    'div',
                    { className: 'pw-stack' },
                    h(
                      'div',
                      { className: 'pw-toolbar' },
                      h('div', { className: 'fa-actions' },
                        h('button', { className: 'fa-btn fa-btn-primary', disabled: busy, onClick: handleDeduceRun }, '确定性重算'),
                        h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setDataReqModal(true) }, `客户提资单 (${dataReq.length})`),
                        h('button', { className: 'fa-btn fa-btn-secondary', onClick: openLedgerHistory }, '底账 Diff / 决策重放')
                      )
                    ),
                    h(
                      'div',
                      { className: 'pw-deduct-split' },
                      // Left: Derived Nodes by Chapter + Three-Way Checks
                      h(
                        'div',
                        { className: 'pw-stack' },
                        h(
                          'div',
                          { className: 'pw-card' },
                          h('div', { className: 'pw-card-head' }, h('span', { className: 'pw-card-title' }, `确定性推演指标链（${nodes.length} 项 · 点击溯源）`)),
                          Object.entries(nodesByChap).map(([chap, list]) =>
                            h(
                              'div',
                              { key: chap, style: { marginBottom: '10px' } },
                              h('div', { style: { fontSize: '12px', fontWeight: 600, color: 'var(--fa-text-tertiary)', marginBottom: '4px' } }, formatChapter(chap)),
                              list.map((n) =>
                                h(
                                  'div',
                                  { key: n.node_key, className: `pw-node-row ${selectedNodeKey === n.node_key ? 'active' : ''}`, onClick: () => handleSelectNode(n.node_key) },
                                  h('div', { style: { minWidth: 0 } },
                                    h('div', { style: { fontSize: '13px', fontWeight: 500 } }, n.label),
                                    n.formula_expr ? h('div', { style: { fontSize: '11.5px', fontFamily: 'monospace', color: 'var(--fa-text-tertiary)' } }, n.formula_expr) : null
                                  ),
                                  h('div', { style: { display: 'flex', alignItems: 'center', gap: '8px', flexShrink: 0 } },
                                    n.original_report_value !== null && n.original_report_value !== undefined
                                      ? h('span', { style: { fontSize: '11.5px', color: 'var(--fa-text-tertiary)' } }, `原稿: ${n.original_report_value}`)
                                      : null,
                                    h('strong', { style: { fontSize: '13.5px', fontVariantNumeric: 'tabular-nums' } }, n.value === null || n.value === undefined ? 'MISSING' : `${n.value} ${n.unit || ''}`),
                                    h('span', { className: `fa-badge ${n.status === 'COMPUTED' ? 'fa-badge-active' : n.status === 'MISSING' ? 'fa-badge-partial' : 'fa-badge-repealed'}` }, n.status)
                                  )
                                )
                              )
                            )
                          )
                        ),
                        // Three-Way Checks
                        h(
                          'div',
                          { className: 'pw-card' },
                          h('div', { className: 'pw-card-head' }, h('span', { className: 'pw-card-title' }, `三类核对与冲突清单（${checks.length} 项）`)),
                          checks.length === 0
                            ? h('div', { style: { fontSize: '12.5px', color: 'var(--fa-text-tertiary)' } }, '暂无冲突项')
                            : h(
                                'div',
                                { className: 'pw-stack', style: { gap: '8px' } },
                                checks.map((ck) =>
                                  h(
                                    'div',
                                    { key: ck.id, className: `pw-check-card ${ck.check_type} ${ck.status === 'resolved' ? 'resolved' : ''}` },
                                    h('div', { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', flexWrap: 'wrap' } },
                                      h('div', { style: { display: 'flex', alignItems: 'center', gap: '6px', fontWeight: 600, fontSize: '13px' } },
                                        h('span', { className: `fa-badge ${ck.check_type === 'causal' ? 'fa-badge-repealed' : ck.check_type === 'dup_value' ? 'fa-badge-partial' : 'fa-badge-blue'}` },
                                          ck.check_type === 'causal' ? '因果约束' : ck.check_type === 'dup_value' ? '两处打架' : '口径差异'
                                        ),
                                        ck.title
                                      ),
                                      h('span', { className: `fa-badge ${ck.status === 'resolved' ? 'fa-badge-active' : 'fa-badge-neutral'}` }, ck.status === 'resolved' ? '已闭环' : ck.status === 'deferred_to_writing' ? '转写作批注' : '待处置')
                                    ),
                                    h('div', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, ck.suggestion || ck.basis_clause),
                                    ck.status !== 'resolved'
                                      ? h('div', { style: { display: 'flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap' } },
                                          h('input', {
                                            className: 'fa-input',
                                            style: { flex: 1, minWidth: '160px', height: '28px', fontSize: '12px' },
                                            placeholder: ck.check_type === 'caliber' ? '必填：说明两处口径归属差异...' : '处置意见（可选）...',
                                            value: resolveNotes[ck.id] || '',
                                            onChange: (e) => setResolveNotes((prev) => ({ ...prev, [ck.id]: e.target.value })),
                                          }),
                                          h('button', { className: 'fa-btn fa-btn-secondary', style: { height: '28px', fontSize: '12px' }, disabled: busy, onClick: () => handleResolveCheck(ck, 'resolved') }, '标记已核实'),
                                          h('button', { className: 'fa-btn fa-btn-secondary', style: { height: '28px', fontSize: '12px' }, disabled: busy, onClick: () => handleResolveCheck(ck, 'deferred_to_writing') }, '转写作批注')
                                        )
                                      : null
                                  )
                                )
                              )
                        )
                      ),
                      // Right: Node Trace Drawer + Sensitivity Top-5
                      h(
                        'div',
                        { className: 'pw-stack' },
                        nodeTrace && nodeTrace.node
                          ? h(
                              'div',
                              { className: 'pw-card' },
                              h('div', { className: 'pw-card-head' }, h('span', { className: 'pw-card-title' }, `节点溯源 · ${nodeTrace.node.label}`)),
                              h('div', { style: { fontSize: '12px', display: 'flex', flexDirection: 'column', gap: '6px' } },
                                h('div', null, h('strong', null, '当前值：'), `${nodeTrace.node.value} ${nodeTrace.node.unit || ''}`),
                                h('div', null, h('strong', null, '计算式：'), h('code', null, nodeTrace.node.formula_expr || '查表/定额')),
                                nodeTrace.node.basis_ref && nodeTrace.node.basis_ref.basis ? h('div', null, h('strong', null, '依据：'), nodeTrace.node.basis_ref.basis) : null,
                                h('div', null, h('strong', null, '上游输入：'),
                                  (nodeTrace.upstream_inputs || []).map((u) => h('div', { key: u.key, style: { paddingLeft: '8px', color: 'var(--fa-text-secondary)' } }, `• ${u.label}: ${u.value === null ? 'MISSING' : u.value} (${u.status})`))
                                )
                              )
                            )
                          : null,
                        h(
                          'div',
                          { className: 'pw-card' },
                          h('div', { className: 'pw-card-head' }, h('span', { className: 'pw-card-title' }, '±10% 敏感性优先核查榜 Top-5')),
                          sens.length === 0
                            ? h('div', { style: { fontSize: '12px', color: 'var(--fa-text-tertiary)' } }, '暂无敏感性分析')
                            : sens.map((s, idx) =>
                                h(
                                  'div',
                                  { key: s.fact_key, style: { padding: '7px 0', borderBottom: idx < sens.length - 1 ? '0.5px solid var(--fa-border-l1)' : 'none' } },
                                  h('div', { style: { display: 'flex', justifyContent: 'space-between', fontSize: '12.5px', fontWeight: 600 } },
                                    h('span', null, `${idx + 1}. ${s.label}`),
                                    h('span', { className: 'fa-badge fa-badge-blue' }, `波动 ±${s.max_rel_pct !== undefined ? s.max_rel_pct : 0}%`)
                                  ),
                                  h('div', { style: { fontSize: '11.5px', color: 'var(--fa-text-secondary)', marginTop: '3px' } }, s.summary)
                                )
                              )
                        )
                      )
                    )
                  )
            ),

        // Create / Replay Project Modal
        createModal
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setCreateModal(null); } },
              h(
                'div',
                { className: 'fa-modal-card' },
                h('div', { className: 'fa-modal-head' }, h('span', null, '新建推演项目 / 历史报告回放'), h('button', { className: 'fa-icon-close', onClick: () => setCreateModal(null) }, h(CloseIcon))),
                h(
                  'div',
                  { className: 'fa-modal-body' },
                  h('div', { className: 'pw-tabs', style: { marginBottom: '8px' } },
                    h('button', { className: `pw-tab ${createModal.mode === 'new' ? 'active' : ''}`, onClick: () => setCreateModal({ ...createModal, mode: 'new' }) }, '新项目推演'),
                    h('button', { className: `pw-tab ${createModal.mode === 'replay' ? 'active' : ''}`, onClick: () => setCreateModal({ ...createModal, mode: 'replay' }) }, '历史报告回放验真')
                  ),
                  h('label', { className: 'fa-field' }, h('span', null, '项目名称'), h('input', { className: 'fa-input', value: createModal.name, placeholder: '例：北京市朝阳区奶西片区36班完全中学新建工程', onChange: (e) => setCreateModal({ ...createModal, name: e.target.value }) })),
                  createModal.mode === 'replay'
                    ? h('label', { className: 'fa-field' }, h('span', null, '回放历史报告'),
                        h('select', { className: 'fa-input', value: createModal.replay_report_id, onChange: (e) => setCreateModal({ ...createModal, replay_report_id: e.target.value }) },
                          reports.map((rp) => h('option', { key: rp.id, value: rp.id }, rp.name))
                        )
                      )
                    : null,
                  h('div', { className: 'pw-grid-2' },
                    h('label', { className: 'fa-field' }, h('span', null, '地域'), h('input', { className: 'fa-input', value: createModal.region, onChange: (e) => setCreateModal({ ...createModal, region: e.target.value }) })),
                    h('label', { className: 'fa-field' }, h('span', null, '行业包'),
                      h('select', { className: 'fa-input', value: createModal.pack_id, onChange: (e) => setCreateModal({ ...createModal, pack_id: e.target.value, industry: e.target.value === 'pack-medical-demo' ? '医疗卫生' : '教育设施', sub_industry: e.target.value === 'pack-medical-demo' ? '综合医院' : '完全中学' }) },
                        h('option', { value: 'pack-edu' }, '教育设施（中小学/完全中学）'),
                        h('option', { value: 'pack-medical-demo' }, '医疗卫生（综合医院示例包）')
                      )
                    )
                  )
                ),
                h('div', { className: 'fa-modal-foot' },
                  h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setCreateModal(null) }, '取消'),
                  h('button', { className: 'fa-btn fa-btn-primary', disabled: busy, onClick: handleCreateProject }, '创建项目')
                )
              )
            )
          : null,

        // Customer Data Request Modal
        dataReqModal
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setDataReqModal(false); } },
              h(
                'div',
                { className: 'fa-modal-card', style: { maxWidth: '640px' } },
                h('div', { className: 'fa-modal-head' }, h('span', null, `客户提资单（共 ${dataReq.length} 项待补资料）`), h('button', { className: 'fa-icon-close', onClick: () => setDataReqModal(false) }, h(CloseIcon))),
                h(
                  'div',
                  { className: 'fa-modal-body' },
                  dataReq.length === 0
                    ? h('div', { className: 'fa-empty-state' }, '当前所有必填项均已齐备')
                    : dataReq.map((item, idx) =>
                        h('div', { key: item.fact_key, style: { padding: '8px 10px', border: '0.5px solid var(--fa-border-l2)', borderRadius: '8px', marginBottom: '6px' } },
                          h('div', { style: { display: 'flex', justifyContent: 'space-between', fontWeight: 600, fontSize: '13px' } },
                            h('span', null, `${idx + 1}. ${item.label}`),
                            h('span', { className: 'fa-badge fa-badge-repealed' }, `优先级 ${item.priority}`)
                          ),
                          h('div', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)', marginTop: '3px' } }, `用途：${item.customer_purpose || '支撑推演与合规核验'}`),
                          h('div', { style: { fontSize: '11.5px', color: 'var(--fa-text-tertiary)', marginTop: '2px' } }, `建议提供格式：${item.suggested_doc_format || '建设单位盖章说明 / 规划条件书'}`)
                        )
                      )
                ),
                h('div', { className: 'fa-modal-foot' },
                  h('button', {
                    className: 'fa-btn fa-btn-secondary',
                    onClick: () => {
                      const txt = dataReq.map((d, i) => `${i + 1}. [${d.priority}] ${d.label}：${d.customer_purpose}（建议文件：${d.suggested_doc_format}）`).join('\n');
                      navigator.clipboard && navigator.clipboard.writeText(txt);
                      showToast('已复制《客户提资单》文本');
                    },
                  }, '复制提资单'),
                  h('button', { className: 'fa-btn fa-btn-primary', onClick: () => setDataReqModal(false) }, '关闭')
                )
              )
            )
          : null,

        // Ledger Diff & Decisions Replay Modal
        ledgerModal
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setLedgerModal(null); } },
              h(
                'div',
                { className: 'fa-modal-card', style: { maxWidth: '720px' } },
                h('div', { className: 'fa-modal-head' }, h('span', null, '不可变底账版本 Diff 与决策重放（decisions.log）'), h('button', { className: 'fa-icon-close', onClick: () => setLedgerModal(null) }, h(CloseIcon))),
                h(
                  'div',
                  { className: 'fa-modal-body', style: { maxHeight: '65vh', overflowY: 'auto' } },
                  h('div', { style: { fontWeight: 600, fontSize: '13px', marginBottom: '6px' } }, `已发布底账版本（${ledgerModal.ledgers.length}）`),
                  ledgerModal.ledgers.map((l) =>
                    h('div', { key: l.id, style: { display: 'flex', justifyContent: 'space-between', padding: '6px 8px', border: '0.5px solid var(--fa-border-l1)', borderRadius: '6px', marginBottom: '4px', fontSize: '12px' } },
                      h('span', null, h('strong', null, `v${l.version}`), ` · ${l.note || '底账快照'}`),
                      h('span', { style: { fontFamily: 'monospace', color: 'var(--fa-text-tertiary)' } }, String(l.ledger_sha256 || '').slice(0, 16))
                    )
                  ),
                  ledgerModal.diff
                    ? h('div', { style: { marginTop: '10px', padding: '8px', background: 'var(--fa-bg-sidebar)', borderRadius: '8px', fontSize: '12px' } },
                        h('strong', null, `版本变更 Diff (v${ledgerModal.diff.from_version} → v${ledgerModal.diff.to_version})：`),
                        JSON.stringify(ledgerModal.diff.facts_diff || {})
                      )
                    : null,
                  h('div', { style: { fontWeight: 600, fontSize: '13px', margin: '12px 0 6px' } }, `决策审计流（${ledgerModal.decisions.length} 条）`),
                  ledgerModal.decisions.slice(-15).reverse().map((d) =>
                    h('div', { key: d.id, style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '5px 8px', borderBottom: '0.5px solid var(--fa-border-l1)', fontSize: '12px' } },
                      h('div', null, h('strong', { style: { fontFamily: 'monospace', marginRight: '6px' } }, d.decision_code), d.summary),
                      h('button', { className: 'fa-btn-link', onClick: () => handleReplayDecision(d.decision_code) }, '重放至此')
                    )
                  ),
                  ledgerModal.replay
                    ? h('div', { style: { marginTop: '10px', padding: '8px', background: '#edf3fe', borderRadius: '8px', fontSize: '12px' } },
                        h('strong', null, `纯内存重放快照（至 ${ledgerModal.replay.code}）：`),
                        `class_count=${ledgerModal.replay.data.facts && ledgerModal.replay.data.facts.class_count && ledgerModal.replay.data.facts.class_count.value}, total_students=${ledgerModal.replay.data.nodes && ledgerModal.replay.data.nodes.total_students && ledgerModal.replay.data.nodes.total_students.value}`
                      )
                    : null
                ),
                h('div', { className: 'fa-modal-foot' }, h('button', { className: 'fa-btn fa-btn-primary', onClick: () => setLedgerModal(null) }, '关闭'))
              )
            )
          : null
      );
    }


    // ---- P3 Module 3: Plan-C 3-Column Co-Editor (`WritingWorkbenchView`) ----
    function WritingWorkbenchView({ rpc, showToast, busy, setBusy, activeProjectId, setActiveProjectId }) {
      const [projects, setProjects] = useState([]);
      const [projDetail, setProjDetail] = useState(null);
      const [sections, setSections] = useState([]);
      const [activeSec, setActiveSec] = useState('sec.03');
      const [leftTab, setLeftTab] = useState('tree'); // tree | waves
      const [rightTab, setRightTab] = useState('brief'); // brief | inspector | decisions
      const [brief, setBrief] = useState(null);
      const [patches, setPatches] = useState([]);
      const [decisions, setDecisions] = useState([]);
      const [exportsList, setExportsList] = useState([]);
      const [editingBlockId, setEditingBlockId] = useState('');
      const [editingTpl, setEditingTpl] = useState('');
      const [blankInputs, setBlankInputs] = useState({});
      const [inspector, setInspector] = useState(null); // {kind: 'clause'|'slot', ...}
      const [slotEditVal, setSlotEditVal] = useState('');
      const [stdSearchQ, setStdSearchQ] = useState('');
      const [stdSearchRes, setStdSearchRes] = useState([]);
      const [waveLogs, setWaveLogs] = useState([]);
      const [metaResult, setMetaResult] = useState(null);
      const [importedComments, setImportedComments] = useState(null);
      const [dataReqOpen, setDataReqOpen] = useState(false);
      const commentsInputRef = useRef(null);

      const rpcRef = useRef(rpc);
      rpcRef.current = rpc;
      const toastRef = useRef(showToast);
      toastRef.current = showToast;
      const wsReqSeq = useRef(0);

      const loadProjects = useCallback(async () => {
        try {
          const res = await rpcRef.current('projects.list', {});
          const list = res.items || [];
          setProjects(list);
          const naixi = list.find((p) => p.id === 'prj-demo-naixi') || list[0];
          if (naixi) setActiveProjectId((cur) => cur || naixi.id);
        } catch (e) {
          toastRef.current(e.message);
        }
      }, [setActiveProjectId]);

      const loadWorkspace = useCallback(async (pid) => {
        if (!pid) return;
        const seq = ++wsReqSeq.current;
        try {
          const [pRes, sRes, bRes, ptRes, dRes, eRes] = await Promise.all([
            rpcRef.current('projects.get', { project_id: pid }),
            rpcRef.current('writing.sectionsList', { project_id: pid }),
            rpcRef.current('writing.briefGet', { project_id: pid }).catch(() => null),
            rpcRef.current('writing.patchesList', { project_id: pid }).catch(() => ({ items: [] })),
            rpcRef.current('projects.decisionsList', { project_id: pid }).catch(() => ({ items: [] })),
            rpcRef.current('writing.exportsList', { project_id: pid }).catch(() => ({ items: [] })),
          ]);
          if (seq !== wsReqSeq.current) return;
          setProjDetail(pRes);
          const secs = sRes.items || [];
          setSections(secs);
          if (bRes) setBrief(bRes);
          setPatches(ptRes.items || []);
          setDecisions(dRes.items || []);
          setExportsList(eRes.items || []);
        } catch (e) {
          if (seq === wsReqSeq.current) toastRef.current(e.message);
        }
      }, []);

      useEffect(() => { loadProjects(); }, []); // eslint-disable-line
      useEffect(() => { if (activeProjectId) loadWorkspace(activeProjectId); }, [activeProjectId, loadWorkspace]);

      const curSection = sections.find((s) => s.canonical_section === activeSec) || sections[0] || null;
      const factsByKey = {};
      ((projDetail && projDetail.facts) || []).forEach((f) => { factsByKey[f.fact_key] = f; });
      const nodesByKey = {};
      ((projDetail && projDetail.nodes) || []).forEach((n) => { nodesByKey[n.node_key] = n; });

      // Parse markdown_tpl into interactive React nodes: SlotChip + CitationPill + plain prose
      const renderInteractiveProse = (tpl) => {
        const clean = String(tpl || '').replace(/<!--[\s\S]*?-->/g, '').trim();
        const tokenRe = /(\{\{\s*(?:facts|computed|tech)\.[a-zA-Z0-9_.\-]+\s*\}\}|\[\^std:[A-Za-z0-9\u4e00-\u9fff/\-\[\]〔〕 ]+?#[^\]"]+(?:\s+"[^"]*")?\])/g;
        const parts = clean.split(tokenRe);
        return parts.map((part, idx) => {
          const mSlot = /^\{\{\s*(facts|computed|tech)\.([a-zA-Z0-9_.\-]+)\s*\}\}$/.exec(part);
          if (mSlot) {
            const ns = mSlot[1];
            const key = mSlot[2];
            const fullKey = ns === 'tech' ? `tech.${key}` : key;
            const info = ns === 'computed' ? nodesByKey[key] : factsByKey[fullKey];
            const isMiss = !info || info.status === 'MISSING' || info.value === null || info.value === undefined;
            const nextPart = String(parts[idx + 1] || '').trimStart();
            const unitStr = (info && info.unit) || '';
            const omitUnit = unitStr && nextPart.startsWith(unitStr);
            const dispVal = isMiss ? `${(info && info.label) || key}（待补）` : `${info.value}${unitStr && !omitUnit ? ` ${unitStr}` : ''}`;
            return h(
              'button',
              {
                key: `slot-${idx}`,
                type: 'button',
                className: `pw-slot-chip ${isMiss ? 'missing' : ''}`,
                'data-slot-key': `${ns}.${key}`,
                title: `${(info && info.label) || key}${info && info.formula_expr ? ` | 公式: ${info.formula_expr}` : ''}`,
                onClick: () => {
                  setInspector({ kind: 'slot', ns, key, fullKey, info });
                  setSlotEditVal(isMiss ? '' : String(info.value));
                  setRightTab('inspector');
                },
              },
              dispVal
            );
          }
          const mCite = /^\[\^std:([A-Za-z0-9\u4e00-\u9fff/\-\[\]〔〕 ]+?)#([A-Za-z0-9.\u4e00-\u9fff]+)(?:\s+"([^"]*)")?\]$/.exec(part);
          if (mCite) {
            const code = mCite[1].trim();
            const cno = mCite[2].trim();
            const quote = (mCite[3] || '').trim();
            return h(
              'button',
              {
                key: `cite-${idx}`,
                type: 'button',
                className: 'pw-cite-pill',
                'data-cite-ref': `${code}#${cno}`,
                title: quote || `${code}#${cno}`,
                onClick: async () => {
                  setRightTab('inspector');
                  setInspector({ kind: 'clause', loading: true, standard_code: code, clause_no: cno, quote });
                  try {
                    const res = await rpc('knowledge.clauseBundle', { standard_code: code, clause_no: cno });
                    setInspector({ kind: 'clause', loading: false, standard_code: code, clause_no: cno, quote, bundle: res.clause || res });
                  } catch (e) {
                    setInspector({ kind: 'clause', loading: false, standard_code: code, clause_no: cno, quote, error: e.message });
                  }
                },
              },
              `${code}#${cno}`
            );
          }
          return part;
        });
      };

      const renderMarkdownTable = (md) => {
        const lines = String(md || '').trim().split('\n').filter((l) => l.trim().startsWith('|'));
        if (lines.length < 2) return h('pre', { style: { fontSize: '12px', whiteSpace: 'pre-wrap' } }, md);
        const parseRow = (l) => l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
        const headers = parseRow(lines[0]);
        const bodyRows = lines.slice(2).map(parseRow);
        return h(
          'div',
          { className: 'pw-matrix-wrap' },
          h('table', { className: 'pw-matrix-table' },
            h('thead', null, h('tr', null, headers.map((hd, i) => h('th', { key: i }, hd)))),
            h('tbody', null, bodyRows.map((row, ri) => h('tr', { key: ri }, row.map((c, ci) => h('td', { key: ci }, c)))))
          )
        );
      };

      const handleSwitchMaturity = async (targetMat) => {
        if (!activeProjectId || !curSection) return;
        setBusy(true);
        try {
          if (targetMat === 'SKELETON') {
            await rpc('writing.initSkeleton', { project_id: activeProjectId, canonical_section: curSection.canonical_section });
            showToast(`已生成 ${curSection.title} 骨架`);
          } else {
            await rpc('writing.generate', { project_id: activeProjectId, canonical_section: curSection.canonical_section, maturity: targetMat });
            showToast(`已完成 ${curSection.title} (${targetMat})`);
          }
          await loadWorkspace(activeProjectId);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleRunVerify = async () => {
        if (!activeProjectId || !curSection) return;
        setBusy(true);
        try {
          const res = await rpc('writing.verifyRun', { project_id: activeProjectId, canonical_section: curSection.canonical_section, gate_mode: curSection.maturity === 'FULL' });
          await loadWorkspace(activeProjectId);
          setRightTab('brief');
          showToast(res.verify.passed ? 'V1–V7 全部通过 ✓' : `检出 ${res.verify.error_count} 项门禁错误`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleToggleLock = async (blk) => {
        setBusy(true);
        try {
          await rpc('writing.toggleLock', { block_id: blk.id, locked: !blk.locked });
          await loadWorkspace(activeProjectId);
          showToast(blk.locked ? '已解除人工锁' : '已锁定为人工编辑块（AI 禁止直接覆写）');
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleSaveBlock = async (blk) => {
        setBusy(true);
        try {
          await rpc('writing.saveBlock', { block_id: blk.id, markdown_tpl: editingTpl, expected_version: blk.version, locked: true });
          setEditingBlockId('');
          await loadWorkspace(activeProjectId);
          showToast('已保存正文并自动加人工锁');
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleTriggerSlotChange = async (factKey, rawVal) => {
        const f = factsByKey[factKey];
        let val = rawVal;
        if (f && f.value_kind === 'number') {
          const n = Number(rawVal);
          if (!Number.isFinite(n)) { showToast('请输入有效数值'); return; }
          val = n;
        }
        setBusy(true);
        try {
          const res = await rpc('writing.changeLoop', {
            project_id: activeProjectId,
            facts: [{ fact_key: factKey, value: val, status: 'CONFIRMED' }],
            reason: `写作工作台调整 ${(f && f.label) || factKey} = ${val}`,
            use_llm: false,
          });
          await loadWorkspace(activeProjectId);
          showToast(`全局联动完成：0-LLM 秒级刷新 ${(res.zero_llm_refreshed_blocks || []).length} 块，生成 ${(res.patches_created || []).length} 张建议卡`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleResolvePatch = async (patchId, action) => {
        setBusy(true);
        try {
          await rpc('writing.patchResolve', { patch_id: patchId, action });
          await loadWorkspace(activeProjectId);
          showToast(action === 'accept' ? '已接受建议卡并更新正文与专家改动率' : '已拒绝该建议卡');
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleExportDocx = async () => {
        setBusy(true);
        try {
          const res = await rpc('writing.exportDocx', { project_id: activeProjectId, convert_pdf: true });
          await loadWorkspace(activeProjectId);
          showToast(`已生成报批 Word（含 ${res.comments_count || 0} 条右侧批注）`);
          if (res.export_id) {
            const a = document.createElement('a');
            a.href = `/api/feasi/file?kind=export&id=${encodeURIComponent(res.export_id)}&download=1`;
            a.download = res.file_name || 'report.docx';
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
          }
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleUploadComments = async (files) => {
        if (!files || !files.length || !activeProjectId) return;
        setBusy(true);
        try {
          const file = files[0];
          const resp = await fetch(`/api/feasi/upload?kind=docx_comments&project_id=${encodeURIComponent(activeProjectId)}`, {
            method: 'POST',
            headers: { 'x-filename': encodeURIComponent(file.name) },
            body: file,
          });
          const data = await resp.json();
          if (!resp.ok || !data.ok) throw new Error(data.error || '导入批注失败');
          setImportedComments(data.imported || null);
          setRightTab('decisions');
          await loadWorkspace(activeProjectId);
          showToast(`已回读 ${(data.imported && data.imported.comments_count) || 0} 条审阅批注`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
          if (commentsInputRef.current) commentsInputRef.current.value = '';
        }
      };

      const handleRunBlindAudit = async () => {
        setBusy(true);
        try {
          const res = await rpc('writing.blindRederive', { project_id: activeProjectId, section_id: curSection ? curSection.id : '' });
          await loadWorkspace(activeProjectId);
          showToast(`独立盲重推完成：核验 ${res.checked_count} 条，冲突 ${res.conflict_count} 条`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleRunMetamorphic = async () => {
        setBusy(true);
        try {
          const res = await rpc('writing.metamorphic', { project_id: activeProjectId });
          setMetaResult(res);
          showToast(`蜕变测试完成：${res.passed}/${res.total} 通过`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleStdSearch = async () => {
        if (!stdSearchQ.trim()) return;
        try {
          const res = await rpc('knowledge.stdQuery', { query: stdSearchQ.trim(), top_k: 5 });
          setStdSearchRes(res.items || []);
        } catch (e) {
          showToast(e.message);
        }
      };

      const handleRunWave = async (waveNo) => {
        setBusy(true);
        try {
          const res = await rpc('writing.wavesRun', { project_id: activeProjectId, waves: [waveNo], maturity: 'CORE' });
          setWaveLogs(res.logs || []);
          await loadWorkspace(activeProjectId);
          showToast(`Wave ${waveNo} 执行完成`);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const proj = projDetail && projDetail.project;
      const curVerify = (curSection && curSection.last_verify) || {};
      const gateSummary = curVerify.gate_summary || ['V1', 'V2', 'V3', 'V4', 'V5', 'V6', 'V7'].map((r) => ({ rule: r, status: 'pass', errors: 0, warnings: 0 }));
      const pendingPatches = patches.filter((p) => p.status === 'pending');
      const dataReq = (brief && brief.data_request) || (projDetail && projDetail.data_request) || [];

      return h(
        'div',
        { className: 'pw-wrap' },
        // Top Bar
        h(
          'div',
          { className: 'pw-topbar' },
          h(
            'div',
            { className: 'pw-topbar-left' },
            h(
              'select',
              {
                className: 'pw-proj-sel',
                'aria-label': '切换写作项目',
                value: activeProjectId || '',
                onChange: (e) => setActiveProjectId(e.target.value),
              },
              projects.map((p) => h('option', { key: p.id, value: p.id }, `${p.name} (v${p.current_ledger_version || 0})`))
            ),
            proj ? h('span', { className: 'fa-badge fa-badge-active' }, `冻结底账 v${proj.current_ledger_version || 0}`) : null,
            pendingPatches.length > 0 ? h('span', { className: 'fa-badge fa-badge-partial' }, `待审建议卡 ${pendingPatches.length}`) : null
          ),
          h(
            'div',
            { className: 'pw-topbar-right' },
            h('input', { ref: commentsInputRef, type: 'file', accept: '.docx', style: { display: 'none' }, onChange: (e) => handleUploadComments(e.target.files) }),
            h('button', { className: 'fa-btn fa-btn-secondary', disabled: busy || !curSection, onClick: handleRunVerify }, 'V1–V7 校验'),
            h('button', { className: 'fa-btn fa-btn-secondary', disabled: busy || !activeProjectId, onClick: () => commentsInputRef.current && commentsInputRef.current.click() }, '导入 Word 批注'),
            h('button', { className: 'fa-btn fa-btn-secondary', onClick: () => setDataReqOpen(true) }, `提资单 (${dataReq.length})`),
            h('button', { className: 'fa-btn fa-btn-primary', disabled: busy || !activeProjectId, onClick: handleExportDocx }, '导出报批 Word')
          )
        ),

        // 3-Column Co-Editor Shell
        h(
          'div',
          { className: 'pw-w-shell' },
          // ---- Left Column: Chapter Tree & 3-Wave View ----
          h(
            'div',
            { className: 'pw-w-left' },
            h(
              'div',
              { className: 'pw-w-left-head' },
              h('div', { className: 'pw-tabs' },
                h('button', { className: `pw-tab ${leftTab === 'tree' ? 'active' : ''}`, onClick: () => setLeftTab('tree') }, '章节'),
                h('button', { className: `pw-tab ${leftTab === 'waves' ? 'active' : ''}`, onClick: () => setLeftTab('waves') }, '3-Wave')
              )
            ),
            leftTab === 'tree'
              ? h(
                  'div',
                  { className: 'pw-w-sec-list' },
                  sections.map((s) => {
                    const isSub = s.canonical_section.startsWith('sec.05.2.');
                    const blkList = s.blocks || [];
                    const blanks = blkList.filter((b) => b.block_type === 'blank').length;
                    const secPending = pendingPatches.filter((p) => p.section_id === s.id).length;
                    const dotCls = s.status === 'escalated' ? 'escalated' : (s.maturity || 'SKELETON');
                    return h(
                      'button',
                      {
                        key: s.id,
                        type: 'button',
                        className: `pw-w-sec-item ${isSub ? 'sub' : ''} ${activeSec === s.canonical_section ? 'active' : ''}`,
                        onClick: () => setActiveSec(s.canonical_section),
                      },
                      h('span', { style: { display: 'flex', alignItems: 'center', gap: '6px', minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } },
                        h('span', { className: `pw-mat-dot ${dotCls}` }),
                        s.title
                      ),
                      h('span', { style: { display: 'inline-flex', gap: '3px', flexShrink: 0 } },
                        blanks > 0 ? h('span', { className: 'fa-badge fa-badge-partial', title: '待补留白' }, blanks) : null,
                        secPending > 0 ? h('span', { className: 'fa-badge fa-badge-repealed', title: '待审建议卡' }, secPending) : null
                      )
                    );
                  })
                )
              : h(
                  'div',
                  { className: 'pw-w-sec-list', style: { gap: '8px', padding: '10px' } },
                  [
                    [1, 'Wave 1 · 基础方案层'],
                    [2, 'Wave 2 · 测算评估层'],
                    [3, 'Wave 3 · 总纲收口层'],
                  ].map(([wn, wlbl]) => {
                    const wSecs = sections.filter((s) => Number(s.wave) === wn);
                    const doneCnt = wSecs.filter((s) => s.status === 'ready' || s.status === 'audited').length;
                    return h('div', { key: wn, className: 'pw-card', style: { padding: '8px 10px' } },
                      h('div', { style: { fontSize: '12px', fontWeight: 600, marginBottom: '4px' } }, wlbl),
                      h('div', { style: { fontSize: '11.5px', color: 'var(--fa-text-secondary)', marginBottom: '6px' } }, `已过门禁 ${doneCnt}/${wSecs.length}`),
                      h('button', { className: 'fa-btn fa-btn-secondary', style: { width: '100%', height: '26px', fontSize: '11.5px' }, disabled: busy, onClick: () => handleRunWave(wn) }, `执行 Wave ${wn}`)
                    );
                  }),
                  waveLogs.length > 0
                    ? h('pre', { style: { fontSize: '11px', background: '#fff', padding: '8px', borderRadius: '6px', border: '0.5px solid var(--fa-border-l2)', whiteSpace: 'pre-wrap' } }, waveLogs.join('\n'))
                    : null
                )
          ),

          // ---- Center Column: Block Co-Editing Canvas ----
          h(
            'div',
            { className: 'pw-w-center' },
            curSection
              ? h(
                  React.Fragment,
                  null,
                  h(
                    'div',
                    { className: 'pw-w-canvas-head' },
                    h('div', { style: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' } },
                      h('strong', { style: { fontSize: '14px' } }, curSection.title),
                      h('span', { className: `fa-badge ${curSection.status === 'escalated' ? 'fa-badge-repealed' : curVerify.passed === false ? 'fa-badge-partial' : 'fa-badge-active'}` },
                        curSection.status === 'escalated' ? '需人工升级' : curVerify.passed === false ? `V1–V7 报错 ${curVerify.error_count}` : 'V1–V7 门禁通过'
                      ),
                      curSection.last_context_tokens ? h('span', { className: 'fa-badge fa-badge-neutral' }, `${curSection.last_context_tokens.toLocaleString()} / 28K tok`) : null
                    ),
                    h('div', { className: 'pw-tabs' },
                      [['SKELETON', '骨架'], ['CORE', '核心'], ['FULL', '完整']].map(([mk, mlbl]) =>
                        h('button', {
                          key: mk,
                          type: 'button',
                          className: `pw-tab ${curSection.maturity === mk ? 'active' : ''}`,
                          disabled: busy,
                          onClick: () => handleSwitchMaturity(mk),
                        }, mlbl)
                      )
                    )
                  ),
                  h(
                    'div',
                    { className: 'pw-w-canvas' },
                    curSection.escalation_md
                      ? h('div', { className: 'pw-check-card causal' },
                          h('strong', null, '硬门禁 3 轮自愈升级单'),
                          h('pre', { style: { fontSize: '12px', whiteSpace: 'pre-wrap', margin: 0 } }, curSection.escalation_md)
                        )
                      : null,
                    (curSection.blocks || []).length === 0
                      ? h('div', { className: 'fa-empty-state' },
                          h('div', null, '本节尚未生成内容'),
                          h('div', { className: 'fa-actions', style: { marginTop: '10px' } },
                            h('button', { className: 'fa-btn fa-btn-secondary', disabled: busy, onClick: () => handleSwitchMaturity('SKELETON') }, '生成骨架 (0 LLM)'),
                            h('button', { className: 'fa-btn fa-btn-primary', disabled: busy, onClick: () => handleSwitchMaturity('CORE') }, '生成核心版 (Flash)')
                          )
                        )
                      : (curSection.blocks || []).map((blk) => {
                          const blkPatches = pendingPatches.filter((p) => p.block_id === blk.id);
                          const isEditing = editingBlockId === blk.id;

                          // Primitive 2: BlankBlock
                          if (blk.block_type === 'blank') {
                            const fInfo = factsByKey[blk.slot_key];
                            return h(
                              'div',
                              { key: blk.id, className: 'pw-blank-card', 'data-block-id': blk.id },
                              h('div', { className: 'pw-blank-head' },
                                h('span', null, `待补充资料留白 · ${(fInfo && fInfo.label) || blk.slot_key || '缺失槽位'}`),
                                h('span', { className: 'fa-badge fa-badge-partial' }, 'MISSING · 硬留白')
                              ),
                              h('div', { style: { fontSize: '12.5px', color: '#78350f', lineHeight: 1.6 } }, renderInteractiveProse(blk.markdown_tpl)),
                              blk.slot_key
                                ? h('div', { style: { display: 'flex', gap: '8px', alignItems: 'center' } },
                                    h('input', {
                                      className: 'fa-input',
                                      style: { width: '160px', height: '30px', background: '#fff' },
                                      placeholder: `填入 ${(fInfo && fInfo.label) || blk.slot_key}...`,
                                      value: blankInputs[blk.id] || '',
                                      onChange: (e) => setBlankInputs((prev) => ({ ...prev, [blk.id]: e.target.value })),
                                    }),
                                    h('button', {
                                      className: 'fa-btn fa-btn-primary',
                                      style: { height: '30px' },
                                      disabled: busy || !(blankInputs[blk.id] || '').trim(),
                                      onClick: () => handleTriggerSlotChange(blk.slot_key, blankInputs[blk.id]),
                                    }, '补料并解锁扩写')
                                  )
                                : null,
                              blkPatches.map((pt) =>
                                h('div', { key: pt.id, className: 'pw-patch-card' },
                                  h('div', { className: 'pw-patch-head' }, h('span', null, `解锁建议卡 · ${pt.trigger_reason}`),
                                    h('div', { className: 'fa-actions' },
                                      h('button', { className: 'fa-btn fa-btn-primary', style: { height: '26px', fontSize: '12px' }, disabled: busy, onClick: () => handleResolvePatch(pt.id, 'accept') }, '接受'),
                                      h('button', { className: 'fa-btn fa-btn-secondary', style: { height: '26px', fontSize: '12px' }, disabled: busy, onClick: () => handleResolvePatch(pt.id, 'reject') }, '拒绝')
                                    )
                                  ),
                                  h('div', { className: 'pw-diff-add' }, pt.new_rendered)
                                )
                              )
                            );
                          }

                          // Standard / Table Block Card
                          return h(
                            'div',
                            { key: blk.id, className: `pw-blk ${blk.locked ? 'locked' : ''} ${blk.stale ? 'stale' : ''}`, 'data-block-id': blk.id },
                            h(
                              'div',
                              { className: 'pw-blk-meta' },
                              h('div', { style: { display: 'flex', alignItems: 'center', gap: '6px' } },
                                h('span', { style: { fontFamily: 'monospace' } }, blk.id),
                                blk.locked || blk.owner === 'human'
                                  ? h('span', { className: 'fa-badge fa-badge-blue' }, '🔒 人工锁')
                                  : h('span', { className: 'fa-badge fa-badge-neutral' }, blk.block_type === 'table' ? '自动附表' : 'AI'),
                                blk.stale ? h('span', { className: 'fa-badge fa-badge-partial' }, `已标脏：${blk.stale_reason}`) : null
                              ),
                              blk.block_type !== 'table'
                                ? h('div', { className: 'fa-actions' },
                                    h('button', { className: 'fa-btn-link', disabled: busy, onClick: () => handleToggleLock(blk) }, blk.locked ? '解锁' : '🔒 锁定'),
                                    isEditing
                                      ? h(React.Fragment, null,
                                          h('button', { className: 'fa-btn-link', disabled: busy, onClick: () => handleSaveBlock(blk) }, `保存(v${blk.version})`),
                                          h('button', { className: 'fa-btn-link', onClick: () => setEditingBlockId('') }, '取消')
                                        )
                                      : h('button', { className: 'fa-btn-link', onClick: () => { setEditingBlockId(blk.id); setEditingTpl(blk.markdown_tpl || ''); } }, '编辑正文')
                                  )
                                : null
                            ),
                            isEditing
                              ? h('textarea', {
                                  className: 'fa-input',
                                  style: { width: '100%', minHeight: '110px', fontFamily: 'monospace', fontSize: '12.5px', lineHeight: 1.6 },
                                  value: editingTpl,
                                  onChange: (e) => setEditingTpl(e.target.value),
                                })
                              : blk.block_type === 'table'
                                ? renderMarkdownTable(blk.rendered_text)
                                : h('div', { className: 'pw-blk-prose' }, renderInteractiveProse(blk.markdown_tpl)),
                            // Primitive 4: PatchSuggestion diff card
                            blkPatches.map((pt) =>
                              h(
                                'div',
                                { key: pt.id, className: 'pw-patch-card', 'data-patch-id': pt.id },
                                h('div', { className: 'pw-patch-head' },
                                  h('span', null, `联动建议卡 · ${pt.trigger_reason}`),
                                  h('div', { className: 'fa-actions' },
                                    h('span', { className: 'fa-badge fa-badge-active' }, '人工锁保护 · 建议态'),
                                    h('button', { className: 'fa-btn fa-btn-primary', style: { height: '26px', fontSize: '12px' }, disabled: busy, onClick: () => handleResolvePatch(pt.id, 'accept') }, '接受'),
                                    h('button', { className: 'fa-btn fa-btn-secondary', style: { height: '26px', fontSize: '12px' }, disabled: busy, onClick: () => handleResolvePatch(pt.id, 'reject') }, '拒绝')
                                  )
                                ),
                                h('div', { className: 'pw-diff-del' }, String(pt.old_rendered || '').replace(/<!--[\s\S]*?-->/g, '').trim()),
                                h('div', { className: 'pw-diff-add' }, String(pt.new_rendered || '').replace(/<!--[\s\S]*?-->/g, '').trim())
                              )
                            )
                          );
                        })
                  )
                )
              : h('div', { className: 'fa-empty-state' }, '请选择左侧章节')
          ),

          // ---- Right Column: 3-Tab Inspector & Brief Drawer ----
          h(
            'div',
            { className: 'pw-w-right' },
            h(
              'div',
              { className: 'pw-w-right-tabs' },
              [
                ['brief', '审校简报'],
                ['inspector', '条款溯源'],
                ['decisions', `联动与决策 (${pendingPatches.length})`],
              ].map(([k, lbl]) =>
                h('button', { key: k, type: 'button', className: `pw-w-rtab ${rightTab === k ? 'active' : ''}`, onClick: () => setRightTab(k) }, lbl)
              )
            ),
            h(
              'div',
              { className: 'pw-w-right-body' },
              // Right Tab 1: 审校简报
              rightTab === 'brief'
                ? h(
                    'div',
                    { className: 'pw-stack' },
                    h('div', { className: 'pw-card', style: { padding: '10px' } },
                      h('div', { className: 'pw-card-head', style: { marginBottom: '6px' } },
                        h('span', { className: 'pw-card-title', style: { fontSize: '12.5px' } }, 'V1–V7 服务端硬门禁'),
                        curVerify.mandatory_coverage ? h('span', { className: 'fa-badge fa-badge-blue' }, `强条 ${curVerify.mandatory_coverage.covered}/${curVerify.mandatory_coverage.total}`) : null
                      ),
                      h('div', { className: 'pw-stack', style: { gap: '4px' } },
                        gateSummary.map((g) =>
                          h('div', { key: g.rule, className: 'pw-gate-row' },
                            h('span', { style: { fontWeight: 600 } }, g.rule),
                            h('span', { className: `fa-badge ${g.status === 'fail' ? 'fa-badge-repealed' : g.status === 'warn' ? 'fa-badge-partial' : 'fa-badge-active'}` },
                              g.status === 'fail' ? `拦截 ${g.errors}` : g.status === 'warn' ? `告警 ${g.warnings}` : '通过'
                            )
                          )
                        )
                      )
                    ),
                    // DeepSeek-V4-Pro Blind Audit & Metamorphic Actions
                    h('div', { className: 'pw-card', style: { padding: '10px' } },
                      h('div', { className: 'pw-card-head', style: { marginBottom: '6px' } }, h('span', { className: 'pw-card-title', style: { fontSize: '12.5px' } }, '高风险独立盲审 (DeepSeek-V4-Pro)')),
                      h('div', { className: 'fa-actions', style: { marginBottom: '8px' } },
                        h('button', { className: 'fa-btn fa-btn-secondary', style: { fontSize: '12px', height: '28px' }, disabled: busy, onClick: handleRunBlindAudit }, '运行强条盲重推'),
                        h('button', { className: 'fa-btn fa-btn-secondary', style: { fontSize: '12px', height: '28px' }, disabled: busy, onClick: handleRunMetamorphic }, '运行蜕变测试')
                      ),
                      brief && (brief.tier1_blind_conflicts || []).length > 0
                        ? brief.tier1_blind_conflicts.map((bc) =>
                            h('div', { key: bc.id, className: 'pw-check-card causal', style: { marginBottom: '6px', fontSize: '12px' } },
                              h('strong', null, `${bc.standard_code}#${bc.clause_no}：草稿「${bc.result}」≠ 盲审「${bc.blind_result}」`),
                              h('div', null, bc.blind_reason)
                            )
                          )
                        : h('div', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, '当前无盲重推冲突告警'),
                      metaResult
                        ? h('div', { style: { marginTop: '8px', fontSize: '11.5px', padding: '6px 8px', background: 'var(--fa-bg-sidebar)', borderRadius: '6px' } },
                            h('strong', null, `蜕变测试：${metaResult.passed}/${metaResult.total} 通过`),
                            (metaResult.cases || []).map((c) => h('div', { key: c.id }, `• ${c.title}: ${c.passed ? '✓' : '✗'}`))
                          )
                        : null
                    ),
                    // Top-5 Sensitivity + Expert Edit Rate
                    brief && (brief.tier5_sensitivity_top5 || []).length > 0
                      ? h('div', { className: 'pw-card', style: { padding: '10px' } },
                          h('div', { className: 'pw-card-title', style: { fontSize: '12.5px', marginBottom: '6px' } }, '敏感性 Top-5'),
                          brief.tier5_sensitivity_top5.slice(0, 5).map((s, i) =>
                            h('div', { key: s.fact_key, style: { fontSize: '11.5px', padding: '3px 0', color: 'var(--fa-text-secondary)' } }, `${i + 1}. ${s.label} (±10% → 波动 ±${s.max_rel_pct !== undefined ? s.max_rel_pct : 0}%)`)
                          )
                        )
                      : null,
                    brief && (brief.tier7_expert_edit_rates || []).length > 0
                      ? h('div', { className: 'pw-card', style: { padding: '10px' } },
                          h('div', { className: 'pw-card-title', style: { fontSize: '12.5px', marginBottom: '6px' } }, '按章专家改动率（字/千字）'),
                          brief.tier7_expert_edit_rates.slice(0, 8).map((er) =>
                            h('div', { key: er.canonical_section, style: { display: 'flex', justifyContent: 'space-between', fontSize: '11.5px', padding: '2px 0' } },
                              h('span', null, er.title),
                              h('strong', null, er.expert_edit_rate === null || er.expert_edit_rate === undefined ? '—' : `${er.expert_edit_rate}`)
                            )
                          )
                        )
                      : null
                  )
                : // Right Tab 2: 条款溯源 + SlotChip 变更 + std_query 查标
                rightTab === 'inspector'
                ? h(
                    'div',
                    { className: 'pw-stack' },
                    inspector && inspector.kind === 'slot'
                      ? h(
                          'div',
                          { className: 'pw-card', style: { padding: '10px' } },
                          h('div', { className: 'pw-card-head', style: { marginBottom: '6px' } },
                            h('span', { className: 'pw-card-title', style: { fontSize: '13px' } }, `槽位溯源 · ${(inspector.info && inspector.info.label) || inspector.key}`),
                            h('span', { className: 'fa-badge fa-badge-blue' }, `${inspector.ns}.${inspector.key}`)
                          ),
                          inspector.ns === 'computed'
                            ? h('div', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } },
                                h('div', null, `当前计算值：${inspector.info && inspector.info.value} ${(inspector.info && inspector.info.unit) || ''}`),
                                h('div', { style: { marginTop: '4px' } }, `公式：${(inspector.info && inspector.info.formula_expr) || '查表派生'}`)
                              )
                            : h('div', { className: 'pw-stack', style: { gap: '8px' } },
                                inspector.fullKey.startsWith('tech.')
                                  ? h('select', { className: 'fa-input', value: slotEditVal, onChange: (e) => setSlotEditVal(e.target.value) },
                                      ((inspector.info && inspector.info.allowed_values) || []).map((opt) => h('option', { key: opt, value: opt }, opt))
                                    )
                                  : h('input', { className: 'fa-input', value: slotEditVal, onChange: (e) => setSlotEditVal(e.target.value), placeholder: '输入新取值...' }),
                                h('button', {
                                  className: 'fa-btn fa-btn-primary',
                                  disabled: busy,
                                  onClick: () => handleTriggerSlotChange(inspector.fullKey, slotEditVal),
                                }, '应用变更并全局联动')
                              )
                        )
                      : null,
                    inspector && inspector.kind === 'clause'
                      ? h(
                          'div',
                          { className: 'pw-card', style: { padding: '10px' } },
                          h('div', { className: 'pw-card-head', style: { marginBottom: '6px' } },
                            h('span', { className: 'pw-card-title', style: { fontSize: '12.5px', fontFamily: 'monospace' } }, `${inspector.standard_code}#${inspector.clause_no}`),
                            h('button', {
                              className: 'fa-btn-link',
                              onClick: () => {
                                const anchor = `[^std:${inspector.standard_code}#${inspector.clause_no} "${inspector.quote || (inspector.bundle && inspector.bundle.body_text || '').slice(0, 30)}"]`;
                                navigator.clipboard && navigator.clipboard.writeText(anchor);
                                showToast('已复制引文锚点');
                              },
                            }, '复制引文')
                          ),
                          inspector.loading
                            ? h('div', { style: { fontSize: '12px' } }, '加载权威条款...')
                            : inspector.bundle
                              ? h('div', { className: 'pw-stack', style: { gap: '8px', fontSize: '12px' } },
                                  h('div', { style: { lineHeight: 1.6 } }, inspector.bundle.body_text),
                                  inspector.bundle.commentary_text
                                    ? h('div', { style: { padding: '6px 8px', background: 'var(--fa-bg-sidebar)', borderRadius: '6px', color: 'var(--fa-text-secondary)' } },
                                        h('strong', null, '条文说明：'), inspector.bundle.commentary_text.slice(0, 260)
                                      )
                                    : null,
                                  inspector.bundle.doc_id
                                    ? h('div', null,
                                        h('div', { style: { fontSize: '11.5px', color: 'var(--fa-text-tertiary)', marginBottom: '4px' } }, `PDF 原件第 ${inspector.bundle.page_start || 1} 页`),
                                        h('iframe', {
                                          className: 'pw-pdf-frame',
                                          title: '标准原件 PDF 预览',
                                          src: `/api/feasi/file?kind=standard&id=${encodeURIComponent(inspector.bundle.doc_id)}#page=${inspector.bundle.page_start || 1}`,
                                        })
                                      )
                                    : null
                                )
                              : h('div', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, inspector.error || inspector.quote)
                        )
                      : null,
                    // Quick std_query search box
                    h('div', { className: 'pw-card', style: { padding: '10px' } },
                      h('div', { className: 'pw-card-title', style: { fontSize: '12.5px', marginBottom: '6px' } }, '双层标准 FTS5 快捷查标'),
                      h('div', { style: { display: 'flex', gap: '6px' } },
                        h('input', {
                          className: 'fa-input',
                          style: { flex: 1, height: '28px', fontSize: '12px' },
                          placeholder: '如：中学主要教学用房层数',
                          value: stdSearchQ,
                          onChange: (e) => setStdSearchQ(e.target.value),
                          onKeyDown: (e) => { if (e.key === 'Enter') handleStdSearch(); },
                        }),
                        h('button', { className: 'fa-btn fa-btn-secondary', style: { height: '28px', fontSize: '12px' }, onClick: handleStdSearch }, '查标')
                      ),
                      stdSearchRes.map((cl) =>
                        h('div', {
                          key: cl.id,
                          style: { marginTop: '6px', padding: '6px 8px', border: '0.5px solid var(--fa-border-l1)', borderRadius: '6px', fontSize: '11.5px', cursor: 'pointer' },
                          onClick: () => setInspector({ kind: 'clause', loading: false, standard_code: cl.standard_code, clause_no: cl.clause_no, bundle: cl }),
                        },
                          h('div', { style: { fontWeight: 600, fontFamily: 'monospace' } }, `${cl.standard_code}#${cl.clause_no} (p.${cl.page_start || 1})`),
                          h('div', { style: { color: 'var(--fa-text-secondary)', marginTop: '2px' } }, String(cl.body_text || '').slice(0, 90))
                        )
                      )
                    )
                  )
                : // Right Tab 3: 联动与决策
                h(
                    'div',
                    { className: 'pw-stack' },
                    pendingPatches.length > 0
                      ? h('div', { className: 'pw-card', style: { padding: '10px' } },
                          h('div', { className: 'pw-card-title', style: { fontSize: '12.5px', marginBottom: '6px' } }, `待审联动建议卡 (${pendingPatches.length})`),
                          pendingPatches.map((pt) =>
                            h('div', { key: pt.id, style: { padding: '6px 0', borderBottom: '0.5px solid var(--fa-border-l1)', fontSize: '12px' } },
                              h('div', { style: { fontWeight: 600 } }, pt.trigger_reason),
                              h('div', { className: 'fa-actions', style: { marginTop: '4px' } },
                                h('button', { className: 'fa-btn-link', disabled: busy, onClick: () => handleResolvePatch(pt.id, 'accept') }, '接受'),
                                h('button', { className: 'fa-btn-link danger', disabled: busy, onClick: () => handleResolvePatch(pt.id, 'reject') }, '拒绝')
                              )
                            )
                          )
                        )
                      : null,
                    importedComments
                      ? h('div', { className: 'pw-card', style: { padding: '10px', fontSize: '12px' } },
                          h('div', { className: 'pw-card-title', style: { fontSize: '12.5px', marginBottom: '4px' } }, `Word 批注回读 (${importedComments.comments_count || 0})`),
                          importedComments.has_tracked_revisions ? h('div', { className: 'fa-badge fa-badge-repealed' }, `检测到 ${importedComments.revisions_warning.length} 处正文修订，未自动合并`) : null,
                          (importedComments.imported_comments || []).map((c) =>
                            h('div', { key: c.comment_id, style: { padding: '4px 0', borderBottom: '0.5px solid var(--fa-border-l1)' } }, `[${c.author}] ${c.comment_text} → ${c.block_id || c.canonical_section}`)
                          )
                        )
                      : null,
                    exportsList.length > 0
                      ? h('div', { className: 'pw-card', style: { padding: '10px', fontSize: '12px' } },
                          h('div', { className: 'pw-card-title', style: { fontSize: '12.5px', marginBottom: '6px' } }, '报批 Word 导出记录'),
                          exportsList.slice(0, 5).map((ex) =>
                            h('div', { key: ex.id, style: { display: 'flex', justifyContent: 'space-between', padding: '4px 0', borderBottom: '0.5px solid var(--fa-border-l1)' } },
                              h('span', null, `v${ex.ledger_version} · ${formatBeijingTime(ex.created_at)}`),
                              h('a', { className: 'fa-btn-link', href: `/api/feasi/file?kind=export&id=${encodeURIComponent(ex.id)}&download=1`, target: '_blank', rel: 'noreferrer' }, '下载 .docx')
                            )
                          )
                        )
                      : null,
                    h('div', { className: 'pw-card', style: { padding: '10px' } },
                      h('div', { className: 'pw-card-title', style: { fontSize: '12.5px', marginBottom: '6px' } }, `decisions.log 决策时间线 (${decisions.length})`),
                      decisions.slice(-12).reverse().map((d) =>
                        h('div', { key: d.id, style: { fontSize: '11.5px', padding: '4px 0', borderBottom: '0.5px solid var(--fa-border-l1)' } },
                          h('strong', { style: { fontFamily: 'monospace', marginRight: '5px' } }, d.decision_code),
                          d.summary
                        )
                      )
                    )
                  )
            )
          )
        ),

        // Data Request Modal inside Writing Workbench
        dataReqOpen
          ? h(
              'div',
              { className: 'fa-modal-backdrop', onClick: (e) => { if (e.target === e.currentTarget) setDataReqOpen(false); } },
              h(
                'div',
                { className: 'fa-modal-card', style: { maxWidth: '600px' } },
                h('div', { className: 'fa-modal-head' }, h('span', null, `客户提资单 (${dataReq.length} 项待补)`), h('button', { className: 'fa-icon-close', onClick: () => setDataReqOpen(false) }, h(CloseIcon))),
                h('div', { className: 'fa-modal-body' },
                  dataReq.length === 0
                    ? h('div', { className: 'fa-empty-state' }, '无缺失资料项')
                    : dataReq.map((d, i) => h('div', { key: d.fact_key, style: { padding: '6px 0', borderBottom: '0.5px solid var(--fa-border-l1)', fontSize: '12.5px' } },
                        h('strong', null, `${i + 1}. [${d.priority}] ${d.label}`),
                        h('div', { style: { fontSize: '12px', color: 'var(--fa-text-secondary)' } }, d.customer_purpose)
                      ))
                ),
                h('div', { className: 'fa-modal-foot' }, h('button', { className: 'fa-btn fa-btn-primary', onClick: () => setDataReqOpen(false) }, '关闭'))
              )
            )
          : null
      );
    }

    /* __P3_COMPONENTS_END__ */

    exports.name = 'feasi-archive-ui';
    exports.inject = ['slots', 'connection'];
    exports.apply = function apply(ctx) {
      ctx.slots.inject('main', () =>
        ctx.slots.register(
          {
            name: 'main',
            key: PANEL_ID,
            inject: () => ({ connection: ctx.connection }),
          },
          ArchiveStudioPage
        )
      );
      ctx.slots.inject('sidebar.panellist', () =>
        ctx.slots.register(
          {
            name: 'sidebar.panellist',
            id: PANEL_ID,
            order: 5,
            label: () => '推演写作',
          },
          ArchivePanelIcon
        )
      );
    };

    return module.exports;
  },
  meta: () => ({
    stylesheets: {
      'src/client/feasi.css': {
        text: () => `
.fa-root, .fa-root *, .fa-root *::before, .fa-root *::after {
  box-sizing: border-box;
}
.fa-root {
  --fa-bg-base: var(--dsw-alias-bg-base, #ffffff);
  --fa-bg-sidebar: var(--dsw-static-neutral-bluish-50, #f9fafb);
  --fa-bg-module: var(--dsw-alias-bg-module-platform, #f1f3f5);
  --fa-bg-hover: var(--dsw-alias-interactive-bg-hover, rgba(38,49,72,0.055));
  --fa-border-l1: var(--dsw-alias-border-l1, rgba(0,0,0,0.05));
  --fa-border-l2: var(--dsw-alias-border-l2, rgba(0,0,0,0.10));
  --fa-border-l3: var(--dsw-alias-border-l3, rgba(0,0,0,0.14));
  --fa-text-primary: var(--dsw-alias-label-primary, #0f1115);
  --fa-text-secondary: var(--dsw-alias-label-secondary, #61666b);
  --fa-text-tertiary: var(--dsw-alias-label-tertiary, #81858c);
  --fa-brand-ink: var(--dsw-alias-button-primary-fill, #0f1115);
  --fa-brand-fg: var(--dsw-alias-label-primary-foreground, #ffffff);
  --fa-ds-blue: var(--dsw-alias-link, #4176e6);
  --fa-ds-blue-50: #edf3fe;
  --fa-green: #16a34a;
  --fa-green-bg: #e6faed;
  --fa-amber: #c27803;
  --fa-amber-bg: #fef5e7;
  --fa-red: #dc2626;
  --fa-red-bg: #fef2f2;
  --fa-yellow: #a16207;
  --fa-yellow-bg: #fdf6dc;
  display: flex;
  width: 100%;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  overflow-x: hidden;
  background: var(--fa-bg-base);
  color: var(--fa-text-primary);
  font-size: 13px;
  line-height: 1.5;
}
body[data-ds-dark-theme] .fa-root {
  --fa-bg-sidebar: var(--dsw-alias-bg-layer-1, #232324);
  --fa-ds-blue-50: rgba(65,118,230,0.16);
  --fa-green-bg: rgba(34,197,94,0.14);
  --fa-amber-bg: rgba(245,158,11,0.14);
  --fa-red-bg: rgba(239,68,68,0.14);
}
.fa-left {
  width: 320px;
  flex-shrink: 0;
  background: var(--fa-bg-sidebar);
  border-right: 0.5px solid var(--fa-border-l2);
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.fa-ku-wrap { display: flex; flex-direction: column; gap: 14px; }
.fa-ku-group { display: flex; flex-direction: column; gap: 8px; }
.fa-ku-group-title { font-size: 13px; font-weight: 600; color: var(--fa-text-primary); padding: 2px 0; }
.fa-ku-fold > summary { list-style: none; display: flex; align-items: center; gap: 6px; padding: 8px 12px; border: 0.5px solid var(--fa-border-l2); border-radius: 10px; background: var(--fa-bg-sidebar); }
.fa-ku-fold[open] > summary { margin-bottom: 8px; }
.fa-ku-main { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.fa-ku-cond { font-size: 11.5px; color: var(--fa-text-secondary); word-break: break-word; }
.fa-ku-quote { font-size: 12px; color: var(--fa-text-secondary); line-height: 1.5; word-break: break-word; }
.fa-ku-vnote { font-size: 11.5px; color: var(--fa-amber); margin-top: 4px; word-break: break-word; }
.fa-ku-qt-card { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; padding: 12px 14px; background: var(--fa-bg-base); max-width: 100%; overflow: hidden; }
.fa-ku-qt-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.fa-ku-qt-filters { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 8px; }
.fa-ku-qt-notes { font-size: 11.5px; color: var(--fa-text-tertiary); margin-top: 6px; line-height: 1.5; }
.fa-qt-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.fa-qt-table th, .fa-qt-table td { padding: 7px 10px; white-space: nowrap; }
.fa-qt-table td:first-child, .fa-qt-table th:first-child { white-space: normal; min-width: 140px; max-width: 260px; word-break: break-word; }

@media (max-width: 1366px) {
  .fa-left { width: 240px; }
  .fa-detail-header { padding: 12px 16px 10px; }
  .fa-tabs-bar { padding: 0 16px; }
}
.fa-nav { width: 204px; flex-shrink: 0; background: var(--fa-bg-sidebar); border-right: 0.5px solid var(--fa-border-l2); display: flex; flex-direction: column; padding: 14px 8px; gap: 2px; overflow-y: auto; }
.fa-nav-title { font-size: 13px; font-weight: 600; color: var(--fa-text-primary); padding: 2px 10px 10px; }
.fa-nav-group { display: flex; flex-direction: column; }
.fa-nav-head { height: 34px; border: none; background: transparent; border-radius: 8px; padding: 0 8px; display: flex; align-items: center; gap: 6px; font: inherit; font-size: 13px; font-weight: 500; color: var(--fa-text-primary); cursor: pointer; text-align: left; }
.fa-nav-head:hover { background: var(--fa-bg-hover); }
.fa-nav-head.disabled { color: var(--fa-text-tertiary); cursor: default; }
.fa-nav-head.disabled:hover { background: transparent; }
.fa-nav-head-label { flex: 1; min-width: 0; }
.fa-nav-chev { color: var(--fa-text-tertiary); transition: transform .15s ease; flex-shrink: 0; }
.fa-nav-chev.open { transform: rotate(90deg); }
.fa-nav-soon { font-size: 10.5px; color: var(--fa-text-tertiary); background: var(--fa-bg-module); border-radius: 999px; padding: 1px 6px; }
.fa-nav-items { display: flex; flex-direction: column; gap: 1px; padding: 2px 0 6px; }
.fa-nav-sub { display: flex; flex-direction: column; gap: 1px; }
.fa-nav-row { display: flex; align-items: center; height: 30px; border-radius: 7px; padding: 0 6px 0 14px; color: var(--fa-text-secondary); }
.fa-nav-row.fa-nav-l3 { padding-left: 24px; height: 28px; font-size: 12.5px; }
.fa-nav-row.fa-nav-l4 { padding-left: 42px; height: 27px; font-size: 12px; }
.fa-nav-row:hover { background: var(--fa-bg-hover); color: var(--fa-text-primary); }
.fa-nav-row.active { background: var(--fa-bg-module); color: var(--fa-text-primary); font-weight: 600; }
.fa-nav-exp { width: 18px; height: 18px; border: none; background: transparent; display: inline-flex; align-items: center; justify-content: center; cursor: pointer; padding: 0; color: var(--fa-text-tertiary); flex-shrink: 0; }
.fa-nav-dot { width: 14px; flex-shrink: 0; }
.fa-nav-btn { flex: 1; min-width: 0; height: 100%; border: none; background: transparent; color: inherit; font: inherit; cursor: pointer; display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 0 4px; text-align: left; }
.fa-nav-trunc { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fa-nav-count { font-size: 11px; color: var(--fa-text-tertiary); font-weight: 400; font-variant-numeric: tabular-nums; flex-shrink: 0; }

.fa-page-head { padding: 14px 20px 6px; display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-shrink: 0; }
.fa-bc { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; min-width: 0; }
.fa-bc-seg { border: none; background: transparent; font: inherit; font-size: 14.5px; font-weight: 500; color: var(--fa-text-secondary); cursor: pointer; padding: 2px 5px; border-radius: 6px; }
.fa-bc-seg:hover { background: var(--fa-bg-hover); color: var(--fa-text-primary); }
.fa-bc-seg.cur { color: var(--fa-text-primary); font-weight: 600; cursor: default; }
.fa-bc-seg.cur:hover { background: transparent; }
.fa-bc-sep { color: var(--fa-text-tertiary); font-size: 13px; }
.fa-left-top.fa-page-toolbar { padding: 6px 20px 10px; background: transparent; }
.fa-toolbar-line { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.fa-toolbar-line .fa-search-wrap { width: 260px; flex: 0 1 260px; }

.fa-page-body { flex: 1; min-height: 0; overflow-y: auto; padding: 12px 20px 88px; display: flex; flex-direction: column; gap: 14px; }
.fa-folder-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px; }
.fa-folder-card { position: relative; display: flex; align-items: center; gap: 11px; padding: 12px 14px; border-radius: 10px; border: 0.5px solid var(--fa-border-l2); background: var(--fa-bg-base); cursor: pointer; transition: border-color .12s, background .12s; min-width: 0; }
.fa-folder-card:hover { background: var(--fa-bg-sidebar); border-color: var(--fa-border-l3); }
.fa-folder-ico { width: 34px; height: 34px; border-radius: 8px; background: var(--fa-ds-blue-50); color: var(--fa-ds-blue); display: flex; align-items: center; justify-content: center; flex-shrink: 0; }
.fa-folder-ico.amber { background: var(--fa-amber-bg); color: var(--fa-amber); }
.fa-folder-ico.green { background: var(--fa-green-bg); color: var(--fa-green); }
.fa-folder-info { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.fa-folder-name { font-size: 13px; font-weight: 500; color: var(--fa-text-primary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fa-folder-meta { font-size: 11.5px; color: var(--fa-text-tertiary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-variant-numeric: tabular-nums; }
.fa-folder-del { position: absolute; top: 6px; right: 6px; width: 20px; height: 20px; border: none; border-radius: 5px; background: transparent; color: var(--fa-text-tertiary); cursor: pointer; font-size: 14px; display: flex; align-items: center; justify-content: center; }
.fa-folder-del:hover { background: var(--fa-red-bg); color: var(--fa-red); }

.fa-table-card { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; overflow: hidden; }
.fa-list-table { width: 100%; border-collapse: collapse; table-layout: fixed; font-size: 12.5px; }
.fa-list-table th { text-align: left; font-weight: 500; color: var(--fa-text-secondary); background: var(--fa-bg-sidebar); padding: 8px 12px; border-bottom: 0.5px solid var(--fa-border-l2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.fa-list-table td { padding: 9px 12px; border-bottom: 0.5px solid var(--fa-border-l1); vertical-align: middle; overflow: hidden; text-overflow: ellipsis; }
.fa-list-table tbody tr { cursor: pointer; }
.fa-list-table tbody tr:hover td { background: var(--fa-bg-hover); }
.fa-list-table tbody tr:last-child td { border-bottom: none; }
.fa-lt-name { font-weight: 500; color: var(--fa-text-primary); word-break: break-word; }
.fa-lt-sub { color: var(--fa-text-secondary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.fa-lt-badges { display: flex; flex-wrap: wrap; gap: 4px; }
.fa-crumb { display: flex; align-items: center; gap: 10px; padding: 10px 20px; border-bottom: 0.5px solid var(--fa-border-l1); flex-shrink: 0; font-size: 12.5px; min-width: 0; }
.fa-crumb-back { border: none; background: transparent; color: var(--fa-ds-blue); font: inherit; font-size: 12.5px; cursor: pointer; padding: 2px 6px; border-radius: 6px; white-space: nowrap; }
.fa-crumb-back:hover { background: var(--fa-ds-blue-50); }
.fa-crumb-path { flex: 1; min-width: 0; display: flex; align-items: center; gap: 6px; color: var(--fa-text-secondary); overflow: hidden; }
.fa-crumb-link { cursor: pointer; white-space: nowrap; }
.fa-crumb-link:hover { color: var(--fa-text-primary); }
.fa-crumb-sep { color: var(--fa-text-tertiary); }
.fa-crumb-cur { color: var(--fa-text-primary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fa-crumb-nav { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
.fa-crumb-idx { font-size: 12px; color: var(--fa-text-tertiary); font-variant-numeric: tabular-nums; }
.fa-ku-wrap { display: flex; flex-direction: column; gap: 14px; }
.fa-ku-group { display: flex; flex-direction: column; gap: 8px; }
.fa-ku-group-title { font-size: 13px; font-weight: 600; color: var(--fa-text-primary); padding: 2px 0; }
.fa-ku-fold > summary { list-style: none; display: flex; align-items: center; gap: 6px; padding: 8px 12px; border: 0.5px solid var(--fa-border-l2); border-radius: 10px; background: var(--fa-bg-sidebar); }
.fa-ku-fold[open] > summary { margin-bottom: 8px; }
.fa-ku-main { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.fa-ku-cond { font-size: 11.5px; color: var(--fa-text-secondary); word-break: break-word; }
.fa-ku-quote { font-size: 12px; color: var(--fa-text-secondary); line-height: 1.5; word-break: break-word; }
.fa-ku-vnote { font-size: 11.5px; color: var(--fa-amber); margin-top: 4px; word-break: break-word; }
.fa-ku-qt-card { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; padding: 12px 14px; background: var(--fa-bg-base); max-width: 100%; overflow: hidden; }
.fa-ku-qt-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.fa-ku-qt-filters { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 8px; }
.fa-ku-qt-notes { font-size: 11.5px; color: var(--fa-text-tertiary); margin-top: 6px; line-height: 1.5; }
.fa-qt-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.fa-qt-table th, .fa-qt-table td { padding: 7px 10px; white-space: nowrap; }
.fa-qt-table td:first-child, .fa-qt-table th:first-child { white-space: normal; min-width: 140px; max-width: 260px; word-break: break-word; }

@media (max-width: 1366px) {
  .fa-nav { width: 186px; }
}
.fa-left-top {
  padding: 12px 12px 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-bottom: 0.5px solid var(--fa-border-l1);
}
.fa-segmented {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  padding: 3px;
  background: var(--fa-bg-module);
  border-radius: 10px;
  gap: 2px;
}
.fa-seg-btn {
  min-width: 0;
  border: none;
  background: transparent;
  border-radius: 7px;
  height: 29px;
  padding: 0 6px;
  font: inherit;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--fa-text-secondary);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  white-space: nowrap;
  overflow: hidden;
}
.fa-seg-btn.active {
  background: var(--fa-bg-base);
  color: var(--fa-text-primary);
  box-shadow: 0 1px 2px rgba(15,17,21,0.06);
}
.fa-seg-count { font-size: 11px; color: var(--fa-text-tertiary); font-variant-numeric: tabular-nums; font-weight: 400; }
.fa-search-row { display: flex; gap: 6px; align-items: center; }
.fa-search-wrap { position: relative; flex: 1; min-width: 0; }
.fa-search-icon { position: absolute; left: 10px; top: 50%; transform: translateY(-50%); color: var(--fa-text-tertiary); pointer-events: none; }
.fa-search-input {
  width: 100%;
  height: 32px;
  padding: 0 10px 0 30px;
  border: 0.5px solid var(--fa-border-l2);
  border-radius: 8px;
  background: var(--fa-bg-base);
  color: var(--fa-text-primary);
  font: inherit;
  font-size: 12.5px;
  outline: none;
}
.fa-search-input:focus { border-color: var(--fa-ds-blue); }
.fa-btn {
  height: 32px;
  padding: 0 12px;
  border-radius: 8px;
  font: inherit;
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  white-space: nowrap;
  flex-shrink: 0;
}
.fa-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.fa-btn-primary { background: var(--fa-brand-ink); color: var(--fa-brand-fg); border: 0.5px solid var(--fa-brand-ink); }
.fa-btn-primary:hover:not(:disabled) { opacity: 0.88; }
.fa-btn-secondary { background: var(--fa-bg-base); color: var(--fa-text-primary); border: 0.5px solid var(--fa-border-l2); }
.fa-btn-secondary:hover:not(:disabled) { background: var(--fa-bg-hover); }
.fa-btn-danger { background: var(--fa-bg-base); color: var(--fa-text-secondary); border: 0.5px solid var(--fa-border-l2); }
.fa-btn-danger:hover:not(:disabled) { background: var(--fa-red-bg); color: var(--fa-red); border-color: rgba(220,38,38,0.28); }
.fa-btn-sm { height: 26px; padding: 0 9px; font-size: 12px; border-radius: 6px; }
.fa-filter-row { display: flex; gap: 5px; flex-wrap: wrap; align-items: center; flex-shrink: 0; }
.fa-filter-selects { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 5px; }
.fa-mini-select {
  min-width: 0;
  width: 100%;
  height: 26px;
  padding: 0 6px;
  border: 0.5px solid var(--fa-border-l2);
  border-radius: 6px;
  background: var(--fa-bg-base);
  color: var(--fa-text-primary);
  font: inherit;
  font-size: 11.5px;
  outline: none;
}
.fa-filter-pill {
  border: 0.5px solid transparent;
  background: transparent;
  color: var(--fa-text-secondary);
  font: inherit;
  font-size: 12px;
  height: 24px;
  padding: 0 8px;
  border-radius: 999px;
  cursor: pointer;
  white-space: nowrap;
}
.fa-filter-pill:hover { background: var(--fa-bg-hover); color: var(--fa-text-primary); }
.fa-filter-pill.active { background: var(--fa-bg-base); color: var(--fa-text-primary); border-color: var(--fa-border-l2); font-weight: 500; }
.fa-chap-picker { display: flex; flex-wrap: wrap; gap: 5px; padding: 6px 8px; border: 0.5px solid var(--fa-border-l2); border-radius: 8px; background: var(--fa-bg-base); }
.fa-list-scroll { flex: 1; overflow-y: auto; padding: 8px 10px 16px; display: flex; flex-direction: column; gap: 3px; }
.fa-item-card {
  padding: 10px 11px;
  border-radius: 10px;
  border: 0.5px solid transparent;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.fa-item-card:hover { background: var(--fa-bg-hover); }
.fa-item-card.selected { background: var(--fa-bg-base); border-color: var(--fa-border-l2); box-shadow: 0 1px 2px rgba(15,17,21,0.04); }
.fa-item-title { font-size: 13px; font-weight: 500; color: var(--fa-text-primary); line-height: 1.4; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.fa-item-meta { display: flex; align-items: center; justify-content: space-between; gap: 6px; font-size: 11.5px; color: var(--fa-text-tertiary); }
.fa-item-code { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-variant-numeric: tabular-nums; min-width: 0; }
.fa-badge { display: inline-flex; align-items: center; height: 20px; padding: 0 7px; border-radius: 999px; font-size: 11px; font-weight: 500; white-space: nowrap; flex-shrink: 0; font-variant-numeric: tabular-nums; }
.fa-badge-active { background: var(--fa-green-bg); color: var(--fa-green); }
.fa-badge-partial { background: var(--fa-amber-bg); color: var(--fa-amber); }
.fa-badge-repealed { background: var(--fa-red-bg); color: var(--fa-red); }
.fa-badge-neutral { background: var(--fa-bg-module); color: var(--fa-text-secondary); }
.fa-badge-blue { background: var(--fa-ds-blue-50); color: var(--fa-ds-blue); }
.fa-src-pill { display: inline-flex; align-items: center; height: 20px; padding: 0 7px; border-radius: 5px; font-size: 11px; font-weight: 500; white-space: nowrap; flex-shrink: 0; }
.fa-src-yellow { background: var(--fa-yellow-bg); color: var(--fa-yellow); }
.fa-src-green { background: var(--fa-green-bg); color: var(--fa-green); }
.fa-src-cyan { background: var(--fa-ds-blue-50); color: var(--fa-ds-blue); }
.fa-src-gray { background: var(--fa-bg-module); color: var(--fa-text-secondary); }
.fa-right { flex: 1; min-width: 0; overflow-x: hidden; display: flex; flex-direction: column; background: var(--fa-bg-base); }
.fa-detail-header { padding: 14px 20px 12px; border-bottom: 0.5px solid var(--fa-border-l2); display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; flex-shrink: 0; }
.fa-title-group { min-width: 0; flex: 1 1 320px; display: flex; flex-direction: column; gap: 6px; }
.fa-detail-title { margin: 0; font-size: 16px; font-weight: 600; color: var(--fa-text-primary); line-height: 1.35; word-break: break-word; }
.fa-subrow { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; font-size: 12px; color: var(--fa-text-secondary); font-variant-numeric: tabular-nums; }
.fa-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; flex-shrink: 0; }
.fa-tabs-bar { display: flex; align-items: center; gap: 16px; row-gap: 0; padding: 0 20px; border-bottom: 0.5px solid var(--fa-border-l2); flex-wrap: wrap; flex-shrink: 0; }
.fa-tab-btn { position: relative; height: 38px; border: none; background: transparent; font: inherit; font-size: 13px; font-weight: 500; color: var(--fa-text-secondary); cursor: pointer; padding: 0 2px; display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; flex-shrink: 0; }
.fa-tab-btn.active { color: var(--fa-text-primary); }
.fa-tab-btn.active::after { content: ""; position: absolute; left: 0; right: 0; bottom: -0.5px; height: 2px; background: var(--fa-brand-ink); border-radius: 2px 2px 0 0; }
.fa-tab-num { font-size: 11px; color: var(--fa-text-tertiary); font-variant-numeric: tabular-nums; }
.fa-body-wrap { flex: 1; min-height: 0; display: flex; overflow: hidden; position: relative; }
.fa-detail-scroll { flex: 1; min-width: 0; overflow-y: auto; overflow-x: hidden; padding: 18px 20px 88px; display: flex; flex-direction: column; gap: 16px; }
.fa-ku-wrap { display: flex; flex-direction: column; gap: 14px; }
.fa-ku-group { display: flex; flex-direction: column; gap: 8px; }
.fa-ku-group-title { font-size: 13px; font-weight: 600; color: var(--fa-text-primary); padding: 2px 0; }
.fa-ku-fold > summary { list-style: none; display: flex; align-items: center; gap: 6px; padding: 8px 12px; border: 0.5px solid var(--fa-border-l2); border-radius: 10px; background: var(--fa-bg-sidebar); }
.fa-ku-fold[open] > summary { margin-bottom: 8px; }
.fa-ku-main { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.fa-ku-cond { font-size: 11.5px; color: var(--fa-text-secondary); word-break: break-word; }
.fa-ku-quote { font-size: 12px; color: var(--fa-text-secondary); line-height: 1.5; word-break: break-word; }
.fa-ku-vnote { font-size: 11.5px; color: var(--fa-amber); margin-top: 4px; word-break: break-word; }
.fa-ku-qt-card { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; padding: 12px 14px; background: var(--fa-bg-base); max-width: 100%; overflow: hidden; }
.fa-ku-qt-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.fa-ku-qt-filters { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 8px; }
.fa-ku-qt-notes { font-size: 11.5px; color: var(--fa-text-tertiary); margin-top: 6px; line-height: 1.5; }
.fa-qt-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.fa-qt-table th, .fa-qt-table td { padding: 7px 10px; white-space: nowrap; }
.fa-qt-table td:first-child, .fa-qt-table th:first-child { white-space: normal; min-width: 140px; max-width: 260px; word-break: break-word; }

@media (max-width: 1366px) {
  .fa-detail-scroll { padding: 14px 16px 68px; }
}
.fa-detail-scroll > * { flex-shrink: 0; max-width: 100%; }
.fa-strip { padding: 11px 14px; border-radius: 10px; display: flex; flex-direction: column; gap: 5px; font-size: 12.5px; line-height: 1.55; }
.fa-strip.repealed { background: var(--fa-red-bg); border: 0.5px solid rgba(220,38,38,0.22); }
.fa-strip.partial { background: var(--fa-amber-bg); border: 0.5px solid rgba(194,120,3,0.24); }
.fa-strip.info { background: var(--fa-ds-blue-50); border: 0.5px solid rgba(65,118,230,0.22); }
.fa-strip-head { font-weight: 600; }
.fa-strip.repealed .fa-strip-head { color: var(--fa-red); }
.fa-strip.partial .fa-strip-head { color: var(--fa-amber); }
.fa-meta-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); border: 0.5px solid var(--fa-border-l2); border-radius: 10px; overflow: hidden; }
.fa-meta-cell { padding: 10px 13px; border-right: 0.5px solid var(--fa-border-l1); border-bottom: 0.5px solid var(--fa-border-l1); display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.fa-meta-cell:nth-child(3n) { border-right: none; }
.fa-meta-full { grid-column: 1 / -1; border-right: none; }
.fa-meta-label { font-size: 11.5px; color: var(--fa-text-tertiary); }
.fa-meta-val { font-size: 13px; color: var(--fa-text-primary); font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fa-summary-box { padding: 11px 14px; border: 0.5px solid var(--fa-border-l2); border-radius: 10px; background: var(--fa-bg-sidebar); font-size: 12.5px; line-height: 1.6; }
.fa-warn-text { color: var(--fa-amber); }
.fa-link-btn { border: none; background: transparent; padding: 0; font: inherit; font-weight: 500; color: var(--fa-ds-blue); cursor: pointer; text-align: left; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fa-link-btn:hover { text-decoration: underline; text-decoration-style: dotted; text-underline-offset: 3px; }
.fa-sec-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
.fa-sec-title { font-size: 13px; font-weight: 600; margin: 0; }
.fa-table-wrap { width: 100%; max-width: 100%; border: 0.5px solid var(--fa-border-l2); border-radius: 10px; overflow-x: auto; }
.fa-table { width: 100%; border-collapse: collapse; font-size: 12.5px; font-variant-numeric: tabular-nums; }
.fa-table th { text-align: left; font-weight: 500; color: var(--fa-text-secondary); background: var(--fa-bg-sidebar); padding: 9px 12px; border-bottom: 0.5px solid var(--fa-border-l2); white-space: nowrap; }
.fa-table td { padding: 10px 12px; border-bottom: 0.5px solid var(--fa-border-l1); vertical-align: top; line-height: 1.5; }
.fa-table tr:last-child td { border-bottom: none; }
.fa-table tbody tr:hover td { background: var(--fa-bg-hover); }
.fa-row-alert td { background: rgba(220,38,38,0.035); }
.fa-num-col { text-align: right; white-space: nowrap; }
.fa-card-list { display: flex; flex-direction: column; gap: 10px; }
.fa-check-card { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; padding: 12px 14px; display: flex; flex-direction: column; gap: 8px; background: var(--fa-bg-base); }
.fa-check-card.resolved { background: var(--fa-bg-sidebar); }
.fa-check-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.fa-check-title { font-size: 12.5px; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; }
.fa-vs-grid { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr); gap: 8px; align-items: center; font-size: 12px; }
.fa-vs-box { padding: 7px 10px; border-radius: 7px; background: var(--fa-bg-sidebar); border: 0.5px solid var(--fa-border-l1); min-width: 0; }
.fa-vs-k { font-size: 11px; color: var(--fa-text-tertiary); }
.fa-vs-v { font-weight: 600; word-break: break-word; }
.fa-vs-arrow { color: var(--fa-text-tertiary); }
.fa-check-snippet { font-size: 12px; color: var(--fa-text-secondary); word-break: break-word; }
.fa-check-advice { font-size: 12.5px; color: var(--fa-text-primary); word-break: break-word; }
.fa-check-actions { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
.fa-fact-card { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; padding: 11px 13px; display: flex; flex-direction: column; gap: 6px; background: var(--fa-bg-base); }
.fa-comment-box { padding: 7px 10px; border-radius: 7px; background: var(--fa-ds-blue-50); font-size: 12px; line-height: 1.55; word-break: break-word; }
.fa-rule-card { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; padding: 11px 13px; background: var(--fa-bg-base); display: flex; flex-direction: column; gap: 6px; font-size: 12.5px; }
.fa-rule-label { font-size: 11.5px; font-weight: 600; color: var(--fa-text-tertiary); }
.fa-rule-code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11.5px; color: var(--fa-text-tertiary); }
.fa-mono-box { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; padding: 8px 10px; border-radius: 7px; background: var(--fa-bg-sidebar); border: 0.5px solid var(--fa-border-l1); line-height: 1.6; word-break: break-word; }
.fa-cand-btn { text-align: left; border: 0.5px solid var(--fa-border-l2); border-radius: 5px; background: var(--fa-bg-base); color: var(--fa-text-secondary); font: inherit; font-size: 11px; padding: 3px 6px; cursor: pointer; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fa-cand-btn:hover { background: var(--fa-bg-hover); color: var(--fa-text-primary); }
.fa-cand-btn.active { border-color: var(--fa-ds-blue); background: var(--fa-ds-blue-50); color: var(--fa-ds-blue); font-weight: 500; }
.fa-subsec-bar { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.fa-chapter-bar { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; padding-bottom: 10px; border-bottom: 0.5px solid var(--fa-border-l1); }
.fa-empty-state { margin: auto; padding: 60px 24px; display: flex; flex-direction: column; align-items: center; gap: 14px; color: var(--fa-text-tertiary); }
.fa-empty-title { font-size: 13.5px; color: var(--fa-text-secondary); }
.fa-drop-area.drag-over { border-color: var(--fa-ds-blue); background: var(--fa-ds-blue-50); }
.fa-subsec-pills { display: flex; gap: 6px; flex-wrap: wrap; }
.fa-subsec-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; flex-shrink: 0; }
.fa-subsec-right .fa-search-wrap { width: 220px; flex: 0 0 220px; }
.fa-subsec-pill { height: 28px; padding: 0 11px; border-radius: 8px; border: 0.5px solid var(--fa-border-l2); background: var(--fa-bg-base); color: var(--fa-text-secondary); font: inherit; font-size: 12px; font-weight: 500; cursor: pointer; }
.fa-subsec-pill.active { background: var(--fa-brand-ink); color: var(--fa-brand-fg); border-color: var(--fa-brand-ink); }
.fa-diff-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.fa-diff-box { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; overflow: hidden; display: flex; flex-direction: column; min-width: 0; }
.fa-diff-head { padding: 8px 12px; background: var(--fa-bg-sidebar); border-bottom: 0.5px solid var(--fa-border-l2); display: flex; align-items: center; justify-content: space-between; gap: 6px; font-size: 12px; font-weight: 500; color: var(--fa-text-secondary); }
.fa-diff-content { padding: 13px 14px; font-size: 12.5px; line-height: 1.75; white-space: pre-wrap; max-height: 360px; overflow-y: auto; word-break: break-word; }
.fa-hl-slot { background: var(--fa-ds-blue-50); color: var(--fa-ds-blue); padding: 1px 5px; border-radius: 4px; font-weight: 500; white-space: nowrap; display: inline-block; line-height: 1.45; }
.fa-search-hl { background: #fde68a; color: #0f1115; padding: 0 2px; border-radius: 3px; }
.fa-dim-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; }
.fa-dim-card { padding: 11px 13px; border: 0.5px solid var(--fa-border-l2); border-radius: 10px; background: var(--fa-bg-sidebar); display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.fa-dim-title { font-size: 11.5px; font-weight: 600; color: var(--fa-text-secondary); }
.fa-dim-tags { display: flex; flex-wrap: wrap; gap: 5px; }
.fa-dim-tag { padding: 2px 7px; background: var(--fa-bg-base); border: 0.5px solid var(--fa-border-l2); border-radius: 5px; font-size: 11.5px; }
.fa-block-list { display: flex; flex-direction: column; gap: 10px; }
.fa-block-card { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; overflow: hidden; }
.fa-block-head { padding: 9px 13px; background: var(--fa-bg-sidebar); border-bottom: 0.5px solid var(--fa-border-l1); display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; font-size: 12.5px; font-weight: 500; }
.fa-block-body { padding: 11px 13px; font-size: 12.5px; line-height: 1.7; white-space: pre-wrap; word-break: break-word; }
.fa-edit-card { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; background: var(--fa-bg-sidebar); padding: 14px; display: flex; flex-direction: column; gap: 12px; margin-bottom: 12px; }
.fa-form-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
.fa-ku-wrap { display: flex; flex-direction: column; gap: 14px; }
.fa-ku-group { display: flex; flex-direction: column; gap: 8px; }
.fa-ku-group-title { font-size: 13px; font-weight: 600; color: var(--fa-text-primary); padding: 2px 0; }
.fa-ku-fold > summary { list-style: none; display: flex; align-items: center; gap: 6px; padding: 8px 12px; border: 0.5px solid var(--fa-border-l2); border-radius: 10px; background: var(--fa-bg-sidebar); }
.fa-ku-fold[open] > summary { margin-bottom: 8px; }
.fa-ku-main { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.fa-ku-cond { font-size: 11.5px; color: var(--fa-text-secondary); word-break: break-word; }
.fa-ku-quote { font-size: 12px; color: var(--fa-text-secondary); line-height: 1.5; word-break: break-word; }
.fa-ku-vnote { font-size: 11.5px; color: var(--fa-amber); margin-top: 4px; word-break: break-word; }
.fa-ku-qt-card { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; padding: 12px 14px; background: var(--fa-bg-base); max-width: 100%; overflow: hidden; }
.fa-ku-qt-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.fa-ku-qt-filters { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 8px; }
.fa-ku-qt-notes { font-size: 11.5px; color: var(--fa-text-tertiary); margin-top: 6px; line-height: 1.5; }
.fa-qt-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.fa-qt-table th, .fa-qt-table td { padding: 7px 10px; white-space: nowrap; }
.fa-qt-table td:first-child, .fa-qt-table th:first-child { white-space: normal; min-width: 140px; max-width: 260px; word-break: break-word; }

@media (max-width: 1366px) {
  .fa-form-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
.fa-field { display: flex; flex-direction: column; gap: 4px; font-size: 11.5px; color: var(--fa-text-secondary); min-width: 0; }
.fa-field-full { grid-column: 1 / -1; }
.fa-input, .fa-textarea { width: 100%; border: 0.5px solid var(--fa-border-l2); border-radius: 7px; background: var(--fa-bg-base); color: var(--fa-text-primary); font: inherit; font-size: 12.5px; padding: 6px 9px; outline: none; }
.fa-input { height: 32px; }
.fa-textarea { resize: vertical; line-height: 1.55; }
.fa-input:focus, .fa-textarea:focus { border-color: var(--fa-ds-blue); }
.fa-form-actions { display: flex; justify-content: flex-end; gap: 8px; }
.fa-drawer { width: 0; overflow: hidden; border-left: 0 solid var(--fa-border-l2); background: var(--fa-bg-sidebar); transition: width 0.16s ease; display: flex; flex-direction: column; flex-shrink: 0; }
.fa-drawer.open { width: 360px; border-left-width: 0.5px; }
@media (max-width: 1480px) {
  .fa-drawer { position: absolute; top: 0; right: 0; bottom: 0; z-index: 30; box-shadow: -8px 0 24px rgba(15,17,21,0.08); }
  .fa-drawer.open { width: min(380px, 52%); }
}
.fa-drawer-head { height: 44px; padding: 0 14px; border-bottom: 0.5px solid var(--fa-border-l2); display: flex; align-items: center; justify-content: space-between; gap: 8px; background: var(--fa-bg-base); flex-shrink: 0; }
.fa-drawer-title { font-size: 12.5px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fa-icon-close { width: 26px; height: 26px; border: none; border-radius: 6px; background: transparent; color: var(--fa-text-secondary); cursor: pointer; display: flex; align-items: center; justify-content: center; }
.fa-icon-close:hover { background: var(--fa-bg-hover); color: var(--fa-text-primary); }
.fa-drawer-body { flex: 1; overflow-y: auto; padding: 14px 14px 68px; }
.fa-doc-page { background: var(--fa-bg-base); border: 0.5px solid var(--fa-border-l2); border-radius: 8px; padding: 16px 14px; font-size: 12px; line-height: 1.75; }
.fa-doc-hl { background: var(--fa-amber-bg); padding: 2px 4px; border-radius: 4px; }
.fa-modal-backdrop { position: fixed; inset: 0; background: rgba(15,17,21,0.28); display: flex; align-items: center; justify-content: center; z-index: 970; }
.fa-modal-card { width: 520px; max-width: 92vw; background: var(--fa-bg-base); border: 0.5px solid var(--fa-border-l2); border-radius: 12px; box-shadow: 0 16px 40px rgba(15,17,21,0.14); overflow: hidden; }
.fa-modal-head { padding: 14px 18px; border-bottom: 0.5px solid var(--fa-border-l1); display: flex; align-items: center; justify-content: space-between; font-size: 14px; font-weight: 600; }
.fa-modal-body { padding: 18px; display: flex; flex-direction: column; gap: 14px; }
.fa-drop-area { border: 1px dashed var(--fa-border-l3); border-radius: 10px; background: var(--fa-bg-sidebar); padding: 24px 16px; text-align: center; cursor: pointer; display: flex; flex-direction: column; align-items: center; gap: 6px; }
.fa-drop-area:hover { border-color: var(--fa-ds-blue); background: var(--fa-ds-blue-50); }
.fa-drop-main { font-size: 13px; font-weight: 500; }
.fa-drop-sub { font-size: 11.5px; color: var(--fa-text-tertiary); }
.fa-job-panel { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; background: var(--fa-bg-sidebar); padding: 10px 12px; display: flex; flex-direction: column; gap: 8px; }
.fa-job-summary { display: flex; align-items: center; justify-content: space-between; font-size: 12px; font-weight: 600; }
.fa-job-list { max-height: 220px; overflow-y: auto; display: flex; flex-direction: column; gap: 8px; }
.fa-job-row { background: var(--fa-bg-base); border: 0.5px solid var(--fa-border-l1); border-radius: 8px; padding: 8px 10px; display: flex; flex-direction: column; gap: 4px; }
.fa-job-row-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.fa-job-fname { font-size: 12px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fa-job-stage { font-size: 11.5px; color: var(--fa-text-secondary); }
.fa-progress-track { height: 4px; border-radius: 999px; background: var(--fa-bg-module); overflow: hidden; }
.fa-progress-bar { height: 100%; background: var(--fa-ds-blue); transition: width 0.2s ease; }
.fa-modal-foot { padding: 12px 18px; border-top: 0.5px solid var(--fa-border-l1); display: flex; justify-content: flex-end; gap: 8px; }

.fa-meta-wrap { white-space: normal !important; word-break: break-word; line-height: 1.45; }
.fa-std-table, .fa-preview-tbl { table-layout: fixed; width: 100%; }
.fa-std-table th, .fa-preview-tbl th, .fa-bm-table th { white-space: normal; word-break: break-word; line-height: 1.2; }
.fa-std-table th, .fa-std-table td, .fa-preview-tbl th, .fa-preview-tbl td { overflow-wrap: anywhere; word-break: break-word; }
.fa-limit-chip { display: inline-block; padding: 2px 7px; border-radius: 6px; background: var(--fa-bg-module); color: var(--fa-text-primary); font-size: 11.5px; font-weight: 500; line-height: 1.45; white-space: normal; word-break: break-word; }
.fa-chap-chip { display: inline-flex; align-items: center; padding: 1px 6px; border-radius: 5px; background: var(--fa-ds-blue-50); color: var(--fa-ds-blue); font-size: 11px; font-weight: 500; white-space: nowrap; }
.fa-bm-scroll { overflow-x: auto; -webkit-overflow-scrolling: touch; }
.fa-bm-table { width: 100%; table-layout: fixed; }
.fa-bm-table th, .fa-bm-table td { font-size: 10.5px; padding: 6px 2px; overflow-wrap: anywhere; word-break: break-word; }
.fa-bm-table .fa-num-col { white-space: normal; }
.fa-bm-table .fa-badge { font-size: 10px; padding: 0 5px; height: 18px; }
.fa-bm-sticky { position: static; min-width: 0; max-width: none; background: transparent; border-right: none; }
.fa-bm-table thead .fa-bm-sticky { background: var(--fa-bg-sidebar); }
.fa-bm-table tbody tr:hover .fa-bm-sticky { background: var(--fa-bg-hover); }
.fa-bm-act-btn { padding: 0 5px; font-size: 10.5px; height: 24px; white-space: nowrap; }
.fa-chapter-bar .fa-filter-row { flex: 1 1 auto; min-width: 0; }
.fa-drawer-backdrop { display: none; }
@media (max-width: 1480px) {
  .fa-drawer-backdrop { display: block; position: absolute; inset: 0; z-index: 25; background: rgba(15,17,21,0.16); }
}
.fa-preview-tbl th, .fa-preview-tbl td { padding: 5px 4px; font-size: 11px; }
.fa-pagination { display: flex; align-items: center; justify-content: flex-end; gap: 10px; padding: 4px 0; flex-wrap: wrap; }
.fa-page-info { font-size: 12px; color: var(--fa-text-secondary); font-variant-numeric: tabular-nums; }
.fa-kv-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 6px; }
.fa-kv-chip { display: flex; flex-direction: column; gap: 2px; padding: 6px 8px; border-radius: 7px; background: var(--fa-bg-sidebar); border: 0.5px solid var(--fa-border-l2); min-width: 0; }
.fa-kv-chip.pending { border-color: rgba(194,120,3,0.35); background: var(--fa-amber-bg); }
.fa-kv-k { font-size: 11px; color: var(--fa-text-tertiary); word-break: break-word; }
.fa-kv-v { font-size: 12px; font-weight: 600; color: var(--fa-text-primary); word-break: break-word; }
.fa-kv-chip.pending .fa-kv-v { color: var(--fa-amber); }

.fa-toast { position: fixed; bottom: 20px; left: 50%; transform: translateX(-50%); background: #0f1115; color: #fff; font-size: 12.5px; padding: 8px 14px; border-radius: 999px; z-index: 990; }

/* ===== R1/R2/R3: Admin Leaf Nav, Models, Extractors & Native PDF Drawer ===== */
.fa-root { --fa-teal: #0d9488; --fa-teal-bg: #e6f7f5; --fa-violet: #7c3aed; --fa-violet-bg: #f3edfe; }
.fa-badge-teal { background: var(--fa-teal-bg); color: var(--fa-teal); }
.fa-badge-violet { background: var(--fa-violet-bg); color: var(--fa-violet); }
.fa-nav-div { height: 0.5px; background: var(--fa-border-l2); margin: 10px 6px; }
.fa-nav-admin-leaf { padding: 0 6px; }
.fa-nav-leaf-lbl { display: inline-flex; align-items: center; gap: 6px; min-width: 0; overflow: hidden; }
.fa-nav-lock { color: var(--fa-text-tertiary); display: inline-flex; align-items: center; opacity: 0.72; }
.fa-nav-draft-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--fa-amber); flex-shrink: 0; }

/* AI Status Capsule */
.fa-ai-pill { display: inline-flex; align-items: center; gap: 5px; height: 28px; padding: 0 10px; border-radius: 999px; font-size: 12px; font-weight: 500; white-space: nowrap; }
.fa-ai-pill-done { background: var(--fa-teal-bg); color: var(--fa-teal); }
.fa-ai-pill-run { background: var(--fa-ds-blue-50); color: var(--fa-ds-blue); }
.fa-ai-pill-queue { background: var(--fa-bg-module); color: var(--fa-text-secondary); }
.fa-ai-pill-warn { background: var(--fa-amber-bg); color: var(--fa-amber); }
.fa-ai-pill-skip { background: var(--fa-bg-module); color: var(--fa-text-tertiary); }
.fa-ai-pill-err { background: var(--fa-red-bg); color: var(--fa-red); }
.fa-page-link { border: none; background: transparent; padding: 0; color: var(--fa-ds-blue); font: inherit; font-size: 11.5px; cursor: pointer; display: inline-flex; align-items: center; gap: 3px; text-align: left; }
.fa-page-link:hover { text-decoration: underline; }

/* Native PDF Preview Drawer + Top Yellow Excerpt Pin Bar */
.fa-pdf-backdrop { position: fixed; inset: 0; background: rgba(15,17,21,0.28); z-index: 940; }
.fa-pdf-drawer { position: fixed; top: 0; right: 0; bottom: 0; width: 720px; max-width: 94vw; z-index: 950; display: flex; flex-direction: column; background: #e9ebee; box-shadow: -12px 0 36px rgba(15,17,21,0.16); }
.fa-pdf-bar { height: 50px; flex-shrink: 0; display: flex; align-items: center; gap: 8px; padding: 0 12px 0 16px; background: var(--fa-bg-base); border-bottom: 0.5px solid var(--fa-border-l2); }
.fa-pdf-name { flex: 1; min-width: 0; font-size: 13px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; display: flex; align-items: center; gap: 7px; }
.fa-pdf-ctl { display: flex; align-items: center; gap: 2px; padding: 2px; background: var(--fa-bg-module); border-radius: 8px; flex-shrink: 0; }
.fa-pdf-ctl button { height: 26px; min-width: 24px; border: none; background: transparent; border-radius: 6px; cursor: pointer; color: var(--fa-text-secondary); display: inline-flex; align-items: center; justify-content: center; padding: 0 5px; font-size: 12px; }
.fa-pdf-ctl button:hover { background: var(--fa-bg-base); color: var(--fa-text-primary); }
.fa-pdf-ctl .fa-pdf-jump { font-weight: 500; color: var(--fa-ds-blue); }
.fa-pdf-pg { font-size: 12px; color: var(--fa-text-secondary); padding: 0 4px; display: flex; align-items: center; gap: 4px; font-variant-numeric: tabular-nums; }
.fa-pdf-pg input { width: 38px; height: 22px; border: 0.5px solid var(--fa-border-l2); border-radius: 5px; text-align: center; font-size: 12px; outline: none; background: var(--fa-bg-base); color: var(--fa-text-primary); }
.fa-pdf-pin { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 9px 16px; background: #fffbeb; border-bottom: 0.5px solid #f5e2a8; font-size: 12px; color: #784b00; flex-shrink: 0; }
.fa-pdf-pin-txt { min-width: 0; flex: 1; word-break: break-word; line-height: 1.5; }
.fa-pdf-pin-txt strong { color: #573600; font-weight: 600; }
.fa-pdf-pin-excerpt { margin-top: 2px; font-size: 11.5px; color: #8c5a00; }
.fa-pdf-body { flex: 1; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
.fa-pdf-frame { width: 100%; height: 100%; border: none; background: #525659; }
.fa-pdf-loading { margin: auto; padding: 24px; text-align: center; color: var(--fa-text-secondary); font-size: 13px; }
.fa-pdf-text-wrap { flex: 1; overflow-y: auto; padding: 18px; background: var(--fa-bg-sidebar); }

/* Models & Extractors Admin Workspace */
.fa-ext-wrap { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
.fa-ext-hdr { padding: 16px 22px 0; flex-shrink: 0; border-bottom: 0.5px solid var(--fa-border-l2); }
.fa-ext-crumb { font-size: 12px; color: var(--fa-text-tertiary); display: flex; align-items: center; gap: 6px; margin-bottom: 6px; }
.fa-ext-crumb button { border: none; background: transparent; color: var(--fa-text-secondary); cursor: pointer; padding: 2px 5px; border-radius: 5px; margin-left: -4px; font: inherit; }
.fa-ext-crumb button:hover { background: var(--fa-bg-hover); color: var(--fa-text-primary); }
.fa-ext-crumb b { font-weight: 500; color: var(--fa-text-primary); }
.fa-ext-hdr-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 14px; flex-wrap: wrap; padding-bottom: 12px; }
.fa-ext-title { font-size: 17px; font-weight: 600; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.fa-ext-meta { margin-top: 4px; font-size: 12px; color: var(--fa-text-tertiary); display: flex; align-items: center; gap: 9px; flex-wrap: wrap; }
.fa-ext-sep { width: 1px; height: 10px; background: var(--fa-border-l2); }
.fa-ext-tabs { display: flex; gap: 20px; margin-top: 2px; flex-wrap: wrap; }
.fa-ext-tab { position: relative; height: 36px; border: none; background: transparent; padding: 0 2px; font: inherit; font-size: 13px; color: var(--fa-text-secondary); cursor: pointer; display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }
.fa-ext-tab:hover { color: var(--fa-text-primary); }
.fa-ext-tab.active { color: var(--fa-text-primary); font-weight: 600; }
.fa-ext-tab.active::after { content: ""; position: absolute; left: 0; right: 0; bottom: -0.5px; height: 2px; background: var(--fa-brand-ink); border-radius: 2px 2px 0 0; }
.fa-ext-tab .c { font-size: 11px; color: var(--fa-text-tertiary); font-weight: 400; }
.fa-ext-tab .mod { width: 5px; height: 5px; border-radius: 50%; background: var(--fa-amber); }
.fa-ext-body { flex: 1; min-height: 0; overflow-y: auto; overflow-x: hidden; padding: 16px 22px 88px; }
.fa-ext-muted { font-size: 12px; color: var(--fa-text-tertiary); font-weight: 400; }
.fa-ext-mono { font-family: "SF Mono", ui-monospace, Menlo, monospace; font-size: 11.5px; color: var(--fa-text-secondary); }
.fa-ext-card { border: 0.5px solid var(--fa-border-l2); border-radius: 12px; background: var(--fa-bg-base); }
.fa-ext-card-b { padding: 14px 16px; }
.fa-ext-sec-t { font-size: 13px; font-weight: 600; margin: 20px 0 10px; display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.fa-ext-sec-t:first-child { margin-top: 0; }
.fa-ext-dir-bar { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 14px; flex-wrap: wrap; }
.fa-ext-seg { display: inline-flex; padding: 3px; border-radius: 9px; background: var(--fa-bg-module); gap: 2px; flex-wrap: wrap; }
.fa-ext-seg-b { height: 28px; padding: 0 10px; border: none; border-radius: 7px; background: transparent; color: var(--fa-text-secondary); font: inherit; font-size: 12.5px; cursor: pointer; display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }
.fa-ext-seg-b:hover { color: var(--fa-text-primary); }
.fa-ext-seg-b.active { background: var(--fa-bg-base); color: var(--fa-text-primary); font-weight: 600; box-shadow: 0 1px 2px rgba(15,17,21,0.08); }
.fa-ext-seg-c { font-size: 11px; color: var(--fa-text-tertiary); font-weight: 400; }
.fa-ext-table { width: 100%; border-collapse: collapse; table-layout: fixed; font-size: 12.5px; }
.fa-ext-table th { text-align: left; font-weight: 500; color: var(--fa-text-tertiary); font-size: 12px; padding: 9px 11px; border-bottom: 0.5px solid var(--fa-border-l2); background: var(--fa-bg-sidebar); overflow-wrap: anywhere; }
.fa-ext-table td { padding: 10px 11px; border-bottom: 0.5px solid var(--fa-border-l1); vertical-align: middle; overflow-wrap: anywhere; word-break: break-word; }
.fa-ext-table tr:last-child td { border-bottom: none; }
.fa-ext-table tr.row-click { cursor: pointer; }
.fa-ext-table tr.row-click:hover td { background: var(--fa-bg-hover); }
.fa-ext-inh-indent { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.fa-ext-inh-branch { color: var(--fa-text-tertiary); font-family: "SF Mono", monospace; font-size: 12px; }
.fa-btn-link { border: none; background: transparent; color: var(--fa-ds-blue); font: inherit; font-size: 12px; cursor: pointer; padding: 2px 5px; border-radius: 5px; white-space: nowrap; }
.fa-btn-link:hover { background: var(--fa-ds-blue-50); }
.fa-ext-switch { position: relative; width: 30px; height: 18px; border-radius: 999px; background: #d4d7dc; border: none; cursor: pointer; flex-shrink: 0; transition: background .15s; padding: 0; }
.fa-ext-switch::after { content: ""; position: absolute; top: 2px; left: 2px; width: 14px; height: 14px; border-radius: 50%; background: #fff; box-shadow: 0 1px 2px rgba(0,0,0,0.2); transition: left .15s; }
.fa-ext-switch.on { background: var(--fa-brand-ink); }
.fa-ext-switch.on::after { left: 14px; }
.fa-ext-chk { display: flex; align-items: center; gap: 6px; font-size: 12.5px; cursor: pointer; }
.fa-ext-kv { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 1px; background: var(--fa-border-l1); border-radius: 12px; overflow: hidden; border: 0.5px solid var(--fa-border-l2); }
.fa-ext-kv > div { background: var(--fa-bg-base); padding: 12px 14px; min-width: 0; }
.fa-ext-kv .k { font-size: 11.5px; color: var(--fa-text-tertiary); }
.fa-ext-kv .v { font-size: 16px; font-weight: 600; margin-top: 2px; font-variant-numeric: tabular-nums; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fa-ext-kv .v small { font-size: 12px; font-weight: 400; color: var(--fa-text-tertiary); margin-left: 4px; }
.fa-ext-tagbox-wrap { display: flex; gap: 6px; align-items: flex-start; flex-wrap: wrap; }
.fa-ext-tagbox { flex: 1; min-width: 180px; display: flex; flex-wrap: wrap; gap: 5px; align-items: center; padding: 4px 6px; border: 0.5px solid var(--fa-border-l2); border-radius: 8px; background: var(--fa-bg-base); min-height: 32px; }
.fa-ext-tagbox:focus-within { border-color: var(--fa-ds-blue); }
.fa-ext-chip { display: inline-flex; align-items: center; gap: 4px; height: 22px; padding: 0 8px; border-radius: 6px; background: var(--fa-ds-blue-50); color: #2f5fc4; font-size: 12px; white-space: nowrap; max-width: 100%; overflow: hidden; text-overflow: ellipsis; }
.fa-ext-chip.gray { background: var(--fa-bg-module); color: var(--fa-text-secondary); }
.fa-ext-chip-x { border: none; background: transparent; padding: 0; cursor: pointer; opacity: 0.6; font-size: 13px; line-height: 1; color: inherit; }
.fa-ext-chip-x:hover { opacity: 1; }
.fa-ext-chip-in { border: none; outline: none; min-width: 80px; flex: 1; height: 22px; font-size: 12px; background: transparent; color: var(--fa-text-primary); }
.fa-ext-sel { height: 32px; padding: 0 8px; border: 0.5px solid var(--fa-border-l2); border-radius: 8px; background: var(--fa-bg-base); font: inherit; font-size: 12.5px; color: var(--fa-text-primary); outline: none; min-width: 0; }
.fa-ext-sel:focus { border-color: var(--fa-ds-blue); }
.fa-ext-quick-sel { flex: 0 0 168px; }
.fa-ext-route { display: flex; align-items: stretch; }
.fa-ext-route-step { flex: 1; min-width: 0; padding: 11px 13px; border: 0.5px solid var(--fa-border-l2); background: var(--fa-bg-base); }
.fa-ext-route-step:first-child { border-radius: 10px 0 0 10px; }
.fa-ext-route-step:last-child { border-radius: 0 10px 10px 0; }
.fa-ext-route-step + .fa-ext-route-step { border-left: none; }
.fa-ext-route-step.cur { background: var(--fa-ds-blue-50); border-color: rgba(65,118,230,0.28); }
.fa-ext-route-step .n { font-size: 11px; color: var(--fa-text-tertiary); }
.fa-ext-route-step .v { font-size: 13px; font-weight: 500; margin-top: 2px; word-break: break-word; }
.fa-ext-src { font-size: 11px; color: var(--fa-text-tertiary); display: inline-flex; align-items: center; gap: 4px; white-space: nowrap; }
.fa-ext-src i { width: 6px; height: 6px; border-radius: 50%; display: inline-block; font-style: normal; }
.fa-ext-src .i-inh { background: #c3c7cd; }
.fa-ext-src .i-ovr { background: var(--fa-amber); }
.fa-ext-src .i-new { background: var(--fa-ds-blue); }
.fa-ext-field-edit-td { background: var(--fa-bg-sidebar) !important; padding: 14px 16px !important; }
.fa-ext-fe-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
.fa-ext-re-bar { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 10px; flex-wrap: wrap; }
.fa-ext-re-desc { font-size: 12px; color: var(--fa-text-tertiary); margin-bottom: 12px; }
.fa-ext-probe { position: relative; display: flex; align-items: center; gap: 8px; height: 34px; padding: 0 10px 0 30px; border: 0.5px solid var(--fa-border-l2); border-radius: 9px; background: var(--fa-bg-sidebar); min-width: 220px; flex: 1; max-width: 390px; }
.fa-ext-probe:focus-within { border-color: var(--fa-ds-blue); background: var(--fa-bg-base); }
.fa-ext-probe input { flex: 1; border: none; outline: none; background: transparent; font-size: 12.5px; min-width: 0; color: var(--fa-text-primary); }
.fa-ext-probe .res { font-size: 11.5px; color: var(--fa-ds-blue); font-weight: 500; white-space: nowrap; }
.fa-ext-rules { display: flex; flex-direction: column; gap: 8px; }
.fa-ext-rule { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; background: var(--fa-bg-base); transition: border-color .15s, box-shadow .15s; }
.fa-ext-rule:hover { border-color: var(--fa-border-l3); }
.fa-ext-rule.hit { border-color: #6b9bf0; box-shadow: 0 0 0 3px rgba(65,118,230,0.12); }
.fa-ext-rule.off { opacity: 0.55; }
.fa-ext-rule.open { border-color: var(--fa-border-l3); box-shadow: 0 2px 10px rgba(15,17,21,0.05); }
.fa-ext-rule-line { display: flex; align-items: center; gap: 10px; padding: 10px 14px; cursor: pointer; }
.fa-ext-rule-sent { flex: 1; min-width: 0; display: flex; align-items: center; flex-wrap: wrap; gap: 5px; font-size: 12.5px; line-height: 22px; }
.fa-ext-kw { font-size: 11px; font-weight: 600; color: var(--fa-text-tertiary); }
.fa-ext-kw.then { color: var(--fa-text-primary); }
.fa-ext-fld { display: inline-flex; align-items: center; height: 22px; padding: 0 7px; border-radius: 6px; background: var(--fa-bg-module); color: var(--fa-text-primary); font-size: 12px; }
.fa-ext-op { color: var(--fa-text-tertiary); font-size: 12px; }
.fa-ext-act { display: inline-flex; align-items: center; height: 22px; padding: 0 8px; border-radius: 6px; background: #0f1115; color: #fff; font-size: 12px; }
.fa-ext-rule-side { display: flex; align-items: center; gap: 10px; flex-shrink: 0; }
.fa-ext-rule-edit { border-top: 0.5px solid var(--fa-border-l1); padding: 12px 14px 14px; display: flex; flex-direction: column; gap: 10px; background: var(--fa-bg-sidebar); border-radius: 0 0 10px 10px; }
.fa-ext-cond-row { display: grid; grid-template-columns: 42px 128px 98px minmax(0, 1fr) 26px; gap: 8px; align-items: start; }
.fa-ext-cond-row .lead { font-size: 11.5px; font-weight: 600; color: var(--fa-text-tertiary); height: 32px; display: flex; align-items: center; }
.fa-ext-cond-row .lead.then { color: var(--fa-text-primary); }
.fa-ext-rm { width: 26px; height: 32px; border: none; background: transparent; color: var(--fa-text-tertiary); cursor: pointer; border-radius: 6px; font-size: 15px; }
.fa-ext-rm:hover { background: var(--fa-red-bg); color: var(--fa-red); }
.fa-ext-rule-foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; padding-top: 2px; }
.fa-ext-add-rule { height: 40px; border: 0.5px dashed var(--fa-border-l3); border-radius: 10px; background: transparent; color: var(--fa-text-secondary); cursor: pointer; font: inherit; font-size: 12.5px; }
.fa-ext-add-rule:hover { background: var(--fa-bg-hover); color: var(--fa-text-primary); }
.fa-ext-hl-swatch { display: inline-flex; align-items: center; gap: 8px; font-weight: 500; }
.fa-ext-hl-box { width: 18px; height: 18px; border-radius: 5px; border: 0.5px solid rgba(0,0,0,0.14); flex-shrink: 0; }
.fa-ext-skel-card { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; padding: 14px 16px; background: var(--fa-bg-base); display: flex; flex-direction: column; gap: 10px; }
.fa-ext-skel-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.fa-ext-skel-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
.fa-ext-skel-col { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
.fa-ext-skel-lbl { font-size: 11.5px; font-weight: 500; color: var(--fa-text-secondary); }
.fa-ext-ai-top { display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap; }
.fa-ext-ai-grid { display: grid; grid-template-columns: 210px minmax(0, 1fr); gap: 16px; align-items: start; }
.fa-ext-ai-task { display: flex; align-items: center; gap: 9px; padding: 10px 11px; border-radius: 10px; border: 0.5px solid transparent; cursor: pointer; }
.fa-ext-ai-task:hover { background: var(--fa-bg-hover); }
.fa-ext-ai-task.active { background: var(--fa-bg-base); border-color: var(--fa-border-l2); box-shadow: 0 1px 2px rgba(15,17,21,0.04); }
.fa-ext-ai-task .nm { font-size: 12.8px; font-weight: 500; }
.fa-ext-ai-task .ds { font-size: 11px; color: var(--fa-text-tertiary); margin-top: 1px; word-break: break-word; }
.fa-ext-ai-step { width: 20px; height: 20px; border-radius: 50%; background: var(--fa-bg-module); color: var(--fa-text-secondary); font-size: 11px; font-weight: 600; display: flex; align-items: center; justify-content: center; flex-shrink: 0; }
.fa-ext-ai-task.active .fa-ext-ai-step { background: var(--fa-brand-ink); color: #fff; }
.fa-ext-form-row-3 { display: grid; grid-template-columns: 1.35fr 1fr 1fr; gap: 10px; }
.fa-ext-prompt { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; overflow: hidden; background: var(--fa-bg-base); }
.fa-ext-prompt:focus-within { border-color: var(--fa-ds-blue); }
.fa-ext-prompt-bar { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 7px 10px; background: var(--fa-bg-sidebar); border-bottom: 0.5px solid var(--fa-border-l1); flex-wrap: wrap; }
.fa-ext-vars { display: flex; gap: 5px; flex-wrap: wrap; align-items: center; }
.fa-ext-var { height: 22px; padding: 0 7px; border-radius: 6px; border: 0.5px solid var(--fa-border-l2); background: var(--fa-bg-base); font-size: 11.5px; color: var(--fa-violet); cursor: pointer; }
.fa-ext-var:hover { background: var(--fa-violet-bg); border-color: transparent; }
.fa-ext-prompt textarea { width: 100%; border: none; outline: none; resize: vertical; min-height: 156px; padding: 12px 14px; font: inherit; font-size: 12.5px; line-height: 1.72; background: transparent; display: block; color: var(--fa-text-primary); }
.fa-ext-schema { margin-top: 10px; border-radius: 10px; background: var(--fa-bg-sidebar); border: 0.5px solid var(--fa-border-l1); }
.fa-ext-schema summary { cursor: pointer; padding: 9px 12px; font-size: 12px; color: var(--fa-text-secondary); display: flex; align-items: center; justify-content: space-between; }
.fa-ext-schema pre { margin: 0; padding: 0 14px 12px; font-family: "SF Mono", ui-monospace, Menlo, monospace; font-size: 11.5px; color: var(--fa-text-secondary); line-height: 1.6; white-space: pre-wrap; }
.fa-ext-opt { display: flex; gap: 10px; padding: 11px 12px; border: 0.5px solid var(--fa-border-l2); border-radius: 10px; cursor: pointer; align-items: flex-start; background: var(--fa-bg-base); }
.fa-ext-opt:hover { background: var(--fa-bg-sidebar); }
.fa-ext-opt.on { border-color: var(--fa-brand-ink); box-shadow: 0 0 0 0.5px var(--fa-brand-ink); }
.fa-ext-radio { width: 15px; height: 15px; border-radius: 50%; border: 1.5px solid #c3c7cd; flex-shrink: 0; margin-top: 2px; position: relative; }
.fa-ext-opt.on .fa-ext-radio { border-color: var(--fa-brand-ink); }
.fa-ext-opt.on .fa-ext-radio::after { content: ""; position: absolute; inset: 2.5px; border-radius: 50%; background: var(--fa-brand-ink); }
.fa-ext-opt-t { font-size: 12.8px; font-weight: 500; }
.fa-ext-opt-d { font-size: 11.5px; color: var(--fa-text-tertiary); margin-top: 1px; }
.fa-ext-tl { position: relative; padding-left: 22px; }
.fa-ext-tl::before { content: ""; position: absolute; left: 6px; top: 6px; bottom: 6px; width: 1px; background: var(--fa-border-l2); }
.fa-ext-tl-i { position: relative; padding: 0 0 18px; }
.fa-ext-tl-i::before { content: ""; position: absolute; left: -20px; top: 5px; width: 9px; height: 9px; border-radius: 50%; background: var(--fa-bg-base); border: 1.5px solid #c3c7cd; }
.fa-ext-tl-i.cur::before { background: var(--fa-brand-ink); border-color: var(--fa-brand-ink); }
.fa-ext-tl-i.draft::before { border-color: var(--fa-amber); border-style: dashed; }
.fa-ext-tl-h { display: flex; align-items: center; gap: 8px; font-size: 13px; font-weight: 600; flex-wrap: wrap; }
.fa-ext-tl-m { font-size: 11.5px; color: var(--fa-text-tertiary); margin-top: 2px; }
.fa-ext-tl-c { margin-top: 6px; display: flex; flex-wrap: wrap; gap: 5px; }
.fa-ext-tl-ops { margin-left: auto; display: flex; gap: 6px; }
.fa-ext-menu { position: absolute; top: 38px; right: 0; width: 204px; background: var(--fa-bg-base); border: 0.5px solid var(--fa-border-l2); border-radius: 10px; box-shadow: 0 12px 32px rgba(15,17,21,0.12); padding: 5px; z-index: 990; }
.fa-ext-mi { display: flex; align-items: center; gap: 9px; width: 100%; height: 34px; padding: 0 10px; border: none; background: transparent; border-radius: 7px; cursor: pointer; font: inherit; font-size: 12.8px; text-align: left; color: var(--fa-text-primary); }
.fa-ext-mi:hover { background: var(--fa-bg-hover); }
.fa-ext-mi.danger { color: var(--fa-red); }
.fa-ext-m-sep { height: 0.5px; background: var(--fa-border-l1); margin: 4px 6px; }
.fa-ext-drawer { position: fixed; top: 0; right: 0; bottom: 0; width: 640px; max-width: 92vw; background: var(--fa-bg-base); z-index: 960; box-shadow: -12px 0 36px rgba(15,17,21,0.12); display: flex; flex-direction: column; }
.fa-ext-drawer.wide { width: 760px; }
.fa-ext-dw-h { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 14px 18px; border-bottom: 0.5px solid var(--fa-border-l2); flex-shrink: 0; }
.fa-ext-dw-t { font-size: 14px; font-weight: 600; }
.fa-ext-dw-b { flex: 1; min-height: 0; overflow-y: auto; padding: 16px 18px 24px; }
.fa-ext-dw-f { padding: 12px 18px; border-top: 0.5px solid var(--fa-border-l2); display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; flex-shrink: 0; }
.fa-ext-yaml { width: 100%; flex: 1; min-height: 440px; border: 0.5px solid var(--fa-border-l2); outline: none; resize: none; font-family: "SF Mono", ui-monospace, Menlo, monospace; font-size: 12px; line-height: 1.65; color: var(--fa-text-primary); background: var(--fa-bg-sidebar); padding: 14px 16px; border-radius: 10px; }
.fa-ext-doc-pick { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border: 0.5px solid var(--fa-border-l2); border-radius: 10px; cursor: pointer; }
.fa-ext-doc-pick + .fa-ext-doc-pick { margin-top: 6px; }
.fa-ext-doc-pick.on { border-color: var(--fa-brand-ink); box-shadow: 0 0 0 0.5px var(--fa-brand-ink); }
.fa-ext-cbx { width: 15px; height: 15px; border-radius: 4px; border: 1.5px solid #c3c7cd; flex-shrink: 0; display: flex; align-items: center; justify-content: center; }
.fa-ext-doc-pick.on .fa-ext-cbx { background: var(--fa-brand-ink); border-color: var(--fa-brand-ink); }
.fa-ext-diff-sum { display: flex; gap: 8px; margin: 14px 0 10px; }
.fa-ext-diff-sum .s { flex: 1; padding: 10px 12px; border-radius: 10px; background: var(--fa-bg-sidebar); }
.fa-ext-diff-sum .s .n { font-size: 18px; font-weight: 600; font-variant-numeric: tabular-nums; }
.fa-ext-diff-sum .s .l { font-size: 11.5px; color: var(--fa-text-tertiary); }

.fa-ku-wrap { display: flex; flex-direction: column; gap: 14px; }
.fa-ku-group { display: flex; flex-direction: column; gap: 8px; }
.fa-ku-group-title { font-size: 13px; font-weight: 600; color: var(--fa-text-primary); padding: 2px 0; }
.fa-ku-fold > summary { list-style: none; display: flex; align-items: center; gap: 6px; padding: 8px 12px; border: 0.5px solid var(--fa-border-l2); border-radius: 10px; background: var(--fa-bg-sidebar); }
.fa-ku-fold[open] > summary { margin-bottom: 8px; }
.fa-ku-main { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.fa-ku-cond { font-size: 11.5px; color: var(--fa-text-secondary); word-break: break-word; }
.fa-ku-quote { font-size: 12px; color: var(--fa-text-secondary); line-height: 1.5; word-break: break-word; }
.fa-ku-vnote { font-size: 11.5px; color: var(--fa-amber); margin-top: 4px; word-break: break-word; }
.fa-ku-qt-card { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; padding: 12px 14px; background: var(--fa-bg-base); max-width: 100%; overflow: hidden; }
.fa-ku-qt-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.fa-ku-qt-filters { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 8px; }
.fa-ku-qt-notes { font-size: 11.5px; color: var(--fa-text-tertiary); margin-top: 6px; line-height: 1.5; }
.fa-qt-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.fa-qt-table th, .fa-qt-table td { padding: 7px 10px; white-space: nowrap; }
.fa-qt-table td:first-child, .fa-qt-table th:first-child { white-space: normal; min-width: 140px; max-width: 260px; word-break: break-word; }

@media (max-width: 1366px) {
  .fa-ext-hdr { padding: 12px 16px 0; }
  .fa-ext-body { padding: 14px 16px 84px; }
  .fa-ext-kv { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .fa-ext-ai-grid { grid-template-columns: 186px minmax(0, 1fr); gap: 12px; }
  .fa-ext-form-row-3 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .fa-ext-cond-row { grid-template-columns: 38px 112px 90px minmax(0, 1fr) 24px; gap: 6px; }
  .fa-ext-skel-grid { grid-template-columns: 1fr; }
}
/* __P3_CSS_START__ */
/* ---- P3 Unified Workbench (Module 2 Deduction + Module 3 Plan-C Co-Editor + Admin P0) ---- */
.pw-wrap { display: flex; flex-direction: column; height: 100%; min-height: 0; overflow: hidden; background: var(--fa-bg-base); }
.pw-topbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 18px; border-bottom: 0.5px solid var(--fa-border-l2); background: var(--fa-bg-base); flex-wrap: wrap; flex-shrink: 0; }
.pw-topbar-left { display: flex; align-items: center; gap: 10px; min-width: 0; flex-wrap: wrap; }
.pw-topbar-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.pw-proj-sel { min-width: 240px; max-width: 340px; height: 32px; padding: 0 10px; border: 0.5px solid var(--fa-border-l3); border-radius: 8px; background: var(--fa-bg-base); color: var(--fa-text-primary); font-size: 13px; font-weight: 500; }
.pw-tabs { display: inline-flex; gap: 2px; padding: 2px; border-radius: 8px; background: var(--fa-bg-module); }
.pw-tab { border: none; background: transparent; padding: 5px 12px; border-radius: 6px; font-size: 12.5px; color: var(--fa-text-secondary); cursor: pointer; font-weight: 500; white-space: nowrap; }
.pw-tab.active { background: var(--fa-bg-base); color: var(--fa-text-primary); box-shadow: 0 1px 2px rgba(0,0,0,0.06); }
.pw-body { flex: 1; min-height: 0; overflow-y: auto; overflow-x: hidden; padding: 14px 18px 40px; }
.pw-stack { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.pw-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.pw-grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.pw-grid-3 { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
.pw-card { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; background: var(--fa-bg-base); padding: 12px 14px; min-width: 0; }
.pw-card-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }
.pw-card-title { font-size: 13.5px; font-weight: 600; color: var(--fa-text-primary); }
.pw-usage-card { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; background: var(--fa-bg-sidebar); padding: 12px 14px; margin-bottom: 12px; }
.pw-usage-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
.pw-kpi { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.pw-kpi-lbl { font-size: 11.5px; color: var(--fa-text-tertiary); }
.pw-kpi-val { font-size: 13.5px; font-weight: 600; color: var(--fa-text-primary); font-variant-numeric: tabular-nums; }
.pw-kpi-sub { font-size: 12px; color: var(--fa-text-secondary); line-height: 1.45; word-break: break-word; }

/* Source color dots & tags */
.pw-src-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
.pw-src-yellow { background: #eab308; }
.pw-src-green { background: #16a34a; }
.pw-src-blue { background: #2563eb; }
.pw-src-gray { background: #9ca3af; }

/* Deduction split layout (nodes + trace drawer) */
.pw-deduct-split { display: grid; grid-template-columns: minmax(0, 1fr) 330px; gap: 14px; align-items: start; }
.pw-node-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 10px; border-bottom: 0.5px solid var(--fa-border-l1); cursor: pointer; border-radius: 6px; }
.pw-node-row:hover { background: var(--fa-bg-hover); }
.pw-node-row.active { background: var(--fa-ds-blue-50); }
.pw-check-card { border: 0.5px solid var(--fa-border-l2); border-left-width: 3px; border-radius: 8px; padding: 10px 12px; display: flex; flex-direction: column; gap: 6px; background: var(--fa-bg-base); }
.pw-check-card.causal { border-left-color: #dc2626; }
.pw-check-card.dup_value { border-left-color: #d97706; }
.pw-check-card.caliber { border-left-color: #7c3aed; }
.pw-check-card.resolved { opacity: 0.65; border-left-color: #16a34a; }

/* Tabular Review matrix scroll container */
.pw-matrix-wrap { width: 100%; overflow-x: auto; border: 0.5px solid var(--fa-border-l2); border-radius: 10px; }
.pw-matrix-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.pw-matrix-table th, .pw-matrix-table td { padding: 8px 10px; border-bottom: 0.5px solid var(--fa-border-l1); border-right: 0.5px solid var(--fa-border-l1); text-align: left; vertical-align: top; }
.pw-matrix-table th { background: var(--fa-bg-sidebar); font-weight: 600; white-space: nowrap; }

/* Module 3 Writing 3-Column Co-Editor */
.pw-w-shell { display: grid; grid-template-columns: 224px minmax(0, 1fr) 340px; flex: 1; min-height: 0; overflow: hidden; }
.pw-w-left { border-right: 0.5px solid var(--fa-border-l2); background: var(--fa-bg-sidebar); display: flex; flex-direction: column; min-height: 0; overflow: hidden; }
.pw-w-left-head { padding: 10px 10px 8px; border-bottom: 0.5px solid var(--fa-border-l1); display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.pw-w-sec-list { flex: 1; overflow-y: auto; padding: 6px; display: flex; flex-direction: column; gap: 2px; }
.pw-w-sec-item { display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 6px 8px; border-radius: 7px; border: none; background: transparent; cursor: pointer; text-align: left; width: 100%; font-size: 12.5px; color: var(--fa-text-primary); }
.pw-w-sec-item:hover { background: var(--fa-bg-hover); }
.pw-w-sec-item.active { background: var(--fa-ds-blue-50); color: var(--fa-ds-blue); font-weight: 600; }
.pw-w-sec-item.sub { padding-left: 20px; font-size: 12px; }
.pw-mat-dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; }
.pw-mat-dot.SKELETON { background: #9ca3af; }
.pw-mat-dot.CORE { background: #f59e0b; }
.pw-mat-dot.FULL { background: #16a34a; }
.pw-mat-dot.escalated { background: #dc2626; }

.pw-w-center { display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden; background: var(--fa-bg-base); }
.pw-w-canvas-head { padding: 10px 16px; border-bottom: 0.5px solid var(--fa-border-l1); display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; flex-shrink: 0; }
.pw-w-canvas { flex: 1; overflow-y: auto; padding: 16px 20px 60px; display: flex; flex-direction: column; gap: 12px; }

.pw-w-right { border-left: 0.5px solid var(--fa-border-l2); background: var(--fa-bg-sidebar); display: flex; flex-direction: column; min-height: 0; overflow: hidden; }
.pw-w-right-tabs { display: flex; border-bottom: 0.5px solid var(--fa-border-l2); padding: 6px 8px 0; gap: 4px; background: var(--fa-bg-base); }
.pw-w-rtab { border: none; background: transparent; padding: 6px 10px; font-size: 12px; font-weight: 500; color: var(--fa-text-secondary); cursor: pointer; border-bottom: 2px solid transparent; }
.pw-w-rtab.active { color: var(--fa-text-primary); border-bottom-color: var(--fa-brand-ink); font-weight: 600; }
.pw-w-right-body { flex: 1; overflow-y: auto; padding: 12px; display: flex; flex-direction: column; gap: 10px; }

/* Block Cards & 4 Interactive Primitives */
.pw-blk { border: 0.5px solid var(--fa-border-l2); border-radius: 10px; padding: 12px 14px; background: var(--fa-bg-base); transition: border-color 0.15s; min-width: 0; overflow: hidden; }
.pw-blk.locked { border-color: #93c5fd; background: #fbfdff; }
.pw-blk.stale { border-color: #f59e0b; }
.pw-blk-meta { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; font-size: 11.5px; color: var(--fa-text-tertiary); flex-wrap: wrap; min-width: 0; }
.pw-blk-meta .fa-badge { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pw-blk-prose { font-size: 13.5px; line-height: 1.75; color: var(--fa-text-primary); word-break: break-word; }

/* Primitive 1: SlotChip */
.pw-slot-chip { display: inline-flex; align-items: center; gap: 3px; padding: 1px 7px; margin: 0 2px; border-radius: 5px; background: #e8f0fe; color: #1d4ed8; font-weight: 600; font-size: 12.5px; border: 0.5px solid #bfdbfe; cursor: pointer; vertical-align: baseline; }
.pw-slot-chip:hover { background: #dbeafe; }
.pw-slot-chip.missing { background: #fef3c7; color: #b45309; border-color: #fcd34d; }

/* Primitive 2: BlankBlock */
.pw-blank-card { border: 1.5px dashed #f59e0b; border-radius: 10px; padding: 12px 14px; background: #fffbeb; display: flex; flex-direction: column; gap: 8px; }
.pw-blank-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 13px; font-weight: 600; color: #92400e; }

/* Primitive 3: CitationPill */
.pw-cite-pill { display: inline-flex; align-items: center; gap: 4px; padding: 1px 7px; margin: 0 2px; border-radius: 5px; background: #f3f4f6; color: #374151; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11.5px; border: 0.5px solid #d1d5db; cursor: pointer; vertical-align: baseline; }
.pw-cite-pill:hover { background: #e5e7eb; color: #111827; }

/* Primitive 4: PatchSuggestion */
.pw-patch-card { margin-top: 10px; border: 1px solid #f59e0b; border-radius: 8px; background: #fffdf5; padding: 10px 12px; display: flex; flex-direction: column; gap: 8px; }
.pw-patch-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 12px; font-weight: 600; color: #92400e; flex-wrap: wrap; }
.pw-diff-del { background: #fee2e2; color: #991b1b; padding: 6px 8px; border-radius: 6px; font-size: 12px; line-height: 1.55; text-decoration: line-through; }
.pw-diff-add { background: #dcfce7; color: #166534; padding: 6px 8px; border-radius: 6px; font-size: 12px; line-height: 1.55; }

/* V1-V7 gate rows & PDF embed */
.pw-gate-row { display: flex; align-items: center; justify-content: space-between; padding: 5px 8px; border-radius: 6px; font-size: 12px; background: var(--fa-bg-base); border: 0.5px solid var(--fa-border-l1); }
.pw-wave-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
.pw-pdf-frame { width: 100%; height: 340px; border: 0.5px solid var(--fa-border-l2); border-radius: 8px; background: #fff; }

/* Responsive tightening for 1280x800 (ZERO horizontal overflow!) */
@media (max-width: 1366px) {
  .pw-w-shell { grid-template-columns: 186px minmax(0, 1fr) 290px; }
  .pw-deduct-split { grid-template-columns: minmax(0, 1fr) 280px; }
  .pw-usage-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .pw-proj-sel { min-width: 180px; max-width: 240px; }
}

/* __P3_CSS_END__ */
        `
      }
    }
  })
});
