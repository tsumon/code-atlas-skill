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

for (const file of ['skills/code-atlas/assets/template.html', 'docs/index.html', 'docs/demo.html']) {
  test(file + ': global search preserves uncovered source destinations and authored steps', () => {
    const html = readFileSync(new URL('../' + file, import.meta.url), 'utf8');
    const source = ['getTabFiles', 'runGlobalSearch', 'openSearchResult']
      .map((name) => templateFunction(html, name)).join('\n');
    const files = [
      { id: 'api', path: 'api.py', codeLines: ['api = True'] },
      { id: 'worker', path: 'worker.py', startLine: 40, codeLines: ['covered_marker', 'uncovered_target'] },
    ];
    const tabs = [
      { label: 'Other', steps: [] },
      { label: 'Worker', files, steps: [
        { fileId: 'api', title: 'API overview', lines: [1, 1] },
        { fileId: 'worker', title: 'Worker overview', lines: [1, 1] },
      ] },
    ];
    const state = { tabIdx: 0, stepIdx: 0, filterText: 'hide', searchLine: null };
    const calls = [];
    const input = { value: 'hide' };
    const results = {
      children: [],
      set innerHTML(_) { this.children = []; },
      appendChild(child) { this.children.push(child); },
    };
    const { runGlobalSearch } = runInNewContext(source + '\n({ runGlobalSearch });', {
      DATA: { tabs }, state, elSearchResults: results, elFilterInput: input,
      document: { createElement: (tagName) => ({ tagName }) },
      escapeHtml: String,
      closeSearchModal() {},
      stopAutoplay() {},
      selectTab(tIdx, sIdx = 0) { state.tabIdx = tIdx; state.stepIdx = sIdx; calls.push(['tab', tIdx, sIdx]); },
      selectStep(sIdx) { state.stepIdx = sIdx; calls.push(['step', sIdx]); },
      renderFileTabs() {},
      renderCodePane() { calls.push(['source', state.activeFileId, state.searchLine]); },
    });
    function click(query) {
      runGlobalSearch(query);
      assert.equal(results.children.length, 1);
      assert.equal(results.children[0].tagName, "button");
      assert.equal(results.children[0].type, "button");
      results.children[0].onclick();
    }
    click('uncovered_target');
    assert.match(results.children[0].innerHTML, /Worker · L41/);
    assert.deepEqual(calls, [['tab', 1, 0], ['source', 'worker', 2]]);
    assert.equal(input.value, '');
    assert.equal(state.filterText, '');
    calls.length = 0;
    state.stepIdx = 1;
    click('uncovered_target');
    assert.deepEqual(calls, [['source', 'worker', 2]]);
    assert.equal(state.stepIdx, 1);
    calls.length = 0;
    state.filterText = input.value = 'unrelated filter';
    click('covered_marker');
    assert.deepEqual(calls, [['step', 1]]);
    assert.equal(state.filterText, '');
    assert.equal(input.value, '');
    calls.length = 0;
    state.filterText = input.value = 'other file';
    click('API overview');
    assert.deepEqual(calls, [['step', 0]]);
    assert.equal(state.filterText, '');
    assert.equal(input.value, '');
    runGlobalSearch('missing');
    assert.deepEqual(results.children, []);
  });
}

for (const file of ['skills/code-atlas/assets/template.html', 'docs/index.html', 'docs/demo.html']) {
  test(file + ': search isolates walkthrough keyboard navigation', () => {
    const html = readFileSync(new URL('../' + file, import.meta.url), 'utf8');
    const handler = html.match(/^      window\.addEventListener\("keydown", \(e\) => \{\n[\s\S]*?^      \}\);/m);
    assert.ok(handler);
    let onKey;
    let searchOpen = false;
    const state = { stepIdx: 2 };
    const steps = [];
    let stops = 0;
    runInNewContext(handler[0], {
      window: { addEventListener(_, fn) { onKey = fn; } },
      document: { activeElement: { tagName: 'BUTTON' } },
      elSearchModal: { classList: { contains: (name) => name === 'open' && searchOpen } },
      elBriefModal: { classList: { remove() {} } },
      openSearchModal() { searchOpen = true; },
      closeSearchModal() { searchOpen = false; },
      stopAutoplay() { stops += 1; },
      selectStep(step) { steps.push(step); state.stepIdx = step; },
      state,
    });
    function press(key, ctrlKey = false) {
      let prevented = false;
      onKey({ key, ctrlKey, preventDefault() { prevented = true; } });
      return prevented;
    }
    assert.equal(press('k', true), true);
    assert.equal(searchOpen, true);
    for (const key of ['ArrowLeft', 'ArrowRight', 'Enter', ' ']) assert.equal(press(key), false);
    assert.deepEqual(steps, []);
    assert.equal(stops, 0);
    press('Escape');
    assert.equal(searchOpen, false);
    assert.equal(press('ArrowRight'), true);
    assert.equal(press('ArrowLeft'), true);
    assert.deepEqual(steps, [3, 2]);
    assert.equal(stops, 2);
  });
}

for (const file of ['skills/code-atlas/assets/template.html', 'docs/index.html', 'docs/demo.html']) {
  test(file + ': cancelling search restores the invoking control', () => {
    const html = readFileSync(new URL('../' + file, import.meta.url), 'utf8');
    const source = ['openSearchModal', 'closeSearchModal']
      .map((name) => templateFunction(html, name)).join('\n');
    const document = { body: {} };
    const control = () => ({
      isConnected: true,
      focus() { document.activeElement = this; },
    });
    const filter = control();
    const button = control();
    const input = control();
    const classes = new Set();
    const { openSearchModal, closeSearchModal } = runInNewContext(
      'let searchOpener = null;\n' + source + '\n({ openSearchModal, closeSearchModal });',
      {
        document, elGlobalSearchInput: input,
        elSearchModal: { classList: {
          add: name => classes.add(name),
          contains: name => classes.has(name),
          remove: name => classes.delete(name),
        } },
        $: () => button, runGlobalSearch() {},
      },
    );
    filter.focus();
    openSearchModal();
    assert.equal(document.activeElement, input);
    openSearchModal();
    closeSearchModal();
    assert.equal(document.activeElement, filter);

    openSearchModal(button);
    closeSearchModal();
    assert.equal(document.activeElement, button);

    filter.focus();
    openSearchModal();
    closeSearchModal(false);
    assert.equal(document.activeElement, button);

    filter.focus();
    openSearchModal();
    filter.isConnected = false;
    closeSearchModal();
    assert.equal(document.activeElement, button);
  });
}
