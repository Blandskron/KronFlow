#!/usr/bin/env node
// Copies the KronFlow Design System into each app so every Docker build context stays independent.
//   node ../design-system/scripts/sync.mjs          -> writes the copies
//   node ../design-system/scripts/sync.mjs --check  -> exits 1 when a copy differs from the source
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const apps = ['app', 'landing'].map((name) => path.resolve(root, '..', name));
const files = [
  'index.css',
  'tokens/primitives.css',
  'tokens/semantic.css',
  'tokens/components.css',
  'base/base.css',
  'components/atoms.css',
  'components/molecules.css'
];
const publicFiles = ['theme-init.js'];
const angularFiles = [
  ['angular/theme.service.ts', 'src/app/core/services/theme.service.ts'],
  ['angular/theme.service.spec.ts', 'src/app/core/services/theme.service.spec.ts'],
  ['angular/theme-toggle.component.ts', 'src/app/shared/ui/theme-toggle.component.ts']
];
const header = '/* GENERATED from frontend/design-system — edit the source and run `npm run ds:sync`. */\n';
const check = process.argv.includes('--check');

const targets = [];
for (const app of apps) {
  for (const file of files) targets.push([file, path.join(app, 'src/styles/kronflow-ds', file), header]);
  for (const file of publicFiles) targets.push([file, path.join(app, 'public', file), header.replace('/*', '//').replace(' */', '')]);
  for (const [file, dest] of angularFiles) targets.push([file, path.join(app, dest), header.replace('/*', '//').replace(' */', '')]);
}

let drift = 0;
for (const [source, target, banner] of targets) {
  const normalize = (text) => text.replace(/\r\n/g, '\n');
  const expected = banner + normalize(fs.readFileSync(path.join(root, source), 'utf8'));
  const current = fs.existsSync(target) ? normalize(fs.readFileSync(target, 'utf8')) : null;
  if (current === expected) continue;
  if (check) {
    drift++;
    console.error(`design-system drift: ${path.relative(path.resolve(root, '..'), target)}`);
  } else {
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, expected);
    console.log(`synced ${path.relative(path.resolve(root, '..'), target)}`);
  }
}
if (check && drift) {
  console.error('Run `npm run ds:sync` from frontend/app or frontend/landing.');
  process.exit(1);
}
if (check) console.log('design-system copies are in sync');
