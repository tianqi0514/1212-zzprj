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

    function Preview({ getOrigin }) {
      const [origin, setOrigin] = useState('')
      const [error, setError] = useState('')
      const [open, setOpen] = useState(false)
      useEffect(() => {
        const controller = new AbortController()
        const { signal } = controller
        setOpen(false)
        setOrigin('')
        setError('')
        getOrigin(signal).then((result) => {
          if (signal.aborted) return
          if (!result?.ok) throw new Error('未获本地演示访问权限')
          setOrigin(checkOrigin(result.value?.origin))
        }, () => { throw new Error('未能读取本地预览配置') }).catch((err) => {
          if (!signal.aborted) setError(err.message)
        })
        return () => controller.abort()
      }, [getOrigin])
      // The credentialless property must be set before the first navigation.
      const attach = useCallback((frame) => {
        if (!frame || !origin) return
        frame.credentialless = true
        frame.src = checkOrigin(origin) + '/#dsh-embedded'
      }, [origin])
      if (error) return h('p', { role: 'alert' }, error)
      if (!origin) return h('p', { role: 'status' }, '正在读取演示配置…')
      if (!open) return h('section', { style: { maxWidth: 520, margin: 'auto', padding: 28 } },
        h('h2', null, '可研工作台 2.0'),
        h('p', null, '请确认此地址运行的是你启动的本地演示。'),
        h('code', null, origin),
        h('p', null, '仅使用示例数据。刷新宿主页面后，嵌入版的临时数据会清空。'),
        h('button', { type: 'button', onClick: () => setOpen(true) }, '打开本地演示'))
      return h('iframe', {
        ref: attach, title: '可研工作台 2.0 本地演示',
        sandbox: 'allow-scripts allow-same-origin allow-downloads',
        referrerPolicy: 'no-referrer',
        allow: "camera 'none'; microphone 'none'; geolocation 'none'; clipboard-read 'none'; clipboard-write 'none'",
        style: { display: 'block', width: '100%', height: '100%', border: 0 }
      })
    }

    return {
      name: 'feasi-workbench-v2-ui',
      inject: ['slots', 'connection'],
      apply(ctx) {
        const getOrigin = (signal) => ctx.connection.rpc.call('/feasi-workbench-v2', 'preview', {}, signal)
        ctx.slots.inject('main', () => ctx.slots.register({
          name: 'main', key: panel, inject: () => ({ getOrigin })
        }, Preview))
        ctx.slots.inject('sidebar.panellist', () => ctx.slots.register({
          name: 'sidebar.panellist', id: panel, order: 6, label: () => '可研工作台 2.0'
        }, Icon))
      }
    }
  }
})
