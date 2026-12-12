window.__ModuleLoader__.load({
  id: 'dsh-plugin-feasi-workbench',
  factory(require) {
    const { createElement: h, useEffect, useState, useCallback } = require('react')
    const panel = 'feasi-workbench-v2'

    function Icon() {
      return h('svg', { viewBox: '0 0 24 24', width: 18, height: 18, fill: 'none',
        stroke: 'currentColor', strokeWidth: 1.7, strokeLinejoin: 'round', 'aria-hidden': true },
        h('path', { d: 'M5 3h10l4 4v14H5z M14 3v5h5 M8 12h8 M8 16h6' }))
    }

    function checkOrigin(origin) {
      if (typeof origin !== 'string' || !/^http:\/\/127\.0\.0\.1:[1-9]\d{3,4}$/.test(origin) ||
          Number(origin.split(':')[2]) < 1024 || Number(origin.split(':')[2]) > 65535) {
        throw new Error('本地预览地址无效')
      }
      const host = window.location
      // Cookies have no port isolation. Keep the parent on a distinct loopback host too.
      if (host.protocol !== 'http:' || !['localhost', '[::1]'].includes(host.hostname) ||
          origin === host.origin) {
        throw new Error('请通过 http://localhost:端口 打开本机 DSH，演示保留 127.0.0.1 以隔离 Cookie')
      }
      if (!('credentialless' in window.HTMLIFrameElement.prototype)) {
        throw new Error('浏览器不支持无凭据嵌入，请使用支持此功能的 Chromium 或单独打开静态演示')
      }
      return origin
    }

    const servicePath = '/writing-v2/'
    const frameStyle = { display: 'block', width: '100%', height: '100%', border: 0 }

    function targetOf(result) {
      if (result?.ok !== true) throw new Error('当前账号未获工作台访问权限，请重新登录后再试。')
      const value = result.value
      if (value && typeof value === 'object' && !Array.isArray(value)) {
        const keys = Object.keys(value)
        // The existing preview RPC has exactly one property and no mode discriminator.
        if (keys.length === 1 && keys[0] === 'origin') return checkOrigin(value.origin)
        if (keys.length === 2 && keys.includes('mode') && keys.includes('path') &&
            value.mode === 'server' && value.path === servicePath &&
            ['https:', 'http:'].includes(window.location.protocol) &&
            (!window.document?.baseURI || new URL(window.document.baseURI).origin === window.location.origin)) {
          return servicePath
        }
      }
      throw new Error('工作台入口配置无效，请联系管理员核对。')
    }

    function Workbench({ getOrigin }) {
      const [target, setTarget] = useState('')
      const [error, setError] = useState('')
      const [open, setOpen] = useState(false)
      const [attempt, retry] = useState(0)
      useEffect(() => {
        const controller = new AbortController()
        const { signal } = controller
        setOpen(false)
        setTarget('')
        setError('')
        const timer = window.setTimeout?.(() => {
          controller.abort()
          setError('工作台入口响应超时，请检查连接。')
        }, 15000)
        Promise.resolve().then(() => getOrigin(signal)).then((result) => {
          if (signal.aborted) return
          try {
            setTarget(targetOf(result))
          } catch (err) {
            setError(err.message)
          }
        }, () => {
          if (!signal.aborted) setError('无法读取工作台入口，请检查连接。')
        }).finally(() => window.clearTimeout?.(timer))
        return () => {
          window.clearTimeout?.(timer)
          controller.abort()
        }
      }, [getOrigin, attempt])
      const origin = target === servicePath ? '' : target
      // The credentialless property must be set before the first navigation.
      const attach = useCallback((frame) => {
        if (!frame || !origin) return
        frame.credentialless = true
        frame.src = checkOrigin(origin) + '/#dsh-embedded'
      }, [origin])
      if (error) return h('section', { role: 'alert', style: { margin: 'auto', padding: 24 } },
        h('p', null, error),
        h('button', { type: 'button', onClick: () => retry(attempt + 1) }, '重试'))
      if (!target) return h('p', { role: 'status' }, '正在打开推演写作 2.0…')
      if (target === servicePath) {
        const failed = () => setError('无法打开推演写作 2.0，请核对登录状态与服务连接。')
        // Trusted same-origin application. Sandboxing would also disable its nested PDF viewer.
        return h('iframe', {
          key: 'server', src: servicePath, title: '推演写作 2.0',
          referrerPolicy: 'no-referrer',
          allow: "camera 'none'; microphone 'none'; geolocation 'none'",
          style: frameStyle,
          onError: failed,
          onLoad(event) {
            try {
              const doc = event.currentTarget.contentDocument
              if (!doc || doc.location.origin !== window.location.origin ||
                  doc.location.pathname !== servicePath ||
                  !doc.querySelector('meta[name="feasi-service"][content="v2"]')) failed()
            } catch {
              failed()
            }
          }
        })
      }
      if (!open) return h('section', { style: { maxWidth: 520, margin: 'auto', padding: 28 } },
        h('h2', null, '推演写作 2.0'),
        h('p', null, '请确认此地址运行的是你启动的本地演示。'),
        h('code', null, origin),
        h('p', null, '仅使用示例数据。刷新宿主页面后，嵌入版的临时数据会清空。'),
        h('button', { type: 'button', onClick: () => setOpen(true) }, '打开本地演示'))
      return h('iframe', {
        key: 'preview', ref: attach, title: '推演写作 2.0 本地演示',
        sandbox: 'allow-scripts allow-same-origin allow-downloads',
        referrerPolicy: 'no-referrer',
        allow: "camera 'none'; microphone 'none'; geolocation 'none'; clipboard-read 'none'; clipboard-write 'none'",
        style: frameStyle
      })
    }

    return {
      name: 'feasi-workbench-v2-ui',
      inject: ['slots', 'connection'],
      apply(ctx) {
        const getOrigin = (signal) => ctx.connection.rpc.call('/feasi-workbench-v2', 'preview', {}, signal)
        ctx.slots.inject('main', () => ctx.slots.register({
          name: 'main', key: panel, inject: () => ({ getOrigin })
        }, Workbench))
        ctx.slots.inject('sidebar.panellist', () => ctx.slots.register({
          name: 'sidebar.panellist', id: panel, order: 6, label: () => '推演写作 2.0'
        }, Icon))
      }
    }
  }
})
