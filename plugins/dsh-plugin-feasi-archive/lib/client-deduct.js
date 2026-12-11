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
