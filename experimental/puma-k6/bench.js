import http from 'k6/http';
import { check } from 'k6';

// Origem autorizada. O caminho entra por K6_PATH e nao cria outro host.
const TARGET = 'http://puma-bench.saude-homolog.svc:3000/';
const PATHS = { health: 'health', login: 'login' };
const MODE = __ENV.K6_MODE || 'smoke';
const PHASE_METRICS = [
  'http_req_duration{phase:measure}',
  'http_reqs{phase:measure}',
  'http_req_failed{phase:measure}',
  'checks{phase:measure}',
  'dropped_iterations{phase:measure}',
  'iterations{phase:measure}',
];

function requestUrl() {
  const key = __ENV.K6_PATH || 'health';
  if (!Object.prototype.hasOwnProperty.call(PATHS, key)) {
    throw new Error('K6_PATH fora da lista autorizada');
  }
  return TARGET + PATHS[key];
}

function requireRate() {
  const raw = __ENV.K6_RATE;
  if (!raw) {
    throw new Error('K6_RATE ausente. A taxa so entra depois de evidencia e aprovacao.');
  }
  const rate = Number(raw);
  if (!Number.isSafeInteger(rate) || rate <= 0) {
    throw new Error('K6_RATE invalido.');
  }
  return rate;
}

function openArrival(rate, duration, phase, startTime) {
  const scenario = {
    executor: 'constant-arrival-rate',
    rate: rate,
    timeUnit: '1s',
    duration: duration,
    preAllocatedVUs: 5,
    maxVUs: 20,
    gracefulStop: phase === 'warmup' ? '0s' : '30s',
    tags: { phase: phase },
    exec: 'hit',
  };
  if (startTime) {
    scenario.startTime = startTime;
  }
  return scenario;
}

function buildOptions() {
  if (MODE === 'smoke') {
    return {
      scenarios: {
        smoke: {
          executor: 'shared-iterations',
          vus: 1,
          iterations: 1,
          maxDuration: '30s',
          tags: { phase: 'smoke' },
          exec: 'hit',
        },
      },
    };
  }
  if (MODE === 'calibration') {
    return {
      scenarios: {
        calibration: openArrival(requireRate(), __ENV.BENCH_DURATION || '30s', 'calibration'),
      },
    };
  }
  if (MODE === 'benchmark') {
    const warmup = __ENV.K6_WARMUP || '30s';
    const measure = __ENV.BENCH_DURATION || '60s';
    const rate = requireRate();
    return {
      scenarios: {
        warmup: openArrival(rate, warmup, 'warmup'),
        measure: openArrival(rate, measure, 'measure', warmup),
      },
    };
  }
  throw new Error('K6_MODE invalido. Use smoke, calibration ou benchmark.');
}

const configured = buildOptions();
configured.summaryTrendStats = ['avg', 'min', 'med', 'max', 'p(90)', 'p(95)', 'p(99)'];
configured.thresholds = { checks: ['rate==1'] };
// Materialization thresholds below are not application performance SLOs.
if (MODE === 'benchmark') {
  PHASE_METRICS.forEach((name) => { configured.thresholds[name] = ['count>=0']; });
  configured.thresholds['http_req_duration{phase:measure}'] = ['p(95)>=0'];
  configured.thresholds['http_req_failed{phase:measure}'] = ['rate>=0'];
  configured.thresholds['checks{phase:measure}'] = ['rate==1'];
}
export const options = configured;

export function hit() {
  const response = http.get(requestUrl(), { timeout: '30s', redirects: 0, tags: { name: 'bench' } });
  check(response, { 'resposta valida': (item) => {
    if (item.status !== 200) return false;
    if ((__ENV.K6_PATH || 'health') === 'login') return /<form[\s>]/i.test(item.body) && /type=[\"']password[\"']/i.test(item.body);
    try { const body = item.json(); return body.status === 'ok' && body.checks && body.checks.database === 'ok' && body.checks.migrations === 'ok'; } catch (_) { return false; }
  }, 'HTTP 200': (item) => item.status === 200 });
}

function valuesOf(data, name) {
  const metric = (data.metrics || {})[name];
  return metric && metric.values ? metric.values : null;
}

export function handleSummary(data) {
  const measure = {};
  PHASE_METRICS.forEach((name) => {
    measure[name] = valuesOf(data, name);
  });
  const phase = (key) => measure[key + '{phase:measure}'] || {};
  const requests = phase('http_reqs').count;
  const iterations = phase('iterations').count;
  const drops = phase('dropped_iterations').count;
  const observed = Number.isSafeInteger(drops) && drops >= 0;
  const duration = phase('http_req_duration');
  const validRate = (v) => Number.isFinite(v) && v >= 0 && v <= 1;
  const checks = (data.metrics || {}).checks;
  const line = JSON.stringify({
    mode: MODE,
    target: requestUrl(),
    measure: measure,
    warmup_excluded: MODE === 'benchmark',
    drops_observed: observed,
    complete: MODE === 'benchmark' && observed &&
      Number.isSafeInteger(requests) && requests > 0 && requests === iterations &&
      Number.isFinite(duration['p(95)']) && duration['p(95)'] >= 0 &&
      Number.isFinite(duration['p(99)']) && duration['p(99)'] >= duration['p(95)'] &&
      validRate(phase('http_req_failed').rate) && validRate(phase('checks').rate) &&
      Boolean(checks && checks.values && validRate(checks.values.rate)),
    http_checks_passed: Boolean(checks && checks.values && checks.values.rate === 1),
  });
  return { stdout: `${line}\n` };
}
