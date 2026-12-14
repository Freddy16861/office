import test from 'node:test';
import assert from 'node:assert/strict';
import { loadPageImage } from './client/src/utils/page-image.js';
const wait = () => new Promise(resolve => setTimeout(resolve, 20));
const image = () => ({ isConnected: true, style: {}, src: '' });

test('transient page failures recover without leaving a broken image', async () => {
  const img = image(); let loaded = 0; let failed = 0;
  loadPageImage(img, '/page?w=1800&v=2', {retryDelay: 1, onLoad: () => loaded++, onError: () => failed++});
  img.onerror(); await wait();
  assert.match(img.src, /retry=1$/);
  img.onload(); assert.equal(loaded, 1); assert.equal(failed, 0);
  assert.equal(img.style.visibility, '');
});
test('persistent failure is bounded and manual reload recovers', async () => {
  const img = image(); let failed = 0;
  loadPageImage(img, '/page', {retryDelay: 1, onError: () => failed++});
  for(let i=0;i<3;i++) {img.onerror(); await wait();}
  assert.equal(failed, 1); assert.equal(img.style.visibility, 'hidden');
  loadPageImage(img, '/page'); img.onload();
  assert.equal(img.style.visibility, '');
});
test('old retry cannot replace a newer revision or a detached page', async () => {
  const img = image();
  loadPageImage(img, '/old', {retryDelay: 1}); img.onerror();
  loadPageImage(img, '/new', {retryDelay: 1}); await wait(); assert.equal(img.src, '/new');
  img.onerror(); img.isConnected = false; await wait(); assert.equal(img.src, '/new');
});
