import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { runInNewContext } from 'node:vm';

const cases = [
  ['docs/architecture.md', 'docs/architecture.md'],
  ['docs/architecture#notes.md', 'docs/architecture%23notes.md'],
  ['docs/perf?/50% complete.md', 'docs/perf%3F/50%25%20complete.md'],
  ['参考/模型 接入.md', '%E5%8F%82%E8%80%83/%E6%A8%A1%E5%9E%8B%20%E6%8E%A5%E5%85%A5.md'],
  ['docs/literal%23.md', 'docs/literal%2523.md'],
  ['docs/notes).md', 'docs/notes%29.md'],
  ['docs/(notes.md', 'docs/%28notes.md'],
];

function templateFunction(html, name) {
  const body = html.match(new RegExp('^      function ' + name + '\\([^\\n]*\\{\\n[\\s\\S]*?^      }', 'm'));
  assert.ok(body, 'Missing template function: ' + name);
  return body[0];
}

const repoUrl = 'https://github.com/example/fixture';
const ref = 'd1d17e5b7314ca6faa992ed0323196a31c9f9a8b';
const base = repoUrl + '/blob/' + ref + '/';

for (const file of ['skills/code-atlas/assets/template.html', 'docs/index.html', 'docs/demo.html']) {
  const html = readFileSync(new URL('../' + file, import.meta.url), 'utf8');
  const helpers = ['getTabFiles', 'getStepFile', 'buildGitHubSourceUrl', 'exportMarkdownNotes']
    .map((name) => templateFunction(html, name)).join('\n');

  for (const [path, encodedPath] of cases) {
    test(file + ': ' + path, () => {
      const tab = {
        mode: 'code',
        label: 'Fixture',
        files: [{ id: 'notes', path, startLine: 7 }],
        steps: [{ title: 'Read', fileId: 'notes', lines: [1, 2], realLines: [10, 11] }]
      };
      let notes;
      const env = runInNewContext(helpers + '\n({ buildGitHubSourceUrl, exportMarkdownNotes });', {
        DATA: { project: { name: 'Fixture', repoUrl: repoUrl + '/', commit: ref }, tabs: [tab] },
        Blob: class { constructor(parts) { notes = parts.join(''); } },
        URL: { createObjectURL: () => 'blob:fixture', revokeObjectURL() {} },
        document: { createElement: () => ({ click() {} }) },
        showToast() {}
      });

      const url = env.buildGitHubSourceUrl(tab, tab.files[0], tab.steps[0]);
      assert.equal(url, base + encodedPath + '#L10-L11');
      const parsed = new URL(url);
      assert.equal(decodeURIComponent(parsed.pathname.split('/').slice(5).join('/')), path);
      assert.equal(parsed.search, '');
      assert.equal(parsed.hash, '#L10-L11');
      assert.equal(env.buildGitHubSourceUrl(tab, tab.files[0], { lines: [2, 2] }), base + encodedPath + '#L8');
      assert.equal(env.buildGitHubSourceUrl(tab, tab.files[0], null), base + encodedPath);
      assert.equal(env.buildGitHubSourceUrl({ ...tab, mode: 'tree' }, tab.files[0], tab.steps[0]), null);
      env.exportMarkdownNotes();
      assert.ok(notes.includes('[' + path + ':L10-L11](' + url + ')'), notes);
    });
  }
}
