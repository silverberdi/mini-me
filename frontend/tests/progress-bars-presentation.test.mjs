import assert from 'node:assert/strict';
import fs from 'node:fs';
import { test } from 'node:test';
import ts from 'typescript';

const presentationPath = new URL('../src/app/shared/pipeline-stage-presentation.ts', import.meta.url);
const presentationSource = fs.readFileSync(presentationPath, 'utf8');
const transpiled = ts.transpileModule(presentationSource, {
  compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022 },
}).outputText;
const mod = await import(`data:text/javascript;base64,${Buffer.from(transpiled).toString('base64')}`);

test('getGlobalPipelineProgress maps OpenSpec, PR, E2E and terminal stages', () => {
  const impl = mod.getGlobalPipelineProgress('IMPLEMENTING');
  assert.equal(impl.step, 5);
  assert.equal(impl.total, 13);
  assert.equal(impl.label, 'Implementación');

  const e2e = mod.getGlobalPipelineProgress('POST_PR1_E2E_PENDING');
  assert.equal(e2e.label, 'E2E Staging');
  assert.ok(e2e.percent > impl.percent && e2e.percent < 100);

  const done = mod.getGlobalPipelineProgress('COMPLETED');
  assert.equal(done.percent, 100);
});

test('getNonOpenSpecStageProgress is null for native OpenSpec stages', () => {
  for (const stage of ['EXPLORING', 'PROPOSING', 'VALIDATING', 'IMPLEMENTING', 'VERIFYING', 'DOC_CLOSING']) {
    assert.equal(
      mod.getNonOpenSpecStageProgress({
        stage,
        stop_details: { required_project_ci_checks: [{ status: 'completed', conclusion: 'success' }] },
      }),
      null
    );
  }
});

test('getNonOpenSpecStageProgress reflects real checks in PR1_PENDING and POST_PR1_E2E_PENDING', () => {
  const pr1 = mod.getNonOpenSpecStageProgress({
    stage: 'PR1_PENDING',
    stop_details: {
      required_project_ci_checks: [
        { check_name: 'unit', status: 'completed', conclusion: 'success' },
        { check_name: 'lint', status: 'in_progress', conclusion: null },
      ],
    },
  });
  assert.equal(pr1.percent, 50);
  assert.equal(pr1.indeterminate, true);
  assert.equal(pr1.tone, 'sky');

  const e2eRunning = mod.getNonOpenSpecStageProgress({
    stage: 'POST_PR1_E2E_PENDING',
    stop_details: {
      post_pr1_e2e_evidence: {
        environment: 'staging',
        check_name: 'deploy-and-e2e',
        status: 'in_progress',
        url: 'https://github.com/Pilopia/multiplo/actions/runs/1',
      },
    },
  });
  assert.equal(e2eRunning.indeterminate, true);
  assert.equal(e2eRunning.tone, 'sky');
  assert.match(e2eRunning.title, /deploy-and-e2e/);

  const e2ePass = mod.getNonOpenSpecStageProgress({
    stage: 'POST_PR1_E2E_PENDING',
    stop_details: {
      post_pr1_e2e_evidence: {
        environment: 'staging',
        check_name: 'deploy-and-e2e',
        status: 'completed',
        conclusion: 'success',
      },
    },
  });
  assert.equal(e2ePass.percent, 100);
  assert.equal(e2ePass.tone, 'emerald');
});

test('TrabajoActualComponent renders global and non-OpenSpec progress bars while keeping stage illustration', () => {
  const componentSrc = fs.readFileSync(
    new URL('../src/app/features/trabajo-actual/trabajo-actual.component.ts', import.meta.url),
    'utf8'
  );
  assert.match(componentSrc, /data-testid="global-pipeline-progress"/);
  assert.match(componentSrc, /data-testid="non-openspec-stage-progress"/);
  assert.match(componentSrc, /data-testid="stage-illustration"/);
  assert.match(componentSrc, /data-testid="current-run-stage"/);
  assert.doesNotMatch(componentSrc, /10 Etapas Verificables/);
});
