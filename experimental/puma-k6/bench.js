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
  if (!PATHS[key]) {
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
  if (!Number.isFinite(rate) || rate <= 0) {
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
        calibration: openArrival(requireRate(), __ENV.K6_DURATION || '30s', 'calibration'),
      },
    };
  }
  if (MODE === 'benchmark') {
    const warmup = __ENV.K6_WARMUP || '30s';
    const measure = __ENV.K6_DURATION || '60s';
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

export const options = buildOptions();

export function hit() {
  const response = http.get(requestUrl(), { tags: { name: 'bench' } });
  check(response, { 'sem erro de servidor': (item) => item.status < 500 });
}

function valuesOf(data, name) {
  const metric = data.metrics[name];
  return metric ? metric.values : null;
}

export function handleSummary(data) {
  const measure = {};
  PHASE_METRICS.forEach((name) => {
    measure[name] = valuesOf(data, name);
  });
  const line = JSON.stringify({
    mode: MODE,
    target: requestUrl(),
    measure: measure,
    warmup_excluded: true,
  });
  return { stdout: `${line}\n` };
}
