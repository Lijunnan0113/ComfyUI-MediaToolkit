// E-09：PSD 保存下载按钮 + 加载上传按钮（与 E-08 配色扩展独立，互不依赖）。
// 按钮 serialize=false，不写入工作流 JSON；不改节点 Schema、输入输出或实例颜色。
// 上传协议与 core/psd_upload.py 对齐：init/chunk/finish 分块，10MiB 每块，仅 .psd。
(function () {
  'use strict';

  const CHUNK_SIZE = 10 * 1024 * 1024;
  const ENDPOINTS = ['/mediatoolkit/psd/upload_psd'];

  async function tryFetch(url, options) {
    const response = await fetch(url, options);
    if (!response.ok) {
      const text = await response.text().catch(() => '');
      throw new Error(`HTTP ${response.status}${text ? ': ' + text : ''}`);
    }
    return response.json();
  }

  async function chunkedUpload(file, onProgress) {
    const totalChunks = Math.max(1, Math.ceil(file.size / CHUNK_SIZE));
    const initForm = new FormData();
    initForm.append('action', 'init');
    initForm.append('filename', file.name);
    initForm.append('total_chunks', String(totalChunks));
    const init = await tryFetch(ENDPOINTS[0], { method: 'POST', body: initForm });
    const uploadId = init.upload_id;

    for (let i = 0; i < totalChunks; i++) {
      const chunk = file.slice(i * CHUNK_SIZE, Math.min((i + 1) * CHUNK_SIZE, file.size));
      const form = new FormData();
      form.append('action', 'chunk');
      form.append('upload_id', uploadId);
      form.append('chunk_index', String(i));
      form.append('file', chunk, file.name);
      await tryFetch(ENDPOINTS[0], { method: 'POST', body: form });
      if (onProgress) onProgress(Math.round(((i + 1) / totalChunks) * 100));
    }

    const finishForm = new FormData();
    finishForm.append('action', 'finish');
    finishForm.append('upload_id', uploadId);
    return tryFetch(ENDPOINTS[0], { method: 'POST', body: finishForm });
  }

  const extension = {
    name: 'MediaToolkit.PSD.Buttons',
    beforeRegisterNodeDef(nodeType, nodeData) {
      const nodeName = nodeData && nodeData.name;

      if (nodeName === 'MediaToolkit_SavePSD') {
        const onExecuted = nodeType.prototype.onExecuted;
        nodeType.prototype.onExecuted = function (message) {
          if (onExecuted) onExecuted.apply(this, arguments);
          if (!message || !Array.isArray(message.psd_filename) || !message.psd_filename.length) return;
          const filename = message.psd_filename[0];
          const subfolder = (message.subfolder && message.subfolder[0]) || '';
          const existing = this.widgets && this.widgets.find((w) => w.name === '下载PSD');
          const callback = () => {
            const params = new URLSearchParams({ filename, subfolder, type: 'output' });
            window.open(`/view?${params.toString()}`, '_blank');
          };
          if (existing) {
            existing.callback = callback;
            return;
          }
          const widget = this.addWidget('button', '下载PSD', null, callback);
          widget.serialize = false;
        };
        return;
      }

      if (nodeName === 'MediaToolkit_LoadPSD') {
        const onNodeCreated = nodeType.prototype.onNodeCreated;
        nodeType.prototype.onNodeCreated = function () {
          if (onNodeCreated) onNodeCreated.apply(this, arguments);
          const widget = this.addWidget('button', '选择PSD文件', null, () => {
            const input = document.createElement('input');
            input.type = 'file';
            input.accept = '.psd';
            input.onchange = async () => {
              const file = input.files && input.files[0];
              if (!file) return;
              const original = widget.name;
              widget.name = '上传中 0%';
              try {
                const result = await chunkedUpload(file, (percent) => {
                  widget.name = `上传中 ${percent}%`;
                  this.setDirtyCanvas(true, true);
                });
                const pathWidget = this.widgets && this.widgets.find((w) => w.name === 'psd_path');
                if (pathWidget) {
                  pathWidget.value = result.path;
                  if (typeof pathWidget.callback === 'function') pathWidget.callback(result.path);
                }
                widget.name = original;
              } catch (error) {
                widget.name = '上传失败';
                alert(`PSD上传失败: ${error && error.message ? error.message : error}`);
                setTimeout(() => {
                  widget.name = original;
                  this.setDirtyCanvas(true, true);
                }, 2000);
              }
              this.setDirtyCanvas(true, true);
            };
            input.click();
          });
          widget.serialize = false;
        };
      }
    },
  };

  const app = (typeof window !== 'undefined' && window.app) || globalThis.app;
  if (!app || typeof app.registerExtension !== 'function') {
    throw new Error('MediaToolkit PSD buttons: ComfyUI app.registerExtension unavailable');
  }
  app.registerExtension(extension);
})();
