import test from 'node:test';
import assert from 'node:assert/strict';

const standalone = await import('./client/src/utils/hosting.js?standalone');
globalThis.__PA_OFFICE__ = {base:'/api/handy-tools/office',csrf:'test-csrf',user:'1'};
const hosted = await import('./client/src/utils/hosting.js?hosted');

test('standalone paths and options are preserved', () => {
  const options = {method:'POST'};
  assert.equal(standalone.officeUrl('/api/doc/open'), '/api/doc/open');
  assert.equal(standalone.officeOptions(options), options);
});
test('hosted URLs prefix once for requests, nested downloads and watermark images', () => {
  const url = '/api/handy-tools/office/api/pdf/watermark/session/a/page/0';
  assert.equal(hosted.officeUrl('/api/doc/open'), '/api/handy-tools/office/api/doc/open');
  assert.equal(hosted.officeUrl(url), url);
  assert.deepEqual(hosted.officeResponse({files:[{download_url:'/api/download/a.pdf'}]}),
    {files:[{download_url:'/api/handy-tools/office/api/download/a.pdf'}]});
  assert.equal(hosted.officeUrl('blob:local'), 'blob:local');
});
test('session CSRF is applied to mutations and existing multipart headers survive', () => {
  const write = hosted.officeOptions({method:'POST',headers:{'Content-Type':'application/json'}});
  assert.equal(write.headers.get('X-CSRF-Token'), 'test-csrf');
  assert.equal(write.headers.get('Content-Type'), 'application/json');
  assert.equal(hosted.officeOptions().headers.has('X-CSRF-Token'), false);
});
