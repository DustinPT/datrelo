// Datrelo 前端增强脚本：用于按脚本版本切换参数表单区块。

function setupVersionToggle() {
  const select = document.getElementById('script_version_id');
  const container = document.getElementById('version-blocks');
  if (!select || !container) {
    return;
  }
  const update = () => {
    const current = select.value;
    container.querySelectorAll('[data-version-block]').forEach((block) => {
      const active = block.getAttribute('data-version-block') === current;
      block.hidden = !active;
      block.querySelectorAll('input, select, textarea').forEach((el) => {
        el.disabled = !active;
      });
    });
  };
  select.addEventListener('change', update);
  update();
}

function setupRunDetailAutoRefresh() {
  const page = document.getElementById('run-detail-page');
  const status = page && page.getAttribute('data-run-status');
  if (!page || (status !== 'running' && status !== 'queued')) {
    return;
  }

  const intervalMs = Number.parseInt(page.getAttribute('data-auto-refresh-ms') || '5000', 10);
  const refreshDelay = Number.isFinite(intervalMs) && intervalMs > 0 ? intervalMs : 5000;
  let timerId = null;

  const scheduleRefresh = () => {
    if (document.hidden || timerId !== null) {
      return;
    }
    timerId = window.setTimeout(() => {
      window.location.reload();
    }, refreshDelay);
  };

  const clearRefresh = () => {
    if (timerId === null) {
      return;
    }
    window.clearTimeout(timerId);
    timerId = null;
  };

  document.addEventListener('visibilitychange', () => {
    clearRefresh();
    scheduleRefresh();
  });

  scheduleRefresh();
}

document.addEventListener('DOMContentLoaded', () => {
  setupVersionToggle();
  setupRunDetailAutoRefresh();

  document.querySelectorAll('[data-confirm]').forEach((el) => {
    el.addEventListener('submit', (event) => {
      if (!window.confirm(el.getAttribute('data-confirm'))) {
        event.preventDefault();
      }
    });
  });
});
