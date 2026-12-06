import assert from 'node:assert/strict';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { createElement } from 'react';
import { renderToString } from 'react-dom/server';
import { useKeyedEffect, useMountEffect, useOnceWhen } from './use-mount-effect';

// A render React sets aside (a lazy section under Suspense) is never mounted: nothing may be asked, started or
// claimed while rendering, or its answer reaches a component that does not exist and what it claimed is lost.
test('a render asks nothing: reads start only once the component is on screen', () => {
  const calls: string[] = [];
  function Probe() {
    useMountEffect(() => { calls.push('mount'); });
    useOnceWhen(true, () => { calls.push('when'); });
    useKeyedEffect('a', () => { calls.push('keyed'); });
    return createElement('p', null, 'x');
  }
  assert.equal(renderToString(createElement(Probe)), '<p>x</p>');
  assert.deepEqual(calls, []);
});

const sources = (dir: string): string[] => readdirSync(dir).flatMap(name => {
  const path = join(dir, name);
  if (statSync(path).isDirectory()) return sources(path);
  return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
});

test('no component starts a read while rendering behind a «first time» guard', () => {
  const guard = /if \(!(?:asked|started|askedWho|askedOrgs)\.current\b|if \((?:asked|loaded)\.current !== /;
  const offenders = sources(new URL('..', import.meta.url).pathname).filter(path => guard.test(readFileSync(path, 'utf8')));
  assert.deepEqual(offenders, []);
});
