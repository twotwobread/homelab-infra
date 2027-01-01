import http from 'k6/http';
import { check } from 'k6';

export const options = {
  duration: '5m',
  vus: 4,
  maxRedirects: 0,
  thresholds: {
    checks: ['rate>0.99'],
    http_req_failed: ['rate<0.01'],
  },
};

// Forward the original home Pod to loopback. Do not follow redirects.
export default function () {
  const res = http.get('http://127.0.0.1:18080/work', { timeout: '4s' });
  check(res, {
    'HTTP 200 with expected run': (r) =>
      r.status === 200 && (__ENV.RUN_ID ? r.body === __ENV.RUN_ID : /^cpu-[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}$/.test(r.body)),
  });
}
