import assert from 'node:assert/strict';
import fs from 'node:fs';
import ts from 'typescript';
import test from 'node:test';

const source = fs.readFileSync(new URL('../src/app/features/proyectos/proyectos.component.ts', import.meta.url), 'utf8');
const start = source.indexOf('  private reviewModelKey(');
const end = source.indexOf('  friendlyDeepseekName(', start);
assert.ok(start >= 0 && end > start);
const code = ts.transpileModule(`class Guard { ${source.slice(start, end)} }`, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText;
const guard = new Function(`${code}; return new Guard();`)();
const m4 = 'openrouter/minimax/minimax-m4';
const deepseek = 'openrouter/deepseek/deepseek-v4-pro';
guard.availableModels = [
  { id: m4, provider_id: 'openrouter', agent: 'opencode' },
  { id: deepseek, provider_id: 'openrouter', agent: 'opencode' },
  { id: 'claude-sonnet-5-5-medium', variants: { high: 'claude-sonnet-5-5-high' } },
];

test('MiniMax author and DeepSeek reviewer can share OpenRouter without a conflict', () => {
  assert.equal(guard.isReviewerConflict({ thinking: m4, execution: m4, independent_review: deepseek }), false);
});

test('rejects author as reviewer despite routing suffix or effort variant', () => {
  assert.equal(guard.isReviewerConflict({ thinking: m4, execution: deepseek, independent_review: m4 + ':nitro' }), true);
  assert.equal(guard.isReviewerConflict({
    thinking: m4, execution: 'claude-sonnet-5-5-medium', independent_review: 'claude-sonnet-5-5-high',
  }), true);
});

test('rejects fallback identical to execution while allowing thinking to match execution', () => {
  assert.equal(guard.isFallbackConflict({ execution: m4, fallback: m4 }), true);
  assert.equal(guard.isFallbackConflict({ execution: m4, fallback: m4 + ':nitro' }), true);
  assert.equal(guard.isFallbackConflict({ execution: m4, fallback: deepseek }), false);
  assert.equal(guard.isReviewerConflict({ thinking: m4, execution: m4, independent_review: deepseek }), false);
});
