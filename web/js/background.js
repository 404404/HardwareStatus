/* Browser-local background preferences. Only decoded raster images are stored. */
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
  if(!button || !dialog || !input || !choose || !reset || !status || !preview || !close) return;

  let database, objectUrl = null, busy = false, epoch = 0;
  let channel;
  try { if(typeof BroadcastChannel !== 'undefined') channel = new BroadcastChannel('hardwarestatus.background'); } catch(_error){}
  function openDatabase(){
    if(!database) database = new Promise((resolve, reject) => {
      if(!window.indexedDB){ reject(new Error()); return; }
      const request = indexedDB.open('hardwarestatus-background', 1);
      request.onupgradeneeded = () => request.result.createObjectStore('settings');
      request.onsuccess = () => {
        const db = request.result;
        db.onversionchange = () => { db.close(); database = null; };
        resolve(db);
      };
      request.onerror = () => reject(new Error());
      request.onblocked = () => reject(new Error());
    }).catch(error => { database = null; throw error; });
    return database;
  }
  async function storedImage(operation, blob){
    const db = await openDatabase();
    return new Promise((resolve, reject) => {
      const tx = db.transaction('settings', operation === 'read' ? 'readonly' : 'readwrite');
      const store = tx.objectStore('settings');
      const request = operation === 'read' ? store.get('wallpaper') :
        operation === 'write' ? store.put(blob, 'wallpaper') : store.delete('wallpaper');
      let result;
      request.onsuccess = () => { result = request.result; };
      tx.oncomplete = () => resolve(result);
      tx.onerror = tx.onabort = () => reject(new Error());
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
  async function load(){
    if(busy) return;
    const current = ++epoch;
    try {
      const blob = await storedImage('read');
      if(current === epoch) apply(blob);
    } catch(_error){}
  }
  function setBusy(value){
    busy = value;
    choose.disabled = value;
    reset.disabled = value || !objectUrl;
    input.disabled = value;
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
  button.addEventListener('click', () => {
    status.textContent = objectUrl ? '已设置自定义背景。图片仅保存在此浏览器。' : '图片仅保存在此浏览器。';
    dialog.showModal();
  });
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', event => { if(event.target === dialog) dialog.close(); });
  choose.addEventListener('click', () => input.click());
  input.addEventListener('change', async () => {
    const file = input.files?.[0];
    input.value = '';
    if(!file || busy) return;
    ++epoch;
    setBusy(true);
    status.textContent = '正在处理图片…';
    try {
      const blob = await prepare(file);
      await storedImage('write', blob);
      apply(blob);
      notify();
      status.textContent = '背景已更新。图片仅保存在此浏览器。';
    } catch(error) {
      status.textContent = error instanceof ImageError ? error.message : '背景保存失败，请检查浏览器存储权限后重试。';
    } finally { setBusy(false); }
  });
  reset.addEventListener('click', async () => {
    if(busy) return;
    ++epoch;
    setBusy(true);
    try {
      await storedImage('delete');
      apply(null);
      notify();
      status.textContent = '已恢复默认背景。';
    } catch(_error) { status.textContent = '恢复失败，请检查浏览器存储权限后重试。'; }
    finally { setBusy(false); }
  });
  if(channel) channel.onmessage = event => { if(event.data === 'updated') void load(); };
  document.addEventListener('visibilitychange', () => { if(!document.hidden) void load(); });
  void load();
})();
