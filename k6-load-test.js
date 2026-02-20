import http from 'k6/http';
import { check, sleep } from 'k6';

export const options = {
  stages: [
    { duration: '10s', target: 50 },  // Разгоняемся до 50 виртуальных пользователей
    { duration: '30s', target: 50 },  // Держим нагрузку
    { duration: '10s', target: 0 },   // Снижаем
  ],
};

export default function () {
  const url = 'http://localhost:8000/v1/chat/completions';
  const payload = JSON.stringify({
    model: "gpt-3.5-turbo",
    messages: [{ role: "user", content: "Hello, what is 2+2?" }]
  });

  const params = {
    headers: {
      'Content-Type': 'application/json',
      'Authorization': 'Bearer test-key'
    },
  };

  const res = http.post(url, payload, params);

  check(res, {
    'status is 200 or 429': (r) => r.status === 200 || r.status === 429,
    'response time < 200ms': (r) => r.timings.duration < 200, // Благодаря Redis это будет < 10ms
  });
  sleep(1);
}