window.__ModuleLoader__.load({
  id: 'dsh-plugin-feasi-auth',
  factory: (require) => {
    var module = { exports: {} };
    var exports = module.exports;
    Object.defineProperty(exports, Symbol.toStringTag, { value: 'Module' });

    const React = require('react');
    const { useState, useEffect, useCallback } = React;
    const h = React.createElement;

    const SECTION_ID = 'feasi-auth-admin';

    function ShieldIcon(props) {
      const size = (props && props.size) || 16;
      return h(
        'svg',
        {
          width: size, height: size, viewBox: '0 0 24 24', fill: 'none',
          stroke: 'currentColor', strokeWidth: 1.8, strokeLinecap: 'round', strokeLinejoin: 'round',
        },
        h('path', { d: 'M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z' }),
        h('path', { d: 'm9 12 2 2 4-4' })
      );
    }

    async function apiJson(path, body) {
      const opts = { credentials: 'same-origin' };
      if (body !== undefined) {
        opts.method = 'POST';
        opts.headers = { 'content-type': 'application/json' };
        opts.body = JSON.stringify(body);
      }
      const res = await fetch(path, opts);
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data.ok === false) {
        throw new Error(data.error || `请求失败 (HTTP ${res.status})`);
      }
      return data;
    }

    function AdminPermissionsSection() {
      const [tab, setTab] = useState('users'); // 'users' | 'departments' | 'projects'
      const [loading, setLoading] = useState(true);
      const [forbidden, setForbidden] = useState(false);
      const [overview, setOverview] = useState({ users: [], departments: [], projects: [], permissionGroups: [], presets: {} });
      const [meUser, setMeUser] = useState(null);
      const [selectedUsername, setSelectedUsername] = useState('');
      const [editForm, setEditForm] = useState(null);
      const [createModal, setCreateModal] = useState(null); // null | 'user' | 'dept' | 'proj'
      const [newUser, setNewUser] = useState({ username: '', displayName: '', password: '', isAdmin: false, roleLabel: '标准咨询师', departmentIds: [], projectIds: [], permissions: {} });
      const [newDept, setNewDept] = useState({ id: '', name: '', description: '' });
      const [newProj, setNewProj] = useState({ id: '', name: '', departmentId: '', description: '' });
      const [busy, setBusy] = useState(false);
      const [toast, setToast] = useState('');

      const showToast = useCallback((msg) => {
        setToast(msg);
        clearTimeout(window.__faAuthToast);
        window.__faAuthToast = setTimeout(() => setToast(''), 2600);
      }, []);

      const loadAll = useCallback(async () => {
        setLoading(true);
        try {
          const meRes = await fetch('/api/auth/me', { credentials: 'same-origin' });
          const meData = await meRes.json().catch(() => ({}));
          if (!meRes.ok || !meData.authenticated || !meData.user || !meData.user.isAdmin) {
            setForbidden(true);
            setLoading(false);
            return;
          }
          setMeUser(meData.user);
          const ov = await apiJson('/api/auth/admin/overview');
          setOverview(ov);
          setForbidden(false);
        } catch (e) {
          showToast(e.message);
        } finally {
          setLoading(false);
        }
      }, [showToast]);

      useEffect(() => { loadAll(); }, [loadAll]);

      const openEditUser = (u) => {
        setSelectedUsername(u.username);
        setEditForm({
          username: u.username,
          displayName: u.displayName || u.username,
          roleLabel: u.roleLabel || (u.isAdmin ? '超级管理员' : '普通成员'),
          isAdmin: Boolean(u.isAdmin),
          enabled: u.enabled !== false,
          newPassword: '',
          departmentIds: [...(u.departmentIds || [])],
          projectIds: [...(u.projectIds || [])],
          permissions: { ...(u.permissions || {}) },
        });
      };

      const applyPreset = (presetKey, setter) => {
        const preset = overview.presets && overview.presets[presetKey];
        if (!preset) return;
        setter((prev) => ({
          ...prev,
          isAdmin: Boolean(preset.isAdmin),
          roleLabel: preset.label,
          permissions: { ...(preset.permissions || {}) },
        }));
      };

      const toggleArr = (arr, id) => (arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id]);

      const handleSaveUser = async () => {
        if (!editForm) return;
        setBusy(true);
        try {
          await apiJson('/api/auth/admin/users/update', editForm);
          showToast(`已保存「${editForm.username}」的权限配置`);
          await loadAll();
          setSelectedUsername('');
          setEditForm(null);
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleDeleteUser = async (username) => {
        if (!window.confirm(`确定删除账号「${username}」吗？`)) return;
        setBusy(true);
        try {
          await apiJson('/api/auth/admin/users/delete', { username });
          showToast(`已删除账号「${username}」`);
          if (selectedUsername === username) { setSelectedUsername(''); setEditForm(null); }
          await loadAll();
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleCreateUser = async () => {
        setBusy(true);
        try {
          await apiJson('/api/auth/admin/users/create', newUser);
          showToast(`已创建账号「${newUser.username}」`);
          setCreateModal(null);
          await loadAll();
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleSaveDept = async () => {
        setBusy(true);
        try {
          await apiJson('/api/auth/admin/departments/save', newDept);
          showToast(`已保存部门「${newDept.name}」`);
          setCreateModal(null);
          await loadAll();
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleDeleteDept = async (d) => {
        if (!window.confirm(`确定删除部门空间「${d.name}」吗？`)) return;
        setBusy(true);
        try {
          await apiJson('/api/auth/admin/departments/delete', { id: d.id });
          showToast(`已删除部门「${d.name}」`);
          await loadAll();
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleSaveProj = async () => {
        setBusy(true);
        try {
          await apiJson('/api/auth/admin/projects/save', newProj);
          showToast(`已保存项目空间「${newProj.name}」`);
          setCreateModal(null);
          await loadAll();
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      const handleDeleteProj = async (p) => {
        if (!window.confirm(`确定删除项目空间「${p.name}」吗？`)) return;
        setBusy(true);
        try {
          await apiJson('/api/auth/admin/projects/delete', { id: p.id });
          showToast(`已删除项目空间「${p.name}」`);
          await loadAll();
        } catch (e) {
          showToast(e.message);
        } finally {
          setBusy(false);
        }
      };

      if (loading) {
        return h('div', { className: 'faa-root' }, h('div', { className: 'faa-empty' }, '加载权限配置中...'));
      }
      if (forbidden) {
        return h('div', { className: 'faa-root' }, h('div', { className: 'faa-empty' }, '仅管理员账号可访问权限管理'));
      }

      const deptMap = Object.fromEntries((overview.departments || []).map((d) => [d.id, d.name]));
      const projMap = Object.fromEntries((overview.projects || []).map((p) => [p.id, p.name]));

      const renderPermMatrix = (form, setter) => h(
        'div',
        { className: 'faa-perm-box' },
        h(
          'div',
          { className: 'faa-perm-presets' },
          h('span', { className: 'faa-muted' }, '快捷预设：'),
          Object.entries(overview.presets || {}).map(([pk, pv]) =>
            h('button', {
              key: pk, type: 'button', className: 'faa-btn faa-btn-secondary faa-btn-sm',
              onClick: () => applyPreset(pk, setter),
            }, pv.label)
          )
        ),
        form.isAdmin
          ? h('div', { className: 'faa-admin-note' }, '管理员账号默认拥有全部功能与全部个人 / 部门 / 项目空间权限。')
          : h(
              'div',
              { className: 'faa-perm-groups' },
              (overview.permissionGroups || []).map((grp) =>
                h(
                  'div',
                  { key: grp.group, className: 'faa-perm-group' },
                  h('div', { className: 'faa-perm-group-title' }, grp.group),
                  h(
                    'div',
                    { className: 'faa-perm-items' },
                    grp.items.map((it) =>
                      h(
                        'label',
                        { key: it.key, className: 'faa-chk' },
                        h('input', {
                          type: 'checkbox',
                          checked: Boolean(form.permissions && form.permissions[it.key]),
                          onChange: () => setter((prev) => ({
                            ...prev,
                            permissions: { ...(prev.permissions || {}), [it.key]: !prev.permissions[it.key] },
                          })),
                        }),
                        h('span', null, it.label)
                      )
                    )
                  )
                )
              )
            )
      );

      let bodyContent = null;
      if (tab === 'users' && editForm) {
        bodyContent = h(
          'div',
          { className: 'faa-body' },
          h(
            'div',
            { className: 'faa-head' },
            h(
              'div',
              { className: 'faa-crumb-inline' },
              h('button', { type: 'button', className: 'faa-link', onClick: () => { setSelectedUsername(''); setEditForm(null); } }, '‹ 返回列表'),
              h('span', { className: 'faa-title-sm' }, `${editForm.displayName}（${editForm.username}）`)
            ),
            h(
              'div',
              { className: 'faa-actions' },
              h('button', { type: 'button', className: 'faa-btn faa-btn-secondary', onClick: () => { setSelectedUsername(''); setEditForm(null); } }, '取消'),
              h('button', { type: 'button', className: 'faa-btn faa-btn-primary', disabled: busy, onClick: handleSaveUser }, '保存权限')
            )
          ),
          h(
            'div',
            { className: 'faa-card' },
            h('div', { className: 'faa-card-title' }, '基本信息与角色'),
            h(
              'div',
              { className: 'faa-grid-2' },
              h('label', { className: 'faa-field' }, h('span', null, '姓名/显示名'), h('input', { className: 'faa-input', value: editForm.displayName, onChange: (e) => setEditForm({ ...editForm, displayName: e.target.value }) })),
              h('label', { className: 'faa-field' }, h('span', null, '岗位角色名'), h('input', { className: 'faa-input', value: editForm.roleLabel, onChange: (e) => setEditForm({ ...editForm, roleLabel: e.target.value }) })),
              h('label', { className: 'faa-field' }, h('span', null, '重置密码（留空不改）'), h('input', { className: 'faa-input', type: 'password', placeholder: '至少 6 位', value: editForm.newPassword, onChange: (e) => setEditForm({ ...editForm, newPassword: e.target.value }) })),
              h(
                'div',
                { className: 'faa-field faa-field-checks' },
                h('label', { className: 'faa-chk' }, h('input', { type: 'checkbox', checked: editForm.isAdmin, onChange: (e) => setEditForm({ ...editForm, isAdmin: e.target.checked, roleLabel: e.target.checked ? '管理员' : (editForm.roleLabel === '超级管理员' || editForm.roleLabel === '管理员' ? '标准咨询师' : editForm.roleLabel) }) }), h('span', null, '管理员')),
                h('label', { className: 'faa-chk' }, h('input', { type: 'checkbox', checked: editForm.enabled, onChange: (e) => setEditForm({ ...editForm, enabled: e.target.checked }) }), h('span', null, '启用账号'))
              )
            )
          ),
          h(
            'div',
            { className: 'faa-card' },
            h('div', { className: 'faa-card-title' }, '所属部门空间与项目空间'),
            h(
              'div',
              { className: 'faa-space-row' },
              h('div', { className: 'faa-space-lbl' }, '部门空间'),
              h(
                'div',
                { className: 'faa-perm-items' },
                (overview.departments || []).map((d) =>
                  h('label', { key: d.id, className: 'faa-chk' },
                    h('input', { type: 'checkbox', checked: editForm.isAdmin || editForm.departmentIds.includes(d.id), disabled: editForm.isAdmin, onChange: () => setEditForm({ ...editForm, departmentIds: toggleArr(editForm.departmentIds, d.id) }) }),
                    h('span', null, d.name)
                  )
                )
              )
            ),
            h(
              'div',
              { className: 'faa-space-row' },
              h('div', { className: 'faa-space-lbl' }, '项目空间'),
              h(
                'div',
                { className: 'faa-perm-items' },
                (overview.projects || []).map((p) =>
                  h('label', { key: p.id, className: 'faa-chk' },
                    h('input', { type: 'checkbox', checked: editForm.isAdmin || editForm.projectIds.includes(p.id), disabled: editForm.isAdmin, onChange: () => setEditForm({ ...editForm, projectIds: toggleArr(editForm.projectIds, p.id) }) }),
                    h('span', null, p.name)
                  )
                )
              )
            )
          ),
          h(
            'div',
            { className: 'faa-card' },
            h('div', { className: 'faa-card-title' }, '功能与空间权限分配'),
            renderPermMatrix(editForm, setEditForm)
          )
        );
      } else if (tab === 'users') {
        bodyContent = h(
          'div',
          { className: 'faa-table-wrap' },
          h(
            'table',
            { className: 'faa-table' },
            h('colgroup', null, ['24%', '20%', '36%', '20%'].map((w, i) => h('col', { key: i, style: { width: w } }))),
            h('thead', null, h('tr', null, ['账号 / 姓名', '角色 / 状态', '所属空间', '操作'].map((t) => h('th', { key: t }, t)))),
            h(
              'tbody',
              null,
              (overview.users || []).map((u) => {
                const deptNames = u.isAdmin ? '全部部门' : ((u.departmentIds || []).map((id) => deptMap[id]).filter(Boolean).join('、') || '—');
                const projNames = u.isAdmin ? '全部项目' : ((u.projectIds || []).map((id) => projMap[id]).filter(Boolean).join('、') || '—');
                return h(
                  'tr',
                  { key: u.username },
                  h('td', null, h('div', { className: 'faa-user-id' }, u.username), h('div', { className: 'faa-sub' }, u.displayName)),
                  h('td', null,
                    h('div', { className: 'faa-badge-stack' },
                      h('span', { className: `faa-badge ${u.isAdmin ? 'faa-b-blue' : 'faa-b-neutral'}` }, u.roleLabel || (u.isAdmin ? '管理员' : '普通成员')),
                      h('span', { className: `faa-badge ${u.enabled ? 'faa-b-green' : 'faa-b-red'}` }, u.enabled ? '启用' : '禁用')
                    )
                  ),
                  h('td', { className: 'faa-sub' }, h('div', null, `部门：${deptNames}`), h('div', null, `项目：${projNames}`)),
                  h(
                    'td',
                    null,
                    h('div', { className: 'faa-row-ops' },
                      h('button', { type: 'button', className: 'faa-link', onClick: () => openEditUser(u) }, '分配权限'),
                      meUser && u.username !== meUser.username
                        ? h('button', { type: 'button', className: 'faa-link faa-link-danger', onClick: () => handleDeleteUser(u.username) }, '删除')
                        : null
                    )
                  )
                );
              })
            )
          )
        );
      } else if (tab === 'departments') {
        bodyContent = h(
          'div',
          { className: 'faa-table-wrap' },
          h(
            'table',
            { className: 'faa-table' },
            h('colgroup', null, ['26%', '42%', '12%', '20%'].map((w, i) => h('col', { key: i, style: { width: w } }))),
            h('thead', null, h('tr', null, ['部门名称', '说明', '成员', '操作'].map((t) => h('th', { key: t }, t)))),
            h(
              'tbody',
              null,
              (overview.departments || []).map((d) => {
                const cnt = (overview.users || []).filter((u) => u.isAdmin || (u.departmentIds || []).includes(d.id)).length;
                return h(
                  'tr',
                  { key: d.id },
                  h('td', { style: { fontWeight: 500 } }, d.name),
                  h('td', { className: 'faa-sub' }, d.description || '—'),
                  h('td', null, `${cnt} 人`),
                  h(
                    'td',
                    null,
                    h('div', { className: 'faa-row-ops' },
                      h('button', { type: 'button', className: 'faa-link', onClick: () => { setNewDept({ id: d.id, name: d.name, description: d.description || '' }); setCreateModal('dept'); } }, '编辑'),
                      h('button', { type: 'button', className: 'faa-link faa-link-danger', onClick: () => handleDeleteDept(d) }, '删除')
                    )
                  )
                );
              })
            )
          )
        );
      } else {
        bodyContent = h(
          'div',
          { className: 'faa-table-wrap' },
          h(
            'table',
            { className: 'faa-table' },
            h('colgroup', null, ['26%', '20%', '24%', '10%', '20%'].map((w, i) => h('col', { key: i, style: { width: w } }))),
            h('thead', null, h('tr', null, ['项目空间', '所属部门', '说明', '成员', '操作'].map((t) => h('th', { key: t }, t)))),
            h(
              'tbody',
              null,
              (overview.projects || []).map((p) => {
                const cnt = (overview.users || []).filter((u) => u.isAdmin || (u.projectIds || []).includes(p.id)).length;
                return h(
                  'tr',
                  { key: p.id },
                  h('td', { style: { fontWeight: 500 } }, p.name),
                  h('td', { className: 'faa-sub' }, deptMap[p.departmentId] || '—'),
                  h('td', { className: 'faa-sub' }, p.description || '—'),
                  h('td', null, `${cnt} 人`),
                  h(
                    'td',
                    null,
                    h('div', { className: 'faa-row-ops' },
                      h('button', { type: 'button', className: 'faa-link', onClick: () => { setNewProj({ id: p.id, name: p.name, departmentId: p.departmentId || '', description: p.description || '' }); setCreateModal('proj'); } }, '编辑'),
                      h('button', { type: 'button', className: 'faa-link faa-link-danger', onClick: () => handleDeleteProj(p) }, '删除')
                    )
                  )
                );
              })
            )
          )
        );
      }

      const openCreateForCurrentTab = () => {
        if (tab === 'users') {
          const preset = overview.presets && overview.presets.consultant;
          setNewUser({
            username: '', displayName: '', password: '', isAdmin: false, roleLabel: '标准咨询师',
            departmentIds: (overview.departments || []).slice(0, 1).map((d) => d.id),
            projectIds: (overview.projects || []).slice(0, 1).map((p) => p.id),
            permissions: { ...((preset && preset.permissions) || {}) },
          });
          setCreateModal('user');
        } else if (tab === 'departments') {
          setNewDept({ id: '', name: '', description: '' });
          setCreateModal('dept');
        } else {
          setNewProj({ id: '', name: '', departmentId: (overview.departments[0] && overview.departments[0].id) || '', description: '' });
          setCreateModal('proj');
        }
      };

      const createBtnLabel = tab === 'users' ? '＋ 新建用户' : (tab === 'departments' ? '＋ 新建部门' : '＋ 新建项目空间');

      return h(
        'div',
        { className: 'faa-root' },
        h(
          'div',
          { className: 'faa-topbar' },
          h(
            'div',
            { className: 'faa-tabs', role: 'tablist' },
            [
              ['users', '用户与权限', (overview.users || []).length],
              ['departments', '部门空间', (overview.departments || []).length],
              ['projects', '项目空间', (overview.projects || []).length],
            ].map(([k, lbl, cnt]) =>
              h('button', {
                key: k,
                type: 'button',
                role: 'tab',
                'aria-selected': tab === k,
                className: `faa-tab ${tab === k ? 'active' : ''}`,
                onClick: () => { setTab(k); setSelectedUsername(''); setEditForm(null); },
              }, h('span', null, lbl), h('span', { className: 'faa-tab-count' }, cnt))
            )
          ),
          !editForm
            ? h('button', { type: 'button', className: 'faa-btn faa-btn-primary', onClick: openCreateForCurrentTab }, createBtnLabel)
            : null
        ),
        bodyContent,

        createModal === 'user'
          ? h(
              'div',
              { className: 'faa-modal-bg', onClick: (e) => { e.stopPropagation(); if (e.target === e.currentTarget) setCreateModal(null); } },
              h(
                'div',
                { className: 'faa-modal', onClick: (e) => e.stopPropagation() },
                h('div', { className: 'faa-modal-head' }, h('span', null, '新建用户账号'), h('button', { type: 'button', className: 'faa-close', onClick: () => setCreateModal(null) }, '×')),
                h(
                  'div',
                  { className: 'faa-modal-body' },
                  h(
                    'div',
                    { className: 'faa-grid-2' },
                    h('label', { className: 'faa-field' }, h('span', null, '登录账号'), h('input', { className: 'faa-input', placeholder: '如 zhangsan', value: newUser.username, onChange: (e) => setNewUser({ ...newUser, username: e.target.value }) })),
                    h('label', { className: 'faa-field' }, h('span', null, '姓名/显示名'), h('input', { className: 'faa-input', placeholder: '如 张三', value: newUser.displayName, onChange: (e) => setNewUser({ ...newUser, displayName: e.target.value }) })),
                    h('label', { className: 'faa-field' }, h('span', null, '初始密码'), h('input', { className: 'faa-input', type: 'password', placeholder: '至少 6 位', value: newUser.password, onChange: (e) => setNewUser({ ...newUser, password: e.target.value }) })),
                    h('label', { className: 'faa-field' }, h('span', null, '角色名称'), h('input', { className: 'faa-input', value: newUser.roleLabel, onChange: (e) => setNewUser({ ...newUser, roleLabel: e.target.value }) }))
                  ),
                  h(
                    'div',
                    { className: 'faa-space-row' },
                    h('div', { className: 'faa-space-lbl' }, '部门空间'),
                    h('div', { className: 'faa-perm-items' }, (overview.departments || []).map((d) =>
                      h('label', { key: d.id, className: 'faa-chk' },
                        h('input', { type: 'checkbox', checked: newUser.departmentIds.includes(d.id), onChange: () => setNewUser({ ...newUser, departmentIds: toggleArr(newUser.departmentIds, d.id) }) }),
                        h('span', null, d.name)
                      )
                    ))
                  ),
                  h(
                    'div',
                    { className: 'faa-space-row' },
                    h('div', { className: 'faa-space-lbl' }, '项目空间'),
                    h('div', { className: 'faa-perm-items' }, (overview.projects || []).map((p) =>
                      h('label', { key: p.id, className: 'faa-chk' },
                        h('input', { type: 'checkbox', checked: newUser.projectIds.includes(p.id), onChange: () => setNewUser({ ...newUser, projectIds: toggleArr(newUser.projectIds, p.id) }) }),
                        h('span', null, p.name)
                      )
                    ))
                  ),
                  renderPermMatrix(newUser, setNewUser)
                ),
                h(
                  'div',
                  { className: 'faa-modal-foot' },
                  h('button', { type: 'button', className: 'faa-btn faa-btn-secondary', onClick: () => setCreateModal(null) }, '取消'),
                  h('button', { type: 'button', className: 'faa-btn faa-btn-primary', disabled: busy, onClick: handleCreateUser }, '创建账号')
                )
              )
            )
          : null,

        createModal === 'dept'
          ? h(
              'div',
              { className: 'faa-modal-bg', onClick: (e) => { e.stopPropagation(); if (e.target === e.currentTarget) setCreateModal(null); } },
              h(
                'div',
                { className: 'faa-modal', style: { width: '400px' }, onClick: (e) => e.stopPropagation() },
                h('div', { className: 'faa-modal-head' }, h('span', null, newDept.id ? '编辑部门空间' : '新建部门空间'), h('button', { type: 'button', className: 'faa-close', onClick: () => setCreateModal(null) }, '×')),
                h(
                  'div',
                  { className: 'faa-modal-body' },
                  h('label', { className: 'faa-field' }, h('span', null, '部门名称'), h('input', { className: 'faa-input', placeholder: '如：市政与环保部', value: newDept.name, onChange: (e) => setNewDept({ ...newDept, name: e.target.value }) })),
                  h('label', { className: 'faa-field' }, h('span', null, '说明'), h('input', { className: 'faa-input', placeholder: '可选', value: newDept.description, onChange: (e) => setNewDept({ ...newDept, description: e.target.value }) }))
                ),
                h(
                  'div',
                  { className: 'faa-modal-foot' },
                  h('button', { type: 'button', className: 'faa-btn faa-btn-secondary', onClick: () => setCreateModal(null) }, '取消'),
                  h('button', { type: 'button', className: 'faa-btn faa-btn-primary', disabled: busy, onClick: handleSaveDept }, '保存')
                )
              )
            )
          : null,

        createModal === 'proj'
          ? h(
              'div',
              { className: 'faa-modal-bg', onClick: (e) => { e.stopPropagation(); if (e.target === e.currentTarget) setCreateModal(null); } },
              h(
                'div',
                { className: 'faa-modal', style: { width: '420px' }, onClick: (e) => e.stopPropagation() },
                h('div', { className: 'faa-modal-head' }, h('span', null, newProj.id ? '编辑项目空间' : '新建项目空间'), h('button', { type: 'button', className: 'faa-close', onClick: () => setCreateModal(null) }, '×')),
                h(
                  'div',
                  { className: 'faa-modal-body' },
                  h('label', { className: 'faa-field' }, h('span', null, '项目空间名称'), h('input', { className: 'faa-input', placeholder: '如：奶西地块学校项目组', value: newProj.name, onChange: (e) => setNewProj({ ...newProj, name: e.target.value }) })),
                  h(
                    'label',
                    { className: 'faa-field' },
                    h('span', null, '归属部门'),
                    h(
                      'select',
                      { className: 'faa-input', value: newProj.departmentId, onChange: (e) => setNewProj({ ...newProj, departmentId: e.target.value }) },
                      h('option', { value: '' }, '不指定'),
                      (overview.departments || []).map((d) => h('option', { key: d.id, value: d.id }, d.name))
                    )
                  ),
                  h('label', { className: 'faa-field' }, h('span', null, '说明'), h('input', { className: 'faa-input', placeholder: '可选', value: newProj.description, onChange: (e) => setNewProj({ ...newProj, description: e.target.value }) }))
                ),
                h(
                  'div',
                  { className: 'faa-modal-foot' },
                  h('button', { type: 'button', className: 'faa-btn faa-btn-secondary', onClick: () => setCreateModal(null) }, '取消'),
                  h('button', { type: 'button', className: 'faa-btn faa-btn-primary', disabled: busy, onClick: handleSaveProj }, '保存')
                )
              )
            )
          : null,

        toast ? h('div', { className: 'faa-toast' }, toast) : null
      );
    }

    exports.name = 'feasi-auth-admin-ui';
    exports.inject = ['slots'];
    exports.apply = function apply(ctx) {
      let disposed = false;
      ctx.on('dispose', () => { disposed = true; });
      // Register「权限管理」exclusively inside DSH bottom-left Settings for authenticated admins
      fetch('/api/auth/me', { credentials: 'same-origin' })
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (disposed) return;
          if (data && data.authenticated && data.user && data.user.isAdmin) {
            ctx.slots.inject('settings.section', () =>
              ctx.slots.register(
                {
                  name: 'settings.section',
                  id: SECTION_ID,
                  order: 15,
                  label: () => '权限管理',
                },
                AdminPermissionsSection
              )
            );
            ctx.slots.inject('settings.section.icon', () =>
              ctx.slots.register(
                {
                  name: 'settings.section.icon',
                  id: SECTION_ID,
                },
                ShieldIcon
              )
            );
          }
        })
        .catch(() => {});
    };

    return module.exports;
  },
  meta: () => ({
    stylesheets: {
      'src/client/feasi-auth-admin.css': {
        text: () => `
.faa-root, .faa-root *, .faa-root *::before, .faa-root *::after { box-sizing: border-box; }
.faa-root {
  display: flex; flex-direction: column; gap: 14px; width: 100%; min-width: 0;
  color: var(--dsw-alias-label-primary, #0f1115); font-size: 13px; line-height: 1.5;
}
.faa-topbar {
  display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
}
.faa-tabs {
  display: inline-flex; align-items: center; gap: 2px; padding: 3px; border-radius: 9px;
  background: var(--dsw-alias-bg-layer-3, #f1f3f5);
}
.faa-tab {
  height: 28px; padding: 0 11px; border: none; border-radius: 7px; background: transparent;
  color: #61666b; font: inherit; font-size: 12.5px; cursor: pointer;
  display: inline-flex; align-items: center; gap: 5px; white-space: nowrap;
}
.faa-tab:hover { color: #0f1115; }
.faa-tab.active {
  background: var(--dsw-alias-bg-base, #ffffff); color: #0f1115; font-weight: 600;
  box-shadow: 0 1px 2px rgba(15, 17, 21, 0.08);
}
.faa-tab-count { font-size: 11px; color: #81858c; font-weight: 400; font-variant-numeric: tabular-nums; }
.faa-body { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.faa-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.faa-crumb-inline { display: flex; align-items: center; gap: 6px; min-width: 0; }
.faa-title-sm { font-size: 14px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.faa-actions { display: flex; gap: 8px; flex-shrink: 0; }
.faa-btn { height: 30px; padding: 0 12px; border-radius: 8px; font: inherit; font-size: 12.5px; font-weight: 500; cursor: pointer; border: 0.5px solid transparent; white-space: nowrap; }
.faa-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.faa-btn-primary { background: #0f1115; color: #fff; border-color: #0f1115; }
.faa-btn-secondary { background: #fff; color: #0f1115; border-color: rgba(0,0,0,0.12); }
.faa-btn-secondary:hover:not(:disabled) { background: rgba(38,49,72,0.055); }
.faa-btn-sm { height: 25px; padding: 0 8px; font-size: 11.5px; border-radius: 6px; }
.faa-link { border: none; background: transparent; color: #4176e6; font: inherit; font-size: 12px; cursor: pointer; padding: 2px 5px; border-radius: 5px; white-space: nowrap; }
.faa-link:hover { background: #edf3fe; }
.faa-link-danger { color: #dc2626; }
.faa-link-danger:hover { background: #fef2f2; }
.faa-table-wrap { border: 0.5px solid rgba(0,0,0,0.10); border-radius: 10px; overflow: hidden; background: var(--dsw-alias-bg-base, #fff); }
.faa-table { width: 100%; border-collapse: collapse; table-layout: fixed; font-size: 12.5px; }
.faa-table th { text-align: left; font-weight: 500; color: #61666b; background: #f9fafb; padding: 8px 10px; border-bottom: 0.5px solid rgba(0,0,0,0.10); font-size: 12px; }
.faa-table td { padding: 9px 10px; border-bottom: 0.5px solid rgba(0,0,0,0.055); vertical-align: middle; word-break: break-word; }
.faa-table tr:last-child td { border-bottom: none; }
.faa-user-id { font-weight: 600; color: #0f1115; }
.faa-badge-stack { display: flex; flex-wrap: wrap; gap: 4px; }
.faa-row-ops { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }
.faa-sub { font-size: 11.5px; color: #61666b; line-height: 1.45; }
.faa-muted { color: #81858c; font-size: 12px; }
.faa-badge { display: inline-flex; align-items: center; height: 20px; padding: 0 7px; border-radius: 999px; font-size: 11px; font-weight: 500; white-space: nowrap; }
.faa-b-blue { background: #edf3fe; color: #4176e6; }
.faa-b-green { background: #e6faed; color: #16a34a; }
.faa-b-red { background: #fef2f2; color: #dc2626; }
.faa-b-neutral { background: #f1f3f5; color: #61666b; }
.faa-card { border: 0.5px solid rgba(0,0,0,0.10); border-radius: 10px; padding: 12px 14px; background: var(--dsw-alias-bg-base, #fff); display: flex; flex-direction: column; gap: 10px; }
.faa-card-title { font-size: 12.5px; font-weight: 600; color: #0f1115; }
.faa-grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.faa-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: #61666b; min-width: 0; }
.faa-field-checks { flex-direction: row; align-items: center; gap: 14px; padding-top: 18px; }
.faa-input { height: 32px; width: 100%; min-width: 0; padding: 0 10px; border: 0.5px solid rgba(0,0,0,0.12); border-radius: 7px; font: inherit; font-size: 12.5px; color: #0f1115; background: #fff; outline: none; }
.faa-input:focus { border-color: #4176e6; }
.faa-space-row { display: flex; flex-direction: column; gap: 5px; }
.faa-space-lbl { font-size: 12px; font-weight: 500; color: #61666b; }
.faa-perm-box { display: flex; flex-direction: column; gap: 10px; }
.faa-perm-presets { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.faa-admin-note { padding: 10px 12px; border-radius: 8px; background: #edf3fe; color: #4176e6; font-size: 12px; }
.faa-perm-groups { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.faa-perm-group { border: 0.5px solid rgba(0,0,0,0.08); border-radius: 8px; padding: 9px 10px; background: #f9fafb; display: flex; flex-direction: column; gap: 6px; }
.faa-perm-group-title { font-size: 12px; font-weight: 600; color: #0f1115; }
.faa-perm-items { display: flex; flex-wrap: wrap; gap: 6px 12px; }
.faa-chk { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; color: #0f1115; cursor: pointer; }
.faa-chk input { width: 13px; height: 13px; accent-color: #0f1115; margin: 0; }
.faa-empty { padding: 48px 0; text-align: center; color: #81858c; font-size: 13px; }
.faa-modal-bg { position: fixed; inset: 0; background: rgba(15,17,21,0.34); display: flex; align-items: center; justify-content: center; z-index: 1200; }
.faa-modal { width: 580px; max-width: 92vw; max-height: 84vh; background: #fff; border-radius: 12px; border: 0.5px solid rgba(0,0,0,0.12); box-shadow: 0 18px 44px rgba(15,17,21,0.18); display: flex; flex-direction: column; overflow: hidden; }
.faa-modal-head { padding: 12px 16px; border-bottom: 0.5px solid rgba(0,0,0,0.08); display: flex; align-items: center; justify-content: space-between; font-weight: 600; font-size: 13.5px; }
.faa-close { border: none; background: transparent; font-size: 16px; color: #61666b; cursor: pointer; width: 26px; height: 26px; border-radius: 6px; }
.faa-close:hover { background: rgba(38,49,72,0.06); }
.faa-modal-body { padding: 14px 16px; overflow-y: auto; display: flex; flex-direction: column; gap: 12px; }
.faa-modal-foot { padding: 10px 16px; border-top: 0.5px solid rgba(0,0,0,0.08); display: flex; justify-content: flex-end; gap: 8px; }
.faa-toast { position: fixed; bottom: 24px; left: 50%; transform: translateX(-50%); background: #0f1115; color: #fff; font-size: 12.5px; padding: 8px 16px; border-radius: 999px; z-index: 1300; }
`
      }
    }
  })
});
