function escapeHtml(str) {
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll("\"", "&quot;")
    .replaceAll("\x27", "&#39;")
}

export function renderLoginHtml({ title = "可研报告推演写作平台", subtitle = "DeepSeek Harness 企业工作台" } = {}) {
  const safeTitle = escapeHtml(title)
  const safeSub = escapeHtml(subtitle)
  return `<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>登录 · ${safeTitle}</title>
  <style>
    :root {
      --bg: #f6f8fb;
      --card: #ffffff;
      --border: #e5e9f0;
      --text: #0f172a;
      --muted: #64748b;
      --primary: #2563eb;
      --primary-hover: #1d4ed8;
      --danger: #dc2626;
      --danger-bg: #fef2f2;
      --ring: rgba(37, 99, 235, 0.16);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
      background: radial-gradient(circle at 20% 20%, #eef4ff 0%, var(--bg) 55%, #f1f5f9 100%);
      color: var(--text);
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 24px;
    }
    .card {
      width: 100%;
      max-width: 400px;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: 0 18px 45px rgba(15, 23, 42, 0.08);
      padding: 36px 32px 32px;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 12px;
      margin-bottom: 24px;
    }
    .logo {
      width: 40px;
      height: 40px;
      border-radius: 10px;
      background: linear-gradient(135deg, #2563eb 0%, #4f46e5 100%);
      color: #fff;
      font-weight: 700;
      font-size: 18px;
      display: flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
      letter-spacing: 0.5px;
    }
    .title {
      font-size: 18px;
      font-weight: 600;
      line-height: 1.3;
      margin: 0;
    }
    .subtitle {
      font-size: 12.5px;
      color: var(--muted);
      margin: 3px 0 0;
    }
    .field { margin-bottom: 16px; }
    label {
      display: block;
      font-size: 13px;
      font-weight: 500;
      color: #334155;
      margin-bottom: 6px;
    }
    input {
      width: 100%;
      height: 42px;
      padding: 0 13px;
      border: 1px solid #cbd5e1;
      border-radius: 10px;
      font-size: 14px;
      color: var(--text);
      background: #fff;
      outline: none;
      transition: border-color 0.15s, box-shadow 0.15s;
    }
    input:focus {
      border-color: var(--primary);
      box-shadow: 0 0 0 3px var(--ring);
    }
    .error {
      display: none;
      margin-bottom: 16px;
      padding: 10px 12px;
      border-radius: 9px;
      background: var(--danger-bg);
      border: 1px solid #fecaca;
      color: var(--danger);
      font-size: 13px;
      line-height: 1.4;
    }
    .error.show { display: block; }
    button {
      width: 100%;
      height: 42px;
      border: none;
      border-radius: 10px;
      background: var(--primary);
      color: #fff;
      font-size: 14.5px;
      font-weight: 500;
      cursor: pointer;
      transition: background 0.15s, opacity 0.15s;
      margin-top: 4px;
    }
    button:hover { background: var(--primary-hover); }
    button:disabled { opacity: 0.65; cursor: not-allowed; }
    .footer {
      margin-top: 20px;
      text-align: center;
      font-size: 12px;
      color: #94a3b8;
    }
  </style>
</head>
<body>
  <main class="card">
    <div class="brand">
      <div class="logo">可研</div>
      <div>
        <h1 class="title">${safeTitle}</h1>
        <p class="subtitle">${safeSub}</p>
      </div>
    </div>

    <div id="err" class="error" role="alert"></div>

    <form id="loginForm" autocomplete="on">
      <div class="field">
        <label for="username">账号</label>
        <input id="username" name="username" type="text" placeholder="请输入账号" autocomplete="username" required autofocus />
      </div>
      <div class="field">
        <label for="password">密码</label>
        <input id="password" name="password" type="password" placeholder="请输入密码" autocomplete="current-password" required />
      </div>
      <button id="submitBtn" type="submit">登 录</button>
    </form>

    <div class="footer">Powered by DeepSeek Harness</div>
  </main>

  <script>
    (function () {
      const form = document.getElementById("loginForm");
      const errBox = document.getElementById("err");
      const btn = document.getElementById("submitBtn");
      const params = new URLSearchParams(window.location.search);
      const rawNext = params.get("next") || "/";
      const nextUrl = (rawNext.startsWith("/") && !rawNext.startsWith("//") && !rawNext.startsWith("/login")) ? rawNext : "/";

      function showError(msg) {
        errBox.textContent = msg;
        errBox.classList.add("show");
      }

      let submitting = false;
      form.addEventListener("submit", async function (e) {
        e.preventDefault();
        if (submitting) return;
        errBox.classList.remove("show");
        const username = document.getElementById("username").value.trim();
        const password = document.getElementById("password").value;
        if (!username || !password) {
          showError("请输入账号和密码");
          return;
        }
        submitting = true;
        btn.disabled = true;
        btn.textContent = "登录中...";
        try {
          const res = await fetch("/api/auth/login", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "same-origin",
            body: JSON.stringify({ username, password })
          });
          const data = await res.json().catch(() => ({}));
          if (res.ok && data.ok) {
            window.location.href = nextUrl;
            setTimeout(function () { window.location.assign(nextUrl); }, 250);
            return;
          }
          submitting = false;
          showError(data.error || ("登录失败（HTTP " + res.status + "）"));
        } catch (err) {
          submitting = false;
          showError("网络请求失败，请检查服务是否正常运行");
        } finally {
          if (!submitting) {
            btn.disabled = false;
            btn.textContent = "登 录";
          }
        }
      });
    })();
  </script>
</body>
</html>`
}

export const AUTH_WIDGET_JS = `
(function () {
  if (window.__dshFeasiAuthWidgetMounted) return;
  window.__dshFeasiAuthWidgetMounted = true;
  if (window.location.pathname === "/login") return;

  function mount(user) {
    const bar = document.createElement("div");
    bar.id = "dsh-feasi-auth-pill";
    bar.style.cssText = [
      "position:fixed",
      "right:16px",
      "bottom:12px",
      "z-index:900",
      "display:inline-flex",
      "align-items:center",
      "gap:8px",
      "padding:5px 10px",
      "border-radius:999px",
      "background:rgba(255,255,255,0.92)",
      "color:#1e293b",
      "border:1px solid rgba(148,163,184,0.35)",
      "box-shadow:0 4px 14px rgba(15,23,42,0.08)",
      "backdrop-filter:blur(8px)",
      "font-size:12px",
      "font-family:-apple-system,BlinkMacSystemFont,PingFang SC,sans-serif",
      "line-height:1"
    ].join(";");

    const name = document.createElement("span");
    const roleTag = user.isAdmin ? " · 管理员" : (user.roleLabel ? " · " + user.roleLabel : "");
    name.textContent = (user.displayName || user.username) + roleTag;
    name.style.fontWeight = "500";

    const sep = document.createElement("span");
    sep.textContent = "|";
    sep.style.opacity = "0.35";

    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = "退出";
    btn.style.cssText = "border:none;background:transparent;color:#2563eb;cursor:pointer;padding:0;font-size:12px;font-weight:500;";
    btn.addEventListener("click", async function () {
      btn.disabled = true;
      btn.textContent = "退出中...";
      try {
        const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
        const timer = ctrl ? setTimeout(function () { ctrl.abort(); }, 1800) : null;
        await fetch("/api/auth/logout", {
          method: "POST",
          credentials: "same-origin",
          signal: ctrl ? ctrl.signal : undefined
        }).catch(function () {});
        if (timer) clearTimeout(timer);
      } finally {
        window.location.href = "/login";
        setTimeout(function () { window.location.assign("/login"); }, 250);
      }
    });

    bar.appendChild(name);
    bar.appendChild(sep);
    bar.appendChild(btn);
    document.body.appendChild(bar);
  }

  fetch("/api/auth/me", { credentials: "same-origin" })
    .then(function (r) {
      if (r.status === 401) {
        window.location.replace("/login");
        return null;
      }
      return r.json();
    })
    .then(function (data) {
      if (data && data.authenticated && data.user) mount(data.user);
    })
    .catch(function () {});
})();
`
