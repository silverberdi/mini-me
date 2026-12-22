import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const backlogSource = fs.readFileSync(
  new URL('../src/app/features/backlog/backlog.component.ts', import.meta.url),
  'utf8'
);
const markdownSource = fs.readFileSync(
  new URL('../src/app/shared/markdown.ts', import.meta.url),
  'utf8'
);

test('backlog removes outer header card and subtitle text', () => {
  assert.doesNotMatch(backlogSource, /Gestión y observabilidad de solicitudes remotas sincronizadas desde GitHub Issues\./);
  assert.match(backlogSource, /data-testid="backlog-header"/);
});

test('backlog paginates pending and closed requests with 5 items per page', () => {
  assert.match(backlogSource, /readonly pageSize = 5;/);
  assert.match(backlogSource, /pagedPendingRequests/);
  assert.match(backlogSource, /pagedClosedRequests/);
  assert.match(backlogSource, /data-testid="backlog-pagination-pending"/);
  assert.match(backlogSource, /data-testid="backlog-pagination-closed"/);
});

test('backlog provides a native dialog modal that renders issue markdown instead of raw text', () => {
  assert.match(backlogSource, /<dialog #issueModal[\s\S]*?closedby="any"[\s\S]*?data-testid="backlog-issue-modal"/);
  assert.match(backlogSource, /openIssueModal\(req\)/);
  assert.match(backlogSource, /data-testid="backlog-view-issue"/);
  assert.match(backlogSource, /data-testid="backlog-issue-modal-close"/);
  assert.match(backlogSource, /data-testid="backlog-issue-markdown"[\s\S]*?\[innerHTML\]="renderedIssueBody\(\)"/);
  assert.match(markdownSource, /export function renderMarkdownToHtml/);
  assert.match(markdownSource, /escapeHtml/);
});
