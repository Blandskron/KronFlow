// Disposable TLS edge on the provider side of the isolated network.
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import https from 'node:https';
import http from 'node:http';

process.umask(0o077);
execFileSync('openssl', ['req', '-new', '-x509', '-nodes', '-newkey', 'rsa:2048',
  '-keyout', '/tmp/server.key', '-out', '/tmp/lab.crt', '-days', '1',
  '-subj', '/CN=id.example.test', '-addext', 'subjectAltName=DNS:id.example.test'],
  {stdio: 'ignore'});
https.createServer({
  key: readFileSync('/tmp/server.key'), cert: readFileSync('/tmp/lab.crt')
}, (req, res) => {
  const upstream = http.request({
    agent: false, // no reuse: the provider may be closing an idle connection
    hostname: '127.0.0.1', port: 8000, method: req.method, path: req.url,
    headers: {...req.headers, connection: 'close', host: 'id.example.test:8443',
      'x-forwarded-proto': 'https', 'x-forwarded-for': req.socket.remoteAddress}
  }, response => {
    res.writeHead(response.statusCode, response.headers);
    response.pipe(res);
  });
  upstream.on('error', () => res.writeHead(502).end());
  req.pipe(upstream);
}).listen(8443, '0.0.0.0');
