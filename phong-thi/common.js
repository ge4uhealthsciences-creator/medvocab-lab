const API = 'https://script.google.com/macros/s/AKfycbwM5oa8sqlqjWg_kw5IAjFovKI7Hfh1skigCltsvnH6u-ktMflNDrzCNWMqUTzuGI-X/exec';
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const nl = s => String(s || '').replace(/\n/g, '<br>');
const wait = ms => new Promise(r => setTimeout(r, ms));
async function call(body, tries = 1) {           // gửi lên máy chủ, tự thử lại khi mạng lỗi
  for (let i = 1; ; i++) {
    try {
      const r = await fetch(API, { method: 'POST', body: JSON.stringify(body) });
      return await r.json();
    } catch (e) {
      if (i >= tries) throw new Error('Không kết nối được máy chủ. Kiểm tra mạng rồi thử lại.');
      await wait(1000 * i + Math.random() * 1500);
    }
  }
}
async function openBin(url, key) {               // tải và giải mã
  for (let i = 1; ; i++) {
    try {
      const r = await fetch(url); if (!r.ok) throw 0;
      const b = new Uint8Array(await r.arrayBuffer());
      const k = await crypto.subtle.importKey('raw', Uint8Array.from(atob(key), c => c.charCodeAt(0)), 'AES-GCM', false, ['decrypt']);
      return await crypto.subtle.decrypt({ name: 'AES-GCM', iv: b.slice(0, 12) }, k, b.slice(12));
    } catch (e) { if (i >= 4) throw new Error('Không tải được đề. Kiểm tra mạng rồi thử lại.'); await wait(1200 * i); }
  }
}
const loadExam = async (id, key) => JSON.parse(new TextDecoder().decode(await openBin(`data/${id}.bin`, key)));
