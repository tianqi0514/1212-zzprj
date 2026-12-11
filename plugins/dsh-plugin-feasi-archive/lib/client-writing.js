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
