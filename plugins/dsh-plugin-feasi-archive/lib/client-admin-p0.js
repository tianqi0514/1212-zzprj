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
