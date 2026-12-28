/* Shared server background. The old browser store is used only for migration. */
(function(){
  'use strict';
  const MAX_BYTES = 20 * 1024 * 1024;
  const MAX_SIDE = 3840;
  const MAX_PIXELS = 16000000;
  function supportedImage(bytes){
    const b = new Uint8Array(bytes);
    const text = (start, end) => String.fromCharCode(...b.slice(start, end));
    return (b.length >= 8 && [137,80,78,71,13,10,26,10].every((v,i) => b[i] === v)) ||
      (b.length >= 3 && b[0] === 255 && b[1] === 216 && b[2] === 255) ||
      (b.length >= 12 && text(0,4) === 'RIFF' && text(8,12) === 'WEBP') ||
      (b.length >= 16 && text(4,8) === 'ftyp' && /avif|avis/.test(text(8,32)));
  }
  function imageSize(width, height){
    if(!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0 ||
      width * height > 80000000) return null;
    const scale = Math.min(1, MAX_SIDE / width, MAX_SIDE / height, Math.sqrt(MAX_PIXELS / (width * height)));
    return {width:Math.max(1, Math.round(width * scale)), height:Math.max(1, Math.round(height * scale))};
  }
  if(typeof module !== 'undefined' && module.exports) module.exports = {supportedImage, imageSize, MAX_BYTES};
  if(typeof document === 'undefined') return;

  const button = document.getElementById('backgroundButton');
  const dialog = document.getElementById('backgroundDialog');
  const input = document.getElementById('backgroundInput');
  const choose = document.getElementById('backgroundChoose');
  const reset = document.getElementById('backgroundReset');
  const status = document.getElementById('backgroundStatus');
  const preview = document.getElementById('backgroundPreview');
  const close = document.getElementById('backgroundClose');
  const token = document.getElementById('backgroundToken');
  const migrate = document.getElementById('backgroundMigrate');
  if(!button || !dialog || !input || !choose || !reset || !status || !preview || !close || !token || !migrate) return;

  let objectUrl = null, busy = false, epoch = 0, etag = null, legacy = null;
  let channel;
  try { if(typeof BroadcastChannel !== 'undefined') channel = new BroadcastChannel('hardwarestatus.background'); } catch(_error){}
  function legacyImage(){
    return new Promise(resolve => {
      if(!window.indexedDB){ resolve(null); return; }
      let request;
      try { request = indexedDB.open('hardwarestatus-background', 1); } catch(_error){ resolve(null); return; }
      request.onupgradeneeded = () => { request.transaction.abort(); };
      request.onerror = request.onblocked = () => resolve(null);
      request.onsuccess = () => {
        const db = request.result;
        if(!db.objectStoreNames.contains('settings')){ db.close(); resolve(null); return; }
        try {
          const tx = db.transaction('settings', 'readonly');
          const get = tx.objectStore('settings').get('wallpaper');
          get.onsuccess = () => resolve(get.result instanceof Blob ? get.result : null);
          get.onerror = () => resolve(null);
          tx.oncomplete = tx.onabort = () => db.close();
        } catch(_error){ db.close(); resolve(null); }
      };
    });
  }
  function apply(blob){
    const previous = objectUrl;
    objectUrl = blob instanceof Blob && blob.size ? URL.createObjectURL(blob) : null;
    if(objectUrl){
      const value = 'url(' + JSON.stringify(objectUrl) + ')';
      document.documentElement.style.setProperty('--or-user-background', value);
      document.documentElement.classList.add('has-custom-background');
      preview.style.backgroundImage = value;
    }else{
      document.documentElement.classList.remove('has-custom-background');
      document.documentElement.style.removeProperty('--or-user-background');
      preview.style.removeProperty('background-image');
    }
    preview.classList.toggle('has-image', Boolean(objectUrl));
    if(previous) URL.revokeObjectURL(previous);
    reset.disabled = busy || !objectUrl;
  }
  function setBusy(value){
    busy = value;
    choose.disabled = value;
    reset.disabled = value || !objectUrl;
    migrate.disabled = value;
    input.disabled = value;
  }
  async function load(){
    if(busy) return;
    const current = ++epoch;
    try {
      const headers = etag ? {'If-None-Match':etag} : {};
      const response = await fetch('/json/background', {headers, cache:'no-store'});
      if(current !== epoch) return;
      if(response.status === 304) return;
      if(response.status === 404){
        etag = null; apply(null);
        if(!legacy) legacy = await legacyImage();
        if(current === epoch) migrate.hidden = !legacy;
        return;
      }
      if(!response.ok) return;
      const blob = await response.blob();
      if(current !== epoch) return;
      etag = response.headers.get('ETag');
      apply(blob); migrate.hidden = true;
    } catch(_error){}
  }
  class ImageError extends Error {}
  async function prepare(file){
    if(!file || !file.size || file.size > MAX_BYTES) throw new ImageError('请选择不超过 20 MB 的图片。');
    if(!supportedImage(await file.slice(0,32).arrayBuffer())) throw new ImageError('请选择 JPEG、PNG、WebP 或 AVIF 图片。');
    const url = URL.createObjectURL(file);
    try {
      const image = new Image();
      await new Promise((resolve, reject) => {
        image.onload = resolve;
        image.onerror = () => reject(new ImageError('无法读取这张图片，请换一张试试。'));
        image.src = url;
      });
      const size = imageSize(image.naturalWidth, image.naturalHeight);
      if(!size) throw new ImageError('图片尺寸过大或无效，请换一张试试。');
      const canvas = document.createElement('canvas');
      canvas.width = size.width;
      canvas.height = size.height;
      const context = canvas.getContext('2d');
      if(!context) throw new Error();
      context.drawImage(image, 0, 0, size.width, size.height);
      const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/webp', .9));
      if(!blob) throw new Error();
      return blob;
    } finally { URL.revokeObjectURL(url); }
  }
  function notify(){ try { channel?.postMessage('updated'); } catch(_error){} }
  async function publish(blob){
    const headers = {'Content-Type':blob.type || 'application/octet-stream'};
    if(token.value) headers['X-Admin-Token'] = token.value;
    const response = await fetch('/api/background', {method:'PUT', headers, body:blob});
    if(!response.ok) throw new Error(String(response.status));
    etag = null; apply(blob); migrate.hidden = true; notify();
  }
  function failure(error){
    if(error instanceof ImageError) return error.message;
    if(error?.message === '401') return '请填写有效的管理令牌后重试。';
    if(error?.message === '503') return '请先在服务端配置管理令牌。';
    return '背景保存失败，请检查服务端状态后重试。';
  }
  button.addEventListener('click', () => {
    status.textContent = '背景保存在服务端，所有设备共享。';
    dialog.showModal();
  });
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => { token.value = ''; });
  dialog.addEventListener('click', event => { if(event.target === dialog) dialog.close(); });
  choose.addEventListener('click', () => input.click());
  input.addEventListener('change', async () => {
    const file = input.files?.[0];
    input.value = '';
    if(!file || busy) return;
    ++epoch; setBusy(true);
    status.textContent = '正在处理并上传图片…';
    try {
      await publish(await prepare(file));
      status.textContent = '背景已更新，其他设备将自动同步。';
    } catch(error) { status.textContent = failure(error); }
    finally { setBusy(false); }
  });
  migrate.addEventListener('click', async () => {
    if(!legacy || busy) return;
    ++epoch; setBusy(true);
    try { await publish(legacy); status.textContent = '旧背景已共享。'; }
    catch(error){ status.textContent = failure(error); }
    finally { setBusy(false); }
  });
  reset.addEventListener('click', async () => {
    if(busy) return;
    ++epoch; setBusy(true);
    try {
      const headers = token.value ? {'X-Admin-Token':token.value} : {};
      const response = await fetch('/api/background', {method:'DELETE', headers});
      if(!response.ok) throw new Error(String(response.status));
      etag = null; apply(null); notify();
      status.textContent = '已为所有设备恢复默认背景。';
    } catch(error){ status.textContent = failure(error); }
    finally { setBusy(false); }
  });
  if(channel) channel.onmessage = event => { if(event.data === 'updated') void load(); };
  document.addEventListener('visibilitychange', () => { if(!document.hidden) void load(); });
  window.setInterval(() => { if(!document.hidden) void load(); }, 60000);
  void load();
})();
