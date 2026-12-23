// The player can ask for arbitrary byte ranges. Fetch complete, versioned parts so
// overlapping requests and later page visits share the browser's private HTTP cache.
self.addEventListener('install', event => event.waitUntil(self.skipWaiting()));
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));

self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method === 'GET' && request.destination === 'video' && url.origin === self.location.origin &&
      /^\/(?:s|public\/categories)\/[^/]+\/media\/\d+$/.test(url.pathname) &&
      url.searchParams.has('v') && url.searchParams.get('play') === '1') {
    event.respondWith(playVideo(request, url));
  }
});

async function playVideo(request, url) {
  const range = request.headers.get('Range');
  const match = range && /^bytes=(\d+)-(\d*)$/.exec(range);
  if (range && !match) return fetch(request);

  url.searchParams.delete('play');
  function fetchPart(index) {
    url.searchParams.set('part', String(index));
    return fetch(url.href);
  }

  const first = await fetchPart(0);
  if (!first.ok) return first.status === 404 ? fetch(request) : first;
  const size = Number(first.headers.get('X-Video-Size'));
  const firstBytes = new Uint8Array(await first.arrayBuffer());
  const partSize = firstBytes.length;
  if (!partSize || !size) return fetch(request);
  let position = match ? Number(match[1]) : 0;
  const end = match && match[2] ? Math.min(Number(match[2]), size - 1) : size - 1;
  if (position > end) {
    return new Response(null, { status: 416, headers: { 'Content-Range': 'bytes */' + size } });
  }
  const headers = {
    'Content-Type': first.headers.get('Content-Type'),
    'Content-Length': String(end - position + 1),
    'Accept-Ranges': 'bytes',
  };
  if (range) headers['Content-Range'] = 'bytes ' + position + '-' + end + '/' + size;

  let cancelled = false;
  const stream = new ReadableStream({
    async pull(controller) {
      const index = Math.floor(position / partSize);
      let bytes = firstBytes;
      if (index > 0) {
        const response = await fetchPart(index);
        if (!response.ok) throw new Error('Video part ' + response.status);
        bytes = new Uint8Array(await response.arrayBuffer());
      }
      if (cancelled || request.signal.aborted) {
        if (!cancelled) controller.close();
        return;
      }
      const offset = position % partSize;
      const slice = bytes.subarray(offset, offset + end - position + 1);
      if (!slice.length) throw new Error('Incomplete video part');
      controller.enqueue(slice);
      position += slice.length;
      if (position > end) controller.close();
    },
    cancel() { cancelled = true; },
  });
  return new Response(stream, { status: range ? 206 : 200, headers });
}
